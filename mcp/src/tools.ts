import type { CallToolResult, McpServer } from '@modelcontextprotocol/server';
import { previewPipeline, validatePipeline } from './preview.js';
import { codeOf } from './refusal.js';
import * as schemas from './schemas.js';
import type { Services } from './server.js';

const READ_ONLY = { readOnlyHint: true, openWorldHint: false };
const CONTROL = { readOnlyHint: false, destructiveHint: false, openWorldHint: false };

async function answer<T extends object>(action: () => Promise<T>) {
  try {
    const value = await action();
    const content = [{ type: 'text' as const, text: JSON.stringify(value) }];
    return { content, structuredContent: value };
  } catch (error) {
    const text = JSON.stringify({ code: codeOf(error) });
    const refused: CallToolResult & { isError: true } = {
      content: [{ type: 'text', text }],
      isError: true,
    };
    return refused;
  }
}

export function registerReaderTools(server: McpServer, { supervisor }: Services): void {
  server.registerTool(
    'get_run_status',
    {
      description: 'State and committed progress of a registered run.',
      inputSchema: schemas.statusInput,
      outputSchema: schemas.statusOutput,
      annotations: READ_ONLY,
    },
    ({ run_id }) => answer(() => supervisor.status(run_id)),
  );
  server.registerTool(
    'get_run_result',
    {
      description:
        'Final state, quality decision, counts and manifest URI of a finished run. ' +
        'Completion never permits publication.',
      inputSchema: schemas.statusInput,
      outputSchema: schemas.resultOutput,
      annotations: READ_ONLY,
    },
    ({ run_id }) => answer(() => supervisor.result(run_id)),
  );
}

function registerInspectionTools(server: McpServer, { config, registry }: Services): void {
  server.registerTool(
    'validate_pipeline',
    {
      description: 'Check a registered job without writing anything.',
      inputSchema: schemas.jobInput,
      outputSchema: schemas.validateOutput,
      annotations: READ_ONLY,
    },
    ({ job_id }) => answer(async () => validatePipeline(config, await registry.job(job_id))),
  );
  if (!config.allow_preview) return;
  server.registerTool(
    'preview_pipeline',
    {
      description: 'A bounded sample of candidate and rejected rows. Contains source values.',
      inputSchema: schemas.previewInput,
      outputSchema: schemas.previewOutput,
      annotations: READ_ONLY,
    },
    ({ job_id, max_rows }) =>
      answer(async () => previewPipeline(config, await registry.job(job_id), max_rows)),
  );
}

export function registerOperatorTools(server: McpServer, services: Services): void {
  const { supervisor } = services;
  registerInspectionTools(server, services);
  server.registerTool(
    'run_pipeline',
    {
      description: 'Start a registered job once. Repeating a request_id returns the same run.',
      inputSchema: schemas.runInput,
      outputSchema: schemas.handleOutput,
      annotations: CONTROL,
    },
    ({ job_id, request_id }) => answer(() => supervisor.start(job_id, request_id)),
  );
  server.registerTool(
    'cancel_run',
    {
      description: 'Stop the active attempt of a run.',
      inputSchema: schemas.cancelInput,
      outputSchema: schemas.handleOutput,
      annotations: CONTROL,
    },
    ({ run_id, attempt_id }) => answer(() => supervisor.cancel(run_id, attempt_id)),
  );
  server.registerTool(
    'resume_run',
    {
      description: 'Restart an interrupted, failed or cancelled attempt from its checkpoint.',
      inputSchema: schemas.resumeInput,
      outputSchema: schemas.handleOutput,
      annotations: CONTROL,
    },
    ({ run_id, attempt_id, request_id }) =>
      answer(() => supervisor.resume(run_id, attempt_id, request_id)),
  );
}
