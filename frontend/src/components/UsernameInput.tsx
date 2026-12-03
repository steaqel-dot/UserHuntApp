import { useState } from 'react';
import { useT, type TKey } from '../i18n';
import { normalizeUsername, usernameIssue } from '../lib/format';
import { Button } from './ui';

export function UsernameCheckForm({ onSubmit, pending, autoFocus }: { onSubmit: (u: string) => void; pending: boolean; autoFocus?: boolean }) {
  const { t } = useT();
  const [raw, setRaw] = useState('');
  const u = normalizeUsername(raw);
  const issue = u ? usernameIssue(u) : null;
  const showIssue = u.length > 0 && issue && !(issue === 'short' && u.length < 4 && document.activeElement?.tagName === 'INPUT');

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (u && !issue) onSubmit(u);
      }}
      style={{ display: 'flex', flexDirection: 'column', gap: 8 }}
    >
      <div className="input-row">
        <div className="input-at">
          <input
            className={`input ${showIssue ? 'invalid' : ''}`}
            value={raw}
            onChange={(e) => setRaw(e.target.value)}
            placeholder={t('home.quickPlaceholder')}
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            autoFocus={autoFocus}
            enterKeyHint="search"
            maxLength={40}
          />
        </div>
        <Button type="submit" loading={pending} disabled={!u || !!issue}>
          {t('home.check')}
        </Button>
      </div>
      {showIssue ? <div className="hint error">{t(`search.invalid.${issue}` as TKey)}</div> : <div className="hint">{t('home.cost')}</div>}
    </form>
  );
}
