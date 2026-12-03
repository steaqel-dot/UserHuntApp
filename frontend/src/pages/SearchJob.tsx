import { useNavigate, useParams } from 'react-router-dom';
import { useJob, useStopJob } from '../api/hooks';
import { ISearch, IStop } from '../components/Icons';
import { UsernameRow } from '../components/username';
import { Button, Empty, ErrorState, Loading, Notice, useErrorText, useToast } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { clockTime, relTime } from '../lib/format';
import { confirmDialog } from '../lib/telegram';

export default function SearchJob() {
  const { id = '' } = useParams();
  const { t, lang } = useT();
  const nav = useNavigate();
  const job = useJob(id);
  const stop = useStopJob();
  const toast = useToast();
  const errText = useErrorText();

  if (job.isPending) return <div className="page"><Loading rows={4} /></div>;
  if (job.isError) return <div className="page"><ErrorState error={job.error} onRetry={() => job.refetch()} /></div>;

  const j = job.data;
  const active = j.status === 'queued' || j.status === 'running';
  const pct = Math.min(100, Math.round((Math.max(j.checked / j.max_checks, j.found / j.target)) * 100));
  const f = j.filters;
  const summary = [
    `${f.length_min}–${f.length_max}`,
    j.pattern ? t(`search.pattern.${j.pattern}` as TKey) : t(`search.chars.${f.chars}` as TKey),
    f.starts_with && `${f.starts_with}…`,
    f.ends_with && `…${f.ends_with}`,
    f.contains && `*${f.contains}*`,
    t(`search.category.${f.category}` as TKey),
  ]
    .filter(Boolean)
    .join(' · ');

  async function onStop() {
    if (!(await confirmDialog(t('job.stopConfirm')))) return;
    try {
      await stop.mutateAsync(j.id);
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  return (
    <div className="page">
      <div>
        <h1 className="page-title">{t(j.mode === 'generator' ? 'job.generator' : 'job.auto')}</h1>
        <p className="page-sub">{summary}</p>
      </div>

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="range-row">
          <span style={{ fontWeight: 700 }}>{t(`job.status.${j.status}` as TKey)}</span>
          <span className="muted mono" style={{ fontSize: 13 }}>{relTime(j.created_at, lang)}</span>
        </div>
        <div className={`progress ${j.status === 'queued' ? 'indeterminate' : ''}`}>
          <i style={{ width: `${active || j.status === 'done' ? (j.status === 'done' ? 100 : pct) : pct}%` }} />
        </div>
        <div className="hint mono">
          {t('job.progress', { checked: j.checked, max: j.max_checks, found: j.found, target: j.target })}
        </div>
        {j.waiting_until && active && (
          <Notice kind="warn">
            {t(j.waiting_reason === 'flood' ? 'job.waiting' : 'job.waitingService', { time: clockTime(j.waiting_until, lang) })}
          </Notice>
        )}
        {active ? (
          <Button variant="danger" block loading={stop.isPending} onClick={onStop}>
            <IStop size={18} /> {t('job.stop')}
          </Button>
        ) : (
          <Button variant="secondary" block onClick={() => nav(`/search?tab=${j.mode}`)}>
            <ISearch size={18} /> {t('job.again')}
          </Button>
        )}
      </div>

      <div className="section-title">{t('job.found')} · {j.results.length}</div>
      {j.results.length === 0 ? (
        <div className="card tinted">
          <Empty icon={<ISearch size={24} />} text={active ? t('job.noneYet') : t('job.noneFound')} />
        </div>
      ) : (
        <div className="list">
          {j.results.map((c) => (
            <UsernameRow key={c.username} card={c} />
          ))}
        </div>
      )}
    </div>
  );
}
