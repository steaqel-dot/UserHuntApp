import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import type { Lang } from '../api/types';
import { en } from './en';
import { ru, type Dict } from './ru';
import { tg } from '../lib/telegram';

export type TKey = keyof Dict;
const dicts: Record<Lang, Dict> = { ru, en };

function plural(lang: Lang, n: number, forms: string[]) {
  if (lang === 'en') return n === 1 ? forms[0] : forms[1] ?? forms[0];
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return forms[0];
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return forms[1] ?? forms[0];
  return forms[2] ?? forms[1] ?? forms[0];
}

export function format(lang: Lang, template: string, vars: Record<string, string | number> = {}) {
  return template.replace(/\{(\w+)(\|[^}]*)?\}/g, (_m, key: string, pl?: string) => {
    const v = vars[key];
    if (pl) return plural(lang, Number(v), pl.slice(1).split('|'));
    return v === undefined ? `{${key}}` : String(v);
  });
}

interface I18n {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: TKey, vars?: Record<string, string | number>) => string;
}

const Ctx = createContext<I18n | null>(null);

export function detectLang(): Lang {
  const code = tg?.initDataUnsafe.user?.language_code ?? navigator.language;
  return code?.toLowerCase().startsWith('ru') ? 'ru' : 'en';
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLang] = useState<Lang>(detectLang);
  const t = useCallback((key: TKey, vars?: Record<string, string | number>) => format(lang, dicts[lang][key] ?? key, vars), [lang]);
  const value = useMemo(() => ({ lang, setLang, t }), [lang, t]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useT() {
  const c = useContext(Ctx);
  if (!c) throw new Error('I18nProvider missing');
  return c;
}
