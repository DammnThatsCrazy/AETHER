// llms.txt for Aether: a plain-text map an AI agent can read before it calls
// anything. Rendered from the generated agent catalog, never hand-written.
import { renderSnippet } from './harness-matrix.mjs';

const AVAILABILITY = {
  live: 'live',
  pending_enablement: 'not yet enabled; use REST until it is announced',
  pending_npm_release: 'the package is not yet published to npm',
};
const STATUS_LABEL = { certified: 'certified (live run)', conformant: 'conformant (protocol replayed in CI)', documented: 'documented (unverified)' };

export function renderLlmsTxt(catalog, { mcpUrl, apiUrl, docsUrl }) {
  const hosted = catalog.transports.hosted_streamable_http;
  const lines = [
    '# Aether',
    '',
    '> Aether is an observation and intelligence platform: identity, journeys, the entity graph, governed 360 views and agent lineage for one tenant. Agents read it through MCP, a CLI or REST. Aether never acts on the world for you; every call is a read or an observation, and the API authorizes each request.',
    '',
    '## Connect',
    '',
    `- Hosted MCP (Streamable HTTP): ${mcpUrl} — ${AVAILABILITY[hosted.availability]}`,
    `  - Protocol revisions: ${hosted.protocol_versions.join(', ')}. Stateless; no sessions.`,
    '  - Auth: Authorization: Bearer <Aether API key>, a human session bearer, or OAuth with scope access_kit:read (discovered from the 401 challenge).',
    `- REST API: ${apiUrl} — ${AVAILABILITY[catalog.transports.rest.availability]}`,
    `- Local stdio: ${[catalog.transports.local_stdio.command, ...catalog.transports.local_stdio.args].join(' ')} (env AETHER_API_URL, AETHER_API_KEY) — ${AVAILABILITY[catalog.transports.local_stdio.availability]}`,
    `- Docs: ${docsUrl}`,
    '',
    '## Tools',
    '',
  ];
  for (const tool of catalog.tools) {
    lines.push(`- ${tool.name}: ${tool.description.replace(/\s+/g, ' ').trim()}${tool.read_only ? '' : tool.name === 'observe' ? ' (writes an observation)' : ' (writes tenant state; needs write)'}`);
  }
  lines.push('', '## Who sees which tools', '');
  for (const caller of catalog.caller_classes) lines.push(`- ${caller.id}: ${caller.description} Tools: ${caller.tools.join(', ')}.`);
  lines.push('', '## Read operations (access_invoke_read)', '');
  for (const op of catalog.operations) {
    lines.push(`- ${op.id}: ${op.description} (${op.api}; needs ${op.required_server_permission}; CLI: ${op.cli})`);
  }
  lines.push('', '## Harnesses', '');
  for (const harness of catalog.harnesses) {
    lines.push(`- ${harness.name} [${STATUS_LABEL[harness.status]}]: ${harness.transport === 'hosted' ? 'hosted MCP' : 'local stdio'}, ${harness.auth}.${harness.doc_url ? ` Vendor docs: ${harness.doc_url}` : ''}`);
    const setup = renderSnippet(harness.setup.snippet, { mcpUrl, apiUrl });
    lines.push(...setup.split('\n').map((line) => `  ${line}`));
  }
  lines.push('');
  return lines.join('\n');
}
