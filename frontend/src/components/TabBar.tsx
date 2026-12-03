import { NavLink } from 'react-router-dom';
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
  return (
    <div className="tabbar">
      <nav>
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
