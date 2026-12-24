import { useState } from 'react';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, Input, LoadingState } from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { REFRESH_MS, useLiveEvents, type StoredEvent } from '@kyber/features/live';
import { formatTimestamp } from '@kyber/lib/utils';

function EventRow({ event }: { readonly event: StoredEvent }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-3 p-2 text-left text-xs hover:bg-surface-raised transition-colors"
      >
        <span className="text-text-muted font-mono shrink-0">{event.timestamp ? formatTimestamp(event.timestamp) : '—'}</span>
        <Badge className="shrink-0">{event.name}</Badge>
        <span className="text-text-secondary truncate">{event.about}</span>
      </button>
      {open && (
        <div className="p-3 bg-surface-sunken text-xs">
          <div className="text-text-muted font-mono">{event.id}</div>
          <pre className="mt-2 text-text-secondary font-mono overflow-auto">{JSON.stringify(event.properties, null, 2)}</pre>
        </div>
      )}
    </li>
  );
}

export function LivePage() {
  const { events, isPaused, setIsPaused, isLoading, error } = useLiveEvents();
  const [search, setSearch] = useState('');
  const wanted = search.trim().toLowerCase();
  const shown = wanted ? events.filter(e => `${e.name} ${e.about} ${e.id}`.toLowerCase().includes(wanted)) : events;

  return (
    <PageWrapper
      title="Live"
      subtitle={isPaused ? 'The latest stored events. Paused.' : `The latest stored events, asked for every ${REFRESH_MS / 1000} seconds`}
      actions={
        <Button variant={isPaused ? 'primary' : 'secondary'} size="sm" onClick={() => setIsPaused(!isPaused)}>
          {isPaused ? 'Resume' : 'Pause'}
        </Button>
      }
    >
      {error && <ErrorState title="Events unavailable" message={error} />}
      {isLoading ? <LoadingState lines={6} /> : (events.length > 0 || !error) && (
        <Card>
          <CardHeader>
            <CardTitle>Events</CardTitle>
            <Input aria-label="Search events" placeholder="Search events..." value={search} onChange={e => setSearch(e.target.value)} />
          </CardHeader>
          <CardContent>
            {shown.length === 0 ? <EmptyState title={wanted ? 'No events match' : 'No events stored yet'} /> : (
              <ul className="divide-y divide-border-subtle">{shown.map(event => <EventRow key={event.id} event={event} />)}</ul>
            )}
          </CardContent>
        </Card>
      )}
    </PageWrapper>
  );
}
