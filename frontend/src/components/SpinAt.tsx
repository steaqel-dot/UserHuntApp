import { useEffect, useRef } from 'react';
import { haptic } from '../lib/telegram';
import { reducedMotion } from '../lib/motion';

const LAYERS = 24; // stacked copies give the «@» real thickness when it turns
// six spots around the «@» where popped names land (px from its centre) — also the limit
const SLOTS: [number, number][] = [[-132, -68], [134, -60], [-146, 0], [146, 6], [-120, 60], [122, 64]];
const SYL = ['ka', 'lo', 'mi', 'ne', 'ro', 'vi', 'xo', 'zu', 'ty', 'qa', 'le', 'no', 'ri', 'sa', 've', 'ki', 'mo', 'lu'];
const pick = <T,>(a: readonly T[]) => a[(Math.random() * a.length) | 0];
/** A made-up handle, 5–6 letters. Decoration only — it is never claimed to be free. */
const randomName = () => (pick(SYL) + pick(SYL) + pick(SYL)).slice(0, Math.random() < 0.5 ? 5 : 6);

type Q = [number, number, number, number]; // w, x, y, z

const mul = (a: Q, b: Q): Q => [
  a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
  a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
  a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1],
  a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0],
];
const axisAngle = (x: number, y: number, z: number, deg: number): Q => {
  const len = Math.hypot(x, y, z) || 1;
  const h = (deg * Math.PI) / 360;
  const s = Math.sin(h) / len;
  return [Math.cos(h), x * s, y * s, z * s];
};
const norm = (q: Q): Q => {
  const l = Math.hypot(...q) || 1;
  return [q[0] / l, q[1] / l, q[2] / l, q[3] / l];
};
/** Rest pose: slight tilt, optionally with a gentle sway. */
const pose = (rx: number, ry: number): Q => mul(axisAngle(1, 0, 0, rx), axisAngle(0, 1, 0, ry));

/**
 * Big 3D «@» on the home screen: drag it any way — sideways, up/down, diagonally — and it
 * tumbles with inertia, then eases back to a gentle sway when left alone. Tap it and a random
 * @name pops out (up to six at a time).
 */
export function SpinAt() {
  const box = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current!;
    const inner = body.current!;
    let q = pose(-8, -18);
    let wx = 0; // angular velocity in screen space, deg per frame
    let wy = 0;
    let drag: { id: number; x: number; y: number; t: number } | null = null;
    let spun = 0; // total degrees turned, for a tick on every full turn
    let raf = 0;
    let idle = 0;
    const still = reducedMotion();
    const K = 0.6; // degrees per dragged pixel

    // tap → a random @name flies out and hangs next to the «@»
    const taken = new Map<number, string>(); // slot → name
    const popName = () => {
      const free = SLOTS.map((_, i) => i).filter((i) => !taken.has(i));
      if (!free.length) {
        haptic.error();
        inner.animate([{ translate: '0' }, { translate: '-7px' }, { translate: '7px' }, { translate: '-4px' }, { translate: '0' }], { duration: 320 });
        return;
      }
      const slot = pick(free);
      let name = randomName();
      while ([...taken.values()].includes(name)) name = randomName();
      taken.set(slot, name);
      haptic.tap();
      inner.animate([{ scale: '1' }, { scale: '0.9' }, { scale: '1.06' }, { scale: '1' }], { duration: 300, easing: 'ease-out' });

      const [x, y] = SLOTS[slot];
      const chip = document.createElement('i');
      chip.className = 'at-pop';
      const label = document.createElement('span');
      label.innerHTML = '<b>@</b>';
      label.append(name);
      label.style.animationDelay = `${-Math.random() * 3}s`;
      chip.appendChild(label);
      el.appendChild(chip);
      const tilt = (Math.random() - 0.5) * 10;
      const fly = chip.animate(
        [
          { transform: 'translate(-50%, -50%) scale(0.2)', opacity: 0 },
          { transform: `translate(-50%, -50%) translate(${x * 0.55}px, ${y * 0.55 - 46}px) scale(1.12) rotate(${-tilt}deg)`, opacity: 1, offset: 0.55 },
          { transform: `translate(-50%, -50%) translate(${x}px, ${y}px) scale(1) rotate(${tilt}deg)`, opacity: 1 },
        ],
        { duration: still ? 1 : 560, easing: 'cubic-bezier(.2,.8,.25,1)', fill: 'forwards' },
      );
      fly.onfinish = () => {
        setTimeout(() => {
          chip.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 500, fill: 'forwards' }).onfinish = () => {
            chip.remove();
            taken.delete(slot);
          };
        }, 9000);
      };
    };

    const apply = () => {
      const [w, x, y, z] = q;
      const deg = (2 * Math.acos(Math.max(-1, Math.min(1, w))) * 180) / Math.PI;
      inner.style.transform = deg < 0.001 ? 'none' : `rotate3d(${x}, ${y}, ${z}, ${deg}deg)`;
    };
    // turn by a screen-space drag/velocity: right → around Y, down → tips toward the viewer
    const turn = (dx: number, dy: number) => {
      const deg = Math.hypot(dx, dy);
      if (deg < 1e-4) return;
      q = norm(mul(axisAngle(-dy, dx, 0, deg), q));
      const before = Math.floor(spun / 360);
      spun += deg;
      if (Math.floor(spun / 360) !== before) haptic.select();
    };

    const loop = (now: number) => {
      if (!drag) {
        if (Math.hypot(wx, wy) > 0.03) {
          turn(wx, wy);
          wx *= 0.955;
          wy *= 0.955;
          idle = now;
        } else if (now - idle > 500) {
          // back home by the shortest way, then sway
          let home = still ? pose(-8, -18) : pose(-8 + Math.sin(now / 1900) * 5, -18 + Math.sin(now / 1400) * 14);
          if (home[0] * q[0] + home[1] * q[1] + home[2] * q[2] + home[3] * q[3] < 0) home = home.map((v) => -v) as Q;
          const k = Math.min(1, (now - idle - 500) / 60000 + 0.03);
          q = norm(q.map((v, i) => v + (home[i] - v) * k) as Q);
        }
        apply();
      }
      raf = requestAnimationFrame(loop);
    };

    let press = { x: 0, y: 0, t: 0 };

    const down = (e: PointerEvent) => {
      press = { x: e.clientX, y: e.clientY, t: performance.now() };
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now() };
      wx = wy = 0;
      el.setPointerCapture(e.pointerId);
      el.classList.add('grab');
    };
    const move = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      const now = performance.now();
      const dx = (e.clientX - drag.x) * K;
      const dy = (e.clientY - drag.y) * K;
      const dt = Math.max(8, now - drag.t);
      turn(dx, dy);
      wx = (dx / dt) * 16;
      wy = (dy / dt) * 16;
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, t: now };
      apply();
    };
    const up = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      if (performance.now() - drag.t > 80) wx = wy = 0; // held still before letting go: no throw
      if (performance.now() - press.t < 260 && Math.hypot(e.clientX - press.x, e.clientY - press.y) < 6) popName();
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
