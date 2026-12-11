import { useEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useJobs, useMe } from '../api/hooks';
import type { SearchJob } from '../api/types';
import { IChevron, ISearch, IStar } from '../components/Icons';
import { SpinAt } from '../components/SpinAt';
import { UsernameCheckForm } from '../components/UsernameInput';
import { Button, Empty, ErrorState, Loading } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { num, relTime } from '../lib/format';
import { useCheckPrice } from '../lib/usePurchase';
import { useQuickCheck } from '../lib/useQuickCheck';
import { useCountUp } from '../lib/motion';

function TimelineItem({ job }: { job: SearchJob }) {
  const { t, lang } = useT();
  const nav = useNavigate();
  const f = job.filters;
  const active = job.status === 'queued' || job.status === 'running';
  const names = job.preview ?? [];
  const more = job.found - names.length;
  const progress = Math.min(1, Math.max(job.found / Math.max(1, job.target), job.checked / Math.max(1, job.max_checks)));
  return (
    <button className={`hb-it ${active ? 'run' : job.status}`} onClick={() => nav(`/search/${job.id}`)}>
      <b>
        {t(job.mode === 'generator' ? 'job.generator' : 'job.auto')} · {f.length_min}–{f.length_max}
        {job.pattern ? ` · ${t(`search.pattern.${job.pattern}` as TKey)}` : ''}
      </b>
      <small>
        {t(`job.status.${job.status}` as TKey)} · {active ? t('home.foundOf', { f: job.found, t: job.target }) : relTime(job.finished_at ?? job.created_at, lang)}
      </small>
      {active ? (
        <div className="hb-bar">
          <i style={{ width: `${Math.max(4, progress * 100)}%` }} />
        </div>
      ) : (
        names.length > 0 && (
          <div className="hb-ch">
            {names.map((n) => (
              <span key={n}>@{n}</span>
            ))}
            {more > 0 && <span className="m">+{more}</span>}
          </div>
        )
      )}
    </button>
  );
}

export default function Home() {
  const { t, lang } = useT();
  const nav = useNavigate();
  const qc = useQueryClient();
  const me = useMe().data!;
  const jobs = useJobs();
  const quick = useQuickCheck();
  const balance = useCountUp(me.balance);
  const price = useCheckPrice();
  const recent = jobs.data?.pages.flatMap((p) => p.items).slice(0, 3) ?? [];
  // a search finished while we watched: balance (refunds) and the found total changed
  const running = recent.filter((j) => j.status === 'queued' || j.status === 'running').length;
  const wasRunning = useRef(running);
  useEffect(() => {
    if (running < wasRunning.current) qc.invalidateQueries({ queryKey: ['me'] });
    wasRunning.current = running;
  }, [running, qc]);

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

      <SpinAt />
      <div className="home-hl">
        <h1>
          {t('home.title1')}
          <br />
          {t('home.title2')}
        </h1>
        <p>{t('home.lead')}</p>
      </div>

      <UsernameCheckForm onSubmit={quick.run} pending={quick.pending} />
      <Button block onClick={() => nav('/search?tab=generator')}>
        <ISearch size={18} /> {t('home.find')}
      </Button>

      <div className="hb-card">
        <div className="hb-head">
          <div>
            <div className="hb-k">{t('common.balance')}</div>
            <div className="hb-v">
              {num(balance, lang)} <IStar size={26} />
            </div>
            <div className="hb-s">{t('shop.checksApprox', { n: num(Math.floor(me.balance / price), lang) })}</div>
          </div>
          <button className="hb-top" onClick={() => nav('/shop')}>
            + {t('profile.topUp')}
          </button>
        </div>
        <div className="hb-ms">
          <button onClick={() => nav('/monitor')}>
            <b>
              {me.monitors_used}/{me.monitor_slots}
            </b>
            <small>{t('home.fWatchL')}</small>
          </button>
          <button onClick={() => nav('/favorites')}>
            <b>{num(me.favorites_count, lang)}</b>
            <small>{t('home.favL')}</small>
          </button>
          <button onClick={() => nav('/history')}>
            <b>{num(me.found_total, lang)}</b>
            <small>{t('job.foundL')}</small>
          </button>
        </div>
      </div>

      <div className="section-title">
        {t('home.recent')}
        {recent.length > 0 && (
          <button className="link-btn" onClick={() => nav('/history')}>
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
        <div className="hb-tl">
          {recent.map((j) => (
            <TimelineItem key={j.id} job={j} />
          ))}
        </div>
      )}
    </div>
  );
}
