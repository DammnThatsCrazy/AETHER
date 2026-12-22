/**
 * Find any person, agent or organization across every tenant (Fleet).
 *
 * No stated reason is asked; every search, and every entity opened, is
 * recorded in History by the backend. Results stay in Kyber.
 */
import { useState } from 'react';
import { Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState } from '@aether/ui';
import { useCrossTenantEntitySearch } from '@kyber/features/kyber-graph';

export function CrossTenantSearchCard() {
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const search = useCrossTenantEntitySearch(query);

  return (
    <Card data-testid="kyber-cross-tenant-search">
      <CardHeader>
        <CardTitle>Find across tenants</CardTitle>
        <p className="text-xs text-text-muted">
          Search every tenant&apos;s people, agents and organizations. Each search and each entity you open is recorded in History.
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        <form
          className="flex gap-2"
          onSubmit={event => {
            event.preventDefault();
            setQuery(draft);
          }}
        >
          <input
            value={draft}
            onChange={event => setDraft(event.target.value)}
            placeholder="Name, email, id…"
            aria-label="Search entities across tenants"
            className="aether-focus-visible flex-1 rounded-md border border-border-default bg-surface-raised px-3 py-1.5 text-sm"
          />
          <button type="submit" disabled={draft.trim().length < 2} className="aether-focus-visible rounded-md bg-accent px-3 py-1.5 text-sm text-text-inverse disabled:opacity-50">
            Search
          </button>
        </form>
        {query.trim().length < 2 ? null : search.isLoading ? (
          <LoadingState lines={3} />
        ) : search.error ? (
          <ErrorState message={search.error} onRetry={search.refetch} />
        ) : search.data && search.data.results.length === 0 ? (
          <EmptyState
            title="No matching entities"
            description={search.data.truncated ? `Only the first ${search.data.scanned.toLocaleString('en-US')} graph entities were searched.` : 'No tenant has an entity matching that.'}
          />
        ) : search.data ? (
          <div className="space-y-1">
            <div className="text-xs text-text-muted" data-testid="kyber-cross-tenant-summary">
              {search.data.result_count} matches in {search.data.tenant_count} tenants
              {search.data.truncated ? ` · first ${search.data.scanned.toLocaleString('en-US')} entities searched` : ''}
            </div>
            <ul className="divide-y divide-border-default">
              {search.data.results.map(row => (
                <li key={`${row.tenant_id}:${row.vertex_id}`} className="flex items-center gap-3 py-2 text-sm">
                  <span className="min-w-0 flex-1 truncate">{row.display ?? row.vertex_id}</span>
                  <Badge>{row.vertex_type ?? 'entity'}</Badge>
                  <span className="font-mono text-xs text-text-muted">{row.tenant_id}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
