import { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTenantList } from '@kyber/features/admin/use-tenant-admin';
import { useSelectedTenant } from './selected-tenant';

interface TenantOption {
  readonly id: string;
  readonly name: string;
}

function toOption(raw: unknown): TenantOption | null {
  if (!raw || typeof raw !== 'object') return null;
  const record = raw as Record<string, unknown>;
  const id = String(record.tenant_id ?? record.id ?? '');
  if (!id) return null;
  const name = String(record.name ?? record.display_name ?? record.organization_name ?? id);
  return { id, name };
}

/**
 * Persistent tenant switcher (top bar). Picking a tenant opens the Tenant
 * workspace on it; the Fleet list stays the place to return to.
 */
export function TenantSwitcher() {
  const navigate = useNavigate();
  const [selected, setSelected] = useSelectedTenant();
  const tenants = useTenantList({ limit: 200 });

  const options = useMemo(() => {
    const list = (tenants.data?.tenants ?? []).map(toOption).filter((o): o is TenantOption => o !== null);
    // Keep the remembered tenant selectable even when the list could not load.
    if (selected && !list.some(o => o.id === selected)) list.unshift({ id: selected, name: selected });
    return list;
  }, [tenants.data, selected]);

  return (
    <label className="flex items-center gap-2 text-xs text-text-secondary" data-testid="kyber-tenant-switcher">
      <span className="hidden sm:inline">Tenant</span>
      <select
        value={selected ?? ''}
        onChange={event => {
          const id = event.target.value || null;
          setSelected(id);
          if (id) void navigate(`/tenant-mirror?tenant=${encodeURIComponent(id)}`);
        }}
        aria-label="Switch tenant"
        className="aether-focus-visible max-w-[220px] rounded-md border border-border-default bg-surface-raised px-2 py-1 text-xs text-text-primary"
      >
        <option value="">{tenants.isLoading ? 'Loading tenants…' : tenants.error ? 'Tenants unavailable' : 'All tenants (Fleet)'}</option>
        {options.map(option => (
          <option key={option.id} value={option.id}>
            {option.name === option.id ? option.id : `${option.name} · ${option.id}`}
          </option>
        ))}
      </select>
    </label>
  );
}
