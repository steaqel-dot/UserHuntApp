import { useFavorites } from '../api/hooks';
import { IHeart } from '../components/Icons';
import { UsernameRow } from '../components/username';
import { Empty, ErrorState, Loading } from '../components/ui';
import { useT } from '../i18n';

export default function Favorites() {
  const { t } = useT();
  const fav = useFavorites();
  return (
    <div className="page">
      <h1 className="page-title">{t('profile.favorites')}</h1>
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
