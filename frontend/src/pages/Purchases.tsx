import { useState } from 'react';
import { useLedger, useOrders, useOrdersSummary } from '../api/hooks';
import type { Order } from '../api/types';
import { IReceipt } from '../components/Icons';
import { Logo, type Method } from '../components/PayCards';
import { Empty, ErrorState, Loading, Seg } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { dateTime, num } from '../lib/format';

const methodOf = (o: Order): Method => (o.currency === 'TON' ? 'gram' : o.currency === 'USDT' ? 'usdt' : 'xtr');

export default function Purchases() {
  const { t, lang } = useT();
  const [tab, setTab] = useState<'orders' | 'ledger'>('orders');
  const orders = useOrders();
  const ledger = useLedger();
  const sum = useOrdersSummary();
  const q = tab === 'orders' ? orders : ledger;
  const s = sum.data;

  const paid = (o: Order) =>
    o.currency === 'TON' ? `${o.amount_crypto} GRAM` : o.currency === 'USDT' ? `${o.amount_crypto} USDT` : `${num(o.price_stars, lang)} ⭐`;

  return (
    <div className="page">
      <h1 className="page-title">{t('profile.purchases')}</h1>
      {s && s.total > 0 && (
        <div className="card oc-sum">
          <span className="k">{t('pur.total')}</span>
          <span className="n">{num(s.total, lang)} ⭐</span>
          <div className="oc-bar">
            {(['stars', 'gram', 'usdt'] as const).map((k) =>
              s[k] > 0 ? <i key={k} className={`oc-c-${k === 'stars' ? 'xtr' : k}`} style={{ flex: s[k] }} /> : null,
            )}
          </div>
          <div className="oc-leg">
            {(['stars', 'gram', 'usdt'] as const).map((k) =>
              s[k] > 0 ? (
                <span key={k}>
                  <i className={`oc-c-${k === 'stars' ? 'xtr' : k}`} />
                  {k === 'stars' ? 'Stars' : k.toUpperCase()} {num(s[k], lang)}
                </span>
              ) : null,
            )}
          </div>
        </div>
      )}
      <Seg value={tab} onChange={setTab} options={[{ v: 'orders', l: t('pur.topups') }, { v: 'ledger', l: t('profile.operations') }]} />
      {q.isPending ? (
        <Loading rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : tab === 'orders' ? (
        orders.data!.items.length === 0 ? (
          <Empty icon={<IReceipt size={24} />} text={t('common.empty')} />
        ) : (
          <div className="oc-list">
            {orders.data!.items.map((o) => {
              const m = methodOf(o);
              return (
                <div className={`oc ${m}${o.status === 'refunded' ? ' dim' : ''}`} key={o.id}>
                  <Logo m={m} size={32} />
                  <div>
                    <div className="oc-t">{o.kind === 'slot' ? t('order.slot') : t('order.requests', { n: num(o.quantity, lang) })}</div>
                    <div className="oc-s">{dateTime(o.paid_at ?? o.created_at, lang)}</div>
                  </div>
                  <div className="oc-r">
                    {paid(o)}
                    <span>{o.status === 'refunded' ? t('pur.refunded') : o.status === 'paid' && o.kind === 'requests' ? t('pur.credited') : t(`order.status.${o.status}` as TKey)}</span>
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : ledger.data!.items.length === 0 ? (
        <Empty icon={<IReceipt size={24} />} text={t('common.empty')} />
      ) : (
        <div className="list">
          {ledger.data!.items.map((l) => (
            <div className="row" key={l.id} style={{ cursor: 'default' }}>
              <div className="grow">
                <div className="title">{t(`reason.${l.reason}` as TKey)}</div>
                <div className="sub">{dateTime(l.created_at, lang)}</div>
              </div>
              <span className={`mono ${l.delta > 0 ? 'pos' : 'neg'}`}>{l.delta > 0 ? `+${l.delta}` : l.delta}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
