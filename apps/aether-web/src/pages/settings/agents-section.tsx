import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge, Button, Card, CardContent, useToast } from '@aether/ui';
import { env } from '@aether-app/lib/env';
import {
  AVAILABILITY_COPY,
  HARNESSES,
  HOSTED,
  STATUS_COPY,
  STDIO,
  mcpUrlFor,
  renderSnippet,
  type AgentHarnessStatus,
} from '@aether-app/features/agent-connect/catalog';

const BADGE_VARIANT = { success: 'success', info: 'info', neutral: 'default' } as const;

function Snippet({ title, path, text }: { readonly title: string; readonly path?: string | undefined; readonly text: string }) {
  const { toast } = useToast();
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-text-muted">{title}{path ? ` — ${path}` : ''}</span>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            void navigator.clipboard?.writeText(text);
            toast.success('Copied. Paste it into the tool, then add your API key.');
          }}
        >
          Copy
        </Button>
      </div>
      <pre className="overflow-x-auto rounded bg-surface-sunken p-3 text-xs font-mono text-text-primary" data-agent-snippet>
        <code>{text}</code>
      </pre>
    </div>
  );
}

/**
 * Settings → Connections & Data → AI Agents.
 * Every harness, status and config shape comes from the generated catalog.
 * The page never shows or stores a key: the user creates one in API Keys
 * (shown once) and pastes it into their tool.
 */
export function AgentsSection() {
  const [selectedId, setSelectedId] = useState<string>(HARNESSES[0]?.id ?? '');
  const selected = HARNESSES.find((h) => h.id === selectedId) ?? HARNESSES[0];
  const urls = useMemo(() => ({ mcpUrl: mcpUrlFor(env.VITE_API_BASE_URL), apiUrl: env.VITE_API_BASE_URL }), []);
  if (!selected) return null;
  const status = STATUS_COPY[selected.status as AgentHarnessStatus];

  return (
    <div className="flex flex-col gap-4" data-agents-section>
      <div>
        <h2 className="text-lg font-semibold text-text-primary">Connect an AI agent</h2>
        <p className="text-sm text-text-secondary">
          Any tool that speaks the Model Context Protocol can read this workspace: identity, journeys, the
          entity graph, governed 360 views and agent lineage. Aether never acts for the agent. Every call is a
          read, or an observation it reports, and is authorized with your key on each request.
        </p>
      </div>

      {HOSTED.availability !== 'live' && (
        <div role="status" className="rounded border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-text-primary">
          {AVAILABILITY_COPY[HOSTED.availability] ?? HOSTED.availability}
        </div>
      )}

      <Card>
        <CardContent className="flex flex-col gap-2 py-3 text-sm">
          <div><span className="text-text-muted">Endpoint</span> <code className="font-mono">{urls.mcpUrl}</code></div>
          <div className="text-text-muted">
            Protocol revisions {HOSTED.protocol_versions.join(', ')} · stateless · Bearer API key, session or OAuth (access_kit:read)
          </div>
          <div>
            1. <Link to="/settings" className="underline">Create an API key</Link> with <code>read</code> (agent behavior reads also need <code>agent:manage</code>).
            {' '}2. Pick your tool. 3. Paste the snippet and your key.
          </div>
        </CardContent>
      </Card>

      <div role="radiogroup" aria-label="AI tool" className="flex flex-wrap gap-2">
        {HARNESSES.map((harness) => (
          <button
            key={harness.id}
            type="button"
            role="radio"
            aria-checked={harness.id === selected.id}
            onClick={() => setSelectedId(harness.id)}
            className={`rounded-full border px-3 py-1 text-sm ${harness.id === selected.id ? 'border-accent bg-accent/10 text-text-primary' : 'border-border-default text-text-secondary'}`}
            data-harness={harness.id}
          >
            {harness.name}
          </button>
        ))}
      </div>

      <section className="flex flex-col gap-3" aria-live="polite" data-selected-harness={selected.id}>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-base font-semibold text-text-primary">{selected.name}</h3>
          <Badge variant={BADGE_VARIANT[status.tone]}>{status.label}</Badge>
          <span className="text-xs text-text-muted">{status.detail}</span>
        </div>
        <div className="text-xs text-text-muted">
          {selected.vendor} · {selected.transport === 'hosted' ? 'hosted MCP' : 'local stdio'} · {selected.auth === 'oauth' ? 'sign in with OAuth' : 'API key bearer'}
          {selected.doc_url && <> · <a className="underline" href={selected.doc_url} target="_blank" rel="noreferrer">vendor docs</a></>}
        </div>
        <Snippet title="Connect" path={'path' in selected.setup ? (selected.setup.path as string) : undefined}
          text={renderSnippet(selected.setup.snippet, urls)} />
        {selected.stdio && (
          <>
            <Snippet title="Local (stdio)" path={'path' in selected.stdio ? (selected.stdio.path as string) : undefined}
              text={renderSnippet(selected.stdio.snippet, urls)} />
            {STDIO.availability !== 'live' && (
              <p className="text-xs text-text-muted">{AVAILABILITY_COPY[STDIO.availability] ?? STDIO.availability}</p>
            )}
          </>
        )}
        {selected.note && <p className="text-xs text-text-muted">{selected.note}</p>}
      </section>
    </div>
  );
}
