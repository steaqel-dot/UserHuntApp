import { useCountUp } from '../lib/motion';
import { useNavigate } from 'react-router-dom';
import type { UsernameCard, UsernameStatus } from '../api/types';
import { useT } from '../i18n';
import { relTime, ton } from '../lib/format';
import { IChevron } from './Icons';

export function StatusBadge({ status }: { status: UsernameStatus | null }) {
  const { t } = useT();
  const s = status ?? 'unchecked';
  return (
    <span className={`badge ${s}`}>
      <span className="dot" />
      {t(`status.${s}` as 'status.free')}
    </span>
  );
}

export function KindBadge({ collectible }: { collectible: boolean }) {
  const { t } = useT();
  return <span className={`badge kind ${collectible ? 'collectible' : ''}`}>{t(collectible ? 'kind.collectible' : 'kind.regular')}</span>;
}

function scoreColor(n: number) {
  if (n >= 80) return '#6a5cf0';
  if (n >= 60) return '#168de2';
  if (n >= 35) return '#18a058';
  return '#8592a3';
}

export function RareScore({ value, size = 'sm' }: { value: number; size?: 'sm' | 'lg' }) {
  const v = Math.max(1, Math.min(100, Math.round(value)));
  // the large ring fills up and counts on mount; small ones in lists stay static
  const counted = useCountUp(v, 900);
  const shown = size === 'lg' ? counted : v;
  const d = size === 'lg' ? 84 : 44;
  const sw = size === 'lg' ? 7 : 4;
  const r = (d - sw) / 2;
  const c = 2 * Math.PI * r;
  return (
    <div className={`score ${size}`} title="Rare Score">
      <svg width={d} height={d}>
        <circle cx={d / 2} cy={d / 2} r={r} stroke="#eef2f6" strokeWidth={sw} fill="none" />
        <circle
          cx={d / 2}
          cy={d / 2}
          r={r}
          stroke={scoreColor(v)}
          strokeWidth={sw}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={`${(c * shown) / 100} ${c}`}
        />
      </svg>
      <b style={{ color: scoreColor(v) }}>{shown}</b>
    </div>
  );
}

export function UsernameRow({ card }: { card: UsernameCard }) {
  const nav = useNavigate();
  const { t, lang } = useT();
  return (
    <button className="row u-row" onClick={() => nav(`/u/${card.username}`)}>
      <RareScore value={card.rare_score} />
      <div className="grow">
        <div className="title u-name">
          <span className="u-at">@</span>
          {card.username}
        </div>
        <div className="u-meta">
          <StatusBadge status={card.status} />
          {card.fragment?.price_ton && <span className="muted">{ton(card.fragment.price_ton, lang)}</span>}
          {card.checked_at && <span className="muted">{relTime(card.checked_at, lang)}</span>}
          {!card.checked_at && <span className="muted">{t('common.never')}</span>}
        </div>
      </div>
      <IChevron className="chev" size={18} />
    </button>
  );
}
