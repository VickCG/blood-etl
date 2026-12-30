import { join } from 'node:path';
import { z } from 'zod';
import { readBounded, sha256 } from './files.js';
import { Refusal } from './refusal.js';
import type { Job } from './registry.js';

export const MAX_METADATA_BYTES = 65_536;
const count = z.int().nonnegative();
const fileReference = z.object({ path: z.string(), bytes: count, sha256: z.string() });

const manifestSchema = z.object({
  contract_version: z.string().regex(/^[12]\./),
  run_id: z.string(),
  attempt_id: z.string(),
  job_sha256: z.string(),
  completion: z.literal('complete'),
  files: z.object({ parts: fileReference, quality: fileReference, summary: fileReference }),
});

export const countsSchema = z.strictObject({
  input: count,
  valid: count,
  rejected: count,
  filtered: count,
  unlocated: count,
});

export const qualitySchema = z.object({
  status: z.enum(['pass', 'hold']),
  reasons: z.array(z.string().regex(/^[A-Z_]+$/)),
  counts: countsSchema,
});

export type Document = 'manifest' | 'quality' | 'summary';
export type Report = { text: string; digest: string };

const REDACTED: Record<'quality' | 'summary', string[]> = {
  quality: [
    'status',
    'reasons',
    'coverage',
    'counts',
    'missing_coordinates',
    'gps_coverage',
    'duplicate_keys',
    'conflict_keys',
    'count_change',
    'reject_basis_points',
    'thresholds',
    'released',
    'metrics',
    'review',
    'matching',
  ],
  summary: ['mode', 'counts', 'comparison', 'streams', 'operations', 'held_keys'],
};

export function redact(document: 'quality' | 'summary', text: string): string {
  const parsed = z.record(z.string(), z.unknown()).parse(JSON.parse(text));
  const kept = Object.entries(parsed).filter(([name]) => REDACTED[document].includes(name));
  return JSON.stringify(Object.fromEntries(kept));
}

async function readMetadata(job: Job, name: string): Promise<Buffer> {
  return readBounded(join(job.directory, 'delivery', name), MAX_METADATA_BYTES);
}

function parseManifest(content: Buffer): z.infer<typeof manifestSchema> {
  try {
    return manifestSchema.parse(JSON.parse(content.toString('utf8')));
  } catch {
    throw new Refusal('E_INVALID_DELIVERY');
  }
}

export async function readReport(job: Job, document: Document, digest: string): Promise<Report> {
  const manifestContent = await readMetadata(job, 'manifest.json');
  if (sha256(manifestContent) !== digest) throw new Refusal('E_INVALID_DELIVERY');

  const manifest = parseManifest(manifestContent);
  const isSameAttempt = manifest.run_id === job.runId && manifest.attempt_id === job.attemptId;
  if (!isSameAttempt || manifest.job_sha256 !== job.digest) {
    throw new Refusal('E_INVALID_DELIVERY');
  }
  if (document === 'manifest') return { text: manifestContent.toString('utf8'), digest };

  const expected = manifest.files[document];
  const content = await readMetadata(job, `${document}.json`);
  if (content.length !== expected.bytes || sha256(content) !== expected.sha256) {
    throw new Refusal('E_INVALID_DELIVERY');
  }
  return { text: content.toString('utf8'), digest: expected.sha256 };
}
