import { useState, type ReactNode } from 'react';
import { Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Input, Select } from '@aether/ui';
import { SCOPE_PURPOSES, describePurpose, enterScope, useAuth, useKyberScope } from '@kyber/features/auth';
import { useSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';
import { describeAuthError } from '@kyber/lib/auth';
import type { ScopePurpose } from '@kyber/types';

const PURPOSES = SCOPE_PURPOSES.map(value => ({ value, label: describePurpose(value) }));
/** `MIN_REASON_LENGTH` in services/api/governance/kyber/access/scopes.py. */
const MIN_REASON = 10;
/** D3: what the tenant itself sees, which is what these pages show. */
const TENANT_VISIBLE = 3;

/**
 * Draws a page for the tenant chosen in the top bar, afresh for each one, once
 * the operator has opened that tenant. Until then it asks for a choice, or for
 * the purpose and reason the server records before it answers anything.
 */
export function ForTenant({ children }: { readonly children: (tenantId: string) => ReactNode }) {
  const [tenantId, setTenantId] = useSelectedTenant();
  const scope = useKyberScope();
  if (!tenantId) {
    return <ChooseTenant onChoose={setTenantId} />;
  }
  if (scope.tenantId !== tenantId) {
    return <OpenTenant key={tenantId} tenantId={tenantId} openNow={scope.tenantId} />;
  }
  return <div key={tenantId}>{children(tenantId)}</div>;
}

/** Takes an ID as well: some roles that may open a tenant may not list them all. */
function ChooseTenant({ onChoose }: { readonly onChoose: (tenantId: string) => void }) {
  const [id, setId] = useState('');
  return (
    <div className="p-6 max-w-xl">
      <EmptyState title="Choose a tenant" description="These records belong to one tenant. Choose it in the top bar, or enter its ID." />
      <form className="flex items-end gap-2" onSubmit={e => { e.preventDefault(); onChoose(id); }}>
        <Input label="Tenant ID" value={id} onChange={e => setId(e.target.value)} />
        <Button type="submit" disabled={!id.trim()}>Continue</Button>
      </form>
    </div>
  );
}

function OpenTenant({ tenantId, openNow }: { readonly tenantId: string; readonly openNow: string | null }) {
  const { refresh } = useAuth();
  const [purpose, setPurpose] = useState<ScopePurpose>('security_investigation');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function open() {
    setBusy(true);
    setError(null);
    try {
      await enterScope({
        tenant_id: tenantId, purpose, reason: reason.trim(), ticket_reference: null,
        disclosure_level: TENANT_VISIBLE, requested_ttl_seconds: null,
      });
      await refresh();
    } catch (err) {
      setError(describeAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="p-6 max-w-xl">
      <Card>
        <CardHeader><CardTitle>Open {tenantId}</CardTitle></CardHeader>
        <CardContent>
          <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); void open(); }}>
            <p className="text-sm text-text-secondary">
              These are a customer’s own records. Say why you need them. Your name, purpose and reason are
              recorded, and access ends by itself.
              {openNow !== null && ` Opening this tenant closes ${openNow}.`}
            </p>
            <Select label="Purpose" options={PURPOSES} value={purpose} onChange={value => setPurpose(value as ScopePurpose)} />
            <Input
              label="Reason"
              value={reason}
              onChange={e => setReason(e.target.value)}
              placeholder={`At least ${MIN_REASON} characters`}
            />
            {error !== null && <p role="alert" className="text-xs text-danger">{error}</p>}
            <Button type="submit" className="self-start" disabled={busy || reason.trim().length < MIN_REASON}>
              {busy ? 'Opening…' : 'Open tenant'}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
