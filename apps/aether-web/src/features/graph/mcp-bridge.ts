import { z } from 'zod';

// The bridge selects fields locally. Tenant and participant IDs come only from Aether.
const name = z.string().regex(/^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/);
const dimension = z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$/).optional();
const report = z.object({
  provider: name, integration_id: name, server_name: name, tool_name: name,
  activity: name, category: name, stage: name.optional(),
  observed_at: z.string().datetime({ offset: true }),
  record_id: z.string().regex(/^[a-f0-9]{64}$/),
  public_sample: z.boolean(), approximate: z.boolean().optional(),
  correlation_id: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  metric_units: z.record(z.string().regex(/^[a-z][a-z0-9_]{0,39}$/),dimension).optional(),
  basis: z.enum(['source_reported','user_declared','inferred']).optional(),
  channel: z.enum(['import', 'mcp', 'rest', 'rpc']), max_age_seconds: z.number().int().positive().optional(),
  dimensions: z.object({ network: dimension, rail: dimension, instrument: dimension, currency: dimension }).strict(),
  metrics: z.record(z.string().regex(/^[a-z][a-z0-9_]{0,39}$/),
    z.string().max(96).regex(/^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?$/))
    .refine(values => Object.keys(values).length > 0 && Object.keys(values).length <= 24),
}).strict();
export type PreviewReport = z.infer<typeof report>;

const listing = z.object({ tools: z.array(z.object({
  name, description: z.string().optional(),
  annotations: z.object({ readOnlyHint: z.boolean().optional(), destructiveHint: z.boolean().optional() }).optional(),
})).max(100) });
const result = z.object({
  isError: z.literal(false).optional(),
  structuredContent: z.object({ reports: z.array(report).max(100) }),
});

export async function connectBridge(token: string) {
  if (!/^bridge-[\w-]{43}$/.test(token)) throw new Error('Invalid bridge token');
  const protocol = '2025-06-18';
  let sequence = 0;
  async function rpc(method: string, params: object, notify = false): Promise<unknown> {
    const id = notify ? undefined : ++sequence;
    const response = await fetch('http://127.0.0.1:8765/mcp', {
      method: 'POST', credentials: 'omit', redirect: 'error', cache: 'no-store',
      signal: AbortSignal.timeout(35000),
      headers: {
        Authorization: 'Bearer ' + token, 'Content-Type': 'application/json',
        Accept: 'application/json, text/event-stream',
        ...(method === 'initialize' ? {} : { 'MCP-Protocol-Version': protocol }),
      },
      body: JSON.stringify({ jsonrpc: '2.0', method, params, id }),
    });
    if (!response.ok) throw new Error('Bridge request failed');
    if (notify) return;
    const message = await response.json();
    if (message.jsonrpc !== '2.0' || message.id !== id || message.error) throw new Error('Invalid bridge response');
    return message.result;
  }
  z.object({ protocolVersion: z.literal(protocol), serverInfo: z.object({ name: z.literal('aether-graph') }) })
    .parse(await rpc('initialize', { protocolVersion: protocol, capabilities: {}, clientInfo: { name: 'Aether', version: '1' } }));
  await rpc('notifications/initialized', {}, true);
  const tools = listing.parse(await rpc('tools/list', {})).tools.filter(tool =>
    tool.name.startsWith('aether_') && tool.annotations?.readOnlyHint === true && tool.annotations.destructiveHint !== true);
  if (!tools.length) throw new Error('No read tools');
  return {
    tools,
    async read(toolName: string) {
      if (!tools.some(t => t.name === toolName)) throw new Error('Unexpected tool');
      const rows = result.parse(await rpc('tools/call', { name: toolName, arguments: {} })).structuredContent.reports;
      if (rows.some(r => r.public_sample !== rows[0]?.public_sample)) throw new Error('Mixed attribution');
      return rows;
    },
  };
}
