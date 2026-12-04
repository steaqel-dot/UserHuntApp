import { useState } from 'react';
import { useMe, useShop, useTonBalance } from '../api/hooks';
import type { CryptoAsset } from '../api/types';
import { IRadar, ISearch, IStar } from '../components/Icons';
import { Button, ErrorState, Loading, Notice, Seg } from '../components/ui';
import { coins, WalletCards } from '../components/WalletCards';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { useCountUp } from '../lib/motion';
import { connectedWallet, disconnectWallet, due as dueFor, dueNum, useTonWallet } from '../lib/ton';
import { usePurchase } from '../lib/usePurchase';
import { Fan } from './Tools';

const QUICK = [50, 100, 250, 500];

export default function Shop() {
  const { t, lang } = useT();
  const me = useMe().data!;
  const shop = useShop();
  const { buy, buyCrypto, buySlot, busy } = usePurchase();
  const [mode, setMode] = useState<'xtr' | 'crypto'>('xtr');
  const [asset, setAsset] = useState<CryptoAsset>('gram');
  const wallet = useTonWallet(mode === 'crypto' && !!shop.data?.crypto);
  const wbal = useTonBalance(mode === 'crypto' ? wallet.address : null);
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
  const crypto = mode === 'crypto' && s.crypto ? asset : null; // paying in GRAM / USDT
  const rate = crypto ? s.crypto![crypto] : null;
  const coin = crypto === 'usdt' ? 'USDT' : 'GRAM';
  const due = rate && crypto ? dueFor(amount, rate, crypto) : '…';
  const need = rate && crypto && ok ? dueNum(amount, rate, crypto) : null;
  const bal = wallet.address ? wbal.data : undefined;
  const have = bal && crypto ? bal[crypto] : null;
  const low = need != null && have != null && have < need;
  const noGas = crypto === 'usdt' && !!bal && !low && bal.gram < 0.05; // a jetton transfer carries 0.05 GRAM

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
          if (crypto) {
            if (rate) buyCrypto(amount, crypto, 'custom');
          } else buy({ kind: 'requests', quantity: amount }, 'custom');
        }}
      >
        <div className="topup-h">
          <b>{t('shop.custom')}</b>
          <span className="hint">{t('shop.range', { min: num(min, lang), max: num(max, lang) })}</span>
        </div>
        {s.crypto && (
          <Seg
            value={mode}
            options={[
              { v: 'xtr', l: t('shop.payStars') },
              { v: 'crypto', l: t('shop.payCrypto') },
            ]}
            onChange={setMode}
          />
        )}
        {crypto && (
          <WalletCards
            asset={crypto}
            onAsset={setAsset}
            address={wallet.address}
            name={wallet.name}
            bal={bal}
            balError={wbal.isError}
            rates={s.crypto!}
            need={need}
            onConnect={() => connectedWallet().catch(() => null)}
            onDisconnect={() => disconnectWallet().catch(() => null)}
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
        {crypto && ok && rate ? (
          <div className="wsum">
            <div>
              <span>{bal ? t('wallet.spend') : t('wallet.due')}</span>
              <b>
                {due} {coin}
              </b>
            </div>
            {bal && have != null && (
              <div>
                <span>{low ? t('wallet.have') : t('wallet.left')}</span>
                <span className={low ? 'bad' : ''}>
                  {low ? t('wallet.low', { n: `${coins(have, crypto)} ${coin}` }) : `${coins(have - need!, crypto)} ${coin}`}
                </span>
              </div>
            )}
            {noGas && <div className="bad">{t('wallet.gas')}</div>}
          </div>
        ) : (
          <div className="hint topup-note">
            {!ok
              ? '\u00a0'
              : crypto
                ? t('shop.cryptoRateOff')
                : t('shop.checksApprox', { n: Math.floor(amount / s.check_price) })}
          </div>
        )}
        <Button block type="submit" disabled={!ok || !!busy || (!!crypto && (!rate || low || noGas))}>
          {busy === 'custom' ? (
            <span className="spinner" />
          ) : crypto ? (
            low ? (
              t('shop.lowBtn', { c: coin })
            ) : wallet.address === null ? (
              t('shop.connectPay')
            ) : (
              t('shop.payCryptoBtn', { a: ok ? due : '…', c: coin })
            )
          ) : (
            t('shop.topUp', { n: ok ? num(amount, lang) : '…' })
          )}
        </Button>
        {crypto && <p className="hint topup-gram">{t('shop.cryptoNote')}</p>}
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
