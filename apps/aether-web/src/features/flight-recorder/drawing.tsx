import { useLayoutEffect, useRef, useState } from 'react';

const WIDTH_BEFORE_MEASURING = 800;

export const INFO = 'var(--color-info)';
export const DANGER = 'var(--color-danger)';
export const WARNING = 'var(--color-warning)';
export const INK = 'var(--color-text-secondary)';
export const SURFACE = 'var(--color-surface-raised)';

export type Look = 'finished' | 'failed' | 'not_permitted' | 'no_result' | 'claimed' | 'event';

/** Every look has its own shape, so none depends on color. */
export function Shape({ look }: { readonly look: Look }) {
  if (look === 'finished') return <circle r={5} fill={INFO} stroke={SURFACE} />;
  if (look === 'failed') return <path d="M-4.5-4.5 4.5 4.5M4.5-4.5-4.5 4.5" stroke={DANGER} strokeWidth={2.5} strokeLinecap="round" />;
  if (look === 'not_permitted') return <path d="M-5-5h10v10h-10zM-5 5 5-5" fill={SURFACE} stroke={DANGER} strokeWidth={1.75} />;
  if (look === 'no_result') return <circle r={4.5} fill={SURFACE} stroke={WARNING} strokeWidth={2} strokeDasharray="3 2" />;
  if (look === 'claimed') return <path d="M0-6 6 0 0 6-6 0z" fill={SURFACE} stroke={INK} strokeWidth={2} />;
  return <path d="M0-6V6" stroke={INK} strokeWidth={2} strokeLinecap="round" />;
}

/** The drawing takes its width from the page. */
export function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(WIDTH_BEFORE_MEASURING);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || typeof ResizeObserver === 'undefined') return;
    const measure = () => setWidth(box.clientWidth || WIDTH_BEFORE_MEASURING);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}
