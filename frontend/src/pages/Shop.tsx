import { useMe, useShop } from '../api/hooks';
import { IRadar, ISearch, IStar } from '../components/Icons';
import { ErrorState, Loading, Notice } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { usePurchase } from '../lib/usePurchase';

export default function Shop() {
  const { t, lang } = useT();
  const me = useMe().data!;
  const shop = useShop();
  const { buy, buySlot, busy } = usePurchase();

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

  // "Best value" = the biggest bonus relative to the price.
  const best = s.products.length > 1 ? [...s.products].sort((a, b) => b.quantity / b.price_stars - a.quantity / a.price_stars)[0] : null;
  const bestId = best && best.quantity > best.price_stars ? best.id : null;

  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">{t('shop.title')}</h1>
        <div style={{ textAlign: 'right' }}>
          <div className="hint">{t('shop.balance')}</div>
          <b className="mono">{t('common.requestsLong', { n: num(me.balance, lang) })}</b>
        </div>
      </div>

      <div className="section-title">{t('shop.requests')}</div>
      <p className="hint" style={{ margin: '-6px 4px 0' }}>
        {t('shop.requestsHint')}
      </p>
      <div className="pkg-grid">
        {s.products.map((p, i) => {
          const last = i === s.products.length - 1 && s.products.length % 2 === 1;
          const bonus = p.quantity - p.price_stars;
          return (
            <button
              key={p.id}
              className={`pkg ${p.id === bestId ? 'best' : ''} ${last ? 'wide' : ''}`}
              onClick={() => buy({ kind: 'requests', product_id: p.id }, `p${p.id}`)}
              disabled={!!busy}
            >
              {p.id === bestId && <span className="flag">{t('shop.best')}</span>}
              <div>
                <div className="q">+{num(p.quantity, lang)} ⭐</div>
                {bonus > 0 ? (
                  <span className="bonus">{t('shop.bonus', { n: num(bonus, lang) })}</span>
                ) : (
                  <div className="ql">{t('common.balance')}</div>
                )}
              </div>
              <div style={last ? { textAlign: 'right' } : undefined}>
                <div className="p">{busy === `p${p.id}` ? <span className="spinner" /> : t('shop.perRequest', { p: num(p.price_stars, lang) })}</div>
              </div>
            </button>
          );
        })}
      </div>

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
