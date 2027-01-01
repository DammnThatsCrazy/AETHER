/**
 * Which source decides when several state the same thing. Rules order the
 * sources; equivalence keys say which statements are about one occurrence.
 * Both are added and ended, never edited, so earlier answers stay explainable.
 */
import { useRef, useState, type FormEvent } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Input, LoadingState, Select, formatInstant, useTimeContext } from '@aether/ui';
import { ActionError } from '@kyber/features/auth';
import { api, type EquivalenceKeyView, type SourceAuthorityRuleView } from '@kyber/lib/api';

const STRATEGIES = [
  { value: 'precedence', label: 'The first source in the order wins' },
  { value: 'latest', label: 'The newest statement wins' },
  { value: 'hold', label: 'Hold the conflict for a person' },
];
const DEDUPE = [
  { value: 'collapse', label: 'Use the newest of each source' },
  { value: 'keep', label: 'Keep every statement' },
];
const list = (text: string) => text.split(',').map(part => part.trim()).filter(Boolean);
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface Loaded {
  /** Empty means the rules for every tenant. */
  readonly tenant: string;
  readonly rules: readonly SourceAuthorityRuleView[];
  readonly keys: readonly EquivalenceKeyView[];
}

export function SourceAuthority() {
  const timeCtx = useTimeContext();
  const [tenant, setTenant] = useState('');
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [ending, setEnding] = useState<string | null>(null);
  const [rule, setRule] = useState({ domain: '', order: '', strategy: 'precedence' });
  const [key, setKey] = useState({ domain: '', components: 'object_id, action', window: '', dedupe: 'collapse' });
  const latest = useRef(0);
  const authority = api.admin.kyber.sourceAuthority;

  const load = async (scope: string) => {
    const turn = ++latest.current;
    setBusy(true);
    setError(null);
    setEnding(null);
    try {
      const [rules, keys] = await Promise.all([authority.rules(scope || undefined), authority.keys(scope || undefined)]);
      if (turn === latest.current) setLoaded({ tenant: scope, rules: rules.items, keys: keys.items });
    } catch (e: unknown) {
      if (turn === latest.current) { setLoaded(null); setError(message(e)); }
    } finally {
      if (turn === latest.current) setBusy(false);
    }
  };

  const show = (event: FormEvent) => {
    event.preventDefault();
    setRefused(null);
    setLoaded(null);
    void load(tenant.trim());
  };

  /** One change, then the list as the server now has it. */
  const change = async (send: () => Promise<unknown>, done?: () => void) => {
    if (!loaded) return;
    setBusy(true);
    setRefused(null);
    try {
      await send();
      done?.();
      await load(loaded.tenant);
    } catch (e: unknown) {
      setRefused(message(e));
      setBusy(false);
    }
  };

  const scope = loaded?.tenant ?? '';
  const whom = scope || 'every tenant';
  const now = Date.now();
  const ended = (to: string | null) => to !== null && Date.parse(to) <= now;

  const state = (row: { readonly valid_from: string | null; readonly valid_to: string | null }) => (
    <span className="text-xs text-text-muted">
      {row.valid_from ? `from ${formatInstant(row.valid_from, timeCtx)}` : 'always'}{row.valid_to && ` to ${formatInstant(row.valid_to, timeCtx)}`}
    </span>
  );

  const end = (id: string, row: { readonly domain: string; readonly tenant_id: string | null; readonly valid_to: string | null },
    close: (id: string, tenantId?: string) => Promise<unknown>) => {
    if (ended(row.valid_to)) return <Badge>ended</Badge>;
    if (ending !== id) return <Button size="sm" variant="secondary" disabled={busy} aria-label={`End ${row.domain}`} onClick={() => setEnding(id)}>End</Button>;
    return (
      <span className="flex flex-wrap items-center gap-1">
        <Button size="sm" variant="danger" disabled={busy} onClick={() => void change(() => close(id, row.tenant_id ?? undefined))}>
          End for {row.tenant_id ?? 'every tenant'}
        </Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => setEnding(null)}>Keep</Button>
      </span>
    );
  };

  const addRule = (event: FormEvent) => {
    event.preventDefault();
    void change(() => authority.addRule({
      domain: rule.domain.trim(), source_precedence: list(rule.order), conflict_strategy: rule.strategy, ...(scope ? { tenant_id: scope } : {}),
    }), () => setRule({ domain: '', order: '', strategy: 'precedence' }));
  };
  const addKey = (event: FormEvent) => {
    event.preventDefault();
    void change(() => authority.addKey({
      domain: key.domain.trim(), key_components: list(key.components), semantic_dedupe_policy: key.dedupe,
      ...(key.window.trim() ? { equivalence_window: key.window.trim() } : {}), ...(scope ? { tenant_id: scope } : {}),
    }), () => setKey({ domain: '', components: 'object_id, action', window: '', dedupe: 'collapse' }));
  };

  return (
    <Card className="mt-4" data-testid="source-authority">
      <CardHeader><CardTitle>Source authority</CardTitle></CardHeader>
      <CardContent>
        <form className="flex flex-wrap items-end gap-3" onSubmit={show}>
          <Input label="Rules for tenant ID (empty for every tenant)" value={tenant} onChange={e => setTenant(e.target.value)} />
          <Button size="sm" type="submit" disabled={busy}>Show rules</Button>
        </form>
        {busy && !loaded && <LoadingState lines={3} />}
        {error && <EmptyState title="Unable to load the rules" description={error} />}
        <div className="mt-2"><ActionError message={refused && `Not changed: ${refused}`} /></div>
        {loaded && (
          <div className="mt-4 space-y-4">
            <div>
              <div className="text-xs font-mono text-text-muted">Rules that apply to {whom}</div>
              {loaded.rules.length === 0 && <p className="text-sm text-text-faint">No rules. A conflict between sources stays visible and undecided.</p>}
              {loaded.rules.map(row => (
                <div key={row.rule_id} className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle py-1.5 text-sm">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs">{row.domain}</span>
                    {!row.tenant_id && <Badge>every tenant</Badge>}
                    <Badge>{row.conflict_strategy}</Badge>
                    {row.source_precedence.length > 0 && <span className="text-xs">{row.source_precedence.join(' › ')}</span>}
                    {state(row)}
                  </span>
                  {end(row.rule_id, row, authority.closeRule)}
                </div>
              ))}
              <form className="mt-2 flex flex-wrap items-end gap-3" onSubmit={addRule}>
                <Input label="Rule domain" required maxLength={64} value={rule.domain} onChange={e => setRule({ ...rule, domain: e.target.value })} />
                <Input label="Source order, comma separated" required={rule.strategy === 'precedence'} value={rule.order} onChange={e => setRule({ ...rule, order: e.target.value })} />
                <Select label="When sources disagree" options={STRATEGIES} value={rule.strategy} onChange={strategy => setRule({ ...rule, strategy })} />
                <Button size="sm" type="submit" disabled={busy}>Add rule for {whom}</Button>
              </form>
            </div>
            <div>
              <div className="text-xs font-mono text-text-muted">Equivalence keys that apply to {whom}</div>
              {loaded.keys.length === 0 && <p className="text-sm text-text-faint">No keys. The default is the same object and action.</p>}
              {loaded.keys.map(row => (
                <div key={row.key_id} className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle py-1.5 text-sm">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs">{row.domain}</span>
                    {!row.tenant_id && <Badge>every tenant</Badge>}
                    <span className="text-xs">{row.key_components.join(' + ')}{row.equivalence_window && ` within ${row.equivalence_window}`}</span>
                    <Badge>{row.semantic_dedupe_policy}</Badge>
                    {state(row)}
                  </span>
                  {end(row.key_id, row, authority.closeKey)}
                </div>
              ))}
              <form className="mt-2 flex flex-wrap items-end gap-3" onSubmit={addKey}>
                <Input label="Key domain" required maxLength={64} value={key.domain} onChange={e => setKey({ ...key, domain: e.target.value })} />
                <Input label="Same when equal, comma separated" required value={key.components} onChange={e => setKey({ ...key, components: e.target.value })} />
                <Input label="Within (optional, such as PT5M)" value={key.window} onChange={e => setKey({ ...key, window: e.target.value })} />
                <Select label="Matching statements" options={DEDUPE} value={key.dedupe} onChange={dedupe => setKey({ ...key, dedupe })} />
                <Button size="sm" type="submit" disabled={busy}>Add key for {whom}</Button>
              </form>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
