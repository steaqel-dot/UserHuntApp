// Thin typed wrapper over the official telegram-web-app.js (loaded in index.html).
// Only the parts UserHunt actually uses are typed.

type InvoiceStatus = 'paid' | 'cancelled' | 'failed' | 'pending';

interface TgBackButton {
  show(): void;
  hide(): void;
  onClick(cb: () => void): void;
  offClick(cb: () => void): void;
}

interface Insets {
  top: number;
  bottom: number;
  left: number;
  right: number;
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
  requestFullscreen?(): void;
  isFullscreen?: boolean;
  lockOrientation?(): void;
  viewportHeight?: number;
  viewportStableHeight?: number;
  safeAreaInset?: Insets;
  contentSafeAreaInset?: Insets;
  onEvent?(event: string, cb: () => void): void;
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

const MOBILE = ['ios', 'android', 'android_x'];

/** True on phones/tablets, where the app opens in fullscreen. */
export const isMobile = Boolean(tg && MOBILE.includes(tg.platform));

/**
 * Publishes Telegram's safe areas as CSS variables. In fullscreen the status bar (safeAreaInset)
 * and Telegram's own close/menu controls (contentSafeAreaInset) overlap the page, so content is
 * padded by their sum. Outside fullscreen both are 0 and CSS falls back to env(safe-area-inset-*).
 */
function applyViewport() {
  if (!tg) return;
  const s = tg.safeAreaInset ?? { top: 0, bottom: 0, left: 0, right: 0 };
  const c = tg.contentSafeAreaInset ?? { top: 0, bottom: 0, left: 0, right: 0 };
  const st = document.documentElement.style;
  st.setProperty('--tg-top', `${(s.top || 0) + (c.top || 0)}px`);
  st.setProperty('--tg-bottom', `${(s.bottom || 0) + (c.bottom || 0)}px`);
  st.setProperty('--tg-left', `${(s.left || 0) + (c.left || 0)}px`);
  st.setProperty('--tg-right', `${(s.right || 0) + (c.right || 0)}px`);
  if (tg.viewportStableHeight) st.setProperty('--app-h', `${tg.viewportStableHeight}px`);
  document.documentElement.classList.toggle('fullscreen', Boolean(tg.isFullscreen));
}

/** Hides the tab bar while the on-screen keyboard is open, so it does not cover inputs. */
function trackKeyboard() {
  const isField = (el: EventTarget | null) =>
    el instanceof HTMLElement && (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && !['checkbox', 'radio', 'range'].includes((el as HTMLInputElement).type)));
  document.addEventListener('focusin', (e) => {
    if (isField(e.target)) document.documentElement.classList.add('kb');
  });
  document.addEventListener('focusout', (e) => {
    if (isField(e.target)) document.documentElement.classList.remove('kb');
  });
}

export function initTelegram() {
  if (isMobile) trackKeyboard();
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
  if (tg.isVersionAtLeast('8.0')) {
    for (const ev of ['safeAreaChanged', 'contentSafeAreaChanged', 'fullscreenChanged', 'viewportChanged']) tg.onEvent?.(ev, applyViewport);
    // Fullscreen only on phones/tablets; on desktop it would cover the whole monitor.
    if (isMobile && !tg.isFullscreen) {
      try {
        tg.requestFullscreen?.();
      } catch {
        /* not supported on this client: stays expanded */
      }
    }
  }
  applyViewport();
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
