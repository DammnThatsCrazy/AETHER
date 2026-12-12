/**
 * Agent ↔ agent communication views (WO-15 3.8b): Agent 360 peers and swarms,
 * one message's detail with an original / translation toggle, and a run's
 * ordered message sequence.
 *
 * Metadata only until the person asks for content. "Show original" and
 * "Show translation" are explicit, audited opens through the render route; a
 * refusal is explained, never hidden. Interpretations stay labelled as
 * interpretations and are never merged into the message text.
 */

import { useState } from 'react';
import {
  Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState,
} from '@aether/ui';
import {
  describeOpenError, openRender, requestTranslation, useAgentContacts, useMessageDetail, useRunSequence,
  type AgentContacts, type RenderResult, type Translation,
} from './use-agent-communication';

type BadgeVariant = 'default' | 'success' | 'warning' | 'danger' | 'info';

function stateVariant(state: string): BadgeVariant {
  if (state === 'available') return 'success';
  if (state === 'degraded' || state === 'unknown') return 'warning';
  if (state === 'unavailable') return 'danger';
  return 'default';
}

function counts(record: Readonly<Record<string, number>>): string {
  const entries = Object.entries(record);
  return entries.length ? entries.map(([k, v]) => `${k} ${v}`).join(' · ') : 'none';
}

function NotShown({ state, reason }: { state: string; reason?: string | undefined }) {
  const title = state === 'disabled' ? 'Agent communication is off'
    : state === 'missing' ? 'No agent communication recorded'
      : state === 'unknown' ? 'Not read' : 'Agent communication unavailable';
  return <EmptyState title={title} description={reason ?? state} />;
}

// ── swarm graph ─────────────────────────────────────────────────────────────

/** Members of each swarm on a circle; declared trees solid, inferred swarms dashed. */
export function SwarmGraph({ swarms, focus }: { swarms: AgentContacts['swarms']; focus: readonly string[] }) {
  if (!swarms.length) return <p className="text-xs text-text-secondary">This agent is in no declared or inferred swarm.</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {swarms.map((swarm, index) => {
        const members = swarm.members.slice(0, 16);
        const size = 180;
        const radius = members.length > 1 ? 62 : 0;
        const points = members.map((member, i) => {
          const angle = (2 * Math.PI * i) / Math.max(members.length, 1) - Math.PI / 2;
          return { member, x: size / 2 + radius * Math.cos(angle), y: size / 2 + radius * Math.sin(angle) };
        });
        const inferred = swarm.basis !== 'declared_tree';
        return (
          <figure className="rounded-md border border-border-default p-2" key={swarm.swarm_id ?? String(index)}>
            <svg viewBox={`0 0 ${size} ${size}`} role="img" className="h-44 w-full text-text-secondary"
              aria-label={`${swarm.basis} swarm of ${swarm.members.length} agents`}>
              {points.map((a, i) => points.slice(i + 1).map(b => (
                <line key={`${a.member}-${b.member}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                  stroke="currentColor" strokeOpacity={0.35} strokeDasharray={inferred ? '4 3' : undefined} />
              )))}
              {points.map(p => (
                <g key={p.member}>
                  <circle cx={p.x} cy={p.y} r={focus.includes(p.member) ? 7 : 5}
                    className={focus.includes(p.member) ? 'fill-accent' : 'fill-text-secondary'} />
                  <text x={p.x} y={p.y + 16} textAnchor="middle" className="fill-text-primary text-[8px]">
                    {p.member.length > 14 ? `${p.member.slice(0, 13)}…` : p.member}
                  </text>
                </g>
              ))}
            </svg>
            <figcaption className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-text-secondary">
              <Badge variant={inferred ? 'warning' : 'info'} size="sm">{swarm.basis}</Badge>
              <span>{swarm.members.length} members</span>
              {swarm.root_run_id ? <span className="font-mono">root run {swarm.root_run_id}</span> : null}
              {inferred && swarm.signals?.length ? <span>signals: {swarm.signals.map(String).join(', ')}</span> : null}
              {swarm.members.length > members.length ? <span>showing {members.length}</span> : null}
            </figcaption>
          </figure>
        );
      })}
    </div>
  );
}

// ── message detail ──────────────────────────────────────────────────────────

type ContentView = 'metadata' | 'original' | 'translation';

/**
 * One message: metadata always; original or translation only on request, each open audited.
 * Keyed by observation, so opened content (and any request still in flight) never carries
 * over to the next message selected.
 */
export function MessageDetailPanel({ observationId, targetLanguage = 'en' }: {
  observationId: string; targetLanguage?: string;
}) {
  return <MessageDetailBody key={observationId} observationId={observationId} targetLanguage={targetLanguage} />;
}

function MessageDetailBody({ observationId, targetLanguage }: { observationId: string; targetLanguage: string }) {
  const detail = useMessageDetail(observationId);
  const [view, setView] = useState<ContentView>('metadata');
  const [render, setRender] = useState<RenderResult | null>(null);
  const [translation, setTranslation] = useState<Translation | null>(null);
  const [busy, setBusy] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);

  async function show(next: ContentView) {
    setView(next);
    setOpenError(null);
    if (next === 'metadata') return;
    setBusy(true);
    try {
      const result = await openRender(observationId, next === 'translation' ? targetLanguage : undefined);
      setRender(result);
      if (next === 'translation') setTranslation(result.decoded_content.translation ?? null);
    } catch (error) {
      setOpenError(describeOpenError(error));
    } finally {
      setBusy(false);
    }
  }

  async function translate() {
    setBusy(true);
    setOpenError(null);
    try {
      setTranslation(await requestTranslation(observationId, targetLanguage));
    } catch (error) {
      setOpenError(describeOpenError(error));
    } finally {
      setBusy(false);
    }
  }

  if (detail.isLoading && !detail.data) return <LoadingState lines={3} />;
  if (detail.error) return <ErrorState title="Message unavailable" message={detail.error} onRetry={detail.refetch} />;
  if (!detail.data) return null;
  const data = detail.data;
  if (data.state !== 'available') return <NotShown state={data.state} />;
  const source = data.sourceEvidence;
  const decoded = render?.decoded_content;

  return (
    <div className="space-y-3 text-xs" data-observation-id={observationId}>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {(['channel', 'transport', 'decode_state', 'payload_kind', 'language', 'run_id', 'delegation_id', 'occurred_at'] as const)
          .map(key => (
            <div key={key}>
              <dt className="text-text-secondary">{key}</dt>
              <dd className="font-mono text-text-primary">{source[key] == null ? 'not recorded' : String(source[key])}</dd>
            </div>
          ))}
      </dl>
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Message content view">
        <Button size="sm" variant={view === 'metadata' ? 'primary' : 'ghost'} onClick={() => show('metadata')}>Metadata</Button>
        <Button size="sm" variant={view === 'original' ? 'primary' : 'ghost'} disabled={!data.bodyStored || busy}
          onClick={() => show('original')}>Show original</Button>
        <Button size="sm" variant={view === 'translation' ? 'primary' : 'ghost'} disabled={!data.bodyStored || busy}
          onClick={() => show('translation')}>Show translation ({targetLanguage})</Button>
        {!data.bodyStored && <span className="text-text-secondary">No body stored ({data.bodyRetention ?? 'metadata only'}).</span>}
      </div>
      <p className="text-[10px] text-text-secondary">Opening the original or a translation is recorded in the security audit log.</p>
      {busy && <LoadingState lines={2} />}
      {openError && <p role="alert" className="text-danger">{openError}</p>}
      {view === 'original' && decoded && (
        <section aria-label="Original message">
          <Badge size="sm" variant="info">decoded_content</Badge>
          {decoded.text != null
            ? <pre className="mt-1 whitespace-pre-wrap rounded bg-surface-raised p-2 text-text-primary">{decoded.text}</pre>
            : <p className="mt-1 text-text-secondary">Not decodable: {decoded.stop_reason ?? decoded.state}</p>}
          {decoded.decoder_chain.length ? <p className="mt-1 text-text-secondary">decoded via {decoded.decoder_chain.join(' → ')}</p> : null}
        </section>
      )}
      {view === 'translation' && !busy && (
        <section aria-label="Translated message">
          {translation ? (
            <>
              <Badge size="sm" variant="warning">{translation.layer ?? 'interpretation'} · {translation.method ?? 'model'}</Badge>
              {translation.uncertain ? <Badge size="sm" variant="warning">uncertain</Badge> : null}
              <pre className="mt-1 whitespace-pre-wrap rounded bg-surface-raised p-2 text-text-primary">{translation.text}</pre>
              <p className="text-[10px] text-text-secondary">A translation is a model interpretation of the original, not the original.</p>
            </>
          ) : render ? (
            <div className="space-y-1">
              <p className="text-text-secondary">No cached {targetLanguage} translation yet.</p>
              <Button size="sm" variant="ghost" onClick={translate}>Translate (uses model budget)</Button>
            </div>
          ) : null}
        </section>
      )}
      <section aria-label="Interpretations">
        <h4 className="font-medium text-text-primary">Interpretations</h4>
        {data.interpretations.length ? (
          <ul className="mt-1 divide-y divide-border-default">
            {data.interpretations.map(item => (
              <li className="py-1" key={item.interpretation_id}>
                <span className="font-mono">{item.method}</span>
                {item.confidence != null ? <span className="text-text-secondary"> · confidence {item.confidence}</span> : null}
                <span className="text-text-secondary"> · {item.review_state ?? 'unreviewed'}</span>
                <p className="text-text-secondary">{item.statement}</p>
              </li>
            ))}
          </ul>
        ) : <p className="text-text-secondary">No interpretation cites this message.</p>}
      </section>
    </div>
  );
}

// ── Agent 360 panel ─────────────────────────────────────────────────────────

/** Agent 360: who this agent talks to, how, and the swarms it belongs to. */
export function AgentCommunicationPanel({ agentEntityId }: { agentEntityId: string }) {
  const query = useAgentContacts(agentEntityId);
  const [selected, setSelected] = useState<string | null>(null);
  const data = query.data;

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Agent communication</CardTitle>
          {data && <Badge variant={stateVariant(data.state)}>{data.state}</Badge>}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-xs text-text-secondary">
          Messages this agent sent and received, joined through its canonical Agent id. Metadata only; peers whose
          runtime reference did not resolve are shown as reported.
        </p>
        {query.isLoading && !data && <LoadingState lines={4} />}
        {query.error && <ErrorState title="Agent communication unavailable" message={query.error} onRetry={query.refetch} />}
        {data && data.state !== 'available' && data.state !== 'degraded' && <NotShown state={data.state} reason={data.reason} />}
        {data && (data.state === 'available' || data.state === 'degraded') && (
          <>
            <dl className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              <div><dt className="text-text-secondary">Sent</dt><dd>{data.counts?.sent ?? 0}</dd></div>
              <div><dt className="text-text-secondary">Received</dt><dd>{data.counts?.received ?? 0}</dd></div>
              <div><dt className="text-text-secondary">Channels</dt><dd>{counts(data.channels)}</dd></div>
              <div><dt className="text-text-secondary">Decode states</dt><dd>{counts(data.decodeStates)}</dd></div>
              <div><dt className="text-text-secondary">Languages</dt><dd>{counts(data.languages)}</dd></div>
              <div><dt className="text-text-secondary">Tool calls</dt><dd>{counts(data.toolCalls)}</dd></div>
            </dl>
            {data.truncated && <p className="text-xs text-warning">{data.reason}</p>}
            <table className="w-full text-left text-xs">
              <caption className="sr-only">Peer contacts</caption>
              <thead className="text-text-secondary">
                <tr><th>Peer</th><th>Sent</th><th>Received</th><th>Decode</th><th>Contact</th><th>Last</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-border-default">
                {data.peers.map(peer => {
                  const assessment = peer.contactAssessment;
                  return (
                    <tr key={peer.peer}>
                      <td className="py-1 font-mono">
                        {peer.peer}{!peer.peerResolved && <Badge size="sm" variant="warning" className="ml-1">unresolved</Badge>}
                      </td>
                      <td>{peer.sent}</td>
                      <td>{peer.received}</td>
                      <td>{counts(peer.decodeStates)}</td>
                      <td>{assessment
                        ? <span title={assessment.roster_evidence_ref ?? undefined}>
                          {assessment.off_roster ? <Badge size="sm" variant="warning">off roster</Badge> : null} {assessment.authority} / {assessment.coverage}
                        </span>
                        : 'not assessed'}</td>
                      <td className="font-mono">{peer.lastAt ?? ''}</td>
                      <td>{peer.evidenceRefs[0] && (
                        <Button size="sm" variant="ghost" onClick={() => setSelected(peer.evidenceRefs[0]?.id ?? null)}>Latest message</Button>
                      )}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <section aria-label="Swarms" className="space-y-2">
              <h3 className="text-xs font-medium text-text-primary">Swarms</h3>
              <SwarmGraph swarms={data.swarms} focus={[agentEntityId]} />
            </section>
            {selected && (
              <section aria-label="Message detail" className="space-y-2 border-t border-border-default pt-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-medium text-text-primary">Message {selected}</h3>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(null)}>Close</Button>
                </div>
                <MessageDetailPanel observationId={selected} />
              </section>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ── Execution 360 run sequence ──────────────────────────────────────────────

/** A run's messages and tool calls in event-time order. */
export function RunCommunicationSequence({ runId }: { runId: string }) {
  const query = useRunSequence(runId);
  const data = query.data;
  if (query.isLoading && !data) return <LoadingState lines={3} />;
  if (query.error) return <ErrorState title="Run messages unavailable" message={query.error} onRetry={query.refetch} />;
  if (!data) return null;
  if (data.state !== 'available' && data.state !== 'degraded') return <NotShown state={data.state} reason={data.reason} />;
  return (
    <ol className="space-y-1 text-xs" aria-label={`Agent messages in run ${runId}`}>
      {data.steps.map(step => (
        <li key={step.observationId} className="flex flex-wrap gap-2 border-l-2 border-border-default pl-2">
          <span className="font-mono text-text-secondary">{step.occurredAt}</span>
          <span className="font-mono text-text-primary">{step.sender}</span>
          <span>→ {step.tool ? `tool ${step.tool}` : step.recipients.join(', ')}</span>
          <Badge size="sm" variant="default">{step.channel ?? 'unknown'}</Badge>
          {step.decodeState && step.decodeState !== 'decoded' ? <Badge size="sm" variant="warning">{step.decodeState}</Badge> : null}
          {step.delegationId ? <span className="text-text-secondary">delegation {step.delegationId}</span> : null}
          {step.resourceRef ? <span className="text-text-secondary">{step.resourceOperation} {step.resourceRef}</span> : null}
        </li>
      ))}
    </ol>
  );
}
