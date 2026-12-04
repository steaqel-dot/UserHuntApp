import { useState } from 'react';
import { useMe, useShop } from '../api/hooks';
import { IRadar, ISearch, IStar } from '../components/Icons';
import { Button, ErrorState, Loading, Notice, Seg } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { useCountUp } from '../lib/motion';
import { gram } from '../lib/ton';
import { usePurchase } from '../lib/usePurchase';
import { Fan } from './Tools';

const QUICK = [50, 100, 250, 500];

export default function Shop() {
  const { t, lang } = useT();
  const me = useMe().data!;
  const shop = useShop();
  const { buy, buyTon, buySlot, busy } = usePurchase();
  const [cur, setCur] = useState<'xtr' | 'gram'>('xtr');
  const balance = useCountUp(me.balance);
  const [raw, setRaw] = useState('100');
  const amount = Number(raw) || 0;

  if (shop.isPending)
    return (
      <div className="page">
        <h1 className="page-title">{t('shop.title')}</h1>
        <Loading rows={4} />
      </div>
    );
  if (shop.isError)
    return (
      <div className="page">
        <ErrorState error={shop.error} onRetry={() => shop.refetch()} />
      </div>
    );
  const s = shop.data;

  const min = s.custom_min ?? 10;
  const max = s.custom_max ?? 10000;
  const ok = amount >= min && amount <= max;
  const bonusPacks = s.products.filter((p) => p.quantity > p.price_stars);
  const fan = s.products.slice(-3).map((p) => `+${num(p.quantity, lang)} ⭐`);
  const rate = s.ton?.stars_per_ton ?? null;
  const inGram = cur === 'gram' && !!s.ton;
  // same rounding as the server: up to 0.001 GRAM
  const due = rate ? gram(Math.ceil((amount / rate) * 1e6) * 1e3) : '…';

  return (
    <div className="page">
      <div className="hero2 gold">
        {fan.length > 0 && <Fan items={fan} tone="gold" />}
        <span className="tc-k">{t('shop.balance')}</span>
        <div className="big2">
          {num(balance, lang)}
          <small>⭐</small>
        </div>
        <p>{t('shop.requestsHint')}</p>
      </div>

      <form
        className="card topup"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ok) return;
          if (inGram) {
            if (rate) buyTon(amount, 'custom');
          } else buy({ kind: 'requests', quantity: amount }, 'custom');
        }}
      >
        <div className="topup-h">
          <b>{t('shop.custom')}</b>
          <span className="hint">{t('shop.range', { min: num(min, lang), max: num(max, lang) })}</span>
        </div>
        {s.ton && (
          <Seg
            value={cur}
            options={[
              { v: 'xtr', l: t('shop.payStars') },
              { v: 'gram', l: t('shop.payGram') },
            ]}
            onChange={setCur}
          />
        )}
        <label className="topup-in">
          <input
            inputMode="numeric"
            value={raw}
            onChange={(e) => setRaw(e.target.value.replace(/\D/g, '').slice(0, 6))}
            placeholder="100"
            aria-label={t('shop.custom')}
          />
          <span>⭐</span>
        </label>
        <div className="topup-chips">
          {QUICK.map((v) => (
            <button type="button" key={v} className={amount === v ? 'on' : ''} onClick={() => setRaw(String(v))}>
              {num(v, lang)}
            </button>
          ))}
        </div>
        <div className="hint topup-note">
          {!ok
            ? '\u00a0'
            : inGram
              ? rate
                ? t('shop.gramQuote', { a: due, r: num(Math.floor(rate), lang) })
                : t('shop.gramRateOff')
              : t('shop.checksApprox', { n: Math.floor(amount / s.check_price) })}
        </div>
        <Button block type="submit" disabled={!ok || !!busy || (inGram && !rate)}>
          {busy === 'custom' ? (
            <span className="spinner" />
          ) : inGram ? (
            t('shop.payGramBtn', { a: ok ? due : '…' })
          ) : (
            t('shop.topUp', { n: ok ? num(amount, lang) : '…' })
          )}
        </Button>
        {inGram && <p className="hint topup-gram">{t('shop.gramNote')}</p>}
      </form>

      {bonusPacks.length > 0 && (
        <>
          <div className="section-title">{t('shop.packs')}</div>
          <div className="list">
            {bonusPacks.map((p) => (
              <button key={p.id} className="row" disabled={!!busy} onClick={() => buy({ kind: 'requests', product_id: p.id }, `p${p.id}`)}>
                <div className="row-icon gold">
                  <IStar size={18} />
                </div>
                <div className="grow">
                  <div className="title">+{num(p.quantity, lang)} ⭐</div>
                  <span className="bonus">{t('shop.bonus', { n: num(p.quantity - p.price_stars, lang) })}</span>
                </div>
                <b>{busy === `p${p.id}` ? <span className="spinner" /> : t('shop.perRequest', { p: num(p.price_stars, lang) })}</b>
              </button>
            ))}
          </div>
        </>
      )}

      <div className="section-title">{t('shop.prices')}</div>
      <div className="list price-list">
        <div className="row">
          <div className="row-icon">
            <IStar size={18} />
          </div>
          <div className="grow title">{t('shop.priceCheck')}</div>
          <b>{t('common.stars', { n: s.check_price })}</b>
        </div>
        {s.search_tiers.map((x) => (
          <div className="row" key={x.depth}>
            <div className="row-icon">
              <ISearch size={18} />
            </div>
            <div className="grow title">{t('shop.priceSearch', { n: num(x.depth, lang) })}</div>
            <b>{t('common.stars', { n: x.price })}</b>
          </div>
        ))}
      </div>

      <div className="section-title">{t('shop.slots')}</div>
      <button className="pkg wide" onClick={buySlot} disabled={!!busy || me.balance < s.next_slot_price}>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <div className="row-icon">
            <IRadar size={18} />
          </div>
          <div>
            <div style={{ fontWeight: 700 }}>
              {t('shop.nextSlot')} #{s.slots_total + 1}
            </div>
            <div className="pp">{t('shop.slotFromBalance')}</div>
          </div>
        </div>
        <div className="p">{busy === 'slot' ? <span className="spinner" /> : t('common.stars', { n: s.next_slot_price })}</div>
      </button>
      <p className="hint" style={{ margin: '-6px 4px 0' }}>
        {t('shop.slotsHint')}
      </p>

      <Notice>{t('shop.freeNote', { n: s.free_requests })}</Notice>
    </div>
  );
}
