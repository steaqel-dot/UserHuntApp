import { useRef, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useT } from '../i18n';
import { haptic } from '../lib/telegram';
import { IGrid, IHome, IUser } from './Icons';

const tabs = [
  { to: '/', key: 'tab.home', Icon: IHome },
  { to: '/tools', key: 'tab.tools', Icon: IGrid },
  { to: '/profile', key: 'tab.profile', Icon: IUser },
] as const;

const PAD = 6; // nav padding, matches .tabbar nav
const SLOP = 6; // px of movement before a press turns into a drag

/** Tab bar with a glass "lens": tap a tab, or press and slide the lens across the bar. */
export function TabBar() {
  const { t } = useT();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const navRef = useRef<HTMLElement>(null);
  const pillRef = useRef<HTMLSpanElement>(null);
  const press = useRef<{ id: number; x0: number; dragging: boolean; hover: number } | null>(null);
  const suppressClick = useRef(false);
  const [hover, setHover] = useState(-1);

  // the tools' own screens (search, monitoring, favorites) keep the «Инструменты» tab lit
  const TOOL_PAGES = ['/tools', '/search', '/monitor', '/favorites'];
  // the shop and account screens open from the profile (balance → «Пополнить»)
  const PROFILE_PAGES = ['/profile', '/shop', '/history', '/purchases', '/referrals', '/support', '/admin'];
  const i = tabs.findIndex(({ to }) =>
    to === '/'
      ? pathname === '/'
      : to === '/tools'
        ? TOOL_PAGES.some((p) => pathname.startsWith(p))
        : PROFILE_PAGES.some((p) => pathname.startsWith(p)),
  );

  const geometry = () => {
    const r = navRef.current!.getBoundingClientRect();
    const w = (r.width - PAD * 2) / tabs.length;
    return { left: r.left + PAD, w };
  };

  const moveLens = (clientX: number) => {
    const { left, w } = geometry();
    const x = Math.min(Math.max(clientX - left - w / 2, 0), w * (tabs.length - 1));
    pillRef.current?.style.setProperty('--x', `${x}px`);
    const idx = Math.round(x / w);
    if (press.current && idx !== press.current.hover) {
      press.current.hover = idx;
      setHover(idx);
      haptic.select();
    }
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    press.current = { id: e.pointerId, x0: e.clientX, dragging: false, hover: i };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (!p || p.id !== e.pointerId) return;
    if (!p.dragging) {
      if (Math.abs(e.clientX - p.x0) < SLOP) return;
      p.dragging = true;
      navRef.current?.setPointerCapture(e.pointerId);
      moveLens(e.clientX);
      pillRef.current?.classList.add('drag');
      navRef.current?.parentElement?.classList.add('dragging');
      return;
    }
    moveLens(e.clientX);
  };

  const finish = (e: React.PointerEvent, commit: boolean) => {
    const p = press.current;
    if (!p || p.id !== e.pointerId) return;
    press.current = null;
    if (!p.dragging) return;
    suppressClick.current = true;
    setTimeout(() => (suppressClick.current = false), 0);
    pillRef.current?.classList.remove('drag');
    navRef.current?.parentElement?.classList.remove('dragging');
    setHover(-1);
    const target = tabs[p.hover];
    if (commit && target && p.hover !== i) {
      haptic.tap();
      navigate(target.to);
    }
  };

  return (
    <div className="tabbar">
      <nav
        ref={navRef}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(e) => finish(e, true)}
        onPointerCancel={(e) => finish(e, false)}
        onClickCapture={(e) => {
          if (suppressClick.current) {
            e.preventDefault();
            e.stopPropagation();
          }
        }}
      >
        <span ref={pillRef} className={i < 0 ? 'pill none' : 'pill'} style={{ '--i': Math.max(i, 0) } as React.CSSProperties} aria-hidden />
        {tabs.map(({ to, key, Icon }, n) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={() => [i === n && 'active', hover === n && 'hover'].filter(Boolean).join(' ')}
            onClick={() => haptic.select()}
            draggable={false}
          >
            <Icon size={23} />
            {t(key)}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
