import { useNavigate } from 'react-router-dom';
import { useJobs } from '../api/hooks';
import type { SearchJob } from '../api/types';
import { IChevron, IHistory, ISearch, IWand } from '../components/Icons';
import { Button, Empty, ErrorState, Loading } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { relTime } from '../lib/format';

export function JobRow({ job }: { job: SearchJob }) {
  const nav = useNavigate();
  const { t, lang } = useT();
  const f = job.filters;
  const active = job.status === 'queued' || job.status === 'running';
  return (
    <button className="row" onClick={() => nav(`/search/${job.id}`)}>
      <div className="row-icon">{job.mode === 'generator' ? <IWand size={18} /> : <ISearch size={18} />}</div>
      <div className="grow">
        <div className="title">
          {t(job.mode === 'generator' ? 'job.generator' : 'job.auto')} · {f.length_min}–{f.length_max}
          {job.pattern ? ` · ${t(`search.pattern.${job.pattern}` as TKey)}` : ''}
        </div>
        <div className="sub">
          {active ? t(`job.status.${job.status}` as TKey) : `${t('job.found')}: ${job.found}`} · {relTime(job.created_at, lang)}
        </div>
      </div>
      {active && <span className="spinner" style={{ color: 'var(--accent)', width: 16, height: 16 }} />}
      <IChevron className="chev" size={18} />
    </button>
  );
}

export default function History() {
  const { t } = useT();
  const nav = useNavigate();
  const jobs = useJobs();
  const items = jobs.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="page">
      <h1 className="page-title">{t('profile.history')}</h1>
      {jobs.isPending ? (
        <Loading rows={5} />
      ) : jobs.isError ? (
        <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} />
      ) : items.length === 0 ? (
        <Empty icon={<IHistory size={24} />} text={t('home.noRecent')} action={<Button size="sm" onClick={() => nav('/search')}>{t('search.title')}</Button>} />
      ) : (
        <>
          <div className="list">{items.map((j) => <JobRow key={j.id} job={j} />)}</div>
          {jobs.hasNextPage && (
            <Button variant="ghost" block loading={jobs.isFetchingNextPage} onClick={() => jobs.fetchNextPage()}>
              {t('common.more')}
            </Button>
          )}
        </>
      )}
    </div>
  );
}
