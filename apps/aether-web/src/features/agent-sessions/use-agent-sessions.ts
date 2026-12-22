import { useCallback, useEffect, useRef, useState } from 'react';
import { queryCache, useQuery } from '@aether/ui';
import {
  MAX_FILE_BYTES, SessionRefused, deleteSession, fetchSessions, importSession, inspectSession,
  type ImportResult, type Inspection, type SavedSessions,
} from './api';

const KEY = 'agent-sessions';

export function useSavedSessions(cursor: string | null) {
  const { data, isLoading, error, refetch } = useQuery<SavedSessions | 'off'>({
    key: `${KEY}:${cursor ?? 'first'}`,
    fetcher: () => fetchSessions(cursor),
  });
  return {
    off: data === 'off',
    page: data === 'off' ? null : data,
    loading: isLoading,
    error,
    refresh: useCallback(() => {
      queryCache.invalidatePrefix(KEY);
      refetch();
    }, [refetch]),
  };
}

export interface ChosenFile {
  readonly name: string;
  readonly text: string;
  readonly inspection: Inspection;
}

const asRefusal = (error: unknown) => (error instanceof SessionRefused ? error : new SessionRefused('unavailable'));

/** A change whose answer was lost may still have been made, so never say that it was not. */
const asChangeRefusal = (error: unknown) => {
  const refusal = asRefusal(error);
  return refusal.code === 'unavailable' ? new SessionRefused('result_unknown') : refusal;
};

/**
 * One file at a time: choose, inspect, confirm. The text that was inspected is
 * the text that is sent, and an answer about an earlier file is ignored.
 */
export function useSessionFile() {
  const [chosen, setChosen] = useState<ChosenFile | null>(null);
  const [refused, setRefused] = useState<SessionRefused | null>(null);
  const [busy, setBusy] = useState(false);
  const latest = useRef(0);
  const current = useRef<ChosenFile | null>(null);
  useEffect(() => { current.current = chosen; }, [chosen]);

  const run = useCallback(async <T,>(work: () => Promise<T>): Promise<T | null> => {
    const mine = ++latest.current;
    setRefused(null);
    setBusy(true);
    try {
      const result = await work();
      return mine === latest.current ? result : null;
    } catch (error) {
      if (mine === latest.current) {
        setChosen(null);
        setRefused(asRefusal(error));
      }
      return null;
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  }, []);

  const choose = useCallback(async (file: File) => {
    setChosen(null);
    const next = await run(async () => {
      if (file.size > MAX_FILE_BYTES) throw new SessionRefused('too_large');
      const text = await file.text();
      return { name: file.name, text, inspection: await inspectSession(text) };
    });
    if (next) setChosen(next);
  }, [run]);

  const confirm = useCallback(async (): Promise<ImportResult | null> => {
    if (!chosen) return null;
    const result = await run(() => importSession(chosen.text, chosen.inspection.digest)
      .catch(error => { throw asChangeRefusal(error); }));
    if (result) setChosen(null);
    return result;
  }, [chosen, run]);

  /** Asks again what importing the open file would do, after its saved session changed. */
  const recheck = useCallback(async (sessionRef: string) => {
    const open = current.current;
    if (open?.inspection.summary.session_ref !== sessionRef) return;
    const asked = latest.current;
    try {
      const inspection = await inspectSession(open.text);
      if (asked === latest.current) setChosen({ ...open, inspection });
    } catch (error) {
      if (asked !== latest.current) return;
      setChosen(null);
      setRefused(asRefusal(error));
    }
  }, []);

  return { chosen, refused, busy, choose, confirm, recheck };
}

/** Deletes one session and returns why it could not, if it could not. */
export async function removeSession(sessionRef: string): Promise<SessionRefused | null> {
  try {
    await deleteSession(sessionRef);
    return null;
  } catch (error) {
    const refusal = asChangeRefusal(error);
    return refusal.code === 'not_found' ? null : refusal;
  }
}
