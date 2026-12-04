import { useFavorites } from '../api/hooks';
import { IHeart } from '../components/Icons';
import { UsernameRow } from '../components/username';
import { Empty, ErrorState, Loading } from '../components/ui';
import { useT } from '../i18n';
import { Fan } from './Tools';

export default function Favorites() {
  const { t } = useT();
  const fav = useFavorites();
  const items = fav.data?.items ?? [];
  const count = items.length;
  const names = items.slice(0, 3).map((c, i) => `@${c.username}${i === 0 ? ' ♥' : ''}`);
  return (
    <div className="page">
      <div className="hero2 pink">
        {names.length > 0 && <Fan items={names} tone="pink" />}
        <span className="tc-k">{t('profile.favorites')}</span>
        <div className="big2">{count ? t('tools.names', { n: count }) : t('tools.noFav')}</div>
        <p>{t('fav.heroText')}</p>
      </div>
      {fav.isPending ? (
        <Loading rows={4} />
      ) : fav.isError ? (
        <ErrorState error={fav.error} onRetry={() => fav.refetch()} />
      ) : fav.data.items.length === 0 ? (
        <Empty icon={<IHeart size={24} />} text={t('common.empty')} />
      ) : (
        <div className="list">{fav.data.items.map((c) => <UsernameRow key={c.username} card={c} />)}</div>
      )}
    </div>
  );
}
