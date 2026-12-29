import { realpath } from 'node:fs/promises';
import { join } from 'node:path';
import { z } from 'zod';
import { type Config, identifier, type JobEntry } from './config.js';
import { readBounded, sha256 } from './files.js';
import { Refusal } from './refusal.js';

const MAX_JOB_BYTES = 16_384;
const jobIdentity = z.object({
  run_id: identifier,
  attempt_id: identifier,
  directory: z.string(),
});

export type Job = {
  jobId: string;
  runId: string;
  attemptId: string;
  directory: string;
  path: string;
  digest: string;
};

async function readJob(config: Config, jobId: string, entry: JobEntry): Promise<Job> {
  const directory = join(config.job_root, entry.directory);
  if ((await realpath(directory)) !== directory) throw new Refusal('E_JOB_PATH');

  const path = join(directory, 'job.json');
  const content = await readBounded(path, MAX_JOB_BYTES);
  if (sha256(content) !== entry.job_sha256) throw new Refusal('E_IDENTITY');

  const parsed = jobIdentity.safeParse(JSON.parse(content.toString('utf8')));
  if (!parsed.success || parsed.data.directory !== directory) throw new Refusal('E_JOB_PATH');
  const { run_id: runId, attempt_id: attemptId } = parsed.data;
  return { jobId, runId, attemptId, directory, path, digest: entry.job_sha256 };
}

export class Registry {
  private readonly config: Config;
  private readonly runs: Map<string, string>;

  private constructor(config: Config, runs: Map<string, string>) {
    this.config = config;
    this.runs = runs;
  }

  static async load(config: Config): Promise<Registry> {
    const entries = Object.entries(config.jobs);
    const jobs = await Promise.all(entries.map(([id, entry]) => readJob(config, id, entry)));
    const runs = new Map(jobs.map((job) => [job.runId, job.jobId]));
    if (runs.size !== jobs.length) throw new Refusal('E_CONFIG');
    return new Registry(config, runs);
  }

  async job(jobId: string): Promise<Job> {
    const entry = Object.hasOwn(this.config.jobs, jobId) ? this.config.jobs[jobId] : undefined;
    if (entry === undefined) throw new Refusal('E_NOT_AUTHORIZED');
    return readJob(this.config, jobId, entry);
  }

  async run(runId: string): Promise<Job> {
    const jobId = this.runs.get(runId);
    if (jobId === undefined) throw new Refusal('E_NOT_AUTHORIZED');
    return this.job(jobId);
  }

  async attempt(runId: string, attemptId: string): Promise<Job> {
    const job = await this.run(runId);
    if (job.attemptId !== attemptId) throw new Refusal('E_ATTEMPT_MISMATCH');
    return job;
  }

  runIds(): string[] {
    return [...this.runs.keys()];
  }
}
