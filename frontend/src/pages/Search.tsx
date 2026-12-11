import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError, newIdempotencyKey } from '../api/client';
import { useCreateSearch, useMe, useShop, useThemeWords, useUnlockTheme } from '../api/hooks';
import type { CharKind, GeneratorPattern, SearchFilters } from '../api/types';
import { IHistory } from '../components/Icons';
import { UsernameCheckForm } from '../components/UsernameInput';
import { Seg, Switch, useErrorText, useToast } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { confirmDialog, haptic } from '../lib/telegram';
import { useQuickCheck } from '../lib/useQuickCheck';

type Tab = 'auto' | 'manual' | 'generator';
const BUBBLES = ['velum', 'nyxon', 'kairo', 'lumio', 'orbax'];
const MODE_TARGETS = [3, 5, 10, 20];
const MODE_ICON = ['⚡', '🎯', '🔥', '🚀'];
const SUGGEST = ['cat', 'neo', 'pro', 'max', 'art'];

const DEFAULT_FILTERS: SearchFilters = {
  length_min: 5,
  length_max: 6,
  chars: 'letters',
  allow_underscore: false,
  starts_with: '',
  ends_with: '',
  contains: '',
  category: 'regular',
};

const PATTERNS: GeneratorPattern[] = ['theme', 'pronounceable', 'word', 'repeat', 'word_number', 'short'];
const THEME_SUGGEST = ['кофе', 'крипта', 'космос', 'музыка', 'котики', 'игры', 'аниме'];
// Pattern carousel: each pattern has its own colour, a big watermark glyph and a few example names (5+ chars).
const PATTERN_LOOK: Record<GeneratorPattern, { tone: string; mark: string; ex: string[] }> = {
  theme: { tone: 'sun', mark: '✦', ex: ['aromocha', 'lunova', 'kittix'] },
  pronounceable: { tone: 'violet', mark: 'Aa', ex: ['kavor', 'melix', 'tobar'] },
  word: { tone: 'blue', mark: 'W', ex: ['pixel', 'storm', 'ember'] },
  repeat: { tone: 'pink', mark: '∞', ex: ['lolol', 'abbba', 'kekek'] },
  word_number: { tone: 'teal', mark: '7', ex: ['zenit7', 'nova42', 'orbit9'] },
  short: { tone: 'amber', mark: '⚡', ex: ['qvexa', 'zorbi', 'lumix'] },
};
const clean = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9_]/g, '')
    .slice(0, 16);

export default function Search() {
  const { t } = useT();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = (params.get('tab') as Tab) || 'auto';
  const setTab = (v: Tab) => setParams({ tab: v }, { replace: true });

  const [f, setF] = useState<SearchFilters>(DEFAULT_FILTERS);
  const [pattern, setPattern] = useState<GeneratorPattern>('theme');
  const [theme, setTheme] = useState('');
  const [themeQ, setThemeQ] = useState(''); // debounced copy for the preview
  useEffect(() => {
    const id = setTimeout(() => setThemeQ(theme.trim()), 350);
    return () => clearTimeout(id);
  }, [theme]);
  const themeWords = useThemeWords(themeQ);
  const widened = useRef(false);
  const carRef = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState(1); // index into the ready-made modes; «Оптимально» by default
  const set = <K extends keyof SearchFilters>(k: K, v: SearchFilters[K]) => setF((p) => ({ ...p, [k]: v }));

  const create = useCreateSearch();
  const shop = useShop();
  const me = useMe().data;
  const unlock = useUnlockTheme();
  const quick = useQuickCheck();
  const toast = useToast();
  const errText = useErrorText();
  // One idempotency key per submission attempt: a retried request after a network glitch never charges twice.
  const keyRef = useRef(newIdempotencyKey());

  const tiers = shop.data?.search_tiers ?? [];
  // Ready-made modes: the first four depth tiers, each with its own "find N" target.
  const modes = tiers.slice(0, MODE_TARGETS.length).map((x, i) => ({ tier: x, target: MODE_TARGETS[i] }));
  const active = modes[Math.min(mode, modes.length - 1)];
  const tier = active?.tier;
  const findN = active?.target ?? MODE_TARGETS[1];
  const minLen = f.category === 'regular' ? 5 : 4;
  const lengthIssue = f.starts_with.length + f.ends_with.length > f.length_max;
  const startIssue = f.starts_with !== '' && !/^[a-z]/.test(f.starts_with);
  const byTheme = tab === 'generator' && pattern === 'theme';
  const themeIssue = byTheme && theme.trim().length < 2;
  const locked = !me?.theme_unlocked; // «by meaning» is a premium mode, paid once
  const themePrice = shop.data?.theme_price ?? 149;
  useEffect(() => {
    // «by meaning» comes first: names built from words read better up to 8 letters
    if (byTheme && !widened.current) {
      widened.current = true;
      setF((p) => (p.length_max < 8 ? { ...p, length_max: 8 } : p));
    }
  }, [byTheme]);

  async function unlockTheme() {
    haptic.tap();
    if ((me?.balance ?? 0) < themePrice) {
      toast(t('err.INSUFFICIENT_BALANCE'), 'error');
      nav('/shop');
      return;
    }
    if (!(await confirmDialog(t('search.premConfirm', { n: themePrice })))) return;
    try {
      await unlock.mutateAsync();
      haptic.success();
      toast(t('search.premDone'), 'success');
    } catch (e) {
      haptic.error();
      if (e instanceof ApiError && e.code === 'INSUFFICIENT_BALANCE') nav('/shop');
      toast(errText(e), 'error');
    }
  }

  async function start() {
    haptic.tap();
    try {
      const job = await create.mutateAsync({
        key: keyRef.current,
        body: {
          mode: tab === 'generator' ? 'generator' : 'auto',
          filters: f,
          pattern: tab === 'generator' ? pattern : undefined,
          theme: byTheme ? theme.trim() : undefined,
          target: findN,
          depth: tier?.depth,
        },
      });
      keyRef.current = newIdempotencyKey();
      nav(`/search/${job.id}`);
    } catch (e) {
      if (e instanceof ApiError) keyRef.current = newIdempotencyKey();
      if (e instanceof ApiError && e.code === 'INSUFFICIENT_BALANCE') {
        toast(t('err.INSUFFICIENT_BALANCE'), 'error');
        nav('/shop');
        return;
      }
      if (e instanceof ApiError && e.code === 'SEARCH_SPACE_SMALL') {
        // the filters hold fewer names than this mode checks: switch to the largest mode that fits
        const fit = modes.findIndex((m) => m.tier.depth === (e.details as { depth?: number })?.depth);
        if (fit >= 0) setMode(fit);
      }
      if (e instanceof ApiError && e.code === 'ACTIVE_SEARCH_EXISTS' && (e.details as { job_id?: string })?.job_id) {
        nav(`/search/${(e.details as { job_id: string }).job_id}`);
        return;
      }
      toast(errText(e), 'error');
    }
  }

  const lenBox = (k: 'length_min' | 'length_max', label: string, min: number, max: number) => {
    const v = f[k];
    const step = (d: number) => {
      const n = v + d;
      if (n < min || n > max) return haptic.error();
      haptic.select();
      set(k, n);
    };
    return (
      <div className="len-box">
        <div>
          <span className="k">{label}</span>
          <span className="n">{v}</span>
        </div>
        <div className="bt">
          <button type="button" onClick={() => step(1)} disabled={v >= max} aria-label="+">
            +
          </button>
          <button type="button" onClick={() => step(-1)} disabled={v <= min} aria-label="−">
            −
          </button>
        </div>
      </div>
    );
  };

  const lengthBlock = (
    <div className="field">
      <span className="label gen-lb">
        {t('search.length')}
        <b className="len-sum">{t('search.lenRange', { a: f.length_min, b: f.length_max })}</b>
      </span>
      <div className="len-pair">
        {lenBox('length_min', t('search.from'), minLen, f.length_max)}
        {lenBox('length_max', t('search.to'), f.length_min, 32)}
      </div>
    </div>
  );

  // Two category cards; both can be on («Все»), but never neither.
  const hasRegular = f.category !== 'collectible';
  const hasFragment = f.category !== 'regular';
  const setCategory = (v: SearchFilters['category']) =>
    setF((p) => ({
      ...p,
      category: v,
      length_min: v === 'regular' ? Math.max(5, p.length_min) : p.length_min,
      length_max: Math.max(p.length_max, v === 'regular' ? 5 : 4),
    }));
  const toggleCategory = (which: 'regular' | 'fragment') => {
    const r = which === 'regular' ? !hasRegular : hasRegular;
    const fr = which === 'fragment' ? !hasFragment : hasFragment;
    if (!r && !fr) return haptic.error();
    haptic.select();
    setCategory(r && fr ? 'all' : r ? 'regular' : 'collectible');
  };

  const categoryBlock = (
    <div className="field">
      <span className="label gen-lb">
        {t('search.category')}
        <em>{t('search.catBoth')}</em>
      </span>
      <div className="cat-cards">
        <button type="button" className={`cat-card reg ${hasRegular ? 'on' : ''}`} aria-pressed={hasRegular} onClick={() => toggleCategory('regular')}>
          <span className="st">
            <i />
            {t('search.catFree')}
          </span>
          <span className="wm" aria-hidden>
            @
          </span>
          {hasRegular && <span className="ck" aria-hidden>✓</span>}
          <b>{t('search.category.regular')}</b>
          <small>{t('search.catRegularSub')}</small>
        </button>
        <button type="button" className={`cat-card frag ${hasFragment ? 'on' : ''}`} aria-pressed={hasFragment} onClick={() => toggleCategory('fragment')}>
          <span className="st">💎 {t('search.catAuction')}</span>
          <span className="wm" aria-hidden>
            ◆
          </span>
          {hasFragment && <span className="ck" aria-hidden>✓</span>}
          <b>{t('search.category.collectible')}</b>
          <small>{t('search.catFragSub')}</small>
        </button>
      </div>
    </div>
  );

  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">{t('search.title')}</h1>
        <button className="btn ghost icon" onClick={() => nav('/history')} aria-label={t('search.history')}>
          <IHistory size={20} />
        </button>
      </div>

      <Seg
        value={tab}
        onChange={setTab}
        options={[
          { v: 'auto', l: t('search.tab.auto') },
          { v: 'generator', l: t('search.tab.generator') },
          { v: 'manual', l: t('search.tab.manual') },
        ]}
      />

      {tab === 'manual' && (
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ fontWeight: 700 }}>{t('search.manualTitle')}</div>
          <p className="hint">{t('search.manualHint', { p: shop.data?.check_price ?? 3 })}</p>
          <UsernameCheckForm onSubmit={quick.run} pending={quick.pending} autoFocus />
        </div>
      )}

      {tab === 'auto' && (
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {categoryBlock}
          {lengthBlock}
          <div className="field">
            <span className="label">{t('search.chars')}</span>
            <div className="chips">
              {(['letters', 'digits', 'mixed'] as CharKind[]).map((c) => (
                <button key={c} className={`chip ${f.chars === c ? 'on' : ''}`} onClick={() => (haptic.select(), set('chars', c))}>
                  {t(`search.chars.${c}` as TKey)}
                </button>
              ))}
            </div>
          </div>
          <Switch label={t('search.underscore')} checked={f.allow_underscore} onChange={(v) => set('allow_underscore', v)} />
          <div className="row-gap">
            <div className="field">
              <label>{t('search.startsWith')}</label>
              <input
                className={`input ${startIssue ? 'invalid' : ''}`}
                value={f.starts_with}
                onChange={(e) => set('starts_with', clean(e.target.value))}
                placeholder="a"
                autoCapitalize="none"
              />
            </div>
            <div className="field">
              <label>{t('search.endsWith')}</label>
              <input
                className="input"
                value={f.ends_with}
                onChange={(e) => set('ends_with', clean(e.target.value))}
                placeholder="x"
                autoCapitalize="none"
              />
            </div>
          </div>
          {startIssue && <div className="hint error">{t('search.invalid.start')}</div>}
          {lengthIssue && <div className="hint error">{t('search.invalid.long')}</div>}
        </div>
      )}

      {tab === 'generator' && (
        <div className="hero2 violet">
          <div className="tc-bub" aria-hidden>
            {BUBBLES.map((n, i) => (
              <span key={n} style={{ left: `${[2, 34, 12, 40, 22][i]}%`, animationDelay: `${-i * 1.2}s` }}>
                @{n}
              </span>
            ))}
          </div>
          <span className="tc-k">{t('tools.kIdeas')}</span>
          <div className="big2">{t('tools.generator')}</div>
          <p>{t('tools.genHint')}</p>
        </div>
      )}

      {tab === 'generator' && (
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="field">
            <span className="label gen-lb">{t('search.pattern')}</span>
            <div className="pat-car" ref={carRef}>
              {PATTERNS.map((p) => {
                const look = PATTERN_LOOK[p];
                return (
                  <button
                    key={p}
                    type="button"
                    data-p={p}
                    className={`pat ${look.tone} ${pattern === p ? 'on' : ''}`}
                    aria-pressed={pattern === p}
                    onClick={(e) => {
                      haptic.select();
                      setPattern(p);
                      if (p === 'theme' && f.length_max < 8) set('length_max', 8);
                      e.currentTarget.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
                    }}
                  >
                    {pattern === p && <span className="ck" aria-hidden>✓</span>}
                    <b>{t(`search.pattern.${p}` as TKey)}</b>
                    {p === 'theme' && <span className={`pat-pro${locked ? ' lk' : ''}`}>{locked ? `🔒 ${t('search.premium')} · ${themePrice} ⭐` : '✦ PRO'}</span>}
                    <span className="wm" aria-hidden>
                      {look.mark}
                    </span>
                    <span className="ex">
                      {look.ex.map((n) => (
                        <span key={n}>@{n}</span>
                      ))}
                    </span>
                  </button>
                );
              })}
            </div>
            <div className="pat-dots" aria-hidden>
              {PATTERNS.map((p) => (
                <i key={p} className={pattern === p ? 'on' : ''} />
              ))}
            </div>
            <div className="hint">{t(`search.patternHint.${pattern}` as TKey)}</div>
          </div>
          {pattern === 'theme' && locked && (
            <div className="prem">
              <div className="prem-hd">
                <span className="prem-ic" aria-hidden>
                  ✦
                </span>
                <div>
                  <b>{t('search.premTitle')}</b>
                  <span>{t('search.premSub')}</span>
                </div>
                <em>{t('common.stars', { n: themePrice })}</em>
              </div>
              <ul>
                <li>{t('search.prem1')}</li>
                <li>{t('search.prem2')}</li>
                <li>{t('search.prem3')}</li>
              </ul>
            </div>
          )}
          {pattern === 'theme' && (
            <div className="field">
              <label>{t('search.themeLabel')}</label>
              <label className="ct-in">
                <span className="at">✦</span>
                <input
                  value={theme}
                  onChange={(e) => setTheme(e.target.value.slice(0, 40))}
                  placeholder={t('search.themePh')}
                  autoCorrect="off"
                  spellCheck={false}
                />
                {theme && (
                  <button type="button" className="x" onClick={() => setTheme('')} aria-label={t('common.delete')}>
                    ✕
                  </button>
                )}
              </label>
              <div className="ct-sug">
                {THEME_SUGGEST.map((w) => (
                  <button type="button" key={w} className={theme === w ? 'on' : ''} onClick={() => (haptic.select(), setTheme(theme === w ? '' : w))}>
                    {w}
                  </button>
                ))}
              </div>
              {themeQ.length >= 2 && themeWords.data && (
                <div className="theme-words">
                  <span className="hint">
                    {themeWords.data.words.length === 0 ? t('search.themeNone') : themeWords.data.theme ? t('search.themeFound') : t('search.themeOwn')}
                  </span>
                  <div>
                    {themeWords.data.words.slice(0, 12).map((w) => (
                      <span key={w}>{w}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
          {categoryBlock}
          {lengthBlock}
          {pattern !== 'theme' && (
            <div className="field">
              <label>{t('search.contains')}</label>
              <label className="ct-in">
                <span className="at">@</span>
                <input
                  value={f.contains}
                  onChange={(e) => set('contains', clean(e.target.value))}
                  placeholder="cat"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                />
                {f.contains && (
                  <button type="button" className="x" onClick={() => set('contains', '')} aria-label={t('common.delete')}>
                    ✕
                  </button>
                )}
              </label>
              <div className="ct-sug">
                {SUGGEST.map((w) => (
                  <button
                    type="button"
                    key={w}
                    className={f.contains === w ? 'on' : ''}
                    onClick={() => (haptic.select(), set('contains', f.contains === w ? '' : w))}
                  >
                    {w}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab !== 'manual' && modes.length > 0 && (
        <>
          <span className="label gen-lb mode-lb">{t('search.mode')}</span>
          <div className="mode-grid">
            {modes.map((m, i) => (
              <button
                type="button"
                key={m.tier.depth}
                className={`mode t${i + 1} ${mode === i ? 'on' : ''}`}
                aria-pressed={mode === i}
                onClick={() => (haptic.select(), setMode(i))}
              >
                {mode === i && <span className="ck" aria-hidden>✓</span>}
                <span className="p">{t('common.stars', { n: m.tier.price })}</span>
                <span className="wm" aria-hidden>
                  {MODE_ICON[i]}
                </span>
                <span className="n">
                  {m.target}
                  <small>{t('search.modeNames', { n: m.target })}</small>
                </span>
                <b>{t(`search.mode.${i}` as TKey)}</b>
                <span className="d">{t('search.modeChecks', { n: m.tier.depth })}</span>
              </button>
            ))}
          </div>
          {byTheme && locked ? (
            <button type="button" className="go-btn sun" disabled={unlock.isPending || !me} onClick={unlockTheme}>
              <span>
                {t('search.premBtn')}
                <small>{t('search.premBtnSub')}</small>
              </span>
              <em>{unlock.isPending ? <span className="spinner" /> : t('common.stars', { n: themePrice })}</em>
            </button>
          ) : (
            <button
              type="button"
              className={`go-btn ${tab === 'generator' ? 'violet' : 'blue'}`}
              disabled={lengthIssue || startIssue || themeIssue || !tier || create.isPending}
              onClick={start}
            >
              <span>
                {t(tab === 'generator' ? 'search.goGen' : 'search.goAuto')}
                <small>{t('search.refundShort')}</small>
              </span>
              <em>{create.isPending ? <span className="spinner" /> : t('common.stars', { n: tier?.price ?? '…' })}</em>
            </button>
          )}
        </>
      )}
    </div>
  );
}
