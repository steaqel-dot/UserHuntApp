import { useNavigate, useParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { useAddMonitors, useCard, usePrepareShare, useRemoveMonitor, useToggleFavorite } from '../api/hooks';
import { IBell, IExternal, IHeart, IRefresh, IShare } from '../components/Icons';
import { KindBadge, RareScore, StatusBadge } from '../components/username';
import { Button, ErrorState, Loading, Notice, useErrorText, useToast } from '../components/ui';
import { useT, type TKey } from '../i18n';
import { dateTime, normalizeUsername, relTime, ton } from '../lib/format';
import { canShareMessage, copyText, haptic, miniAppLink, openTelegramLink, shareMessage, tg } from '../lib/telegram';
import { useQuickCheck } from '../lib/useQuickCheck';
import { useCheckPrice } from '../lib/usePurchase';

export default function UsernamePage() {
  const { username: raw = '' } = useParams();
  const username = normalizeUsername(raw);
  const { t, lang } = useT();
  const checkPrice = useCheckPrice();
  const nav = useNavigate();
  const card = useCard(username);
  const fav = useToggleFavorite();
  const addMon = useAddMonitors();
  const rmMon = useRemoveMonitor();
  const share = usePrepareShare();
  const quick = useQuickCheck();
  const toast = useToast();
  const errText = useErrorText();

  if (card.isPending)
    return (
      <div className="page">
        <div className="skeleton" style={{ height: 260, borderRadius: 22 }} />
        <Loading rows={2} />
      </div>
    );
  if (card.isError)
    return (
      <div className="page">
        <ErrorState error={card.error} onRetry={() => card.refetch()} />
      </div>
    );
  const c = card.data;

  async function toggleFav() {
    haptic.tap();
    try {
      await fav.mutateAsync({ username: c.username, on: !c.is_favorite });
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  async function toggleMonitor() {
    haptic.tap();
    try {
      if (c.is_monitored) {
        await rmMon.mutateAsync(c.username);
      } else {
        const r = await addMon.mutateAsync([c.username]);
        if (r.skipped.length) toast(t('monitor.skipped', { list: r.skipped.map((s) => '@' + s.username).join(', ') }), 'error');
        else toast(t('monitor.added', { n: 1 }), 'success');
      }
    } catch (e) {
      if (e instanceof ApiError && e.code === 'NO_FREE_SLOTS') {
        toast(t('monitor.noSlots'), 'error');
        nav('/monitor');
        return;
      }
      toast(errText(e), 'error');
    }
  }

  async function onShare() {
    haptic.tap();
    const link = miniAppLink(`u_${c.username}`);
    try {
      if (canShareMessage()) {
        const r = await share.mutateAsync(c.username);
        await shareMessage(r.prepared_message_id);
        return;
      }
    } catch (e) {
      toast(errText(e), 'error');
    }
    // Older Telegram clients: native share link with text.
    const text = `@${c.username} — Rare Score ${c.rare_score}/100 · UserHunt`;
    openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`);
  }

  const status = c.status;

  return (
    <div className="page">
      <div className="hero">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
          <div style={{ minWidth: 0 }}>
            <div className="hero-name">
              <span className="at">@</span>
              {c.username}
            </div>
            <div className="u-meta" style={{ marginTop: 8 }}>
              <StatusBadge status={status} />
              <KindBadge collectible={c.collectible} />
            </div>
          </div>
          <div style={{ textAlign: 'center' }}>
            <RareScore value={c.rare_score} size="lg" />
            <div className="hint" style={{ marginTop: 4, fontSize: 11 }}>
              {t('card.rareScore')}
            </div>
          </div>
        </div>

        {status && <p className="hint">{t(`statusHint.${status}` as TKey)}</p>}

        <dl className="kv">
          <dt>{t('card.lastCheck')}</dt>
          <dd>{c.checked_at ? `${relTime(c.checked_at, lang)}` : t('common.never')}</dd>
          {c.checked_at && (
            <>
              <dt />
              <dd className="muted" style={{ fontWeight: 400, fontSize: 12, marginTop: -8 }}>
                {dateTime(c.checked_at, lang)}
              </dd>
            </>
          )}
          {c.fragment?.price_ton && (
            <>
              <dt>{t('card.price')}</dt>
              <dd>{ton(c.fragment.price_ton, lang)}</dd>
            </>
          )}
          {c.fragment?.ends_at && (
            <>
              <dt>{t('card.auctionEnds')}</dt>
              <dd>{dateTime(c.fragment.ends_at, lang)}</dd>
            </>
          )}
        </dl>

        <div className="actions-grid">
          <button className={`action ${c.is_favorite ? 'on' : ''}`} onClick={toggleFav} disabled={fav.isPending}>
            <IHeart size={22} fill={c.is_favorite ? 'currentColor' : 'none'} />
            {t(c.is_favorite ? 'card.unfavorite' : 'card.favorite')}
          </button>
          <button className={`action ${c.is_monitored ? 'on' : ''}`} onClick={toggleMonitor} disabled={addMon.isPending || rmMon.isPending}>
            <IBell size={22} fill={c.is_monitored ? 'currentColor' : 'none'} />
            {t(c.is_monitored ? 'card.unmonitor' : 'card.monitor')}
          </button>
          <button className="action" onClick={onShare} disabled={share.isPending}>
            <IShare size={22} />
            {t('card.share')}
          </button>
        </div>
      </div>

      {status === 'free' && (
        <>
          <Notice>{t('card.takeHint', { u: c.username })}</Notice>
          <Button
            variant="secondary"
            block
            onClick={async () => {
              await copyText(c.username);
              toast(t('common.copied'), 'success');
            }}
          >
            {t('card.takeIt')}
          </Button>
        </>
      )}

      {c.fragment && (
        <Button variant="secondary" block onClick={() => (tg?.openLink ? tg.openLink(c.fragment!.url) : window.open(c.fragment!.url, '_blank'))}>
          <IExternal size={18} /> {t('card.openFragment')}
        </Button>
      )}

      <Button block loading={quick.pending} onClick={() => quick.run(c.username)}>
        <IRefresh size={18} /> {t(c.checked_at ? 'card.recheck' : 'card.check', { p: checkPrice })}
      </Button>
    </div>
  );
}
