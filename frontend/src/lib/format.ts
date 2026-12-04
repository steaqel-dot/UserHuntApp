import type { Lang } from '../api/types';

export function relTime(iso: string | null, lang: Lang): string {
  if (!iso) return '';
  const d = new Date(iso).getTime();
  const diff = Math.round((d - Date.now()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' });
  const abs = Math.abs(diff);
  if (abs < 45) return rtf.format(diff, 'second');
  if (abs < 45 * 60) return rtf.format(Math.round(diff / 60), 'minute');
  if (abs < 22 * 3600) return rtf.format(Math.round(diff / 3600), 'hour');
  if (abs < 7 * 86400) return rtf.format(Math.round(diff / 86400), 'day');
  return dateTime(iso, lang);
}

export function dateTime(iso: string | null, lang: Lang): string {
  if (!iso) return '';
  return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(
    new Date(iso),
  );
}

export function clockTime(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(lang, { hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
}

export function num(n: number, lang: Lang) {
  return new Intl.NumberFormat(lang).format(n);
}

export function ton(v: string | null, lang: Lang) {
  if (v == null) return '';
  const n = Number(String(v).replace(/[\s,]/g, ''));
  if (!Number.isFinite(n)) return `${v} TON`;
  return `${new Intl.NumberFormat(lang, { maximumFractionDigits: 2 }).format(n)} TON`;
}

/** Local syntax rules (docs §1.2). Returns an i18n key suffix or null when valid. */
export type UsernameIssue = 'short' | 'long' | 'chars' | 'start' | 'end' | 'double';

export function normalizeUsername(raw: string) {
  return raw.trim().replace(/^@/, '').replace(/^https?:\/\/t\.me\//i, '').toLowerCase();
}

export function usernameIssue(u: string, allowCollectible = true): UsernameIssue | null {
  if (!/^[a-z0-9_]*$/.test(u)) return 'chars';
  if (u.length < (allowCollectible ? 4 : 5)) return 'short';
  if (u.length > 32) return 'long';
  if (!/^[a-z]/.test(u)) return 'start';
  if (u.endsWith('_')) return 'end';
  if (u.includes('__')) return 'double';
  return null;
}

export function splitUsernames(raw: string): string[] {
  return Array.from(
    new Set(
      raw
        .split(/[\s,;]+/)
        .map(normalizeUsername)
        .filter(Boolean),
    ),
  );
}
