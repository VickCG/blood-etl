#!/usr/bin/env node
import { serveStdio } from '@modelcontextprotocol/server/stdio';
import { loadConfig } from './config.js';
import { codeOf } from './refusal.js';
import { Registry } from './registry.js';
import { createServer, type Services } from './server.js';
import { Supervisor } from './supervisor.js';

const USAGE = 'usage: blood-etl-mcp --config FILE\n';

async function loadServices(path: string): Promise<Services> {
  const config = await loadConfig(path);
  const registry = await Registry.load(config);
  return { config, registry, supervisor: new Supervisor(config, registry) };
}

async function serve(path: string): Promise<void> {
  const services = await loadServices(path);
  const connection = serveStdio(() => createServer(services), {
    onerror: () => process.stderr.write('blood-etl-mcp: E_PROTOCOL\n'),
  });
  let isStopping = false;
  const shutdown = async (): Promise<void> => {
    if (isStopping) return;
    isStopping = true;
    await services.supervisor.stop();
    await connection.close();
    process.exit(0);
  };
  process.stdin.once('end', () => void shutdown());
  process.once('SIGTERM', () => void shutdown());
  process.once('SIGINT', () => void shutdown());
}

const [flag, path, ...rest] = process.argv.slice(2);
if (flag !== '--config' || path === undefined || rest.length > 0) {
  process.stderr.write(USAGE);
  process.exitCode = 2;
} else {
  await serve(path).catch((error: unknown) => {
    process.stderr.write(`blood-etl-mcp: ${codeOf(error)}\n`);
    process.exitCode = 2;
  });
}
