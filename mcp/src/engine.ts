import { type ChildProcessByStdio, spawn } from 'node:child_process';
import type { Readable } from 'node:stream';
import { z } from 'zod';
import { fileDigest } from './files.js';
import { Refusal } from './refusal.js';
import type { Config } from './config.js';
import type { Job } from './registry.js';

const MAX_OUTPUT_BYTES = 65_536;
const MAX_STDERR_TAIL = 4_096;
const COMMAND_TIMEOUT_MS = 120_000;
const count = z.int().nonnegative();

export const attemptStatus = z.object({
  state: z.enum(['absent', 'running', 'interrupted', 'published']),
  phase: z.string().nullable(),
  committed_bytes: count,
  input_bytes: count,
  rows: count,
  manifest_sha256: z.string().nullable(),
});

export type AttemptStatus = z.infer<typeof attemptStatus>;

export type Exit = {
  code: number | null;
  signal: NodeJS.Signals | null;
  output: string;
  errorCode: string | undefined;
};

export type Running = {
  child: ChildProcessByStdio<null, Readable, Readable>;
  exit: Promise<Exit>;
  processedBytes: () => number | undefined;
};

function lastMatch(text: string, pattern: RegExp): string | undefined {
  return [...text.matchAll(pattern)].at(-1)?.[1];
}

export async function launch(config: Config, parameters: string[]): Promise<Running> {
  if ((await fileDigest(config.engine)) !== config.engine_sha256) throw new Refusal('E_ENGINE');
  const child = spawn(config.engine, parameters, { env: {}, stdio: ['ignore', 'pipe', 'pipe'] });
  let output = '';
  let tail = '';
  let processed: number | undefined;

  child.stdout.setEncoding('utf8').on('data', (chunk: string) => {
    if (output.length <= MAX_OUTPUT_BYTES) output += chunk;
  });
  child.stderr.setEncoding('utf8').on('data', (chunk: string) => {
    tail = (tail + chunk).slice(-MAX_STDERR_TAIL);
    const latest = lastMatch(tail, /^progress: processed=(\d+) /gm);
    if (latest !== undefined) processed = Number(latest);
  });
  const exit = new Promise<Exit>((resolve) => {
    child.on('error', () => resolve({ code: null, signal: null, output, errorCode: 'E_ENGINE' }));
    child.on('close', (code, signal) => {
      resolve({ code, signal, output, errorCode: lastMatch(tail, /^(E_[A-Z_]+):/gm) });
    });
  });
  return { child, exit, processedBytes: () => processed };
}

export async function runToEnd(config: Config, parameters: string[]): Promise<Exit> {
  const running = await launch(config, parameters);
  const timer = setTimeout(() => running.child.kill('SIGKILL'), COMMAND_TIMEOUT_MS);
  try {
    return await running.exit;
  } finally {
    clearTimeout(timer);
  }
}

export function parseOutput(exit: Exit): unknown {
  if (exit.output.length > MAX_OUTPUT_BYTES) throw new Refusal('E_LIMIT');
  if (exit.code !== 0 && exit.code !== 3) throw new Refusal(exit.errorCode ?? 'E_ENGINE');
  try {
    return JSON.parse(exit.output);
  } catch {
    throw new Refusal('E_ENGINE');
  }
}

export async function readStatus(config: Config, job: Job): Promise<AttemptStatus> {
  const exit = await runToEnd(config, ['bundle-status', job.directory]);
  return attemptStatus.parse(parseOutput(exit));
}
