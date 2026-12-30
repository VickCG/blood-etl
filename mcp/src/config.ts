import { lstat, mkdir, realpath } from 'node:fs/promises';
import { isAbsolute, join } from 'node:path';
import { z } from 'zod';
import { fileDigest, readBounded } from './files.js';
import { Refusal } from './refusal.js';

const MAX_CONFIG_BYTES = 65_536;
export const MAX_JOBS = 100;
export const identifier = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/);
const digest = z.string().regex(/^[0-9a-f]{64}$/);

const jobEntry = z.strictObject({
  directory: z.string().regex(/^[A-Za-z0-9_-][A-Za-z0-9._-]*(\/[A-Za-z0-9_-][A-Za-z0-9._-]*)*$/),
  job_sha256: digest,
});

const configSchema = z.strictObject({
  version: z.literal(1),
  engine: z.string().refine(isAbsolute),
  engine_sha256: digest.optional(),
  job_root: z.string().refine(isAbsolute),
  role: z.enum(['operator', 'reader']),
  allow_preview: z.boolean().default(false),
  max_running: z.int().min(1).max(4).default(1),
  run_timeout_seconds: z.int().min(1).max(86_400).default(3_600),
  stop_grace_seconds: z.int().min(1).max(60).default(5),
  jobs: z.record(identifier, jobEntry),
});

export type JobEntry = z.infer<typeof jobEntry>;
export type Config = z.infer<typeof configSchema> & {
  engine_sha256: string;
  state_root: string;
};

function parseConfig(text: string): z.infer<typeof configSchema> {
  try {
    return configSchema.parse(JSON.parse(text));
  } catch {
    throw new Refusal('E_CONFIG');
  }
}

export async function loadConfig(path: string): Promise<Config> {
  const parsed = parseConfig((await readBounded(path, MAX_CONFIG_BYTES)).toString('utf8'));
  if (Object.keys(parsed.jobs).length > MAX_JOBS) throw new Refusal('E_CONFIG');
  if (!(await lstat(parsed.engine)).isFile()) throw new Refusal('E_ENGINE');

  const engine_sha256 = await fileDigest(parsed.engine);
  if (parsed.engine_sha256 !== undefined && parsed.engine_sha256 !== engine_sha256) {
    throw new Refusal('E_ENGINE');
  }
  const job_root = await realpath(parsed.job_root);
  const state_root = join(job_root, '.adapter-state');
  await mkdir(join(state_root, 'runs'), { recursive: true, mode: 0o700 });
  await mkdir(join(state_root, 'requests'), { recursive: true, mode: 0o700 });
  return { ...parsed, engine_sha256, job_root, state_root };
}
