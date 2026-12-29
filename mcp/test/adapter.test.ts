import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdir, readFile, rm, stat, symlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, it } from 'node:test';
import { digest, ENGINE, type Session, Workspace } from './harness.js';

const OPERATOR_TOOLS = [
  'cancel_run',
  'get_run_result',
  'get_run_status',
  'preview_pipeline',
  'resume_run',
  'run_pipeline',
  'validate_pipeline',
];
const BLOCKED = { run_id: 'example-blocked', attempt_id: 'attempt-01' };
const URI = 'blood://runs/example-blocked/attempt-01';

async function toolNames(session: Session): Promise<string[]> {
  const listed = await session.client.listTools();
  return listed.tools.map((tool) => tool.name).sort();
}

async function manifestPath(workspace: Workspace): Promise<string> {
  return join(workspace.directory('blocked'), 'delivery', 'manifest.json');
}

async function complete(session: Session): Promise<void> {
  await session.succeed('run_pipeline', { job_id: 'job-blocked', request_id: 'start-1' });
  await session.settled('example-blocked');
}

describe('blood-etl-mcp', { skip: ENGINE === undefined && 'set BLOOD_ETL_BINARY' }, () => {
  let workspace: Workspace;
  const sessions: Session[] = [];

  async function connect(changes = {}): Promise<Session> {
    const session = await workspace.connect(changes);
    sessions.push(session);
    return session;
  }

  beforeEach(async () => {
    workspace = await Workspace.create();
  });

  afterEach(async () => {
    await Promise.all(sessions.splice(0).map((session) => session.close()));
    await workspace.remove();
  });

  it('negotiates the protocol and lists only the tools of its role', async () => {
    const operator = await connect();
    assert.equal(operator.client.getNegotiatedProtocolVersion(), '2025-11-25');
    assert.deepEqual(await toolNames(operator), OPERATOR_TOOLS);

    const quiet = await connect({ allow_preview: false });
    assert.ok(!(await toolNames(quiet)).includes('preview_pipeline'));

    const reader = await connect({ role: 'reader' });
    assert.deepEqual(await toolNames(reader), ['get_run_result', 'get_run_status']);
    const denied = await reader
      .call('run_pipeline', { job_id: 'job-blocked', request_id: 'x' })
      .then((outcome) => outcome.isError, () => true);
    assert.ok(denied, 'a reader cannot start a run');
    await assert.rejects(stat(await manifestPath(workspace)));
  });

  it('checks and previews a registered job without writing', async () => {
    const session = await connect();
    const check = await session.succeed('validate_pipeline', { job_id: 'job-blocked' });
    assert.equal(check['valid'], true);
    assert.equal(check['mode'], 'comparison');

    const sample = await session.succeed('preview_pipeline', {
      job_id: 'job-blocked',
      max_rows: 4,
    });
    assert.equal(sample['rows'], 4);
    assert.equal((sample['candidates'] as unknown[]).length, 3);
    assert.ok(!JSON.stringify(sample).includes('nameFolded'), 'only allowed fields');

    const extra = { job_id: 'job-blocked', path: '/etc/passwd' };
    assert.equal((await session.call('validate_pipeline', extra)).isError, true);
    const many = { job_id: 'job-blocked', max_rows: 21 };
    assert.equal((await session.call('preview_pipeline', many)).isError, true);
    const unknown = { job_id: 'job-other' };
    assert.equal(await session.refusal('validate_pipeline', unknown), 'E_NOT_AUTHORIZED');
    await assert.rejects(stat(await manifestPath(workspace)));
  });

  it('runs a job once and serves its verified reports', async () => {
    const session = await connect();
    const request = { job_id: 'job-blocked', request_id: 'start-1' };
    const started = await session.succeed('run_pipeline', request);
    assert.deepEqual(started, { ...BLOCKED, status: 'running' });
    assert.equal((await session.settled('example-blocked'))['status'], 'completed');

    const result = await session.succeed('get_run_result', { run_id: 'example-blocked' });
    assert.equal(result['quality_status'], 'hold');
    assert.deepEqual(result['counts'], {
      input: 4,
      valid: 3,
      rejected: 1,
      filtered: 0,
      unlocated: 3,
    });
    assert.equal(result['manifest_uri'], `${URI}/manifest`);

    const manifest = await session.read(`${URI}/manifest`);
    assert.equal(digest(manifest), result['manifest_sha256']);
    assert.equal(manifest, await readFile(await manifestPath(workspace), 'utf8'));
    assert.match(await session.read(`${URI}/quality`), /SHARP_DECLINE/);
    const listed = await session.client.listResources();
    assert.equal(listed.resources.length, 3);

    const written = (await stat(await manifestPath(workspace))).mtimeMs;
    assert.equal((await session.succeed('run_pipeline', request))['status'], 'completed');
    const again = { job_id: 'job-blocked', request_id: 'start-2' };
    assert.equal((await session.succeed('run_pipeline', again))['status'], 'completed');
    assert.equal((await stat(await manifestPath(workspace))).mtimeMs, written);

    const reused = { job_id: 'job-empty', request_id: 'start-1' };
    assert.equal(await session.refusal('run_pipeline', reused), 'E_REQUEST_CONFLICT');
    await assert.rejects(session.read('blood://runs/example-blocked/attempt-02/quality'));
    await assert.rejects(session.read('blood://runs/other/attempt-01/quality'));
    await assert.rejects(session.read(`${URI}/parts`));
  });

  it('refuses a report that no longer matches its manifest', async () => {
    const session = await connect();
    await complete(session);
    const quality = join(workspace.directory('blocked'), 'delivery', 'quality.json');
    await writeFile(quality, (await readFile(quality, 'utf8')).replace('hold', 'pass'));
    await assert.rejects(session.read(`${URI}/quality`), /E_INVALID_DELIVERY/);
    const refused = await session.refusal('get_run_result', { run_id: 'example-blocked' });
    assert.equal(refused, 'E_INVALID_DELIVERY');
  });

  it('gives a reader redacted summaries of a finished run', async () => {
    await complete(await connect());
    const reader = await connect({ role: 'reader' });
    const quality = await reader.read(`${URI}/quality`);
    assert.match(quality, /CONFLICTING_KEYS/);
    assert.ok(!quality.includes('baseline'), quality);
    assert.ok(!(await reader.read(`${URI}/summary`)).includes('run_id'));
    await assert.rejects(reader.read(`${URI}/manifest`));
    const result = await reader.succeed('get_run_result', { run_id: 'example-blocked' });
    assert.equal(result['quality_status'], 'hold');

    const seen = [
      quality,
      await reader.read(`${URI}/summary`),
      JSON.stringify(result),
      JSON.stringify(await reader.succeed('get_run_status', { run_id: 'example-blocked' })),
      JSON.stringify(await reader.client.listResources()),
      JSON.stringify(await reader.client.listTools()),
    ].join('\n');
    for (const value of ['Sample Tea', 'Another', 'Unrelated Lane', workspace.root]) {
      assert.ok(!seen.includes(value), `a reader saw ${value}`);
    }
  });

  it('refuses oversized, linked and missing reports without a partial answer', async () => {
    const session = await connect();
    await complete(session);
    const delivery = join(workspace.directory('blocked'), 'delivery');
    const quality = join(delivery, 'quality.json');

    await writeFile(quality, ' '.repeat(65_537));
    await assert.rejects(session.read(`${URI}/quality`), /E_LIMIT/);
    await rm(quality);
    await symlink('/etc/hostname', quality);
    await assert.rejects(session.read(`${URI}/quality`), /E_ADAPTER/);
    await rm(join(delivery, 'manifest.json'));
    await assert.rejects(session.read(`${URI}/summary`));
  });

  it('cancels only the matching attempt and resumes it', async () => {
    const hold = join(workspace.directory('blocked'), 'hold');
    await writeFile(hold, '');
    const session = await connect();
    await session.succeed('run_pipeline', { job_id: 'job-blocked', request_id: 'start-1' });
    const second = { job_id: 'job-blocked', request_id: 'start-2' };
    assert.equal(await session.refusal('run_pipeline', second), 'E_BUSY');
    const other = { job_id: 'job-empty', request_id: 'start-3' };
    assert.equal(await session.refusal('run_pipeline', other), 'E_BUSY');
    const early = await session.refusal('get_run_result', { run_id: 'example-blocked' });
    assert.equal(early, 'E_NOT_FINISHED');

    const stale = { run_id: 'example-blocked', attempt_id: 'attempt-00' };
    assert.equal(await session.refusal('cancel_run', stale), 'E_ATTEMPT_MISMATCH');
    assert.equal((await session.succeed('cancel_run', BLOCKED))['status'], 'cancelled');
    const result = await session.succeed('get_run_result', { run_id: 'example-blocked' });
    assert.equal(result['reason'], 'E_CANCELLED');
    assert.equal(await session.refusal('run_pipeline', second), 'E_RESUME_REQUIRED');

    await rm(hold);
    const resume = { ...BLOCKED, request_id: 'resume-1' };
    await session.succeed('resume_run', resume);
    assert.equal((await session.settled('example-blocked'))['status'], 'completed');
    assert.equal((await session.succeed('resume_run', resume))['status'], 'completed');
  });

  it('stops its child on disconnect and resumes after a restart', async () => {
    const hold = join(workspace.directory('blocked'), 'hold');
    await writeFile(hold, '');
    const first = await connect();
    await first.succeed('run_pipeline', { job_id: 'job-blocked', request_id: 'start-1' });
    await first.close();
    await rm(hold);

    const second = await connect();
    const status = await second.succeed('get_run_status', { run_id: 'example-blocked' });
    assert.equal(status['status'], 'interrupted');
    const replay = { job_id: 'job-blocked', request_id: 'start-1' };
    assert.equal((await second.succeed('run_pipeline', replay))['status'], 'interrupted');
    await second.succeed('resume_run', { ...BLOCKED, request_id: 'resume-1' });
    assert.equal((await second.settled('example-blocked'))['status'], 'completed');
  });

  it('never starts a second producer after the adapter is killed', async () => {
    const hold = join(workspace.directory('blocked'), 'hold');
    await writeFile(hold, '');
    const first = await connect();
    await first.succeed('run_pipeline', { job_id: 'job-blocked', request_id: 'start-1' });
    await new Promise((done) => setTimeout(done, 500));
    first.kill();

    const second = await connect();
    const status = await second.succeed('get_run_status', { run_id: 'example-blocked' });
    assert.equal(status['status'], 'running');
    const again = { job_id: 'job-blocked', request_id: 'start-2' };
    assert.equal(await second.refusal('run_pipeline', again), 'E_BUSY');
    const resume = { ...BLOCKED, request_id: 'resume-1' };
    assert.equal(await second.refusal('resume_run', resume), 'E_BUSY');
    assert.equal(await second.refusal('cancel_run', BLOCKED), 'E_NOT_OWNED');
    const orphan = await readFile(join(workspace.directory('blocked'), 'pid'), 'utf8');
    process.kill(Number(orphan), 'SIGKILL');
    await rm(hold);
    await new Promise((done) => setTimeout(done, 200));
    const left = await second.succeed('get_run_status', { run_id: 'example-blocked' });
    assert.equal(left['status'], 'interrupted');
    await second.succeed('resume_run', { ...BLOCKED, request_id: 'resume-2' });
    assert.equal((await second.settled('example-blocked'))['status'], 'completed');
  });

  it('sees a delivery that the command line published', async () => {
    const directory = workspace.directory('blocked');
    execFileSync('/bin/sh', ['-c', `'${ENGINE}' bundle job.json >/dev/null; test $? -eq 3`], {
      cwd: directory,
    });
    const session = await connect();
    const request = { job_id: 'job-blocked', request_id: 'start-1' };
    assert.equal((await session.succeed('run_pipeline', request))['status'], 'completed');
  });

  it('reports a timeout, a crash and a changed input', async () => {
    await writeFile(join(workspace.directory('blocked'), 'hold'), '');
    const session = await connect({ run_timeout_seconds: 1 });
    await session.succeed('run_pipeline', { job_id: 'job-blocked', request_id: 'start-1' });
    assert.equal((await session.settled('example-blocked'))['status'], 'interrupted');
    const slow = await session.succeed('get_run_result', { run_id: 'example-blocked' });
    assert.equal(slow['reason'], 'E_TIMEOUT');

    await writeFile(join(workspace.directory('empty'), 'crash'), '');
    await session.succeed('run_pipeline', { job_id: 'job-empty', request_id: 'start-2' });
    assert.equal((await session.settled('example-empty'))['status'], 'interrupted');
    const crashed = await session.succeed('get_run_result', { run_id: 'example-empty' });
    assert.equal(crashed['reason'], 'E_SIGNAL');

    await writeFile(join(workspace.directory('populated'), 'input', 'stores.csv'), 'changed\n');
    await session.succeed('run_pipeline', { job_id: 'job-populated', request_id: 'start-3' });
    assert.equal((await session.settled('example-populated'))['status'], 'failed');
    const failed = await session.succeed('get_run_result', { run_id: 'example-populated' });
    assert.equal(failed['reason'], 'E_INPUT_CHANGED');
  });

  it('recovers a run accepted by an adapter that died before launch', async () => {
    const runs = join(workspace.root, '.adapter-state', 'runs');
    await mkdir(runs, { recursive: true });
    const receipt = {
      version: 1,
      run_id: BLOCKED.run_id,
      attempt_id: BLOCKED.attempt_id,
      job_sha256: workspace.jobs['job-blocked']?.job_sha256,
      engine_sha256: digest(await readFile(join(workspace.root, 'engine.sh'))),
      state: 'accepted',
      reason: null,
      manifest_sha256: null,
    };
    await writeFile(join(runs, `${digest(BLOCKED.run_id)}.json`), JSON.stringify(receipt));

    const session = await connect();
    const status = await session.succeed('get_run_status', { run_id: BLOCKED.run_id });
    assert.equal(status['status'], 'interrupted');
    await session.succeed('resume_run', { ...BLOCKED, request_id: 'resume-1' });
    assert.equal((await session.settled(BLOCKED.run_id))['status'], 'completed');
  });

  it('survives a burst of diagnostics and a full disk', async () => {
    await writeFile(join(workspace.directory('blocked'), 'noise'), '');
    const session = await connect();
    await complete(session);
    assert.equal((await session.settled(BLOCKED.run_id))['status'], 'completed');
    assert.equal((await session.succeed('cancel_run', BLOCKED))['status'], 'completed');

    const full = join(workspace.directory('empty'), 'full');
    await writeFile(full, '');
    const started = { job_id: 'job-empty', request_id: 'start-2' };
    await session.succeed('run_pipeline', started);
    assert.equal((await session.settled('example-empty'))['status'], 'failed');
    const failed = await session.succeed('get_run_result', { run_id: 'example-empty' });
    assert.equal(failed['reason'], 'E_IO');

    await rm(full);
    const resume = { run_id: 'example-empty', attempt_id: 'attempt-01', request_id: 'resume-1' };
    await session.succeed('resume_run', resume);
    assert.equal((await session.settled('example-empty'))['status'], 'completed');
  });

  it('refuses a changed job, engine or configuration at startup', async () => {
    const jobs = { ...workspace.jobs };
    jobs['job-empty'] = { directory: 'empty', job_sha256: '0'.repeat(64) };
    assert.match(await workspace.startupFailure({ jobs }), /E_IDENTITY/);
    const engine_sha256 = '0'.repeat(64);
    assert.match(await workspace.startupFailure({ engine_sha256 }), /E_ENGINE/);
    assert.match(await workspace.startupFailure({ extra: true }), /E_CONFIG/);
    const outside = { escape: { directory: '../x', job_sha256: '0'.repeat(64) } };
    assert.match(await workspace.startupFailure({ jobs: outside }), /E_CONFIG/);
  });
});
