import { useEffect, useRef } from 'react';
import { haptic } from '../lib/telegram';
import { reducedMotion } from '../lib/motion';

const LAYERS = 24; // stacked copies give the «@» real thickness when it turns

/**
 * Big 3D «@» on the home screen: drag it to spin (with inertia), it slowly settles back
 * to a gentle sway when left alone.
 */
export function SpinAt() {
  const box = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current!;
    const inner = body.current!;
    let rx = -8;
    let ry = -18;
    let vx = 0;
    let vy = 0;
    let drag: { id: number; x: number; y: number; t: number } | null = null;
    let lastTurn = 0;
    let raf = 0;
    let idle = 0;
    const still = reducedMotion();

    const apply = () => {
      inner.style.transform = `rotateX(${rx}deg) rotateY(${ry}deg)`;
    };

    const loop = (now: number) => {
      if (!drag) {
        if (Math.abs(vy) > 0.02 || Math.abs(vx) > 0.02) {
          ry += vy;
          rx += vx;
          vy *= 0.955;
          vx *= 0.9;
          idle = now;
        } else if (!still) {
          // back to a gentle sway: ease the nearest full turn home
          const home = Math.round(ry / 360) * 360 - 18 + Math.sin(now / 1400) * 14;
          ry += (home - ry) * Math.min(1, (now - idle) / 60000 + 0.02);
          rx += (-8 + Math.sin(now / 1900) * 5 - rx) * 0.04;
        }
        rx = Math.max(-40, Math.min(40, rx));
        const turn = Math.floor((ry + 180) / 360);
        if (turn !== lastTurn) {
          lastTurn = turn;
          haptic.select();
        }
        apply();
      }
      raf = requestAnimationFrame(loop);
    };

    const down = (e: PointerEvent) => {
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now() };
      vx = vy = 0;
      el.setPointerCapture(e.pointerId);
      el.classList.add('grab');
    };
    const move = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      const now = performance.now();
      const dx = e.clientX - drag.x;
      const dy = e.clientY - drag.y;
      const dt = Math.max(8, now - drag.t);
      ry += dx * 0.6;
      rx = Math.max(-40, Math.min(40, rx - dy * 0.4));
      vy = ((dx * 0.6) / dt) * 16;
      vx = ((-dy * 0.4) / dt) * 16;
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, t: now };
      apply();
    };
    const up = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      if (performance.now() - drag.t > 80) vx = vy = 0; // held still before letting go: no throw
      drag = null;
      idle = performance.now();
      el.classList.remove('grab');
    };

    apply();
    raf = requestAnimationFrame(loop);
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
    };
  }, []);

  return (
    <div className="spin-at" ref={box} aria-hidden>
      <div className="spin-at-body" ref={body}>
        {Array.from({ length: LAYERS }, (_, i) => (
          <span key={i} className={i === 0 ? 'front' : i === LAYERS - 1 ? 'back' : 'side'} style={{ transform: `translateZ(${(LAYERS / 2 - i) * 1.2}px)` }}>
            @
          </span>
        ))}
      </div>
      <div className="spin-at-shadow" />
    </div>
  );
}
