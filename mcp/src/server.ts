import { McpServer } from '@modelcontextprotocol/server';
import type { Config } from './config.js';
import type { Registry } from './registry.js';
import { registerResources } from './resources.js';
import type { Supervisor } from './supervisor.js';
import { registerOperatorTools, registerReaderTools } from './tools.js';
import { VERSION } from './version.js';

export type Services = { config: Config; registry: Registry; supervisor: Supervisor };

const INSTRUCTIONS =
  'Runs registered Blood ETL file delivery jobs. Results describe files on the local host. ' +
  'No tool approves, publishes or loads data.';

export function createServer(services: Services): McpServer {
  const server = new McpServer(
    { name: 'blood-etl-mcp', version: VERSION },
    { instructions: INSTRUCTIONS },
  );
  registerReaderTools(server, services);
  if (services.config.role === 'operator') registerOperatorTools(server, services);
  registerResources(server, services);
  return server;
}
