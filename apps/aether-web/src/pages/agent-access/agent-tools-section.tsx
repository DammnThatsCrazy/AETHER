/**
 * Connected agent tools — which AI tools called this workspace through
 * Aether (MCP, CLI, server SDK), what they read, and what was blocked.
 *
 * Read from `GET /v1/agent-interface/activity`, which groups the audit
 * ledger's access.interaction rows. The client name is what the tool reported
 * about itself (its User-Agent): a claim, shown as such, never an identity.
 * Every call links to its request and audit references. Admin only; a
 * non-admin sees why, not an empty list.
 */
import { Link } from 'react-router-dom';
import { EmptyState, ErrorState, LoadingState, formatDateTime, useTimeContext } from '@aether/ui';
import { Eyebrow, Panel, TonePill, type Tone } from '@aether-app/components/ae-ui';
import { useAgentActivity, type AgentToolClient } from '@aether-app/features/agent-access';

const MUTE = { color: 'var(--ae-mute)' } as const;
const OUTCOME_TONE: Record<string, Tone> = { allowed: 'sage', blocked: 'amber', failed: 'ember' };

function clientName(client: AgentToolClient): string {
  return client.client_reported === 'unreported' ? 'Unnamed client' : client.client_reported;
}

export function AgentToolsSection() {
  const activity = useAgentActivity({ limit: 25 });
  const timeCtx = useTimeContext();

  if (activity.isLoading && !activity.data) return <LoadingState lines={3} />;
  if (activity.error) {
    const forbidden = /403|admin|forbidden/i.test(String(activity.error));
    return forbidden ? (
      <Panel className="p-4 text-sm">
        Connected agent tools are visible to workspace admins, because they come from the audit ledger.
      </Panel>
    ) : (
      <ErrorState message={activity.error} onRetry={activity.refetch} />
    );
  }
  const data = activity.data;
  if (!data) return null;

  return (
    <section className="flex flex-col gap-3" data-agent-tools-section aria-labelledby="agent-tools-title">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="agent-tools-title" className="m-0"><Eyebrow>Agent tools connected to Aether</Eyebrow></h2>
        <Link to="/settings/agents" className="text-[12px] underline">Connect a tool →</Link>
      </div>

      {data.clients.length === 0 ? (
        <EmptyState
          title="No agent tool has called this workspace yet"
          description="Connect Claude, ChatGPT, Gemini, Copilot, Grok or another MCP tool from Settings → AI Agents. Calls appear here with their audit references."
        />
      ) : (
        <>
          <p className="text-[12px]" style={MUTE}>
            {data.totals.interactions} calls · {data.totals.allowed} allowed · {data.totals.blocked} blocked ·{' '}
            {data.totals.failed} failed{data.truncated ? ` · newest ${data.scanned} audit rows only` : ''}. Names are
            what each tool reports about itself, not verified identity.
          </p>
          <div className="grid gap-3 md:grid-cols-2">
            {data.clients.map((client) => (
              <Panel key={`${client.client_reported}|${client.protocol}`} className="flex flex-col gap-2 p-4">
                <div className="flex items-center justify-between gap-2" data-agent-tool={client.client_reported}>
                  <span className="font-medium">{clientName(client)}</span>
                  <TonePill tone="mute">{client.protocol ?? 'unknown protocol'}</TonePill>
                </div>
                <div className="flex flex-wrap gap-2 text-[12px]">
                  <TonePill tone="sage">{client.allowed} allowed</TonePill>
                  {client.blocked > 0 && <TonePill tone="amber">{client.blocked} blocked</TonePill>}
                  {client.failed > 0 && <TonePill tone="ember">{client.failed} failed</TonePill>}
                </div>
                <div className="text-[12px]" style={MUTE}>
                  Last call {client.last_seen ? formatDateTime(client.last_seen, timeCtx) : 'not recorded'} ·{' '}
                  {client.actor_count} {client.actor_count === 1 ? 'credential holder' : 'credential holders'}
                </div>
                <div className="text-[12px]">
                  Read: {client.capabilities.slice(0, 4).map((c) => `${c.capability_id} (${c.count})`).join(', ')}
                  {client.capabilities.length > 4 ? ` and ${client.capabilities.length - 4} more` : ''}
                </div>
              </Panel>
            ))}
          </div>
          <details>
            <summary className="cursor-pointer text-[12px]">Recent calls and their evidence</summary>
            <ul className="mt-2 flex flex-col gap-1 text-[12px]" data-agent-tool-calls>
              {data.recent.map((call) => (
                <li key={call.audit_event_id ?? call.request_id ?? `${call.occurred_at}`} className="flex flex-wrap gap-2">
                  <span style={MUTE}>{call.occurred_at ? formatDateTime(call.occurred_at, timeCtx) : '—'}</span>
                  <span>{call.client_reported === 'unreported' ? 'Unnamed client' : call.client_reported}</span>
                  <span>{call.capability_id}</span>
                  <TonePill tone={OUTCOME_TONE[call.outcome ?? ''] ?? 'mute'}>{call.outcome ?? 'unknown'}</TonePill>
                  <span style={MUTE}>request {call.request_id ?? 'not recorded'} · audit {call.audit_event_id ?? 'not recorded'}
                    {call.integrity_hash_present ? ' · chained' : ' · not chained'}</span>
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </section>
  );
}
