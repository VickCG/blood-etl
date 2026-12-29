import { z } from 'zod';
import { identifier } from './config.js';
import { countsSchema } from './delivery.js';
import { executionStates } from './receipts.js';

export const MAX_PREVIEW_ROWS = 20;
const count = z.int().nonnegative();
const code = z.string().regex(/^E_[A-Z_]+$/);
const handle = {
  run_id: identifier,
  attempt_id: identifier,
  status: z.enum(executionStates),
};

export const jobInput = z.strictObject({ job_id: identifier });
export const previewInput = z.strictObject({
  job_id: identifier,
  max_rows: z.int().min(1).max(MAX_PREVIEW_ROWS),
});
export const runInput = z.strictObject({ job_id: identifier, request_id: identifier });
export const statusInput = z.strictObject({ run_id: identifier });
export const cancelInput = z.strictObject({ run_id: identifier, attempt_id: identifier });
export const resumeInput = z.strictObject({
  run_id: identifier,
  attempt_id: identifier,
  request_id: identifier,
});

export const validateOutput = z.strictObject({
  valid: z.boolean(),
  diagnostics: z.array(code).max(1),
  mode: z.enum(['ingestion', 'comparison']).optional(),
  input_bytes: count.optional(),
  features: z.array(z.string()).optional(),
  engine_sha256: z.string(),
  adapter_version: z.string(),
});

const previewCandidate = z.strictObject({
  sourceRecordId: z.string(),
  countryCode: z.string(),
  name: z.string(),
  address: z.string(),
  latitude: z.number().optional(),
  longitude: z.number().optional(),
});

export const previewOutput = z.strictObject({
  rows: count,
  candidates: z.array(z.strictObject({ row: count, candidate: previewCandidate })),
  rejected: z.array(
    z.strictObject({ row: count, code, field: z.string().nullable() }),
  ),
  truncated: z.boolean(),
});

export const handleOutput = z.strictObject(handle);
export const statusOutput = z.strictObject({
  ...handle,
  phase: z.string().optional(),
  processed_bytes: count.optional(),
  committed_bytes: count,
  total_bytes: count.optional(),
  rows: count,
});
export const resultOutput = z.strictObject({
  ...handle,
  reason: code.optional(),
  quality_status: z.enum(['pass', 'hold']).optional(),
  counts: countsSchema.optional(),
  manifest_uri: z.string().optional(),
  manifest_sha256: z.string().optional(),
});
