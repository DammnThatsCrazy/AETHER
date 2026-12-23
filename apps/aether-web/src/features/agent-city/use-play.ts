import { useCallback, useEffect, useState } from 'react';

const STEP_MS = 60;
const LESS_MOTION = '(prefers-reduced-motion: reduce)';
const lessMotion = () => (typeof window.matchMedia === 'function' ? window.matchMedia(LESS_MOTION) : null);

function useLessMotion() {
  const [less, setLess] = useState(() => lessMotion()?.matches ?? false);
  useEffect(() => {
    const query = lessMotion();
    if (!query) return;
    const read = () => setLess(query.matches);
    query.addEventListener('change', read);
    return () => query.removeEventListener('change', read);
  }, []);
  return less;
}

/** One step at a time from 0 to `last`. Playing only moves the same value that dragging moves. */
export function usePlay(last: number) {
  const [at, setAt] = useState(last);
  const [wanted, setWanted] = useState(false);
  const still = useLessMotion();
  const playing = wanted && !still && at < last;

  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setAt(now => Math.min(now + 1, last)), STEP_MS);
    return () => clearInterval(timer);
  }, [playing, last]);
  useEffect(() => { if (still) setWanted(false); }, [still]);

  const move = useCallback((to: number) => { setWanted(false); setAt(to); }, []);
  const toggle = () => {
    if (playing) { setWanted(false); return; }
    if (at >= last) setAt(0);
    setWanted(true);
  };
  return { at, move, playing, toggle, still };
}
