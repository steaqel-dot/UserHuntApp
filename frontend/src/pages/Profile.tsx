import type { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMe, useSetLanguage } from '../api/hooks';
import type { Lang } from '../api/types';
import { IChevron, IGift, IGlobe, IHeart, IHistory, IRadar, IReceipt, IShield, IStar } from '../components/Icons';
import { useCountUp } from '../lib/motion';
import { Seg, useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';

function NavRow({ icon, title, sub, to }: { icon: ReactNode; title: string; sub?: string; to: string }) {
  const nav = useNavigate();
  return (
    <button className="row" onClick={() => nav(to)}>
      <div className="row-icon">{icon}</div>
      <div className="grow">
        <div className="title">{title}</div>
        {sub && <div className="sub">{sub}</div>}
      </div>
      <IChevron className="chev" size={18} />
    </button>
  );
}

export default function Profile() {
  const { t, lang, setLang } = useT();
  const me = useMe().data!;
  const setLanguage = useSetLanguage();
  const toast = useToast();
  const errText = useErrorText();
  const nav = useNavigate();
  const balance = useCountUp(me.balance);

  async function changeLang(l: Lang) {
    const prev = lang;
    setLang(l);
    try {
      await setLanguage.mutateAsync(l);
    } catch (e) {
      setLang(prev);
      toast(errText(e), 'error');
    }
  }

  return (
    <div className="page">
      <div className="pf-banner">
        <div className="bnr">{me.photo_url && <i style={{ backgroundImage: `url("${me.photo_url.replace(/"/g, '%22')}")` }} />}</div>
        <div className="avatar pf-ava">{me.photo_url ? <img src={me.photo_url} alt="" /> : me.first_name.slice(0, 1).toUpperCase()}</div>
      </div>
      <div className="pf-name">
        <div>
          <h1 className="page-title">{me.first_name}</h1>
          <div className="muted">{me.username ? `@${me.username}` : 'Telegram'}</div>
        </div>
        <button className="pf-chip" onClick={() => nav('/referrals')}>
          <IGift size={14} />
          {t('profile.invite')}
        </button>
      </div>

      <div className="pf-bal">
        <div>
          <span>{t('common.balance')}</span>
          <b>
            {num(balance, lang)} <IStar size={20} />
          </b>
        </div>
        <button onClick={() => nav('/shop')}>{t('profile.topUp')}</button>
      </div>

      <div className="stats">
        <div className="stat">
          <div className="v">
            {me.monitors_used}/{me.monitor_slots}
          </div>
          <div className="l">{t('monitor.slots')}</div>
        </div>
        <div className="stat">
          <div className="v">{num(me.favorites_count, lang)}</div>
          <div className="l">{t('profile.favorites')}</div>
        </div>
      </div>

      <div className="list">
        <NavRow icon={<IHistory size={18} />} title={t('profile.history')} to="/history" />
        <NavRow icon={<IReceipt size={18} />} title={t('profile.purchases')} sub={t('profile.operations')} to="/purchases" />
        <NavRow
          icon={<IHeart size={18} />}
          title={t('profile.favorites')}
          sub={me.favorites_count ? String(me.favorites_count) : undefined}
          to="/favorites"
        />
        <NavRow
          icon={<IRadar size={18} />}
          title={t('profile.monitoring')}
          sub={t('monitor.slotsUsed', {
            used: me.monitors_used,
            total: me.monitor_slots,
          })}
          to="/monitor"
        />
        <NavRow icon={<IGift size={18} />} title={t('profile.referrals')} to="/referrals" />
      </div>

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div className="row-icon">
            <IGlobe size={18} />
          </div>
          <b>{t('profile.language')}</b>
        </div>
        <Seg
          value={lang}
          onChange={changeLang}
          options={[
            { v: 'ru', l: 'Русский' },
            { v: 'en', l: 'English' },
          ]}
        />
      </div>

      {me.is_admin && (
        <div className="list">
          <NavRow icon={<IShield size={18} />} title={t('profile.admin')} to="/admin" />
        </div>
      )}

      <p className="footnote">UserHunt · ID {me.id}</p>
    </div>
  );
}
