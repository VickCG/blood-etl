import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, it } from 'node:test';
import { digest, ENGINE, type Fields, PROCESSING_RUN, type Session, Workspace } from './harness.js';

const RUN = { run_id: PROCESSING_RUN, attempt_id: 'attempt-01' };
const URI = `blood://runs/${RUN.run_id}/${RUN.attempt_id}`;

async function deliveryOf(directory: string): Promise<Map<string, string>> {
  const root = join(directory, 'delivery');
  const names = await readdir(root, { recursive: true, withFileTypes: true });
  const files = names.filter((entry) => entry.isFile() && entry.name !== 'manifest.json');
  const paths = files.map((entry) => join(entry.parentPath, entry.name)).sort();
  const texts = await Promise.all(paths.map((path) => readFile(path, 'utf8')));
  return new Map(paths.map((path, index) => [path.slice(root.length), texts[index] ?? '']));
}

describe('blood-etl-mcp with a version 2 job', {
  skip: ENGINE === undefined && 'set BLOOD_ETL_BINARY',
}, () => {
  let workspace: Workspace;
  const sessions: Session[] = [];

  async function connect(changes = {}): Promise<Session> {
    const session = await workspace.connect(changes);
    sessions.push(session);
    return session;
  }

  beforeEach(async () => {
    workspace = await Workspace.create();
    const job_sha256 = await workspace.addProcessingJob('processed');
    workspace.jobs['job-processed'] = { directory: 'processed', job_sha256 };
  });

  afterEach(async () => {
    await Promise.all(sessions.splice(0).map((session) => session.close()));
    await workspace.remove();
  });

  it('checks and previews without writing', async () => {
    const session = await connect();
    const check = await session.succeed('validate_pipeline', { job_id: 'job-processed' });
    assert.equal(check['valid'], true);
    assert.deepEqual(check['features'], ['preview', 'bundle']);

    const asked = { job_id: 'job-processed', max_rows: 2 };
    const sample = await session.succeed('preview_pipeline', asked);
    assert.equal((sample['candidates'] as unknown[]).length, 2);
    assert.ok(!JSON.stringify(sample).includes('search_address'), 'only allowed fields');
    await assert.rejects(readdir(join(workspace.directory('processed'), 'delivery')), /ENOENT/);
  });

  it('publishes what the command line publishes', async () => {
    await workspace.addProcessingJob('direct');
    const job = join(workspace.directory('direct'), 'job.json');
    const direct = spawnSync(ENGINE ?? '', ['bundle', job], { env: {} });
    assert.equal(direct.status, 0, direct.stderr.toString());
    const expected = JSON.parse(direct.stdout.toString()) as Fields;

    const session = await connect();
    const request = { job_id: 'job-processed', request_id: 'start-1' };
    await session.succeed('run_pipeline', request);
    assert.equal((await session.settled(RUN.run_id))['status'], 'completed');
    const result = await session.succeed('get_run_result', { run_id: RUN.run_id });
    assert.equal(result['quality_status'], expected['quality_status']);
    assert.deepEqual(result['counts'], expected['counts']);

    const [published, reference] = await Promise.all(
      ['processed', 'direct'].map((name) => deliveryOf(workspace.directory(name))),
    );
    assert.deepEqual(published, reference);
    const manifest = await session.read(`${URI}/manifest`);
    assert.equal(digest(manifest), result['manifest_sha256']);
    assert.match(manifest, /"contract_version":"2\.1"/);
    assert.equal((await session.succeed('run_pipeline', request))['status'], 'completed');
  });

  it('serves a reader no identifier of the approved state', async () => {
    const operator = await connect();
    await operator.succeed('run_pipeline', { job_id: 'job-processed', request_id: 'start-1' });
    await operator.settled(RUN.run_id);

    const reader = await connect({ role: 'reader' });
    const quality = await reader.read(`${URI}/quality`);
    assert.match(quality, /"reasons":\["NO_BASELINE"\]/);
    assert.ok(!/authorization_fingerprint|rules_version/.test(quality), quality);
    const summary = await reader.read(`${URI}/summary`);
    assert.match(summary, /"held_keys"/);
    assert.ok(!summary.includes(RUN.run_id), summary);
  });
});
