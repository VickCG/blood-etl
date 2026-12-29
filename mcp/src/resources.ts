import {
  type McpServer,
  ProtocolError,
  ProtocolErrorCode,
  ResourceTemplate,
} from '@modelcontextprotocol/server';
import { type Document, readReport, redact } from './delivery.js';
import { codeOf } from './refusal.js';
import type { Services } from './server.js';

const MIME_TYPE = 'application/json';

type Target = { document: Document; runId: string; attemptId: string };

function uriOf(target: Target): string {
  return `blood://runs/${target.runId}/${target.attemptId}/${target.document}`;
}

async function readDocument(services: Services, target: Target): Promise<string> {
  const { config, registry, supervisor } = services;
  const job = await registry.attempt(target.runId, target.attemptId);
  const report = await readReport(job, target.document, await supervisor.completedDigest(job));
  if (config.role === 'operator' || target.document === 'manifest') return report.text;
  return redact(target.document, report.text);
}

async function listDocuments(services: Services, document: Document) {
  const { registry, supervisor } = services;
  const found = await Promise.all(
    registry.runIds().map(async (runId) => {
      try {
        const job = await registry.run(runId);
        await supervisor.completedDigest(job);
        const uri = uriOf({ document, runId, attemptId: job.attemptId });
        return [{ uri, name: `${runId} ${document}`, mimeType: MIME_TYPE }];
      } catch {
        return [];
      }
    }),
  );
  return { resources: found.flat() };
}

function registerDocument(server: McpServer, services: Services, document: Document): void {
  const template = new ResourceTemplate(`blood://runs/{run_id}/{attempt_id}/${document}`, {
    list: () => listDocuments(services, document),
  });
  server.registerResource(
    document,
    template,
    { description: `Verified ${document} of a completed run.`, mimeType: MIME_TYPE },
    async (uri, variables) => {
      const runId = String(variables['run_id']);
      const attemptId = String(variables['attempt_id']);
      try {
        const text = await readDocument(services, { document, runId, attemptId });
        return { contents: [{ uri: uri.href, mimeType: MIME_TYPE, text }] };
      } catch (error) {
        throw new ProtocolError(ProtocolErrorCode.InvalidParams, codeOf(error));
      }
    },
  );
}

export function registerResources(server: McpServer, services: Services): void {
  if (services.config.role === 'operator') registerDocument(server, services, 'manifest');
  registerDocument(server, services, 'quality');
  registerDocument(server, services, 'summary');
}
