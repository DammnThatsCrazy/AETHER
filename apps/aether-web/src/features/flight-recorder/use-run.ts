import { useEffect, useState } from 'react';
import { useQuery } from '@aether/ui';
import { fetchRun, type Run } from './api';

const RECHECK_MS = 5 * 60_000;

/**
 * One run, checked again every five minutes and when the person returns to the
 * page, so a session that was deleted or expired does not stay on screen. While
 * a check runs, or if it fails, the last answer stays.
 */
export function useRun(sessionRef: string, asOf: string | null) {
  const key = `flight-recorder:${sessionRef}:${asOf ?? 'now'}`;
  const { data, error, refetch } = useQuery<Run | 'gone'>({
    key, fetcher: () => fetchRun(sessionRef, asOf), staleTime: 0, pollInterval: RECHECK_MS,
  });
  const [last, setLast] = useState<{ readonly key: string; readonly answer: Run | 'gone' } | null>(null);
  useEffect(() => {
    if (data) setLast({ key, answer: data });
  }, [key, data]);
  useEffect(() => {
    window.addEventListener('focus', refetch);
    return () => window.removeEventListener('focus', refetch);
  }, [refetch]);

  const answer = data ?? (last?.key === key ? last.answer : null);
  // The moments to choose from stay while another moment loads.
  const known = answer ?? last?.answer;
  const arrivals = known && known !== 'gone' ? known.knowledge.arrivals : [];
  return { run: answer === 'gone' ? null : answer, arrivals, gone: answer === 'gone', error, refetch };
}
