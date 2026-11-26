/**
 * Per-harness setup, rendered from the generated agent catalog
 * (packages/shared/contracts/agent-operation-catalog.json). Status is earned:
 * conformant means CI replays the harness's connection profile against the
 * real MCP server; documented means the steps follow vendor docs but are not
 * yet verified. Nothing here is typed by hand.
 */
import catalogJson from '../../../../packages/shared/contracts/agent-operation-catalog.json';

interface Snippet { format: string; path?: string; snippet: unknown }
interface Harness {
  id: string; name: string; vendor: string; status: 'certified' | 'conformant' | 'documented';
  transport: string; auth: string; setup: Snippet; stdio: Snippet | null; note: string | null; doc_url: string | null;
}
interface Catalog {
  endpoints: { mcp_url: string; api_url: string; docs_url: string } | null;
  transports: { hosted_streamable_http: { availability: string; protocol_versions: string[] } };
  harnesses: Harness[];
}

const catalog = catalogJson as unknown as Catalog;

const STATUS: Record<Harness['status'], { label: string; bg: string; fg: string }> = {
  certified: { label: 'Certified', bg: '#dcfce7', fg: '#15803d' },
  conformant: { label: 'Conformant', bg: '#dbeafe', fg: '#1d4ed8' },
  documented: { label: 'Unverified', bg: '#f3f4f6', fg: '#6b7280' },
};

function render(snippet: unknown): string {
  const text = typeof snippet === 'string' ? snippet : JSON.stringify(snippet, null, 2);
  const urls = catalog.endpoints;
  return urls ? text.split('{{MCP_URL}}').join(urls.mcp_url).split('{{API_URL}}').join(urls.api_url) : text;
}

function Block({ title, snippet }: { title: string; snippet: Snippet }) {
  return (
    <div style={{ marginTop: '0.5rem' }}>
      <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{title}{snippet.path ? ` — ${snippet.path}` : ''}</div>
      <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: '0.75rem', borderRadius: 6, overflowX: 'auto', fontSize: '0.8rem' }}>
        <code>{render(snippet.snippet)}</code>
      </pre>
    </div>
  );
}

export function AgentHarnesses() {
  const hosted = catalog.transports.hosted_streamable_http;
  return (
    <div>
      {hosted.availability !== 'live' && (
        <p style={{ background: '#fef3c7', color: '#92400e', padding: '0.5rem 0.75rem', borderRadius: 6 }}>
          The hosted MCP endpoint is not yet enabled. These steps show how each tool will connect; until it is
          announced, use the REST API.
        </p>
      )}
      {catalog.harnesses.map((harness) => {
        const badge = STATUS[harness.status];
        return (
          <section key={harness.id} id={harness.id} style={{ borderTop: '1px solid #e5e7eb', padding: '1rem 0' }}>
            <h3 style={{ margin: 0 }}>
              {harness.name}{' '}
              <span style={{ background: badge.bg, color: badge.fg, borderRadius: 999, padding: '0 0.5rem', fontSize: '0.75rem' }}>
                {badge.label}
              </span>
            </h3>
            <div style={{ fontSize: '0.85rem', color: '#4b5563' }}>
              {harness.vendor} · {harness.transport === 'hosted' ? 'hosted MCP' : 'local stdio'} · {harness.auth === 'oauth' ? 'OAuth sign-in' : 'API key bearer'}
              {harness.doc_url && <> · <a href={harness.doc_url}>vendor docs</a></>}
            </div>
            <Block title="Connect" snippet={harness.setup} />
            {harness.stdio && <Block title="Local (stdio)" snippet={harness.stdio} />}
            {harness.note && <p style={{ fontSize: '0.85rem', color: '#6b7280' }}>{harness.note}</p>}
          </section>
        );
      })}
    </div>
  );
}
