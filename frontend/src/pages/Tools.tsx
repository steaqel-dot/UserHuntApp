import { useState, type CSSProperties, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { useFavorites, useMe, useMonitors, useShop } from '../api/hooks';
import { IArrowRight } from '../components/Icons';
import { useT, type TKey } from '../i18n';
import { normalizeUsername, num, usernameIssue } from '../lib/format';
import { useCountUp } from '../lib/motion';
import { useCheckPrice } from '../lib/usePurchase';
import { useQuickCheck } from '../lib/useQuickCheck';

// Decorative names for the moving backgrounds (not results, just texture).
const RIBBON = ['kairo', 'fenix', 'rixal', 'pyrax', 'novax', 'lyren', 'nexor', 'ravix', 'zento', 'velum', 'orbix', 'lumio', 'kyvon', 'nyxar', 'tobix', 'miran'];
const BUBBLES = ['velum', 'nyxon', 'kairo', 'lumio', 'orbax'];
const DOT = ['#22c55e', '#4fc3ff', '#94a3b8', '#94a3b8'];

function Ribbons() {
  const rows = [0, 1, 2, 3, 4].map((k) => {
    const names = [...RIBBON.slice(k * 3), ...RIBBON.slice(0, k * 3)].slice(0, 9);
    const one = names.map((n, i) => (
      <span key={i}>
        <i style={{ background: DOT[(i + k) % DOT.length] }} />@{n}
      </span>
    ));
    return (
      <div key={k} className="ur" style={{ '--d': `${22 + k * 6}s`, animationDirection: k % 2 ? 'reverse' : 'normal' } as CSSProperties}>
        {one}
        {one}
      </div>
    );
  });
  return (
    <>
      <div className="uw" aria-hidden>
        {rows}
      </div>
      <i className="uf" aria-hidden />
    </>
  );
}

/** Dark search card: moving username ribbons, headline and the quick check field. */
function SearchCard() {
  const { t } = useT();
  const price = useCheckPrice();
  const quick = useQuickCheck();
  const [raw, setRaw] = useState('');
  const u = normalizeUsername(raw);
  const bad = !u || !!usernameIssue(u);
  return (
    <form
      className="tc tc-search"
      onSubmit={(e) => {
        e.preventDefault();
        if (!bad) quick.run(u);
      }}
    >
      <Ribbons />
      <div className="tc-in">
        <h2 className="tc-h">
          {t('tools.find')}
          <br />
          <em>@username</em>
        </h2>
        <div className="tc-tags">
          <span>{t('tools.len')}</span>
          <span className="live">
            <i />
            {t('tools.online')}
          </span>
        </div>
        <label className="tc-q">
          <span className="at">@</span>
          <input
            value={raw}
            onChange={(e) => setRaw(e.target.value)}
            placeholder={t('home.quickPlaceholder')}
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
            maxLength={40}
            aria-label={t('home.quickCheck')}
          />
          <button type="submit" disabled={bad || quick.pending} aria-label={t('home.check')}>
            {quick.pending ? <span className="spinner" /> : u && !bad ? <IArrowRight size={18} /> : `${price} ⭐`}
          </button>
        </label>
      </div>
    </form>
  );
}

export function Fan({ items, tone }: { items: string[]; tone: 'gold' | 'pink' }) {
  const pos = [
    { r: -10, x: -18, y: 34 },
    { r: 6, x: 22, y: 18 },
    { r: -4, x: -6, y: 0 },
  ];
  return (
    <div className={`tc-fan ${tone}`} aria-hidden>
      {items.slice(0, 3).map((s, i) => (
        <span key={i} style={{ '--r': `${pos[i].r}deg`, '--x': `${pos[i].x}px`, '--y': `${pos[i].y}px`, animationDelay: `${i * 0.3}s` } as CSSProperties}>
          {s}
        </span>
      ))}
    </div>
  );
}

export default function Tools() {
  const { t, lang } = useT();
  const nav = useNavigate();
  const me = useMe().data!;
  const monitors = useMonitors();
  const fav = useFavorites();
  const shop = useShop();
  const balance = useCountUp(me.balance);

  const freeMon = monitors.data?.items.find((m) => m.last_status === 'free');
  const used = monitors.data?.slots_used ?? me.monitors_used;
  const total = monitors.data?.slots_total ?? me.monitor_slots;
  const packs = (shop.data?.products ?? []).slice(-3).map((p) => `+${num(p.quantity, lang)} ⭐`);
  const favNames = (fav.data?.items ?? []).slice(0, 3).map((c, i) => `@${c.username}${i === 0 ? ' ♥' : ''}`);
  const favCount = fav.data?.items.length ?? me.favorites_count;

  const card = (to: string, cls: string, kicker: TKey, body: ReactNode, deco: ReactNode) => (
    <button className={`tc ${cls}`} onClick={() => nav(to)}>
      {deco}
      <span className="tc-k">{t(kicker)}</span>
      {body}
    </button>
  );

  return (
    <div className="page tools">
      <div className="topbar">
        <div className="brand">
          <span className="brand-mark">@</span>
          UserHunt
        </div>
        <button className="bal-chip" onClick={() => nav('/shop')}>
          ⭐ {num(me.balance, lang)}
        </button>
      </div>

      <div className="tools-head">
        <h1 className="page-title">{t('tools.title')}</h1>
        <span>{t('tools.sub')}</span>
      </div>

      <SearchCard />

      <div className="tc-grid">
        {card(
          '/monitor',
          'tc-mon',
          'tools.kWatch',
          <>
            <b className="tc-t">{t('tools.monitor')}</b>
            <div className="tc-mst">
              {freeMon && (
                <span className="ok">
                  <i />@{freeMon.username}
                </span>
              )}
              <span>
                {used}/{total}
              </span>
            </div>
          </>,
          <div className="tc-rad" aria-hidden>
            <i className="sw" />
            <i className="bl b1" />
            <i className="bl b2" />
            <i className="bl b3" />
          </div>,
        )}
        {card(
          '/search?tab=generator',
          'tc-gen',
          'tools.kIdeas',
          <>
            <b className="tc-t">{t('tools.generator')}</b>
            <small className="tc-s">{t('tools.genHint')}</small>
          </>,
          <div className="tc-bub" aria-hidden>
            {BUBBLES.map((n, i) => (
              <span key={n} style={{ left: `${[8, 46, 18, 56, 30][i]}%`, animationDelay: `${-i * 1.2}s` }}>
                @{n}
              </span>
            ))}
          </div>,
        )}
        {card(
          '/shop',
          'tc-bal',
          'tools.kBalance',
          <b className="tc-t big">{num(balance, lang)} ⭐</b>,
          packs.length ? <Fan items={packs} tone="gold" /> : null,
        )}
        {card(
          '/favorites',
          'tc-fav',
          'tools.kFav',
          <b className="tc-t">{favCount ? t('tools.names', { n: favCount }) : t('tools.noFav')}</b>,
          favNames.length ? <Fan items={favNames} tone="pink" /> : null,
        )}
      </div>
    </div>
  );
}
