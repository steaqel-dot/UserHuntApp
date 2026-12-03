import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../api/client';
import { useAddMonitors, useEnableNotifications, useMonitors, useRemoveMonitor } from '../api/hooks';
import type { Monitor as M } from '../api/types';
import { IBell, IPlus, IRadar, ITrash } from '../components/Icons';
import { RareScore, StatusBadge } from '../components/username';
import { Button, Empty, ErrorState, Loading, Notice, Sheet, useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { relTime, splitUsernames, ton, usernameIssue } from '../lib/format';
import { confirmDialog, haptic, requestWriteAccess } from '../lib/telegram';
import { usePurchase } from '../lib/usePurchase';

function MonitorRow({ m, onRemove }: { m: M; onRemove: () => void }) {
  const { t, lang } = useT();
  const nav = useNavigate();
  return (
    <div className="row u-row" onClick={() => nav(`/u/${m.username}`)}>
      <RareScore value={m.rare_score} />
      <div className="grow">
        <div className="title u-name"><span className="u-at">@</span>{m.username}</div>
        <div className="u-meta">
          <StatusBadge status={m.last_status} />
          {m.fragment_price_ton && <span className="muted">{ton(m.fragment_price_ton, lang)}</span>}
          <span className="muted">
            {m.last_checked_at ? t('monitor.lastChecked', { time: relTime(m.last_checked_at, lang) }) : t('monitor.pending')}
          </span>
        </div>
      </div>
      <button
        className="btn ghost icon"
        aria-label={t('common.delete')}
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
      >
        <ITrash size={18} />
      </button>
    </div>
  );
}

export default function Monitor() {
  const { t } = useT();
  const list = useMonitors();
  const add = useAddMonitors();
  const rm = useRemoveMonitor();
  const notify = useEnableNotifications();
  const { buy, busy } = usePurchase();
  const toast = useToast();
  const errText = useErrorText();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');

  const names = splitUsernames(text);
  const bad = names.filter((n) => usernameIssue(n));
  const good = names.filter((n) => !usernameIssue(n));

  async function submit() {
    try {
      const r = await add.mutateAsync(good);
      if (r.added.length) toast(t('monitor.added', { n: r.added.length }), 'success');
      if (r.skipped.length) {
        const reasons = r.skipped.map((s) => `@${s.username}`).join(', ');
        toast(t('monitor.skipped', { list: reasons }), 'error');
      }
      setText('');
      setOpen(false);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'NO_FREE_SLOTS') toast(t('monitor.noSlots'), 'error');
      else toast(errText(e), 'error');
    }
  }

  async function enableNotify() {
    const granted = await requestWriteAccess();
    // The server re-checks by sending a test message; if the user blocked the bot it stays disabled.
    try {
      await notify.mutateAsync();
    } catch (e) {
      toast(errText(e), 'error');
    }
    if (!granted) haptic.error();
  }

  async function remove(username: string) {
    if (!(await confirmDialog(`${t('monitor.remove')}\n@${username}`))) return;
    try {
      await rm.mutateAsync(username);
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  if (list.isPending) return <div className="page"><h1 className="page-title">{t('monitor.title')}</h1><Loading rows={3} /></div>;
  if (list.isError) return <div className="page"><ErrorState error={list.error} onRetry={() => list.refetch()} /></div>;
  const d = list.data;
  const free = d.slots_total - d.slots_used;

  return (
    <div className="page">
      <div>
        <h1 className="page-title">{t('monitor.title')}</h1>
        <p className="page-sub">{t('monitor.subtitle')}</p>
      </div>

      {!d.can_notify && (
        <div className="card tinted" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Notice kind="warn">{t('monitor.notifyOff')}</Notice>
          <Button variant="secondary" loading={notify.isPending} onClick={enableNotify}>
            <IBell size={18} /> {t('monitor.notifyOn')}
          </Button>
        </div>
      )}

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="range-row">
          <span className="label">{t('monitor.slots')}</span>
          <b className="mono">{t('monitor.slotsUsed', { used: d.slots_used, total: d.slots_total })}</b>
        </div>
        <div className="progress"><i style={{ width: `${d.slots_total ? (d.slots_used / d.slots_total) * 100 : 0}%` }} /></div>
        <div className="row-gap">
          <Button onClick={() => setOpen(true)} disabled={free <= 0}>
            <IPlus size={18} /> {t('monitor.add')}
          </Button>
          <Button variant="secondary" loading={busy === 'slot'} onClick={() => buy({ kind: 'slot' }, 'slot')}>
            {t('monitor.buySlot', { price: d.next_slot_price })}
          </Button>
        </div>
        <div className="hint center">{t('monitor.slotForever')}</div>
      </div>

      {d.items.length === 0 ? (
        <div className="card tinted"><Empty icon={<IRadar size={24} />} text={t('monitor.empty')} /></div>
      ) : (
        <div className="list">
          {d.items.map((m) => <MonitorRow key={m.id} m={m} onRemove={() => remove(m.username)} />)}
        </div>
      )}

      <Sheet open={open} onClose={() => setOpen(false)} title={t('monitor.add')}>
        <textarea
          className="input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t('monitor.addPlaceholder')}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          autoFocus
        />
        <div className="hint">{t('monitor.addHint')}</div>
        {good.length > free && <Notice kind="warn">{t('monitor.noSlots')}</Notice>}
        {bad.length > 0 && <div className="hint error">{t('err.INVALID_USERNAME')}: {bad.map((b) => '@' + b).join(', ')}</div>}
        <div className="hint mono">{t('monitor.slotsUsed', { used: d.slots_used + Math.min(good.length, free), total: d.slots_total })}</div>
        <Button block loading={add.isPending} disabled={good.length === 0 || free <= 0} onClick={submit}>
          {t('monitor.add')} {good.length > 0 ? `· ${Math.min(good.length, free)}` : ''}
        </Button>
      </Sheet>
    </div>
  );
}
