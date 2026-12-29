import { z } from 'zod';
import type { Config } from './config.js';
import { parseOutput, runToEnd } from './engine.js';
import { Refusal } from './refusal.js';
import type { Job } from './registry.js';
import { previewOutput, validateOutput } from './schemas.js';
import { VERSION } from './version.js';

export const MAX_PREVIEW_BYTES = 32_768;
const checkSchema = z.object({
  valid: z.literal(true),
  mode: z.enum(['ingestion', 'comparison']),
  input_bytes: z.int().nonnegative(),
  features: z.array(z.string()),
});

const sampleSchema = z.object({
  rows: z.int().nonnegative(),
  candidates: z.array(
    z.object({ row: z.int(), candidate: z.record(z.string(), z.unknown()) }),
  ),
  rejected: z.array(z.object({ row: z.int(), code: z.string(), field: z.string().nullable() })),
});

const PREVIEW_FIELDS = [
  'sourceRecordId',
  'countryCode',
  'name',
  'address',
  'latitude',
  'longitude',
];

export type Validation = z.infer<typeof validateOutput>;
export type Preview = z.infer<typeof previewOutput>;

export async function validatePipeline(config: Config, job: Job): Promise<Validation> {
  const identity = { engine_sha256: config.engine_sha256, adapter_version: VERSION };
  const exit = await runToEnd(config, ['bundle-check', job.path]);
  if (exit.code !== 0) {
    return { valid: false, diagnostics: [exit.errorCode ?? 'E_ENGINE'], ...identity };
  }
  const check = checkSchema.parse(parseOutput(exit));
  return { ...check, diagnostics: [], ...identity };
}

function allowedFields(candidate: Record<string, unknown>): Record<string, unknown> {
  const kept = Object.entries(candidate).filter(([name]) => PREVIEW_FIELDS.includes(name));
  return Object.fromEntries(kept);
}

function bounded(sample: Preview): Preview {
  while (Buffer.byteLength(JSON.stringify(sample)) > MAX_PREVIEW_BYTES) {
    if (sample.candidates.pop() === undefined) sample.rejected.pop();
    sample.truncated = true;
  }
  return sample;
}

export async function previewPipeline(config: Config, job: Job, limit: number): Promise<Preview> {
  const validation = await validatePipeline(config, job);
  if (!validation.valid) throw new Refusal(validation.diagnostics[0] ?? 'E_ENGINE');
  if (!validation.features?.includes('preview')) throw new Refusal('E_UNSUPPORTED_FEATURE');

  const exit = await runToEnd(config, ['bundle-preview', job.path, String(limit)]);
  const sample = sampleSchema.parse(parseOutput(exit));
  const candidates = sample.candidates.map(({ row, candidate }) => ({
    row,
    candidate: allowedFields(candidate),
  }));
  const allowed = { ...sample, candidates, truncated: false };
  return bounded(previewOutput.parse(allowed));
}
