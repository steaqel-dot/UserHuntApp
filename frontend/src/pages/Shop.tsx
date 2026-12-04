import { useState } from 'react';
import { useMe, useShop, useTonBalance } from '../api/hooks';
import { IRadar } from '../components/Icons';
import { coins, PayCards, type Method } from '../components/PayCards';
import { Button, ErrorState, Loading } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { connectedWallet, disconnectWallet, due as dueFor, dueNum, useTonWallet } from '../lib/ton';
import { usePurchase } from '../lib/usePurchase';

const QUICK = [50, 100, 250, 500, 1000];

export default function Shop() {
  const { t, lang } = useT();
  const me = useMe().data!;
  const shop = useShop();
  const { buy, buyCrypto, buySlot, busy } = usePurchase();
  const [method, setMethod] = useState<Method>('xtr');
  const [raw, setRaw] = useState('100');
  const crypto = method !== 'xtr' && shop.data?.crypto ? method : null; // paying in GRAM / USDT
  const wallet = useTonWallet(!!shop.data?.crypto);
  const wbal = useTonBalance(wallet.address);
  const amount = Number(raw) || 0;

  if (shop.isPending)
    return (
      <div className="page">
        <h1 className="page-title">{t('pay.title')}</h1>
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
  const rate = crypto ? s.crypto![crypto] : null;
  const coin = crypto === 'usdt' ? 'USDT' : 'GRAM';
  const due = rate && crypto ? dueFor(amount, rate, crypto) : '…';
  const need = rate && crypto && ok ? dueNum(amount, rate, crypto) : null;
  const bal = wallet.address ? wbal.data : undefined;
  const have = bal && crypto ? bal[crypto] : null;
  const low = need != null && have != null && have < need;
  const noGas = crypto === 'usdt' && !!bal && !low && bal.gram < 0.05; // a jetton transfer carries 0.05 GRAM
  const methods: Method[] = s.crypto ? ['xtr', 'usdt', 'gram'] : ['xtr'];

  let summary: { top: string; sub: string; bad?: boolean } | null = null;
  if (ok && !crypto) summary = { top: t('shop.checksApprox', { n: Math.floor(amount / s.check_price) }), sub: t('pay.toBalance') };
  else if (ok && crypto && !rate) summary = { top: '…', sub: t('shop.cryptoRateOff'), bad: true };
  else if (ok && crypto)
    summary = {
      top: `= ${due} ${coin}`,
      sub:
        !bal || have == null
          ? t('pay.atRate')
          : low
            ? t('wallet.low', { n: `${coins(have, crypto)} ${coin}` })
            : t('pay.left', { n: coins(have - need!, crypto) }),
      bad: low,
    };

  return (
    <div className="page shop2">
      <div className="pay-head">
        <h1 className="page-title">{t('pay.title')}</h1>
        {s.crypto && <span className="hint">{t('pay.tapCard')}</span>}
      </div>

      <PayCards
        methods={methods}
        method={method}
        onMethod={setMethod}
        balance={me.balance}
        checks={Math.floor(me.balance / s.check_price)}
        address={wallet.address}
        name={wallet.name}
        bal={bal}
        balError={wbal.isError}
        rates={s.crypto ?? null}
        need={need}
        onConnect={() => connectedWallet().catch(() => null)}
      />

      <form
        className="card pay-panel"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ok) return;
          if (crypto) {
            if (rate) buyCrypto(amount, crypto, 'custom');
          } else buy({ kind: 'requests', quantity: amount }, 'custom');
        }}
      >
        <div className="pay-amt">
          <label>
            <input
              inputMode="numeric"
              value={raw}
              onChange={(e) => setRaw(e.target.value.replace(/\D/g, '').slice(0, 5))}
              placeholder="100"
              aria-label={t('shop.custom')}
              style={{ width: `${Math.max(raw.length, 2) * 0.92}ch` }}
            />
            <span>⭐</span>
          </label>
          <div className="pay-sum">
            {ok ? (
              summary && (
                <>
                  <b>{summary.top}</b>
                  <span className={summary.bad ? 'bad' : ''}>{summary.sub}</span>
                </>
              )
            ) : (
              <span>{t('shop.range', { min: num(min, lang), max: num(max, lang) })}</span>
            )}
          </div>
        </div>
        <div className="pay-quick">
          {QUICK.map((v) => (
            <button type="button" key={v} className={amount === v ? 'on' : ''} onClick={() => setRaw(String(v))}>
              {num(v, lang)}
            </button>
          ))}
        </div>
        {noGas && <div className="pay-warn">{t('wallet.gas')}</div>}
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
        {crypto && (
          <p className="pay-note">
            {t('pay.cryptoNote')}
            {wallet.address && (
              <>
                {' · '}
                <button type="button" onClick={() => disconnectWallet().catch(() => null)}>
                  {t('wallet.change')}
                </button>
              </>
            )}
          </p>
        )}
      </form>

      <button className="pay-slot" onClick={buySlot} disabled={!!busy || me.balance < s.next_slot_price}>
        <IRadar size={18} />
        <span>{t('pay.slot', { n: s.slots_total + 1 })}</span>
        <b>{busy === 'slot' ? <span className="spinner" /> : t('common.stars', { n: s.next_slot_price })}</b>
      </button>
    </div>
  );
}
