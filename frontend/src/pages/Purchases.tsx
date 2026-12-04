import { useState } from 'react';
import { useLedger, useOrders } from '../api/hooks';
import { IReceipt } from '../components/Icons';
import { Empty, ErrorState, Loading, Seg } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { dateTime } from '../lib/format';

export default function Purchases() {
  const { t, lang } = useT();
  const [tab, setTab] = useState<'orders' | 'ledger'>('orders');
  const orders = useOrders();
  const ledger = useLedger();
  const q = tab === 'orders' ? orders : ledger;

  return (
    <div className="page">
      <h1 className="page-title">{t('profile.purchases')}</h1>
      <Seg value={tab} onChange={setTab} options={[{ v: 'orders', l: t('profile.purchases') }, { v: 'ledger', l: t('profile.operations') }]} />
      {q.isPending ? (
        <Loading rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : tab === 'orders' ? (
        orders.data!.items.length === 0 ? (
          <Empty icon={<IReceipt size={24} />} text={t('common.empty')} />
        ) : (
          <div className="list">
            {orders.data!.items.map((o) => (
              <div className="row" key={o.id} style={{ cursor: 'default' }}>
                <div className="grow">
                  <div className="title">{o.kind === 'slot' ? t('order.slot') : t('order.requests', { n: o.quantity })}</div>
                  <div className="sub">{dateTime(o.paid_at ?? o.created_at, lang)} · {t(`order.status.${o.status}` as TKey)}</div>
                </div>
                <b className="mono">{o.currency === 'TON' ? `${o.amount_crypto} GRAM` : o.currency === 'USDT' ? `${o.amount_crypto} USDT` : `${o.price_stars} ⭐`}</b>
              </div>
            ))}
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
