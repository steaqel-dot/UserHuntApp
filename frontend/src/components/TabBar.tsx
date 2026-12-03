import { NavLink, useLocation } from 'react-router-dom';
import { useT } from '../i18n';
import { haptic } from '../lib/telegram';
import { IBag, IHome, IRadar, ISearch, IUser } from './Icons';

const tabs = [
  { to: '/', key: 'tab.home', Icon: IHome },
  { to: '/search', key: 'tab.search', Icon: ISearch },
  { to: '/monitor', key: 'tab.monitor', Icon: IRadar },
  { to: '/shop', key: 'tab.shop', Icon: IBag },
  { to: '/profile', key: 'tab.profile', Icon: IUser },
] as const;

export function TabBar() {
  const { t } = useT();
  const { pathname } = useLocation();
  const i = tabs.findIndex(({ to }) => (to === '/' ? pathname === '/' : pathname.startsWith(to)));
  return (
    <div className="tabbar">
      <nav>
        <span className={i < 0 ? 'pill none' : 'pill'} style={{ '--i': Math.max(i, 0) } as React.CSSProperties} aria-hidden />
        {tabs.map(({ to, key, Icon }) => (
          <NavLink key={to} to={to} end={to === '/'} onClick={() => haptic.select()}>
            <Icon size={23} />
            {t(key)}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
