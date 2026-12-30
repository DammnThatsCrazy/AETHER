import { useEffect, useRef, useState } from 'react';
import { Button } from '@aether/ui';
import type { GraphNode } from '@aether-app/components/graph/graph-canvas';
import { api } from '@aether-app/lib/api/endpoints';
import { graphActors } from './financial-evidence';
import { SourceLibrary } from './source-library';
import { connectBridge, type PreviewReport } from './mcp-bridge';

const baskets = [
  { id: 'venues', label: 'Compare ETH spot venues', names: ['spot','kraken','binance','bitstamp','okx','bitget','kucoin','gemini','cryptocom','gate'] },
  { id: 'rates', label: 'Perpetual markets', names: ['funding','okx_funding','dydx','perpetual'] },
  { id: 'defi', label: 'Protocol and chain liquidity', names: ['liquidity','solana','stablecoins','aave','morpho','uniswap','pendle'] },
  { id: 'context', label: 'Market and security context', names: ['markets','sentiment','advisories','blocks','fx'] },
  { id: 'prediction', label: 'Prediction markets', names: ['polymarket','kalshi'] },
];

type Bridge = Awaited<ReturnType<typeof connectBridge>>;
const input = 'rounded-md border border-border-default bg-surface-raised p-2 max-w-full';
const base = import.meta.env.BASE_URL;

export function McpPull({ tenantId, nodes, initialSubject, onImported, onClose }: {
  initialSubject: string; tenantId: string; nodes: GraphNode[]; onImported: (ids: string[]) => void; onClose: () => void;
}) {
  const [token, setToken] = useState('');
  const [bridge, setBridge] = useState<Bridge>();
  const [tool, setTool] = useState('');
  const [rows, setRows] = useState<PreviewReport[]>([]);
  const [subject, setSubject] = useState('');
  const [partner, setPartner] = useState('');
  const [role, setRole] = useState('');
  const [watch, setWatch] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const actors = graphActors(nodes);
  function identity(id: string) {
    const actor = actors.find(a => a.id === id);
    return actor && { id, kind: actor.kind };
  }
  const privateRead = rows[0]?.public_sample === false;
  const participant = identity(partner);
  const validPartner = !partner || (participant && partner !== subject && role
    && (role !== 'wallet' || participant.kind === 'wallet'));
  const valid = !privateRead || (identity(subject) && validPartner);

  const available = baskets.filter(b => b.names.every(n => bridge?.tools.some(t=>t.name === 'aether_'+n)));
  const basket = available.find(b => b.id === tool);
  const publicTool = !!basket || baskets.some(b => b.names.some(n => 'aether_'+n === tool));
  const refresh = useRef(preview);
  useEffect(() => { refresh.current = preview; });
  useEffect(() => {
    if (!watch || busy || !bridge || !publicTool) return;
    const timer = window.setTimeout(() => void refresh.current(), 60000);
    return () => window.clearTimeout(timer);
  }, [watch, busy, bridge, publicTool, tool]);

  async function preview() {
    setBusy(true);
    setRows([]);
    setSubject(identity(initialSubject) ? initialSubject : '');
    setPartner('');
    setMessage('');
    try {
      if (!bridge) {
        const connection = await connectBridge(token);
        setToken('');
        setBridge(connection);
        setTool(connection.tools[0]!.name);
      } else {
        const items: PreviewReport[] = [];
        const failed: string[] = [];
        for (const source of basket ? basket.names.map(n => 'aether_'+n) : [tool]) {
          if (!mounted.current) return;
          try {
            const batch = await bridge.read(source);
            if (publicTool && batch.some(r=>!r.public_sample)) throw new Error('Unexpected private result');
            if (!batch.length) failed.push(source);
            items.push(...batch);
          } catch {
            if (!basket) throw new Error('Read failed');
            failed.push(source);
          }
        }
        if (items.length > 100) throw new Error('Too many records');
        setRows(items);
        if (failed.length) setMessage('No data from ' + failed.join(', ') + '. Review coverage before confirming.');
        else if (!items.length) setMessage('The source returned no records.');
      }
    } catch {
      setWatch(false);
      setMessage(bridge ? 'Read failed. Check the source, field mapping and 100-record limit.'
        : 'Check the temporary token, bridge origin and browser permission to access localhost.');
    } finally { setBusy(false); }
  }

  async function submit() {
    if (!valid || !rows.length || busy || watch) return;
    setBusy(true);
    setWatch(false);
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
      <SourceLibrary />
      {!bridge && <p>Start the SDK bridge on this device with <code>--origin {window.location.origin}</code>. Use its temporary token here. Keep exchange keys in your connector.</p>}
      <fieldset disabled={busy} className="flex flex-wrap gap-2 items-center min-w-0">
        {!bridge ? <input className={input} type="password" autoComplete="off" aria-label="Bridge token" placeholder="Bridge token" value={token} onChange={e => setToken(e.target.value)} />
          : <select className={input} aria-label="Source" value={tool} onChange={e => { setWatch(false); setTool(e.target.value); setRows([]); setMessage(''); }}>
            {available.length > 0 && <optgroup label="Multi-source reads">{available.map(b=><option key={b.id} value={b.id}>{b.label}</option>)}</optgroup>}
            {bridge.tools.map(t => <option key={t.name} value={t.name}>{t.description || t.name}</option>)}
          </select>}
        <Button size="sm" disabled={!bridge && !token} onClick={preview}>{bridge ? 'Preview records' : 'Connect bridge'}</Button>
        {bridge && publicTool && <label className="text-xs"><input type="checkbox" checked={watch} onChange={e=>setWatch(e.target.checked)}/> Refresh public preview every minute</label>}
      </fieldset>
      {watch && <p className="text-xs">Watching while open. Pause to review a fixed preview. Imports always require confirmation.</p>}
      {rows.length > 0 && <>
        <p>{rows.length} records · {privateRead ? 'Confirm the same subject for every row. Humans require financial activity consent.' : 'Public context only. No people or agents will be linked.'}</p>
        <div className="max-h-36 overflow-auto text-xs space-y-1">
          {rows.map((r, i) => <p key={i} className="break-words">{r.provider} · {r.activity} {r.stage} · {r.basis || 'source_reported'} · {Object.values(r.dimensions).join(' · ')} · {r.observed_at} · {r.approximate && '≈ '}{Object.entries(r.metrics).map(([k,v]) => k + ' ' + v + ' ' + (r.metric_units?.[k] || '')).join(' · ')}</p>)}
        </div>
        {privateRead && <fieldset className="flex flex-wrap gap-2 items-center min-w-0" disabled={busy}>
          <select className={input} aria-label="Subject" value={subject} onChange={e => { setSubject(e.target.value); setPartner(''); }}>
            <option value="">Choose a graph subject</option>
            {actors.map(a => <option key={a.id} value={a.id}>{a.label} · {a.kind} · {a.id}</option>)}
          </select>
          <select className={input} aria-label="Participant" value={partner} onChange={e => { setPartner(e.target.value); setRole(''); }}>
            <option value="">Optional participant</option>
            {actors.filter(a => a.id !== subject).map(a => <option key={a.id} value={a.id}>{a.label} · {a.kind} · {a.id}</option>)}
          </select>
          {partner && <select className={input} aria-label="Reported role" value={role} onChange={e => setRole(e.target.value)}>
            <option value="">Choose reported role</option>
            {participant?.kind === 'wallet' && <option value="wallet">wallet</option>}
            {['requester', 'operator', 'approver', 'principal', 'payer', 'payee'].map(r => <option key={r}>{r}</option>)}
          </select>}
        </fieldset>}
        <Button size="sm" disabled={!valid || busy || watch} onClick={submit}>Confirm import</Button>
      </>}
      {bridge && <button className="text-xs underline" disabled={busy} onClick={() => {
        setWatch(false); setBridge(undefined); setRows([]); setMessage(''); setTool('');
      }}>Disconnect bridge</button>}
      <p role="status">{busy ? 'Working…' : message}</p>
    </section>
  );
}
