import { useReferrals } from '../api/hooks';
import { ICopy, IGift, IShare } from '../components/Icons';
import { Button, ErrorState, Loading, useToast } from '../components/ui';
import { useT } from '../i18n';
import { relTime } from '../lib/format';
import { copyText, miniAppLink, openTelegramLink } from '../lib/telegram';

export default function Referrals() {
  const { t, lang } = useT();
  const ref = useReferrals();
  const toast = useToast();

  if (ref.isPending) return <div className="page"><Loading rows={4} /></div>;
  if (ref.isError) return <div className="page"><ErrorState error={ref.error} onRetry={() => ref.refetch()} /></div>;
  const r = ref.data;
  const link = miniAppLink(`ref_${r.link_code}`);

  return (
    <div className="page">
      <div className="hero" style={{ alignItems: 'center', textAlign: 'center' }}>
        <div className="row-icon" style={{ width: 56, height: 56, borderRadius: 18 }}><IGift size={28} /></div>
        <h1 className="page-title" style={{ fontSize: 22 }}>{t('ref.title')}</h1>
        <p className="page-sub" style={{ marginTop: -8 }}>{t('ref.subtitle', { join: r.bonus_join, buy: r.bonus_purchase })}</p>
        <div className="field" style={{ width: '100%' }}>
          <span className="label" style={{ textAlign: 'left' }}>{t('ref.link')}</span>
          <div className="input-row">
            <input className="input mono" value={link} readOnly onFocus={(e) => e.target.select()} style={{ fontSize: 13 }} />
            <button
              className="btn secondary icon"
              style={{ height: 48, width: 48 }}
              aria-label={t('common.copy')}
              onClick={async () => toast((await copyText(link)) ? t('common.copied') : t('err.generic'), 'success')}
            >
              <ICopy size={18} />
            </button>
          </div>
        </div>
        <Button
          block
          onClick={() => openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(t('ref.shareText'))}`)}
        >
          <IShare size={18} /> {t('ref.share')}
        </Button>
      </div>

      <div className="stats" style={{ gridTemplateColumns: '1fr 1fr 1fr' }}>
        <div className="stat"><div className="v">{r.invited}</div><div className="l">{t('ref.invited')}</div></div>
        <div className="stat"><div className="v">{r.purchased}</div><div className="l">{t('ref.purchased')}</div></div>
        <div className="stat"><div className="v">+{r.earned}</div><div className="l">{t('ref.earned')}</div></div>
      </div>

      {r.recent.length > 0 && (
        <>
          <div className="section-title">{t('ref.recent')}</div>
          <div className="list">
            {r.recent.map((f, i) => (
              <div className="row" key={i} style={{ cursor: 'default' }}>
                <div className="avatar" style={{ width: 34, height: 34, fontSize: 14 }}>{f.first_name.slice(0, 1)}</div>
                <div className="grow">
                  <div className="title">{f.first_name}</div>
                  <div className="sub">{relTime(f.joined_at, lang)}</div>
                </div>
                {f.purchased && <span className="badge free">{t('ref.boughtYes')}</span>}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
