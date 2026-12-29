import { useEffect, useRef, useState } from 'react';
import { Button } from '@aether/ui';
import type { GraphNode } from '@aether-app/components/graph/graph-canvas';
import { api } from '@aether-app/lib/api/endpoints';
import { connectBridge, type PreviewReport } from './mcp-bridge';

type Bridge = Awaited<ReturnType<typeof connectBridge>>;
const input = 'rounded-md border border-border-default bg-surface-raised p-2 max-w-full';
const base = import.meta.env.BASE_URL;

export function McpPull({ tenantId, nodes, onImported, onClose }: {
  tenantId: string; nodes: GraphNode[]; onImported: (ids: string[]) => void; onClose: () => void;
}) {
  const [token, setToken] = useState('');
  const [bridge, setBridge] = useState<Bridge>();
  const [tool, setTool] = useState('');
  const [rows, setRows] = useState<PreviewReport[]>([]);
  const [subject, setSubject] = useState('');
  const [partner, setPartner] = useState('');
  const [role, setRole] = useState('requester');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const actors = nodes.flatMap(node => {
    const kind = node.kind.toLowerCase() === 'user' ? 'human' : node.kind.toLowerCase();
    return ['agent', 'human', 'wallet', 'organization'].includes(kind)
      ? [{ id: node.id, kind, label: node.label }] : [];
  });
  function identity(id: string) {
    const actor = actors.find(a => a.id === id);
    return actor && { id, kind: actor.kind };
  }
  const privateRead = rows[0]?.public_sample === false;
  const valid = !privateRead || (identity(subject) && (!partner || (identity(partner) && partner !== subject)));

  async function preview() {
    setBusy(true);
    setRows([]);
    setSubject('');
    setPartner('');
    setMessage('');
    try {
      if (!bridge) {
        const connection = await connectBridge(token);
        setToken('');
        setBridge(connection);
        setTool(connection.tools[0]!.name);
      } else {
        const items = await bridge.read(tool);
        setRows(items);
        if (!items.length) setMessage('The source returned no records.');
      }
    } catch {
      setMessage(bridge ? 'Read failed. Check the source, field mapping and 100-record limit.'
        : 'Check the temporary token, bridge origin and browser permission to access localhost.');
    } finally { setBusy(false); }
  }

  async function submit() {
    if (!valid || !rows.length || busy) return;
    setBusy(true);
    const ids: string[] = [];
    let queued = 0;
    try {
      for (const row of rows) {
        if (!mounted.current) return;
        const receipt = await api.graphIntelligence.importFeed({
          ...row, tenant_id: tenantId,
          ...(privateRead && { subject: identity(subject) }),
          ...(privateRead && partner && { participants: { [role]: identity(partner) } }),
        });
        ids.push(receipt.observation_id);
        queued += receipt.graph_mutations_queued;
      }
      setRows([]);
      setMessage(queued + ' queued · ' + (ids.length - queued) + ' already recorded.');
    } catch (error) {
      const code = (error as { status?: number })?.status;
      const reason = code === 409 ? 'An existing record has different evidence or attribution.'
        : code === 403 ? 'Check write permission, MCP enablement and financial activity consent.'
        : code === 422 ? 'Check the mapping and participant identities.'
        : 'Check the API connection and MCP availability.';
      setMessage(ids.length + ' of ' + rows.length + ' confirmed. ' + reason + ' Unchanged records can be retried.');
    } finally {
      setBusy(false);
      if (mounted.current && ids.length) onImported(ids);
    }
  }

  return (
    <section aria-label="MCP import" className="space-y-3 p-4 text-sm rounded-lg bg-surface-raised border border-border-default">
      <div className="flex flex-wrap items-center gap-4">
        <strong>Read a financial source</strong>
        <a className="underline" href={base + 'mcp-guide.html'} target="_blank" rel="noreferrer">Integration guide</a>
        <a className="underline" href={base + 'mcp-starter.zip'} download>SDK and examples</a>
        <a className="underline" href={base + 'mcp-report.html'} target="_blank" rel="noreferrer">Coverage report</a>
        <Button className="ml-auto" size="sm" variant="ghost" disabled={busy} onClick={onClose}>Close</Button>
      </div>
      {!bridge && <p>Start the SDK bridge on this device with <code>--origin {window.location.origin}</code>. Use its temporary token here. Keep exchange keys in your connector.</p>}
      <fieldset disabled={busy} className="flex flex-wrap gap-2 items-center min-w-0">
        {!bridge ? <input className={input} type="password" autoComplete="off" aria-label="Bridge token" placeholder="Bridge token" value={token} onChange={e => setToken(e.target.value)} />
          : <select className={input} aria-label="Source" value={tool} onChange={e => { setTool(e.target.value); setRows([]); setMessage(''); }}>
            {bridge.tools.map(t => <option key={t.name} value={t.name}>{t.description || t.name}</option>)}
          </select>}
        <Button size="sm" disabled={!bridge && !token} onClick={preview}>{bridge ? 'Preview records' : 'Connect bridge'}</Button>
      </fieldset>
      {rows.length > 0 && <>
        <p>{rows.length} records · {privateRead ? 'Confirm the same subject for every row. Humans require financial activity consent.' : 'Public context only. No people or agents will be linked.'}</p>
        <div className="max-h-36 overflow-auto text-xs space-y-1">
          {rows.map((r, i) => <p key={i} className="break-words">{r.provider} · {r.activity} {r.stage} · {Object.values(r.dimensions).join(' · ')} · {r.observed_at} · {r.approximate && '≈ '}{Object.entries(r.metrics).map(([k,v]) => k + ' ' + v).join(' · ')}</p>)}
        </div>
        {privateRead && <fieldset className="flex flex-wrap gap-2 items-center min-w-0" disabled={busy}>
          <select className={input} aria-label="Subject" value={subject} onChange={e => { setSubject(e.target.value); setPartner(''); }}>
            <option value="">Choose a graph subject</option>
            {actors.map(a => <option key={a.id} value={a.id}>{a.label} · {a.kind} · {a.id}</option>)}
          </select>
          <select className={input} aria-label="Participant" value={partner} onChange={e => setPartner(e.target.value)}>
            <option value="">Optional participant</option>
            {actors.filter(a => a.id !== subject).map(a => <option key={a.id} value={a.id}>{a.label} · {a.kind} · {a.id}</option>)}
          </select>
          {partner && <select className={input} aria-label="Reported role" value={role} onChange={e => setRole(e.target.value)}>
            {['requester', 'operator', 'approver', 'principal', 'payer', 'payee'].map(r => <option key={r}>{r}</option>)}
          </select>}
        </fieldset>}
        <Button size="sm" disabled={!valid || busy} onClick={submit}>Confirm import</Button>
      </>}
      <p role="status">{busy ? 'Working…' : message}</p>
    </section>
  );
}
