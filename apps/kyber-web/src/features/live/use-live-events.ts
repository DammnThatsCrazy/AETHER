import { useState, useEffect } from 'react';
import { api } from '@kyber/lib/api/endpoints';

/** The socket for this feed answers workspace credentials only, so Kyber asks again instead. */
export const REFRESH_MS = 15_000;
const KEPT = 200;

/** A stored analytics event. It has no severity or controller, so none is shown. */
export interface StoredEvent {
  readonly id: string;
  readonly name: string;
  readonly about: string;
  readonly timestamp: string;
  readonly properties: Record<string, unknown>;
}

const text = (value: unknown) => (typeof value === 'string' ? value : '');

function toStoredEvent(row: unknown): StoredEvent[] {
  const e = (row ?? {}) as Record<string, unknown>;
  const id = text(e.event_id) || text(e.id);
  if (!id) return [];
  return [{
    id,
    name: text(e.event_type) || 'event',
    about: [text(e.user_id) && `user ${text(e.user_id)}`, text(e.session_id) && `session ${text(e.session_id)}`].filter(Boolean).join(', '),
    timestamp: text(e.occurred_at) || text(e.created_at),
    properties: (e.properties ?? {}) as Record<string, unknown>,
  }];
}

export function useLiveEvents() {
  const [events, setEvents] = useState<StoredEvent[]>([]);
  const [isPaused, setIsPaused] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (isPaused) return;
    let active = true;
    let busy = false;
    const refresh = async () => {
      if (busy) return;
      busy = true;
      try {
        const latest = (await api.analytics.queryEvents({ limit: 50 })).flatMap(toStoredEvent);
        if (!active) return;
        const ids = new Set(latest.map(e => e.id));
        setEvents(prev => [...latest, ...prev.filter(e => !ids.has(e.id))].slice(0, KEPT));
        setError(null);
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load events');
      } finally {
        busy = false;
        if (active) setIsLoading(false);
      }
    };
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_MS);
    return () => { active = false; clearInterval(timer); };
  }, [isPaused]);

  return { events, isPaused, setIsPaused, isLoading, error };
}
