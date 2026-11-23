/**
 * Visiting agents — who reached this tenant's site and apps, first.
 *
 * Read from `GET /v1/analytics/visiting-agents`: touchpoints the traffic
 * classifier attributed to an agent (an assistant acting for a person) or a
 * machine (crawlers, automation), grouped by provider and product with the
 * strongest proof observed. A user-agent string is a claim — `declared` — and
 * reads as such; a Web Bot Auth signature or protocol identity is verified.
 * Everything else counts as "other traffic", never as verified people.
 */
import { EmptyState, ErrorState, LoadingState } from '@aether/ui';
import { Eyebrow, Panel, TonePill, type Tone } from '@aether-app/components/ae-ui';
import { useVisitingAgents, type VisitingAgent } from '@aether-app/features/agent-access';

const MUTE = { color: 'var(--ae-mute)' } as const;

const PROOF: Record<string, { readonly label: string; readonly tone: Tone }> = {
  cryptographic: { label: 'signed', tone: 'sage' },
  platform_verified: { label: 'verified', tone: 'sage' },
  server_observed: { label: 'server observed', tone: 'blue' },
  domain_verified: { label: 'domain verified', tone: 'blue' },
  declared: { label: 'claimed', tone: 'amber' },
  inferred: { label: 'inferred', tone: 'mute' },
  none: { label: 'unproven', tone: 'mute' },
};

function name(agent: VisitingAgent): string {
  const product = agent.product ? agent.product.replace(/[_-]+/g, ' ') : null;
  const provider = agent.provider ? agent.provider.replace(/[_-]+/g, ' ') : null;
  if (product && provider && !product.toLowerCase().includes(provider.toLowerCase())) return `${product} · ${provider}`;
  return product ?? provider ?? 'Unidentified';
}

function share(part: number, total: number): string {
  if (total === 0) return '0%';
  const pct = (part / total) * 100;
  return pct > 0 && pct < 1 ? '<1%' : `${Math.round(pct)}%`;
}

export function VisitingAgentsSection({ days = 30 }: { readonly days?: number }) {
  const visiting = useVisitingAgents(days);

  if (visiting.isLoading && !visiting.data) return <LoadingState lines={3} />;
  if (visiting.error) return <ErrorState message={visiting.error} onRetry={visiting.refetch} />;
  const data = visiting.data;
  if (!data) return null;

  const { agent, machine, other } = data.totals;
  const total = agent + machine + other;

  return (
    <section aria-label="Visiting agents" className="flex min-w-0 flex-col gap-3" data-testid="visiting-agents">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <Eyebrow>Visiting your site and apps · last {days} days</Eyebrow>
          <span className="text-[13px]" style={MUTE}>
            Agents acting for people, and crawlers, detected in your traffic.
          </span>
        </div>
        <span className="flex flex-wrap gap-x-3.5 gap-y-1 text-[12px]" style={MUTE} data-testid="visiting-agents-totals">
          <span><span className="ae-mono" style={{ color: 'var(--ae-ink)' }}>{share(agent, total)}</span> agents</span>
          <span><span className="ae-mono" style={{ color: 'var(--ae-ink)' }}>{share(machine, total)}</span> crawlers</span>
          <span><span className="ae-mono" style={{ color: 'var(--ae-ink)' }}>{share(other, total)}</span> other traffic</span>
        </span>
      </div>

      {data.agents.length === 0 ? (
        <EmptyState
          title={total === 0 ? 'No traffic observed yet' : 'No agents detected in your traffic'}
          description={total === 0
            ? 'Install an SDK to see who visits, people and agents alike.'
            : 'None of the observed visits carried agent evidence. That is an absence of evidence, not proof every visitor was a person.'}
        />
      ) : (
        <Panel className="flex min-w-0 flex-col" style={{ padding: 'clamp(8px,1.5vw,12px)' }}>
          <ul className="flex flex-col">
            {data.agents.map(row => {
              const proof = PROOF[row.proof_level] ?? PROOF.none!;
              const key = `${row.actor_type}:${row.provider ?? ''}:${row.product ?? ''}`;
              return (
                <li
                  key={key}
                  className="flex min-w-0 items-center gap-3 rounded-[14px] px-3 py-2.5 transition-colors hover:bg-[var(--ae-glass-card)]"
                  data-testid={`visiting-agent-${key}`}
                >
                  <span
                    aria-hidden="true"
                    className="h-2 w-2 flex-none rounded-full"
                    style={{ background: row.actor_type === 'agent' ? 'var(--ae-blue)' : 'var(--ae-faint)' }}
                  />
                  <span className="flex min-w-0 flex-1 flex-col leading-tight">
                    <span className="truncate text-[14px] font-medium capitalize">{name(row)}</span>
                    <span className="ae-mono text-[11px]" style={MUTE}>
                      {row.actor_type === 'agent' ? 'agent' : 'crawler'} · {row.touchpoints.toLocaleString('en-US')} visits · {row.visitors.toLocaleString('en-US')} visitors
                    </span>
                  </span>
                  <TonePill tone={proof.tone}>{proof.label}</TonePill>
                </li>
              );
            })}
          </ul>
          {data.truncated ? (
            <span className="px-3 pb-1 pt-2 text-[11px]" style={MUTE}>Showing the most active; more were detected.</span>
          ) : null}
        </Panel>
      )}
    </section>
  );
}
