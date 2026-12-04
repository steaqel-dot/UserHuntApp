import type { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMe, useSetLanguage } from '../api/hooks';
import type { Lang } from '../api/types';
import { IChat, IChevron, IGlobe, IHeart, IHistory, IRadar, IReceipt, IShield, IStar } from '../components/Icons';
import { useCountUp } from '../lib/motion';
import { Seg, useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';

function Tile({ tone, icon, title, sub, value, to }: { tone: string; icon: ReactNode; title: string; sub: string; value?: string; to: string }) {
  const nav = useNavigate();
  return (
    <button className={`pf-tile ${tone}`} onClick={() => nav(to)}>
      <b>{title}</b>
      <small>{sub}</small>
      {value && <span className="n">{value}</span>}
      <span className="wm" aria-hidden>
        {icon}
      </span>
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
      </div>

      <div className="pf-holo">
        <div className="top">
          <span>USERHUNT</span>
          <span>ID {me.id}</span>
        </div>
        <i className="chip" />
        <span className="k">{t('common.balance')}</span>
        <b>
          {num(balance, lang)} <IStar size={26} />
        </b>
        <button onClick={() => nav('/shop')}>+ {t('profile.topUp')}</button>
      </div>

      <div className="pf-tiles">
        <Tile tone="blue" icon={<IHistory size={64} />} title={t('profile.history')} sub={t('profile.historySub')} to="/history" />
        <Tile tone="green" icon={<IReceipt size={64} />} title={t('profile.purchases')} sub={t('profile.operations')} to="/purchases" />
        <Tile tone="pink" icon={<IHeart size={64} />} title={t('profile.favorites')} sub={t('profile.favSub')} value={num(me.favorites_count, lang)} to="/favorites" />
        <Tile tone="teal" icon={<IRadar size={64} />} title={t('profile.monitoring')} sub={t('profile.monSub')} value={`${me.monitors_used}/${me.monitor_slots}`} to="/monitor" />
        <button className="pf-tile violet pf-friends" onClick={() => nav('/referrals')}>
          <span className="gift" aria-hidden>
            🎁
          </span>
          <span className="t">
            <b>{t('profile.referrals')}</b>
            <small>{t('profile.friendsSub')}</small>
          </span>
          <span className="go">{t('profile.call')}</span>
        </button>
      </div>

      <button className="pf-tile slate pf-friends pf-support" onClick={() => nav('/support')}>
        <span className="gift" aria-hidden>
          <IChat size={28} />
          {me.support_unread > 0 && <i className="dot" />}
        </span>
        <span className="t">
          <b>{t('profile.support')}</b>
          <small>{me.support_unread > 0 ? t('profile.supportNew', { n: me.support_unread }) : t('profile.supportSub')}</small>
        </span>
        <IChevron size={20} />
      </button>

      <div className="card pf-lang">
        <b>
          <IGlobe size={18} /> {t('profile.language')}
        </b>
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
        <button className="card pf-admin" onClick={() => nav('/admin')}>
          <IShield size={18} /> {t('profile.admin')}
          <IChevron className="chev" size={18} />
        </button>
      )}

      <p className="footnote">UserHunt · ID {me.id}</p>
    </div>
  );
}
