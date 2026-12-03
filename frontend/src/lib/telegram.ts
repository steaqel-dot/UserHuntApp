// Thin typed wrapper over the official telegram-web-app.js (loaded in index.html).
// Only the parts UserHunt actually uses are typed.

type InvoiceStatus = 'paid' | 'cancelled' | 'failed' | 'pending';

interface TgBackButton {
  show(): void;
  hide(): void;
  onClick(cb: () => void): void;
  offClick(cb: () => void): void;
}

interface TgWebApp {
  initData: string;
  initDataUnsafe: {
    user?: { id: number; first_name: string; last_name?: string; username?: string; language_code?: string; photo_url?: string };
    start_param?: string;
  };
  version: string;
  platform: string;
  ready(): void;
  expand(): void;
  close(): void;
  isVersionAtLeast(v: string): boolean;
  setHeaderColor(c: string): void;
  setBackgroundColor(c: string): void;
  setBottomBarColor?(c: string): void;
  disableVerticalSwipes?(): void;
  BackButton: TgBackButton;
  HapticFeedback: {
    impactOccurred(s: 'light' | 'medium' | 'heavy' | 'rigid' | 'soft'): void;
    notificationOccurred(t: 'error' | 'success' | 'warning'): void;
    selectionChanged(): void;
  };
  openInvoice(url: string, cb?: (status: InvoiceStatus) => void): void;
  openTelegramLink(url: string): void;
  openLink(url: string, opts?: { try_instant_view?: boolean }): void;
  showAlert(msg: string, cb?: () => void): void;
  showConfirm(msg: string, cb?: (ok: boolean) => void): void;
  requestWriteAccess?(cb?: (granted: boolean) => void): void;
  shareMessage?(msgId: string, cb?: (sent: boolean) => void): void;
  shareToStory?(mediaUrl: string, params?: { text?: string; widget_link?: { url: string; name?: string } }): void;
}

declare global {
  interface Window {
    Telegram?: { WebApp: TgWebApp };
  }
}

export const tg: TgWebApp | undefined = typeof window !== 'undefined' ? window.Telegram?.WebApp : undefined;

/** True when running inside Telegram with signed initData. */
export const insideTelegram = Boolean(tg && tg.initData);

export function initTelegram() {
  if (!tg) return;
  tg.ready();
  tg.expand();
  try {
    tg.setHeaderColor('#FFFFFF');
    tg.setBackgroundColor('#FFFFFF');
    tg.setBottomBarColor?.('#FFFFFF');
    if (tg.isVersionAtLeast('7.7')) tg.disableVerticalSwipes?.();
  } catch {
    /* older clients: ignore cosmetic failures */
  }
}

export const haptic = {
  tap: () => tg?.HapticFeedback?.impactOccurred('light'),
  success: () => tg?.HapticFeedback?.notificationOccurred('success'),
  error: () => tg?.HapticFeedback?.notificationOccurred('error'),
  select: () => tg?.HapticFeedback?.selectionChanged(),
};

export function openInvoice(url: string): Promise<InvoiceStatus> {
  return new Promise((resolve) => {
    if (!tg?.openInvoice) {
      // Outside Telegram the invoice link still works in the Telegram app.
      window.open(url, '_blank');
      resolve('pending');
      return;
    }
    tg.openInvoice(url, resolve);
  });
}

export function requestWriteAccess(): Promise<boolean> {
  return new Promise((resolve) => {
    if (!tg?.requestWriteAccess || !tg.isVersionAtLeast('6.9')) return resolve(false);
    tg.requestWriteAccess(resolve);
  });
}

export function shareMessage(id: string): Promise<boolean> {
  return new Promise((resolve) => {
    if (!tg?.shareMessage || !tg.isVersionAtLeast('8.0')) return resolve(false);
    tg.shareMessage(id, resolve);
  });
}

export const canShareMessage = () => Boolean(tg?.shareMessage && tg.isVersionAtLeast('8.0'));

export function openTelegramLink(url: string) {
  if (tg?.openTelegramLink) tg.openTelegramLink(url);
  else window.open(url, '_blank');
}

export function confirmDialog(msg: string): Promise<boolean> {
  return new Promise((resolve) => {
    if (tg?.showConfirm && tg.isVersionAtLeast('6.2')) tg.showConfirm(msg, (ok) => resolve(ok));
    else resolve(window.confirm(msg));
  });
}

export let BOT_USERNAME = (import.meta.env.VITE_BOT_USERNAME as string | undefined) || 'UserHuntApp';
let APP_SHORT = (import.meta.env.VITE_APP_SHORT_NAME as string | undefined) || '';

/** The server is the source of truth for the bot username (set from /api/me). */
export function setAppLinks(bot: string, short: string) {
  if (bot) BOT_USERNAME = bot;
  APP_SHORT = short;
}

export function miniAppLink(startParam?: string) {
  const base = `https://t.me/${BOT_USERNAME}${APP_SHORT ? '/' + APP_SHORT : ''}`;
  return startParam ? `${base}?startapp=${encodeURIComponent(startParam)}` : base;
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  }
}
