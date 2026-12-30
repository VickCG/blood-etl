import { join } from 'node:path';
import { z } from 'zod';
import type { Config } from './config.js';
import { createFile, readBounded, replaceFile, sha256 } from './files.js';
import { Refusal } from './refusal.js';
import type { Job } from './registry.js';

const MAX_RECEIPT_BYTES = 16_384;

export const executionStates = [
  'accepted',
  'running',
  'cancelling',
  'interrupted',
  'failed',
  'cancelled',
  'completed',
] as const;

const receiptSchema = z.strictObject({
  version: z.literal(1),
  run_id: z.string(),
  attempt_id: z.string(),
  job_sha256: z.string(),
  engine_sha256: z.string(),
  state: z.enum(executionStates),
  reason: z.string().nullable(),
  manifest_sha256: z.string().nullable(),
});

const claimSchema = z.strictObject({
  request_id: z.string(),
  operation: z.enum(['run', 'resume']),
  run_id: z.string(),
  attempt_id: z.string(),
  job_sha256: z.string(),
});

export type ExecutionState = (typeof executionStates)[number];
export type Receipt = z.infer<typeof receiptSchema>;
export type Claim = z.infer<typeof claimSchema>;

export function claimOf(requestId: string, operation: Claim['operation'], job: Job): Claim {
  return {
    request_id: requestId,
    operation,
    run_id: job.runId,
    attempt_id: job.attemptId,
    job_sha256: job.digest,
  };
}

async function readOptional<T>(path: string, schema: z.ZodType<T>): Promise<T | undefined> {
  try {
    const content = await readBounded(path, MAX_RECEIPT_BYTES);
    return schema.parse(JSON.parse(content.toString('utf8')));
  } catch (error) {
    if (error instanceof Error && 'code' in error && error.code === 'ENOENT') return undefined;
    throw new Refusal('E_RECEIPT');
  }
}

export class Receipts {
  private readonly config: Config;

  constructor(config: Config) {
    this.config = config;
  }

  private runPath(runId: string): string {
    return join(this.config.state_root, 'runs', `${sha256(runId)}.json`);
  }

  private claimPath(requestId: string): string {
    return join(this.config.state_root, 'requests', `${sha256(requestId)}.json`);
  }

  async load(job: Job): Promise<Receipt | undefined> {
    const receipt = await readOptional(this.runPath(job.runId), receiptSchema);
    if (receipt === undefined) return undefined;
    if (receipt.attempt_id !== job.attemptId || receipt.job_sha256 !== job.digest) {
      throw new Refusal('E_IDENTITY');
    }
    return receipt;
  }

  async save(receipt: Receipt): Promise<void> {
    await replaceFile(this.runPath(receipt.run_id), JSON.stringify(receipt));
  }

  async isReplay(claim: Claim): Promise<boolean> {
    const known = await readOptional(this.claimPath(claim.request_id), claimSchema);
    if (known === undefined) return false;
    if (JSON.stringify(known) !== JSON.stringify(claim)) throw new Refusal('E_REQUEST_CONFLICT');
    return true;
  }

  async claim(claim: Claim): Promise<void> {
    const content = JSON.stringify(claimSchema.parse(claim));
    if (await createFile(this.claimPath(claim.request_id), content)) return;
    await this.isReplay(claim);
  }
}
