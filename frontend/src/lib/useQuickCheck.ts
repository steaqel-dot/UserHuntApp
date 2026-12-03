import { useNavigate } from 'react-router-dom';
import { useCheck } from '../api/hooks';
import { ApiError } from '../api/client';
import { useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { haptic } from './telegram';

/** Manual check: charges 1 request on the server (refunded automatically on technical error). */
export function useQuickCheck() {
  const check = useCheck();
  const nav = useNavigate();
  const toast = useToast();
  const errText = useErrorText();
  const { t } = useT();

  const run = async (username: string) => {
    haptic.tap();
    try {
      const r = await check.mutateAsync(username);
      if (!r.charged) toast(t('statusHint.error'), 'error');
      nav(`/u/${r.card.username}`);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'INSUFFICIENT_BALANCE') {
        toast(t('err.INSUFFICIENT_BALANCE'), 'error');
        nav('/shop');
        return;
      }
      toast(errText(e), 'error');
    }
  };
  return { run, pending: check.isPending };
}
