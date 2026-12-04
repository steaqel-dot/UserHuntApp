import { useRef } from 'react';
import type { CryptoAsset, TonWallet } from '../api/types';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { haptic } from '../lib/telegram';

/** GRAM / USDT wallet cards for crypto top-ups: the chosen coin's card in front, the other one
 * peeking behind it (tap it or swipe to switch). Shows what the connected wallet really holds. */

const NAME: Record<CryptoAsset, string> = { gram: 'GRAM', usdt: 'USDT' };

function Logo({ a, size = 30 }: { a: CryptoAsset; size?: number }) {
  return (
    <span className={`wcard-logo ${a}`} style={{ width: size, height: size }}>
      {a === 'gram' ? (
        <svg viewBox="0 0 24 24" width={size * 0.56} height={size * 0.56} fill="none">
          <path d="M5 6h14l-7 13z" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" />
          <path d="M12 6v13" stroke="currentColor" strokeWidth="2.4" />
        </svg>
      ) : (
        <b style={{ fontSize: size * 0.58 }}>$</b>
      )}
    </span>
  );
}

function Mark({ a }: { a: CryptoAsset }) {
  return a === 'gram' ? (
    <svg className="wcard-mark" viewBox="0 0 24 24" fill="none">
      <path d="M3 4h18L12 21z" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M12 4v17" stroke="#fff" strokeWidth="1.6" />
    </svg>
  ) : (
    <span className="wcard-mark dollar">$</span>
  );
}

export const coins = (v: number, a: CryptoAsset) => {
  const d = a === 'gram' ? (v >= 100 ? 2 : 3) : 2;
  return String(Math.floor(v * 10 ** d) / 10 ** d);
};

const coinsUp = (v: number, a: CryptoAsset) => {
  const d = a === 'gram' ? 3 : 2;
  return String(Math.ceil(v * 10 ** d - 1e-9) / 10 ** d);
};

const short = (a: string) => (a.length > 12 ? `${a.slice(0, 4)}…${a.slice(-4)}` : a);

export function WalletCards({
  asset,
  onAsset,
  address,
  name,
  bal,
  balError,
  rates,
  need,
  onConnect,
  onDisconnect,
}: {
  asset: CryptoAsset;
  onAsset: (a: CryptoAsset) => void;
  /** undefined while the wallet session is restored, null when none is connected */
  address: string | null | undefined;
  name: string | null;
  bal?: TonWallet;
  balError: boolean;
  rates: Record<CryptoAsset, number | null>;
  need: number | null;
  onConnect: () => void;
  onDisconnect: () => void;
}) {
  const { t, lang } = useT();
  const other: CryptoAsset = asset === 'gram' ? 'usdt' : 'gram';
  const x0 = useRef<number | null>(null);
  const flip = () => {
    haptic.select();
    onAsset(other);
  };
  const have = (a: CryptoAsset) => (bal ? bal[a] : null);
  const usd = (a: CryptoAsset) => (bal ? bal[`${a}_usd`] : null);
  const short_ = need != null && have(asset) != null && have(asset)! < need ? need - have(asset)! : 0;
  const rate = rates[asset];

  return (
    <div className="wcards">
      <div
        className="wcard-stack"
        onPointerDown={(e) => (x0.current = e.clientX)}
        onPointerUp={(e) => {
          if (x0.current != null && Math.abs(e.clientX - x0.current) > 40) flip();
          x0.current = null;
        }}
      >
        <button type="button" className={`wcard back ${other}`} onClick={flip} aria-label={NAME[other]}>
          <Logo a={other} size={22} />
          {NAME[other]}
          <span className="wcard-peek">{have(other) != null ? coins(have(other)!, other) : '—'}</span>
        </button>
        <div className={`wcard front ${asset}`} key={asset}>
          <Mark a={asset} />
          {address === null ? (
            <div className="wcard-empty">
              <Logo a={asset} size={44} />
              <b>{t('wallet.connectTitle')}</b>
              <span>{t('wallet.connectSub')}</span>
              <button type="button" onClick={onConnect}>
                {t('wallet.connect')}
              </button>
            </div>
          ) : (
            <>
              <div className="wcard-hd">
                <Logo a={asset} />
                {NAME[asset]}
                {(bal?.address || address) && <span className="wcard-addr">{short(bal?.address || address!)}</span>}
              </div>
              <div className="wcard-k">{t('wallet.balance')}</div>
              <div className="wcard-big">
                {have(asset) != null ? coins(have(asset)!, asset) : balError ? '—' : <span className="wcard-skel" />}
                <small>{NAME[asset]}</small>
              </div>
              <div className="wcard-usd">{balError ? t('wallet.err') : usd(asset) != null ? `≈ $${usd(asset)!.toFixed(2)}` : ' '}</div>
              <div className="wcard-ft">
                {rate && <span>{t('wallet.rate', { c: NAME[asset], r: num(Math.floor(rate), lang) })}</span>}
                {short_ > 0 ? <span className="warn">{t('wallet.short', { n: coinsUp(short_, asset) })}</span> : name && <span>{name}</span>}
              </div>
            </>
          )}
        </div>
      </div>
      <div className={`wcard-dots ${asset}`}>
        <i className={asset === 'gram' ? 'on' : ''} />
        <i className={asset === 'usdt' ? 'on' : ''} />
      </div>
      <div className="wcard-hint">
        {t('wallet.swipe', { c: NAME[other] })}
        {address && (
          <>
            {' · '}
            <button type="button" onClick={onDisconnect}>
              {t('wallet.change')}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
