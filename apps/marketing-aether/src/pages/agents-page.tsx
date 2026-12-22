import { AGENT_CATALOG } from '@olympuslabs/aether-shared/agent-catalog';
import { CtaBand, Eyebrow, PageHero } from '@aether-marketing/components/marketing-section';
import { usePageMeta } from '@aether-marketing/lib/meta';

/**
 * Aether /developers/agents — public discovery page for AI agents and harnesses.
 *
 * Everything on this page comes from the generated agent catalog, built from
 * the live MCP server (packages/access-kit/scripts/generate-agent-catalog.mjs):
 * the tools, which AI tools connect and how sure we are, and whether each
 * transport is available yet. Nothing is typed here, so the page cannot claim
 * a tool or a status the server does not back.
 */
/** The page's own path, shared with the router and the SEO manifest parity test. */
export const AGENTS_PAGE_PATH = '/developers/agents';

const STATUS_LABEL: Record<string, string> = {
  certified: 'Certified: live run recorded',
  conformant: 'Conformant: protocol replayed in CI',
  documented: 'Unverified: follows vendor docs',
};

const AVAILABILITY_LABEL: Record<string, string> = {
  live: 'Live',
  pending_enablement: 'Not yet enabled',
  pending_npm_release: 'Not yet published',
};

export function AgentsPage() {
  const catalog = AGENT_CATALOG;
  const hosted = catalog.transports.hosted_streamable_http;
  usePageMeta({
    title: 'Connect AI agents — Aether developers',
    description:
      'Connect Claude, ChatGPT, Gemini, Copilot, Grok and other MCP tools to Aether. Read-only, authorized per request, with an honest verification status for each tool.',
  });

  return (
    <>
      <PageHero
        eyebrow="Developers · AI agents"
        title="Give your agents Aether's view of your customers"
        lead="Any tool that speaks the Model Context Protocol can read identity, journeys, the entity graph, governed 360 views and agent lineage. Aether never acts for the agent: every call is a read or a reported observation, authorized with your key on each request."
      />

      <section className="mkt-container py-12" aria-labelledby="agents-connect">
        <Eyebrow>How to connect</Eyebrow>
        <h2 id="agents-connect" className="mkt-h2">One endpoint, every harness</h2>
        <ul className="mt-4 grid gap-3 md:grid-cols-3" data-agent-transports>
          <li className="rounded border border-border-default p-4">
            <strong>Hosted MCP</strong> · {AVAILABILITY_LABEL[hosted.availability] ?? hosted.availability}
            <p className="text-sm text-text-secondary">
              Streamable HTTP at <code>{catalog.endpoints?.mcp_url}</code>. Protocol revisions{' '}
              {hosted.protocol_versions.join(', ')}. Bearer API key or OAuth.
            </p>
          </li>
          <li className="rounded border border-border-default p-4">
            <strong>Local stdio</strong> · {AVAILABILITY_LABEL[catalog.transports.local_stdio.availability] ?? catalog.transports.local_stdio.availability}
            <p className="text-sm text-text-secondary">The <code>aether-mcp</code> bridge for desktop and CLI tools.</p>
          </li>
          <li className="rounded border border-border-default p-4">
            <strong>REST API</strong> · {AVAILABILITY_LABEL[catalog.transports.rest.availability] ?? catalog.transports.rest.availability}
            <p className="text-sm text-text-secondary"><code>{catalog.endpoints?.api_url}</code></p>
          </li>
        </ul>
        <p className="mt-4 text-sm">
          Machine-readable: <a href="/llms.txt">/llms.txt</a> and{' '}
          <a href="/.well-known/aether-agents.json">/.well-known/aether-agents.json</a>.
        </p>
      </section>

      <section className="mkt-container py-12" aria-labelledby="agents-harnesses">
        <Eyebrow>Supported tools</Eyebrow>
        <h2 id="agents-harnesses" className="mkt-h2">Verified, not assumed</h2>
        <p className="text-sm text-text-secondary">
          Conformant means CI replays the tool's connection profile against the real server on every change.
          Certified needs a recorded live session. Unverified means we follow the vendor's documentation and have
          not replayed it yet.
        </p>
        <ul className="mt-4 grid gap-3 md:grid-cols-2 lg:grid-cols-3" data-agent-harnesses>
          {catalog.harnesses.map((harness) => (
            <li key={harness.id} className="rounded border border-border-default p-4" data-harness-status={harness.status}>
              <strong>{harness.name}</strong>
              <div className="text-xs text-text-secondary">{harness.vendor}</div>
              <div className="mt-2 text-sm">{STATUS_LABEL[harness.status] ?? harness.status}</div>
              <div className="text-xs text-text-secondary">
                {harness.transport === 'hosted' ? 'Hosted MCP' : 'Local stdio'} · {harness.auth === 'oauth' ? 'OAuth sign-in' : 'API key'}
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="mkt-container py-12" aria-labelledby="agents-tools">
        <Eyebrow>What agents can read</Eyebrow>
        <h2 id="agents-tools" className="mkt-h2">{catalog.tools.length} tools</h2>
        <ul className="mt-4 grid gap-2 md:grid-cols-2" data-agent-tools>
          {catalog.tools.map((tool) => (
            <li key={tool.name} className="text-sm">
              <code>{tool.name}</code>
              {tool.read_only ? '' : ' (writes)'} — {tool.title}
            </li>
          ))}
        </ul>
      </section>

      <CtaBand
        title="Connect your first agent"
        body="Create a read-only API key, pick your tool, paste one snippet."
        primary={{ label: 'Start in the app', to: 'https://app.olympuslabsml.com/settings/agents', external: true }}
        secondary={{ label: 'Read the guide', to: 'https://docs.olympuslabsml.com/quickstart/connect-your-agent', external: true }}
      />
    </>
  );
}
