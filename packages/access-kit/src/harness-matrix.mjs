// Harness matrix: how each AI tool connects to Aether, and how sure we are.
//
// Status is earned, never asserted:
//   certified  — a live recorded session (initialize, tools/list, one read)
//                against staging is committed under evidence. None yet.
//   conformant — CI replays this harness's connection profile (transport,
//                protocol revisions, auth style) against the real server and
//                it passes (test/harness-conformance.test.mjs).
//   documented — setup steps follow the vendor's documentation, but no
//                profile is replayed. Treat as unverified.
//
// Config shapes come from each vendor's official documentation (doc_url).
// Placeholders: {{MCP_URL}} (hosted endpoint), {{API_URL}}, {{API_KEY_ENV}}.

export const HOSTED_PROTOCOL_VERSIONS = Object.freeze(['2026-07-28', '2025-11-25', '2025-06-18', '2025-03-26']);
export const HARNESS_STATUSES = Object.freeze(['certified', 'conformant', 'documented']);

export const STDIO_COMMAND = Object.freeze({
  command: 'npx',
  args: ['-y', '-p', '@olympuslabs/aether-access-kit', 'aether-mcp'],
  env: { AETHER_API_URL: '{{API_URL}}', AETHER_API_KEY: '<your Aether API key>' },
  availability: 'pending_npm_release',
});

// profile.auth: 'bearer' sends a static Authorization header the user pastes;
// 'oauth' discovers the protected-resource metadata and runs OAuth.
export const HARNESSES = Object.freeze([
  {
    id: 'claude_code',
    name: 'Claude Code',
    vendor: 'Anthropic',
    kind: 'cli',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'shell',
      snippet: 'claude mcp add --transport http aether {{MCP_URL}} --header "Authorization: Bearer $AETHER_API_KEY"',
    },
    stdio: { format: 'shell', snippet: 'claude mcp add --transport stdio aether --env AETHER_API_KEY=$AETHER_API_KEY -- npx -y -p @olympuslabs/aether-access-kit aether-mcp' },
    doc_url: 'https://code.claude.com/docs/en/mcp',
  },
  {
    id: 'claude_desktop',
    name: 'Claude (desktop and web)',
    vendor: 'Anthropic',
    kind: 'desktop',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'oauth', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'ui',
      snippet: 'Settings → Connectors → Add custom connector (Team/Enterprise: Organization settings → Connectors) → URL {{MCP_URL}}. Authentication: sign in (OAuth, access_kit:read), or add a request header Authorization: Bearer <your Aether API key>. Connections come from Anthropic\'s cloud over public HTTPS on port 443.',
    },
    stdio: { format: 'json', path: 'claude_desktop_config.json (Settings → Developer → Edit Config)', snippet: { mcpServers: { aether: STDIO_COMMAND } } },
    doc_url: 'https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp',
  },
  {
    id: 'chatgpt',
    name: 'ChatGPT (connectors)',
    vendor: 'OpenAI',
    kind: 'web_connector',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'oauth', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'ui',
      snippet: 'Developer mode: chatgpt.com/plugins → + → Add custom MCP server → Server URL {{MCP_URL}}, authentication OAuth (static headers are not offered).',
    },
    stdio: null,
    doc_url: 'https://developers.openai.com/api/docs/guides/developer-mode',
  },
  {
    id: 'openai_responses',
    name: 'OpenAI Responses API (remote MCP tool)',
    vendor: 'OpenAI',
    kind: 'api',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      snippet: { tools: [{ type: 'mcp', server_label: 'aether', server_url: '{{MCP_URL}}',
        authorization: '<your Aether API key>', require_approval: 'never' }] },
    },
    stdio: null,
    note: 'authorization is sent as the bearer on every request and is not stored by the API.',
    doc_url: 'https://developers.openai.com/api/docs/guides/tools-connectors-mcp',
  },
  {
    id: 'codex_cli',
    name: 'Codex CLI',
    vendor: 'OpenAI',
    kind: 'cli',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'toml',
      path: '~/.codex/config.toml',
      snippet: '[mcp_servers.aether]\nurl = "{{MCP_URL}}"\nbearer_token_env_var = "AETHER_API_KEY"',
    },
    stdio: { format: 'toml', path: '~/.codex/config.toml',
      snippet: '[mcp_servers.aether]\ncommand = "npx"\nargs = ["-y", "-p", "@olympuslabs/aether-access-kit", "aether-mcp"]\nenv = { AETHER_API_KEY = "<your Aether API key>" }' },
    doc_url: 'https://learn.chatgpt.com/docs/config-file/config-reference',
  },
  {
    id: 'gemini_cli',
    name: 'Gemini CLI',
    vendor: 'Google',
    kind: 'cli',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      path: '~/.gemini/settings.json',
      snippet: { mcpServers: { aether: { httpUrl: '{{MCP_URL}}',
        headers: { Authorization: 'Bearer $AETHER_API_KEY' } } } },
    },
    stdio: { format: 'json', path: '~/.gemini/settings.json', snippet: { mcpServers: { aether: STDIO_COMMAND } } },
    doc_url: 'https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md',
  },
  {
    id: 'gemini_custom',
    name: 'Gemini API (custom agent with an MCP client)',
    vendor: 'Google',
    kind: 'api',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'text',
      snippet: 'Open an MCP client session to {{MCP_URL}} with header Authorization: Bearer <key> (Streamable HTTP), then pass the session to the Gemini SDK as a tool.',
    },
    stdio: null,
    doc_url: 'https://ai.google.dev/gemini-api/docs/function-calling#mcp',
  },
  {
    id: 'copilot_vscode',
    name: 'GitHub Copilot in VS Code',
    vendor: 'Microsoft / GitHub',
    kind: 'ide',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      path: '.mcp.json (workspace) or ~/.copilot/mcp-config.json',
      snippet: { mcpServers: { aether: { type: 'http', url: '{{MCP_URL}}',
        headers: { Authorization: 'Bearer ${AETHER_API_KEY}' } } } },
    },
    stdio: { format: 'json', path: '.mcp.json', snippet: { mcpServers: { aether: { type: 'stdio', ...STDIO_COMMAND } } } },
    note: 'The editor-managed .vscode/mcp.json (servers) form is deprecated.',
    doc_url: 'https://code.visualstudio.com/docs/agents/reference/mcp-configuration',
  },
  {
    id: 'copilot_studio',
    name: 'Microsoft Copilot Studio',
    vendor: 'Microsoft',
    kind: 'web_connector',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'header_api_key', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'ui',
      snippet: 'Agent → Tools → Add a tool → New tool → Model Context Protocol. Server URL {{MCP_URL}} (Copilot Studio uses Streamable HTTP). Authentication: API key, Type Header, header name X-API-Key, value your Aether API key (no Bearer prefix). When hosted OAuth is enabled, OAuth 2.0 dynamic discovery also works.',
    },
    stdio: null,
    doc_url: 'https://learn.microsoft.com/en-us/microsoft-copilot-studio/agent-extend-action-mcp',
  },
  {
    id: 'grok_api',
    name: 'Grok (xAI API remote MCP tools)',
    vendor: 'xAI',
    kind: 'api',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      snippet: { tools: [{ type: 'mcp', server_label: 'aether', server_url: '{{MCP_URL}}',
        headers: { Authorization: 'Bearer <your Aether API key>' } }] },
    },
    stdio: null,
    note: 'The headers object is used so the Bearer prefix is explicit; the native SDK calls it extra_headers.',
    doc_url: 'https://docs.x.ai/docs/guides/tools/remote-mcp-tools',
  },
  {
    id: 'muse',
    name: 'Muse agent harness',
    vendor: 'Muse',
    kind: 'cli',
    status: 'documented',
    profile: { transport: 'stdio', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'text',
      snippet: 'Register an MCP server named aether in the harness config: Streamable HTTP URL {{MCP_URL}} with header Authorization: Bearer <key>, or the local stdio command below.',
    },
    stdio: { format: 'json', snippet: { aether: STDIO_COMMAND } },
    doc_url: null,
  },
  {
    id: 'cursor',
    name: 'Cursor',
    vendor: 'Anysphere',
    kind: 'ide',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      path: '~/.cursor/mcp.json (project: .cursor/mcp.json)',
      snippet: { mcpServers: { aether: { url: '{{MCP_URL}}', headers: { Authorization: 'Bearer ${env:AETHER_API_KEY}' } } } },
    },
    stdio: { format: 'json', path: '~/.cursor/mcp.json', snippet: { mcpServers: { aether: STDIO_COMMAND } } },
    note: 'Cursor resolves ${env:AETHER_API_KEY} from your environment.',
    doc_url: 'https://cursor.com/docs/context/mcp',
  },
  {
    id: 'devin_windsurf',
    name: 'Devin (formerly Windsurf)',
    vendor: 'Cognition',
    kind: 'ide',
    status: 'conformant',
    profile: { transport: 'hosted', auth: 'bearer', protocol_versions: HOSTED_PROTOCOL_VERSIONS },
    setup: {
      format: 'json',
      path: '~/.config/devin/mcp_config.json (project: .devin/mcp_config.json)',
      snippet: { mcpServers: { aether: { url: '{{MCP_URL}}', transport: 'http',
        headers: { Authorization: 'Bearer <your Aether API key>' } } } },
    },
    stdio: { format: 'json', path: '~/.config/devin/mcp_config.json', snippet: { mcpServers: { aether: STDIO_COMMAND } } },
    doc_url: 'https://docs.devin.ai/desktop/cascade/mcp',
  },
]);

const seen = new Set();
for (const harness of HARNESSES) {
  if (seen.has(harness.id)) throw new Error(`Duplicate harness id ${harness.id}`);
  seen.add(harness.id);
  if (!HARNESS_STATUSES.includes(harness.status)) throw new Error(`Unknown harness status ${harness.status}`);
  if (harness.status === 'certified' && !harness.evidence) {
    throw new Error(`Harness ${harness.id} cannot be certified without committed evidence`);
  }
}

export function harnessSummary(harness) {
  return {
    id: harness.id,
    name: harness.name,
    vendor: harness.vendor,
    kind: harness.kind,
    status: harness.status,
    transport: harness.profile.transport,
    auth: harness.profile.auth,
    protocol_versions: [...harness.profile.protocol_versions],
    setup: harness.setup,
    stdio: harness.stdio,
    note: harness.note ?? null,
    doc_url: harness.doc_url,
  };
}

export function renderSnippet(snippet, { mcpUrl, apiUrl }) {
  const text = typeof snippet === 'string' ? snippet : JSON.stringify(snippet, null, 2);
  return text.replaceAll('{{MCP_URL}}', mcpUrl).replaceAll('{{API_URL}}', apiUrl);
}
