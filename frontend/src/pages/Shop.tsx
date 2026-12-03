import { useMe, useShop } from '../api/hooks';
import { IRadar } from '../components/Icons';
import { ErrorState, Loading, Notice } from '../components/ui';
import { useT } from '../i18n';
import { num } from '../lib/format';
import { usePurchase } from '../lib/usePurchase';

export default function Shop() {
  const { t, lang } = useT();
  const me = useMe().data!;
  const shop = useShop();
  const { buy, busy } = usePurchase();

  if (shop.isPending) return <div className="page"><h1 className="page-title">{t('shop.title')}</h1><Loading rows={4} /></div>;
  if (shop.isError) return <div className="page"><ErrorState error={shop.error} onRetry={() => shop.refetch()} /></div>;
  const s = shop.data;

  // "Best value" = lowest price per request.
  const best =
    s.products.length > 1 ? [...s.products].sort((a, b) => a.price_stars / a.quantity - b.price_stars / b.quantity)[0].id : null;

  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">{t('shop.title')}</h1>
        <div style={{ textAlign: 'right' }}>
          <div className="hint">{t('shop.balance')}</div>
          <b className="mono">{t('common.requestsLong', { n: me.balance })}</b>
        </div>
      </div>

      <div className="section-title">{t('shop.requests')}</div>
      <p className="hint" style={{ margin: '-6px 4px 0' }}>{t('shop.requestsHint')}</p>
      <div className="pkg-grid">
        {s.products.map((p, i) => {
          const last = i === s.products.length - 1 && s.products.length % 2 === 1;
          return (
            <button
              key={p.id}
              className={`pkg ${p.id === best ? 'best' : ''} ${last ? 'wide' : ''}`}
              onClick={() => buy({ kind: 'requests', product_id: p.id }, `p${p.id}`)}
              disabled={!!busy}
            >
              {p.id === best && <span className="flag">{t('shop.best')}</span>}
              <div>
                <div className="q">{num(p.quantity, lang)}</div>
                <div className="ql">{t('common.requestsWord', { n: p.quantity })}</div>
              </div>
              <div style={last ? { textAlign: 'right' } : undefined}>
                <div className="p">{busy === `p${p.id}` ? <span className="spinner" /> : t('common.stars', { n: p.price_stars })}</div>
                <div className="pp">{t('shop.perRequest', { p: (p.price_stars / p.quantity).toFixed(1).replace(/\.0$/, '') })}</div>
              </div>
            </button>
          );
        })}
      </div>

      <div className="section-title">{t('shop.slots')}</div>
      <button className="pkg wide" onClick={() => buy({ kind: 'slot' }, 'slot')} disabled={!!busy}>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <div className="row-icon"><IRadar size={18} /></div>
          <div>
            <div style={{ fontWeight: 700 }}>{t('shop.nextSlot')} #{s.slots_total + 1}</div>
            <div className="pp">{t('monitor.slotsUsed', { used: me.monitors_used, total: s.slots_total })}</div>
          </div>
        </div>
        <div className="p">{busy === 'slot' ? <span className="spinner" /> : t('common.stars', { n: s.next_slot_price })}</div>
      </button>
      <p className="hint" style={{ margin: '-6px 4px 0' }}>{t('shop.slotsHint')}</p>

      <Notice>{t('shop.freeNote', { n: s.free_requests })}</Notice>
    </div>
  );
}
