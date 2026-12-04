import { useNavigate } from 'react-router-dom';
import { useJobs, useMe, useMonitors } from '../api/hooks';
import { IChevron, ISearch, IStar } from '../components/Icons';
import { UsernameCheckForm } from '../components/UsernameInput';
import { Button, Empty, ErrorState, Loading } from '../components/ui';
import { JobRow } from './History';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { useQuickCheck } from '../lib/useQuickCheck';
import { useCountUp } from '../lib/motion';

export default function Home() {
  const { t, lang } = useT();
  const nav = useNavigate();
  const me = useMe().data!;
  const jobs = useJobs();
  const monitors = useMonitors();
  const quick = useQuickCheck();
  const balance = useCountUp(me.balance);
  const recent = jobs.data?.pages.flatMap((p) => p.items).slice(0, 3) ?? [];

  return (
    <div className="page">
      <div className="topbar">
        <div className="brand">
          <span className="brand-mark">@</span>
          UserHunt
        </div>
        <button className="avatar" onClick={() => nav('/profile')} aria-label={t('tab.profile')}>
          {me.photo_url ? <img src={me.photo_url} alt="" /> : me.first_name.slice(0, 1).toUpperCase()}
        </button>
      </div>

      <div className="home-orb" aria-hidden>
        <div className="ring" />
        <div className="at">@</div>
      </div>
      <div className="home-hl">
        <h1>
          {t('home.title1')}
          <br />
          {t('home.title2')}
        </h1>
        <p>{t('home.lead')}</p>
      </div>

      <UsernameCheckForm onSubmit={quick.run} pending={quick.pending} />
      <Button block onClick={() => nav('/search?tab=auto')}>
        <ISearch size={18} /> {t('home.find')}
      </Button>

      <div className="home-f3">
        <button onClick={() => nav('/shop')}>
          <b>
            {num(balance, lang)} <IStar size={15} />
          </b>
          <small>{t('common.balance')}</small>
        </button>
        <button onClick={() => nav('/search?tab=auto')}>
          <b>{t('home.fAuto')}</b>
          <small>{t('home.fAutoL')}</small>
        </button>
        <button onClick={() => nav('/monitor')}>
          <b>{monitors.data ? `${monitors.data.slots_used}/${monitors.data.slots_total}` : '24/7'}</b>
          <small>{t('home.fWatchL')}</small>
        </button>
      </div>

      <div className="section-title">
        {t('home.recent')}
        {recent.length > 0 && (
          <button
            style={{
              background: 'none',
              border: 0,
              color: 'var(--accent)',
              padding: 0,
              cursor: 'pointer',
            }}
            onClick={() => nav('/history')}
          >
            {t('search.history')} <IChevron size={14} />
          </button>
        )}
      </div>
      {jobs.isPending ? (
        <Loading rows={2} />
      ) : jobs.isError ? (
        <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} />
      ) : recent.length === 0 ? (
        <div className="card tinted">
          <Empty icon={<ISearch size={24} />} text={t('home.noRecent')} />
        </div>
      ) : (
        <div className="list">
          {recent.map((j) => (
            <JobRow key={j.id} job={j} />
          ))}
        </div>
      )}
    </div>
  );
}
