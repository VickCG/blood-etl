import type { Config } from './config.js';
import { countsSchema, qualitySchema, readReport } from './delivery.js';
import { type AttemptStatus, type Exit, launch, readStatus, runToEnd, type Running } from './engine.js';
import { type Claim, claimOf, type ExecutionState, type Receipt, Receipts } from './receipts.js';
import { codeOf, Refusal } from './refusal.js';
import type { Job, Registry } from './registry.js';

const ACTIVE: ExecutionState[] = ['accepted', 'running', 'cancelling'];
const SERVER_TERMINATION = 'E_SHUTDOWN';

export type Handle = { run_id: string; attempt_id: string; status: ExecutionState };

export type Progress = Handle & {
  phase?: string;
  processed_bytes?: number;
  committed_bytes: number;
  total_bytes?: number;
  rows: number;
};

export type Result = Handle & {
  reason?: string;
  quality_status?: 'pass' | 'hold';
  counts?: ReturnType<typeof countsSchema.parse>;
  manifest_uri?: string;
  manifest_sha256?: string;
};

type Owned = { process: Running; stopReason: string | undefined; settled: Promise<void> };

function handleOf(receipt: Receipt): Handle {
  return { run_id: receipt.run_id, attempt_id: receipt.attempt_id, status: receipt.state };
}

export function manifestUri(job: Job): string {
  return `blood://runs/${job.runId}/${job.attemptId}/manifest`;
}

export class Supervisor {
  private readonly config: Config;
  private readonly registry: Registry;
  private readonly receipts: Receipts;
  private readonly owned = new Map<string, Owned>();
  private queue: Promise<unknown> = Promise.resolve();
  private isStopping = false;

  constructor(config: Config, registry: Registry) {
    this.config = config;
    this.registry = registry;
    this.receipts = new Receipts(config);
  }

  private serialize<T>(action: () => Promise<T>): Promise<T> {
    const next = this.queue.then(action, action);
    this.queue = next.catch(() => undefined);
    return next;
  }

  start(jobId: string, requestId: string): Promise<Handle> {
    return this.serialize(async () => {
      const job = await this.registry.job(jobId);
      const claim = claimOf(requestId, 'run', job);
      if (await this.receipts.isReplay(claim)) return this.replayed(job, claim);

      const known = await this.reconcile(job);
      if (known?.state === 'completed') return this.bind(claim, known);
      if (known !== undefined && ACTIVE.includes(known.state)) throw new Refusal('E_BUSY');
      if (known !== undefined) throw new Refusal('E_RESUME_REQUIRED');
      return this.spawnAttempt(job, claim);
    });
  }

  resume(runId: string, attemptId: string, requestId: string): Promise<Handle> {
    return this.serialize(async () => {
      const job = await this.registry.attempt(runId, attemptId);
      const claim = claimOf(requestId, 'resume', job);
      if (await this.receipts.isReplay(claim)) return this.replayed(job, claim);

      const known = await this.reconcile(job);
      if (known === undefined) throw new Refusal('E_NOT_STARTED');
      if (known.state === 'completed') return this.bind(claim, known);
      if (ACTIVE.includes(known.state)) throw new Refusal('E_BUSY');
      return this.spawnAttempt(job, claim);
    });
  }

  private async bind(claim: Claim, receipt: Receipt): Promise<Handle> {
    await this.receipts.claim(claim);
    return handleOf(receipt);
  }

  private async replayed(job: Job, claim: Claim): Promise<Handle> {
    const known = await this.reconcile(job);
    if (known !== undefined) return handleOf(known);
    return this.spawnAttempt(job, claim);
  }

  private receiptOf(job: Job, state: ExecutionState): Receipt {
    return {
      version: 1,
      run_id: job.runId,
      attempt_id: job.attemptId,
      job_sha256: job.digest,
      engine_sha256: this.config.engine_sha256,
      state,
      reason: null,
      manifest_sha256: null,
    };
  }

  private async spawnAttempt(job: Job, claim: Claim): Promise<Handle> {
    if (this.isStopping) throw new Refusal(SERVER_TERMINATION);
    if (this.owned.size >= this.config.max_running) throw new Refusal('E_BUSY');

    await this.receipts.claim(claim);
    await this.receipts.save(this.receiptOf(job, 'accepted'));
    const process = await this.launchAttempt(job);
    const receipt = this.receiptOf(job, 'running');
    const owned: Owned = { process, stopReason: undefined, settled: Promise.resolve() };
    this.owned.set(job.runId, owned);
    await this.receipts.save(receipt);
    owned.settled = this.supervise(job, owned);
    return handleOf(receipt);
  }

  private async launchAttempt(job: Job): Promise<Running> {
    try {
      return await launch(this.config, ['bundle', job.path, '--progress']);
    } catch (error) {
      await this.receipts.save({ ...this.receiptOf(job, 'failed'), reason: codeOf(error) });
      throw error;
    }
  }

  private async supervise(job: Job, owned: Owned): Promise<void> {
    const timeout = setTimeout(
      () => this.signal(owned, 'E_TIMEOUT'),
      this.config.run_timeout_seconds * 1_000,
    );
    const exit = await owned.process.exit;
    clearTimeout(timeout);
    await this.serialize(async () => {
      try {
        await this.receipts.save(await this.settle(job, exit, owned.stopReason));
      } catch (error) {
        process.stderr.write(`blood-etl-mcp: ${codeOf(error)} while settling a run\n`);
      } finally {
        this.owned.delete(job.runId);
      }
    });
  }

  private signal(owned: Owned, reason: string): void {
    owned.stopReason ??= reason;
    owned.process.child.kill('SIGTERM');
    const force = setTimeout(
      () => owned.process.child.kill('SIGKILL'),
      this.config.stop_grace_seconds * 1_000,
    );
    void owned.process.exit.then(() => clearTimeout(force));
  }

  private async settle(job: Job, exit: Exit, stopReason: string | undefined): Promise<Receipt> {
    if (exit.code === 0 || exit.code === 3) return this.completion(job);
    if (stopReason === undefined && exit.signal === null) {
      const failed = this.receiptOf(job, 'failed');
      return { ...failed, reason: exit.errorCode ?? 'E_ENGINE' };
    }
    const status = await readStatus(this.config, job).catch(() => undefined);
    if (status?.state === 'published') return this.verified(job);
    const state = stopReason === 'E_CANCELLED' ? 'cancelled' : 'interrupted';
    return { ...this.receiptOf(job, state), reason: stopReason ?? 'E_SIGNAL' };
  }

  private async completion(job: Job): Promise<Receipt> {
    try {
      const status = await readStatus(this.config, job);
      if (status.manifest_sha256 === null) throw new Refusal('E_INVALID_DELIVERY');
      await readReport(job, 'quality', status.manifest_sha256);
      await readReport(job, 'summary', status.manifest_sha256);
      return { ...this.receiptOf(job, 'completed'), manifest_sha256: status.manifest_sha256 };
    } catch (error) {
      return { ...this.receiptOf(job, 'failed'), reason: codeOf(error) };
    }
  }

  private async verified(job: Job): Promise<Receipt> {
    const exit = await runToEnd(this.config, ['bundle', job.path]);
    if (exit.code === 0 || exit.code === 3) return this.completion(job);
    return { ...this.receiptOf(job, 'failed'), reason: exit.errorCode ?? 'E_ENGINE' };
  }

  private async reconcile(job: Job): Promise<Receipt | undefined> {
    const receipt = await this.receipts.load(job);
    if (this.owned.has(job.runId) || receipt?.state === 'completed') return receipt;

    const isSettled = receipt !== undefined && !ACTIVE.includes(receipt.state);
    let status: AttemptStatus;
    try {
      status = await readStatus(this.config, job);
    } catch (error) {
      if (isSettled) return receipt;
      return this.persist({ ...this.receiptOf(job, 'failed'), reason: codeOf(error) });
    }
    if (status.state === 'running') return this.receiptOf(job, 'running');
    if (status.state === 'published') return this.persist(await this.verified(job));
    if (receipt === undefined && status.state === 'absent') return undefined;
    if (isSettled) return receipt;
    return this.persist({ ...this.receiptOf(job, 'interrupted'), reason: 'E_INTERRUPTED' });
  }

  private async persist(receipt: Receipt): Promise<Receipt> {
    await this.receipts.save(receipt);
    return receipt;
  }

  private async existing(job: Job): Promise<Receipt> {
    const receipt = await this.reconcile(job);
    if (receipt === undefined) throw new Refusal('E_NOT_STARTED');
    return receipt;
  }

  status(runId: string): Promise<Progress> {
    return this.serialize(async () => {
      const job = await this.registry.run(runId);
      const receipt = await this.existing(job);
      const attempt = await readStatus(this.config, job);
      const progress: Progress = {
        ...handleOf(receipt),
        committed_bytes: attempt.committed_bytes,
        rows: attempt.rows,
      };
      if (attempt.phase !== null) progress.phase = attempt.phase;
      if (attempt.input_bytes > 0) progress.total_bytes = attempt.input_bytes;
      const processed = this.owned.get(runId)?.process.processedBytes();
      if (processed !== undefined) progress.processed_bytes = processed;
      return progress;
    });
  }

  async cancel(runId: string, attemptId: string): Promise<Handle> {
    const owned = await this.serialize(async () => {
      const job = await this.registry.attempt(runId, attemptId);
      const receipt = await this.existing(job);
      const current = this.owned.get(runId);
      if (current === undefined) {
        if (receipt.state === 'completed') return undefined;
        throw new Refusal(receipt.state === 'running' ? 'E_NOT_OWNED' : 'E_NOT_RUNNING');
      }
      await this.receipts.save(this.receiptOf(job, 'cancelling'));
      this.signal(current, 'E_CANCELLED');
      return current;
    });
    await owned?.settled;
    return this.serialize(async () => {
      return handleOf(await this.existing(await this.registry.attempt(runId, attemptId)));
    });
  }

  result(runId: string): Promise<Result> {
    return this.serialize(async () => {
      const job = await this.registry.run(runId);
      const receipt = await this.existing(job);
      if (ACTIVE.includes(receipt.state)) throw new Refusal('E_NOT_FINISHED');
      if (receipt.state !== 'completed' || receipt.manifest_sha256 === null) {
        return { ...handleOf(receipt), reason: receipt.reason ?? 'E_ENGINE' };
      }
      const report = await readReport(job, 'quality', receipt.manifest_sha256);
      const quality = qualitySchema.parse(JSON.parse(report.text));
      return {
        ...handleOf(receipt),
        quality_status: quality.status,
        counts: quality.counts,
        manifest_uri: manifestUri(job),
        manifest_sha256: receipt.manifest_sha256,
      };
    });
  }

  completedDigest(job: Job): Promise<string> {
    return this.serialize(async () => {
      const receipt = await this.existing(job);
      if (receipt.state !== 'completed' || receipt.manifest_sha256 === null) {
        throw new Refusal('E_NOT_FINISHED');
      }
      return receipt.manifest_sha256;
    });
  }

  async stop(): Promise<void> {
    this.isStopping = true;
    await this.queue;
    const running = [...this.owned.values()];
    for (const owned of running) this.signal(owned, SERVER_TERMINATION);
    await Promise.all(running.map((owned) => owned.settled));
  }
}
