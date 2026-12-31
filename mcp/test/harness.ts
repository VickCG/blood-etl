import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cp, mkdir, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { mkdtemp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

export const ENGINE = process.env['BLOOD_ETL_BINARY'];
const PACKAGE = resolve(import.meta.dirname, '..', '..');
const EXAMPLES = resolve(PACKAGE, '..', 'examples', 'store-delivery');
const MAIN = join(PACKAGE, 'dist', 'src', 'main.js');
export const PROCESSING_RUN = 'example-processing';
const PROCESSING = resolve(PACKAGE, '..', 'examples', 'store-processing', 'populated');
const RULES = `quality:
  max_decline_percent: 20
  max_reject_percent: 1
  min_gps_percent: null
  minimum_retained_percent: 50
  minimum_first_records: null
  hold_if_all_gps_lost: true
comparison:
  key: sourceRecordId
  fields: [countryCode, name, address, latitude, longitude, division]
  on_missing: propose_unlist
  on_conflict: hold
  on_missing_location: retain_and_hide_if_address_changed
`;
const POLL_MS = 100;
const POLL_LIMIT = 200;

export type Fields = Record<string, unknown>;
export type Outcome = { isError: boolean; value: Fields };

export function digest(data: Buffer | string): string {
  return createHash('sha256').update(data).digest('hex');
}

async function prepareJob(root: string, example: string): Promise<string> {
  const directory = join(root, example);
  await mkdir(directory, { recursive: true });
  await cp(join(EXAMPLES, example, 'input'), join(directory, 'input'), { recursive: true });
  const job = JSON.parse(await readFile(join(EXAMPLES, example, 'job.json'), 'utf8')) as Fields;
  const text = JSON.stringify({ ...job, directory });
  await writeFile(join(directory, 'job.json'), text);
  return digest(text);
}

export class Workspace {
  readonly root: string;
  readonly jobs: Record<string, { directory: string; job_sha256: string }>;

  private constructor(root: string) {
    this.root = root;
    this.jobs = {};
  }

  static async create(): Promise<Workspace> {
    const root = await realpath(await mkdtemp(join(tmpdir(), 'blood-mcp-')));
    const workspace = new Workspace(root);
    for (const example of ['populated', 'empty', 'blocked']) {
      const job_sha256 = await prepareJob(root, example);
      workspace.jobs[`job-${example}`] = { directory: example, job_sha256 };
    }
    await workspace.writeEngine();
    return workspace;
  }

  async addProcessingJob(name: string): Promise<string> {
    const directory = join(this.root, name);
    await mkdir(directory, { recursive: true });
    await cp(join(PROCESSING, 'input'), join(directory, 'input'), { recursive: true });
    const policy = `${await readFile(join(directory, 'input', 'policy.yaml'), 'utf8')}${RULES}`;
    await writeFile(join(directory, 'input', 'policy.yaml'), policy);
    const example = await readFile(join(PROCESSING, 'job.json'), 'utf8');
    const text = JSON.stringify({
      ...(JSON.parse(example) as Fields),
      directory,
      run_id: PROCESSING_RUN,
      policy: { path: 'input/policy.yaml', bytes: Buffer.byteLength(policy), sha256: digest(policy) },
      baseline: null,
      decisions: null,
      references: [],
    });
    await writeFile(join(directory, 'job.json'), text);
    return digest(text);
  }

  directory(example: string): string {
    return join(this.root, example);
  }

  private async writeEngine(): Promise<void> {
    const script = [
      '#!/bin/sh',
      'if [ "$1" = bundle ]; then',
      '    job_directory="${2%/job.json}"',
      '    if [ -e "$job_directory/hold" ]; then',
      '        echo $$ > "$job_directory/pid"',
      '        exec /usr/bin/flock -F "$job_directory" /bin/sleep 60',
      '    fi',
      '    if [ -e "$job_directory/crash" ]; then /bin/kill -KILL $$; fi',
      '    if [ -e "$job_directory/full" ]; then',
      "        echo 'E_IO: no space left on device' >&2",
      '        exit 1',
      '    fi',
      '    if [ -e "$job_directory/noise" ]; then',
      "        /usr/bin/head -c 8000000 /dev/zero | /usr/bin/tr '\\0' x >&2",
      '    fi',
      'fi',
      `exec '${ENGINE}' "$@"`,
      '',
    ].join('\n');
    await writeFile(join(this.root, 'engine.sh'), script, { mode: 0o700 });
  }

  async configure(changes: Fields = {}): Promise<string> {
    const config = {
      version: 1,
      engine: join(this.root, 'engine.sh'),
      job_root: this.root,
      role: 'operator',
      allow_preview: true,
      stop_grace_seconds: 2,
      jobs: this.jobs,
      ...changes,
    };
    const path = join(this.root, `config-${digest(JSON.stringify(config)).slice(0, 8)}.json`);
    await writeFile(path, JSON.stringify(config));
    return path;
  }

  async connect(changes: Fields = {}): Promise<Session> {
    const transport = new StdioClientTransport({
      command: process.execPath,
      args: [MAIN, '--config', await this.configure(changes)],
      stderr: 'inherit',
    });
    const client = new Client({ name: 'adapter-test', version: '1.0.0' });
    await client.connect(transport);
    return new Session(client, transport);
  }

  async startupFailure(changes: Fields): Promise<string> {
    const path = await this.configure(changes);
    const process_ = spawnSync(process.execPath, [MAIN, '--config', path], { input: '' });
    return process_.stderr.toString();
  }

  async remove(): Promise<void> {
    await rm(this.root, { recursive: true, force: true });
  }
}

export class Session {
  readonly client: Client;
  private readonly transport: StdioClientTransport;

  constructor(client: Client, transport: StdioClientTransport) {
    this.client = client;
    this.transport = transport;
  }

  async call(name: string, parameters: Fields): Promise<Outcome> {
    const result = await this.client.callTool({ name, arguments: parameters });
    const isError = result.isError === true;
    const content = result.content as { type: string; text: string }[];
    const fallback = content[0]?.text ?? '{}';
    const value = (result.structuredContent ?? parseText(fallback)) as Fields;
    return { isError, value };
  }

  async succeed(name: string, parameters: Fields): Promise<Fields> {
    const outcome = await this.call(name, parameters);
    if (outcome.isError) throw new Error(`${name}: ${JSON.stringify(outcome.value)}`);
    return outcome.value;
  }

  async refusal(name: string, parameters: Fields): Promise<unknown> {
    const outcome = await this.call(name, parameters);
    if (!outcome.isError) throw new Error(`${name} succeeded: ${JSON.stringify(outcome.value)}`);
    return outcome.value['code'];
  }

  async settled(runId: string): Promise<Fields> {
    for (let attempt = 0; attempt < POLL_LIMIT; attempt += 1) {
      const status = await this.succeed('get_run_status', { run_id: runId });
      if (!['accepted', 'running', 'cancelling'].includes(String(status['status']))) {
        return status;
      }
      await new Promise((done) => setTimeout(done, POLL_MS));
    }
    throw new Error('the run did not settle');
  }

  async read(uri: string): Promise<string> {
    const result = await this.client.readResource({ uri });
    const [first] = result.contents;
    return first !== undefined && 'text' in first ? first.text : '';
  }

  kill(): void {
    const pid = this.transport.pid;
    if (pid !== null) process.kill(pid, 'SIGKILL');
  }

  async close(): Promise<void> {
    await this.client.close();
  }
}

function parseText(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return { text };
  }
}
