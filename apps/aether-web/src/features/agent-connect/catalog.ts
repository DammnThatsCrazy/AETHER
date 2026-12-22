// Connect-your-agent helpers over the generated agent catalog
// (@olympuslabs/aether-shared/agent-catalog). The catalog is built from the
// live MCP server; the UI only formats it and never invents a harness, a
// status or a config shape.
import { AGENT_CATALOG, type AgentHarness, type AgentHarnessStatus } from '@olympuslabs/aether-shared/agent-catalog';

export type { AgentHarness, AgentHarnessStatus };
export const HARNESSES: readonly AgentHarness[] = AGENT_CATALOG.harnesses;
// Availability is widened to string: the catalog is regenerated as states change.
export const HOSTED: { path: string; availability: string; protocol_versions: readonly string[] } =
  AGENT_CATALOG.transports.hosted_streamable_http;
export const STDIO: { availability: string } = AGENT_CATALOG.transports.local_stdio;
export const MCP_PATH = HOSTED.path;

/** The hosted endpoint for this app's own API origin (staging shows staging). */
export function mcpUrlFor(apiBaseUrl: string): string {
  return `${apiBaseUrl.replace(/\/+$/, '')}${MCP_PATH}`;
}

export function renderSnippet(snippet: unknown, { mcpUrl, apiUrl }: { mcpUrl: string; apiUrl: string }): string {
  const text = typeof snippet === 'string' ? snippet : JSON.stringify(snippet, null, 2);
  return text.split('{{MCP_URL}}').join(mcpUrl).split('{{API_URL}}').join(apiUrl);
}

export const STATUS_COPY: Record<AgentHarnessStatus, { label: string; tone: 'success' | 'info' | 'neutral'; detail: string }> = {
  certified: { label: 'Certified', tone: 'success', detail: 'A live session against staging is recorded.' },
  conformant: { label: 'Conformant', tone: 'info', detail: 'CI replays this tool’s connection profile against the real server on every change.' },
  documented: { label: 'Unverified', tone: 'neutral', detail: 'Steps follow the vendor’s docs and have not been replayed yet.' },
};

export const AVAILABILITY_COPY: Record<string, string> = {
  live: 'Live',
  pending_enablement: 'The hosted MCP endpoint is not yet enabled for this workspace. Setup steps below show how each tool will connect; use the REST API until it is announced.',
  pending_npm_release: 'The local aether-mcp bridge is not yet published to npm.',
};
