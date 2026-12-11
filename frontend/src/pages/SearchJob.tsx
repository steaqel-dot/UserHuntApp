import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useJob, useStopJob } from '../api/hooks';
import { ISearch } from '../components/Icons';
import { UsernameRow } from '../components/username';
import { Button, Empty, ErrorState, Loading, Notice, useErrorText, useToast } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { clockTime, relTime } from '../lib/format';
import type { SearchJob as Job } from '../api/types';
import { confirmDialog } from '../lib/telegram';
import { reducedMotion, useSteadyCount } from '../lib/motion';

// Syllables for the blurred spin between real results (decoration only: never shown with a status).
const SYL = 'ka ve lo mi ri to nu sa ze xo pa de fi qu ba co ya su me ra do ly vo ti'.split(' ');
function fakeName(min: number, max: number) {
  const len = min + Math.floor(Math.random() * (Math.min(max, min + 3) - min + 1));
  let s = '';
  while (s.length < len) s += SYL[Math.floor(Math.random() * SYL.length)];
  return s.slice(0, len);
}

const SPIN_MS = 520; // blurred spin before each real name lands
const HOLD_MS = 650; // how long a landed name stays still before spinning again

type Checked = Job['recent'][number];

/** "≈ 25 мин" / "≈ 3 ч" — an upper estimate, so it is rounded up. */
function etaText(sec: number, lang: string) {
  const ru = lang === 'ru';
  if (sec < 3600) return `${Math.max(1, Math.ceil(sec / 60))} ${ru ? 'мин' : 'min'}`;
  const h = Math.ceil(sec / 3600);
  return `${h} ${ru ? 'ч' : 'h'}`;
}

function useElapsed(from: string, on: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [on]);
  const sec = Math.max(0, Math.floor((now - new Date(from).getTime()) / 1000));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
}

/**
 * Live drum: spins fast between checks, then lands on each name the checker REALLY checked
 * (from job.recent) with its real status. Counters and found names come from the server too.
 */
function Drum({ job, paused, onStop, stopping }: { job: Job; paused: boolean; onStop: () => void; stopping: boolean }) {
  const { t } = useT();
  const still = paused || job.status === 'queued' || reducedMotion();
  const seen = useRef(new Set(job.recent.map((r) => r.username)));
  const queue = useRef<Checked[]>([]);
  const shownRef = useRef<Checked | null>(job.recent[0] ?? null);
  const [shown, setShown] = useState<Checked | null>(shownRef.current);
  const [hist, setHist] = useState<Checked[]>(job.recent.slice(0, 6));
  const [spinning, setSpinning] = useState(false);
  const [land, setLand] = useState(0);
  const [blur, setBlur] = useState<string[]>([]);
  const elapsed = useElapsed(job.created_at, true);
  const checked = useSteadyCount(job.checked);
  const f = job.filters;

  // queue the names checked since the last poll, oldest first (keep only the latest few)
  useEffect(() => {
    const fresh = [...job.recent].reverse().filter((r) => !seen.current.has(r.username));
    fresh.forEach((r) => seen.current.add(r.username));
    queue.current = [...queue.current, ...fresh].slice(-4);
  }, [job.recent]);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const startSpin = () => {
      setBlur(Array.from({ length: 10 }, () => fakeName(f.length_min, f.length_max)));
      setSpinning(true);
    };
    const next = () => {
      if (!alive) return;
      const item = queue.current.shift();
      if (!item) {
        if (still) setSpinning(false);
        else startSpin();
        timer = setTimeout(next, 200);
        return;
      }
      if (!still) startSpin();
      timer = setTimeout(
        () => {
          if (!alive) return;
          shownRef.current = item;
          setHist((h) => [item, ...h.filter((x) => x.username !== item.username)].slice(0, 6));
          setShown(item);
          setSpinning(false);
          setLand((k) => k + 1);
          timer = setTimeout(next, HOLD_MS);
        },
        still ? 0 : SPIN_MS,
      );
    };
    next();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [still, f.length_min, f.length_max]);

  const free = shown?.status === 'free';
  const pctChecked = Math.min(100, (checked / Math.max(1, job.max_checks)) * 100);
  const pctFound = Math.min(100, (job.found / Math.max(1, job.target)) * 100);

  return (
    <div className={`drum-card ${spinning ? 'spin' : ''} ${paused ? 'paused' : ''}`}>
      <div className="dc-hd">
        <i />
        {paused ? t('job.paused') : job.status === 'queued' ? t('job.status.queued') : t('job.hunting')}
        <span className="tm">{elapsed}</span>
        <button type="button" className="dc-stop" onClick={onStop} disabled={stopping}>
          {stopping ? <span className="spinner" /> : t('job.stopShort')}
        </button>
      </div>
      <div className="dc-lane">
        <div className="bg" aria-hidden>
          {blur.map((n, i) => (
            <span key={i}>@{n}</span>
          ))}
        </div>
        {shown ? (
          <div key={land} className={`res ${free ? 'free' : ''}`}>
            @{shown.username}
            <span className="st">{t(`status.${shown.status}` as TKey)}</span>
          </div>
        ) : (
          !spinning && <div className="res wait">{t('job.scanWait')}</div>
        )}
      </div>
      {hist.length > 0 && (
        <div className="dc-hist">
          {hist.map((r) => (
            <span key={r.username} className={r.status === 'free' ? 'free' : ''}>
              @{r.username}
            </span>
          ))}
        </div>
      )}
      <div className="dc-tiles">
        <div>
          <b>{checked}</b>
          <small>{t('job.checkedOfMax', { max: job.max_checks })}</small>
          <div className="dc-bar">
            <i style={{ width: `${pctChecked}%` }} />
          </div>
        </div>
        <div className="g">
          <b>
            {job.found}/{job.target}
          </b>
          <small>{t('job.foundL')}</small>
          <div className="dc-bar">
            <i style={{ width: `${pctFound}%` }} />
          </div>
        </div>
      </div>
    </div>
  );
}

export default function SearchJob() {
  const { id = '' } = useParams();
  const { t, lang } = useT();
  const nav = useNavigate();
  const job = useJob(id);
  const stop = useStopJob();
  const toast = useToast();
  const errText = useErrorText();

  if (job.isPending)
    return (
      <div className="page">
        <Loading rows={4} />
      </div>
    );
  if (job.isError)
    return (
      <div className="page">
        <ErrorState error={job.error} onRetry={() => job.refetch()} />
      </div>
    );

  const j = job.data;
  const active = j.status === 'queued' || j.status === 'running';
  const pct = Math.min(100, Math.round(Math.max(j.checked / j.max_checks, j.found / j.target) * 100));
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

      {active ? (
        <>
          <Drum job={j} paused={Boolean(j.waiting_until)} onStop={onStop} stopping={stop.isPending} />
          {j.waiting_until && (
            <Notice kind="warn">
              {t(j.waiting_reason === 'flood' ? 'job.waiting' : 'job.waitingService', { time: clockTime(j.waiting_until, lang) })}
            </Notice>
          )}
          {!j.waiting_until && j.eta_seconds != null && j.eta_seconds > 0 && (
            <div className="hint" style={{ textAlign: 'center' }}>
              {t('job.eta', { time: etaText(j.eta_seconds, lang) })}
            </div>
          )}
        </>
      ) : (
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="range-row">
            <span style={{ fontWeight: 700 }}>{t(`job.status.${j.status}` as TKey)}</span>
            <span className="muted mono" style={{ fontSize: 13 }}>
              {relTime(j.created_at, lang)}
            </span>
          </div>
          <div className="progress">
            <i style={{ width: `${j.status === 'done' ? 100 : pct}%` }} />
          </div>
          <div className="hint mono">{t('job.progress', { checked: j.checked, max: j.max_checks, found: j.found, target: j.target })}</div>
          {j.status === 'done' && j.error === 'exhausted' && <Notice kind="info">{t('job.exhausted', { checked: j.checked, max: j.max_checks })}</Notice>}
          <Button variant="secondary" block onClick={() => nav(`/search?tab=${j.mode}`)}>
            <ISearch size={18} /> {t('job.again')}
          </Button>
        </div>
      )}

      <div className="section-title">
        {t('job.found')} · {j.results.length}
      </div>
      {j.results.length === 0 ? (
        <div className="card tinted">
          <Empty
            icon={<ISearch size={24} />}
            text={active ? t('job.noneYet') : j.status === 'done' && j.error !== 'exhausted' ? t('job.noneFoundRefund') : t('job.noneFound')}
          />
        </div>
      ) : (
        <div className="list live">
          {j.results.map((c) => (
            <UsernameRow key={c.username} card={c} />
          ))}
        </div>
      )}
    </div>
  );
}
