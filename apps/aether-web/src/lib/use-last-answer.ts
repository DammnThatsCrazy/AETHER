import { useRef } from 'react';
import { queryCache } from '@aether/ui';

/**
 * The answer to show: the new one, or the one before it while the new one loads, so that a filter
 * keeps the keyboard. An answer from before a change of account is never shown.
 */
export function useLastAnswer<T>(data: T | null | undefined, error: string | null): { readonly shown: T | null; readonly waiting: boolean } {
  const last = useRef<{ generation: number; data: T } | null>(null);
  const { generation } = queryCache;
  if (data) last.current = { generation, data };
  const shown = data ?? (!error && last.current?.generation === generation ? last.current.data : null);
  return { shown, waiting: !data && shown !== null };
}
