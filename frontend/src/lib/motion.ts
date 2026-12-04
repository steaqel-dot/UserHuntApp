import { useEffect, useRef, useState } from 'react';

export const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Animates a number from its previous value to `value` (ease-out). */
export function useCountUp(value: number, duration = 700): number {
  const [shown, setShown] = useState(() => (reducedMotion() ? value : 0));
  const from = useRef(shown);
  useEffect(() => {
    if (reducedMotion()) {
      setShown(value);
      return;
    }
    const start = performance.now();
    const a = from.current;
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / duration);
      const v = Math.round(a + (value - a) * (1 - Math.pow(1 - p, 3)));
      from.current = v;
      setShown(v);
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);
  return shown;
}

/**
 * Counts to `value` one unit at a time, spreading the steps evenly over `period` ms
 * (≈ the polling interval), so a live counter reads 98 → 99 → 100 instead of jumping by +4.
 * Starts at the current value (no count-up from 0 on mount); drops instantly if the value goes down.
 */
export function useSteadyCount(value: number, period = 1500): number {
  const [shown, setShown] = useState(value);
  const cur = useRef(value);
  useEffect(() => {
    if (reducedMotion() || value <= cur.current) {
      cur.current = value;
      setShown(value);
      return;
    }
    const delta = value - cur.current;
    const every = Math.max(30, period / delta); // ms per tick
    const by = Math.max(1, Math.round((delta * every) / period)); // >1 only for very big jumps
    const t = setInterval(() => {
      cur.current = Math.min(value, cur.current + by);
      setShown(cur.current);
      if (cur.current >= value) clearInterval(t);
    }, every);
    return () => clearInterval(t);
  }, [value, period]);
  return shown;
}
