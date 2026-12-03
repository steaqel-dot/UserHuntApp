import { useEffect, useState } from 'react';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import {
  useAdminMonitors,
  useAdminPayments,
  useAdminPrices,
  useAdminRefund,
  useAdminSearches,
  useAdminSessions,
  useAdminStats,
  useAdminUserAction,
  useAdminUsers,
  useSaveAdminPrices,
} from '../../api/hooks';
import type { AdminPrices, AdminUser } from '../../api/types';
import { StatusBadge } from '../../components/username';
import { Button, ErrorState, Loading, Notice, Sheet, useErrorText, useToast } from '../../components/ui';
import { useT, type TKey } from '../../i18n';
import { dateTime, num, relTime } from '../../lib/format';
import { confirmDialog } from '../../lib/telegram';

const sections = ['stats', 'users', 'payments', 'prices', 'searches', 'monitors', 'sessions'] as const;

export default function Admin() {
  const { t } = useT();
  return (
    <div className="page">
      <h1 className="page-title">{t('admin.title')}</h1>
      <div className="tabs-scroll">
        {sections.map((s) => (
          <NavLink key={s} to={`/admin/${s}`} className={({ isActive }) => `chip ${isActive ? 'on' : ''}`} style={{ display: 'inline-flex', alignItems: 'center' }}>
            {t(`admin.${s}` as TKey)}
          </NavLink>
        ))}
      </div>
      <Routes>
        <Route index element={<Navigate to="stats" replace />} />
        <Route path="stats" element={<Stats />} />
        <Route path="users" element={<Users />} />
        <Route path="payments" element={<Payments />} />
        <Route path="prices" element={<Prices />} />
        <Route path="searches" element={<Searches />} />
        <Route path="monitors" element={<Monitors />} />
        <Route path="sessions" element={<Sessions />} />
      </Routes>
    </div>
  );
}

function Stats() {
  const { t, lang } = useT();
  const q = useAdminStats();
  if (q.isPending) return <Loading rows={4} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  const items: [TKey, number][] = [
    ['admin.usersTotal', s.users_total],
    ['admin.usersToday', s.users_today],
    ['admin.active7d', s.active_7d],
    ['admin.starsTotal', s.stars_total],
    ['admin.stars30d', s.stars_30d],
    ['admin.searchesToday', s.searches_today],
    ['admin.checksToday', s.checks_today],
    ['admin.monitorsActive', s.monitors_active],
  ];
  const c = s.checker;
  return (
    <>
      <div className="stats">
        {items.map(([k, v]) => (
          <div className="stat" key={k}><div className="v">{num(v, lang)}</div><div className="l">{t(k)}</div></div>
        ))}
      </div>
      <div className="section-title">{t('admin.checker')}</div>
      {!c.checker_online && <Notice kind="err">{t('admin.checkerOffline')}</Notice>}
      <div className="card">
        <dl className="kv">
          <dt>{t('admin.sessions')}</dt>
          <dd>{c.sessions_active} / {c.sessions_cooldown} / {c.sessions_dead}</dd>
          <dt>{t('admin.capacity')}</dt>
          <dd>{num(c.capacity_per_hour, lang)}</dd>
          <dt>{t('admin.lag')}</dt>
          <dd style={{ color: c.monitor_lag_seconds > 300 ? 'var(--red)' : undefined }}>{Math.round(c.monitor_lag_seconds)} s</dd>
          <dt>{t('admin.fragmentOk')}</dt>
          <dd style={{ color: c.fragment_parser_ok == null ? undefined : c.fragment_parser_ok ? 'var(--green)' : 'var(--red)' }}>
            {c.fragment_parser_ok == null ? '—' : t(c.fragment_parser_ok ? 'admin.ok' : 'admin.broken')}
          </dd>
        </dl>
      </div>
    </>
  );
}

function Users() {
  const { t, lang } = useT();
  const [q, setQ] = useState('');
  const [debounced, setDebounced] = useState('');
  useEffect(() => {
    const h = setTimeout(() => setDebounced(q.trim()), 350);
    return () => clearTimeout(h);
  }, [q]);
  const users = useAdminUsers(debounced);
  const [sel, setSel] = useState<AdminUser | null>(null);

  return (
    <>
      <input className="input" placeholder={t('admin.searchUser')} value={q} onChange={(e) => setQ(e.target.value)} />
      {users.isPending ? (
        <Loading rows={5} />
      ) : users.isError ? (
        <ErrorState error={users.error} onRetry={() => users.refetch()} />
      ) : (
        <div className="list">
          {users.data.items.map((u) => (
            <button className="row" key={u.id} onClick={() => setSel(u)}>
              <div className="grow">
                <div className="title">
                  {u.first_name} {u.username && <span className="muted">@{u.username}</span>}
                </div>
                <div className="sub mono">
                  {u.id} · {u.balance} req · {u.monitor_slots} sl · {u.stars_spent} ⭐ · {relTime(u.last_seen_at ?? u.created_at, lang)}
                </div>
              </div>
              {u.is_blocked && <span className="badge error">{t('admin.block')}</span>}
              {u.is_admin && <span className="badge kind">admin</span>}
            </button>
          ))}
        </div>
      )}
      <UserSheet user={sel} onClose={() => setSel(null)} />
    </>
  );
}

function UserSheet({ user, onClose }: { user: AdminUser | null; onClose: () => void }) {
  const { t } = useT();
  const act = useAdminUserAction();
  const toast = useToast();
  const errText = useErrorText();
  const [reason, setReason] = useState('');
  if (!user) return null;

  async function run(action: 'block' | 'unblock' | 'balance' | 'slots') {
    let delta: number | undefined;
    if (action === 'balance' || action === 'slots') {
      const v = window.prompt(t(action === 'balance' ? 'admin.adjustPrompt' : 'admin.slotsPrompt'));
      if (v == null) return;
      delta = parseInt(v, 10);
      if (!Number.isFinite(delta) || delta === 0) return;
    }
    try {
      await act.mutateAsync({ id: user!.id, action, delta, reason: reason || undefined });
      toast(t('admin.saved'), 'success');
      onClose();
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  return (
    <Sheet open onClose={onClose} title={`${user.first_name} · ${user.id}`}>
      <dl className="kv">
        <dt>{t('common.balance')}</dt><dd>{user.balance}</dd>
        <dt>{t('monitor.slots')}</dt><dd>{user.monitor_slots}</dd>
        <dt>Stars</dt><dd>{user.stars_spent} ⭐</dd>
      </dl>
      <div className="row-gap">
        <Button variant="secondary" loading={act.isPending} onClick={() => run('balance')}>{t('admin.adjust')}</Button>
        <Button variant="secondary" loading={act.isPending} onClick={() => run('slots')}>{t('admin.addSlots')}</Button>
      </div>
      {user.is_blocked ? (
        <Button variant="secondary" block loading={act.isPending} onClick={() => run('unblock')}>{t('admin.unblock')}</Button>
      ) : (
        <>
          <input className="input" placeholder={t('admin.blockReason')} value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button variant="danger" block loading={act.isPending} onClick={() => run('block')}>{t('admin.block')}</Button>
        </>
      )}
    </Sheet>
  );
}

function Payments() {
  const { t, lang } = useT();
  const q = useAdminPayments();
  const refund = useAdminRefund();
  const toast = useToast();
  const errText = useErrorText();
  if (q.isPending) return <Loading rows={5} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <div className="list">
      {q.data.items.map((p) => (
        <div className="row" key={p.id} style={{ cursor: 'default' }}>
          <div className="grow">
            <div className="title">{p.user_name} · {p.kind === 'slot' ? t('order.slot') : t('order.requests', { n: p.quantity })}</div>
            <div className="sub">{dateTime(p.paid_at ?? p.created_at, lang)} · {t(`order.status.${p.status}` as TKey)}</div>
          </div>
          <b className="mono">{p.price_stars} ⭐</b>
          {p.status === 'paid' && (
            <Button
              size="sm"
              variant="danger"
              loading={refund.isPending && refund.variables === p.id}
              onClick={async () => {
                if (!(await confirmDialog(t('admin.refundConfirm')))) return;
                try {
                  await refund.mutateAsync(p.id);
                  toast(t('admin.saved'), 'success');
                } catch (e) {
                  toast(errText(e), 'error');
                }
              }}
            >
              {t('admin.refund')}
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}

function Prices() {
  const { t } = useT();
  const q = useAdminPrices();
  const save = useSaveAdminPrices();
  const toast = useToast();
  const errText = useErrorText();
  const [p, setP] = useState<AdminPrices | null>(null);
  useEffect(() => {
    if (q.data) setP(q.data);
  }, [q.data]);
  if (q.isPending || !p) return q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : <Loading rows={4} />;

  const numField = (k: keyof AdminPrices, label: TKey) => (
    <div className="range-row" key={k}>
      <span className="label">{t(label)}</span>
      <input className="input" style={{ width: 96, height: 40 }} type="number" min={0} value={p[k] as number} onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })} />
    </div>
  );

  return (
    <>
      <div className="section-title">{t('admin.packages')}</div>
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div className="row-gap hint"><span>{t('admin.qty')}</span><span>{t('admin.price')}</span><span style={{ flex: '0 0 40px' }} /></div>
        {p.products.map((pr, i) => (
          <div className="row-gap" key={pr.id || `new${i}`}>
            <input className="input" type="number" min={1} value={pr.quantity} onChange={(e) => setP({ ...p, products: p.products.map((x, j) => (j === i ? { ...x, quantity: Number(e.target.value) } : x)) })} />
            <input className="input" type="number" min={1} value={pr.price_stars} onChange={(e) => setP({ ...p, products: p.products.map((x, j) => (j === i ? { ...x, price_stars: Number(e.target.value) } : x)) })} />
            <button className="btn ghost icon" style={{ flex: '0 0 40px', height: 48 }} onClick={() => setP({ ...p, products: p.products.filter((_, j) => j !== i) })}>×</button>
          </div>
        ))}
        <Button variant="ghost" size="sm" onClick={() => setP({ ...p, products: [...p.products, { id: 0, kind: 'requests', quantity: 10, price_stars: 50 }] })}>
          + {t('admin.addPackage')}
        </Button>
      </div>
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="field">
          <label>{t('admin.slotPrices')}</label>
          <input
            className="input"
            value={p.slot_prices.join(', ')}
            onChange={(e) => setP({ ...p, slot_prices: e.target.value.split(/[,\s]+/).filter(Boolean).map(Number).filter((n) => Number.isFinite(n)) })}
          />
        </div>
        {numField('free_requests', 'admin.freeRequests')}
        {numField('referral_join_bonus', 'admin.refJoin')}
        {numField('referral_purchase_bonus', 'admin.refBuy')}
        {numField('search_target_default', 'admin.searchTarget')}
        {numField('search_max_checks', 'admin.searchMax')}
      </div>
      <Button
        block
        loading={save.isPending}
        onClick={async () => {
          try {
            await save.mutateAsync(p);
            toast(t('admin.saved'), 'success');
          } catch (e) {
            toast(errText(e), 'error');
          }
        }}
      >
        {t('common.save')}
      </Button>
    </>
  );
}

function Searches() {
  const { t, lang } = useT();
  const q = useAdminSearches();
  if (q.isPending) return <Loading rows={5} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <div className="list">
      {q.data.items.map((j) => (
        <div className="row" key={j.id} style={{ cursor: 'default' }}>
          <div className="grow">
            <div className="title">{j.user_name} · {t(j.mode === 'generator' ? 'job.generator' : 'job.auto')}</div>
            <div className="sub mono">
              {t(`job.status.${j.status}` as TKey)} · {j.checked}/{j.max_checks} · {j.found}/{j.target} · {relTime(j.created_at, lang)}
            </div>
            {j.error && <div className="hint error">{j.error}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

function Monitors() {
  const { lang } = useT();
  const q = useAdminMonitors();
  if (q.isPending) return <Loading rows={5} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <div className="list">
      {q.data.items.map((m) => (
        <div className="row" key={m.id} style={{ cursor: 'default' }}>
          <div className="grow">
            <div className="title">@{m.username} <span className="muted">· {m.user_name}</span></div>
            <div className="u-meta">
              <StatusBadge status={m.last_status} />
              <span className="muted">{relTime(m.last_checked_at, lang)}</span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function Sessions() {
  const { t, lang } = useT();
  const q = useAdminSessions();
  if (q.isPending) return <Loading rows={3} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <>
      <Notice>{t('admin.sessionsHint')}</Notice>
      <div className="list">
        {q.data.map((s) => (
          <div className="row" key={s.id} style={{ cursor: 'default' }}>
            <div className="grow">
              <div className="title mono">{s.phone_masked}</div>
              <div className="sub mono">
                {s.checks_today} today · {relTime(s.last_used_at, lang)}
                {s.cooldown_until && ` · FloodWait → ${dateTime(s.cooldown_until, lang)}`}
              </div>
              {s.last_error && <div className="hint error">{s.last_error}</div>}
            </div>
            <span className={`badge ${s.status === 'active' ? 'free' : s.status === 'cooldown' ? 'fragment_unknown' : 'error'}`}>{s.status}</span>
          </div>
        ))}
      </div>
    </>
  );
}
