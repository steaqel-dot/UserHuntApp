import { Fragment, useEffect, useRef, useState } from 'react';
import { NavLink, Navigate, Route, Routes, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, newIdempotencyKey } from '../../api/client';
import {
  useAdminGrant,
  useAdminMonitors,
  useAdminPayHealth,
  useAdminPayments,
  useAdminReconcile,
  useAdminPrices,
  useAdminRefund,
  useAdminSearches,
  useAdminSessions,
  useAdminStats,
  useAdminSupport,
  useAdminSupportAnswer,
  useAdminSupportThread,
  useAdminUserAction,
  useAdminUsers,
  useRemoveSession,
  useSaveAdminPrices,
  useSessionLogin,
} from '../../api/hooks';
import type { AdminGrantResult, AdminPrices, AdminUser, SearchMetrics } from '../../api/types';
import { IChevron, IPlus, ITrash, IX } from '../../components/Icons';
import { Chat } from '../../components/Chat';
import { StatusBadge } from '../../components/username';
import { Button, ErrorState, Loading, Notice, Seg, Sheet, Switch, useErrorText, useToast } from '../../components/ui';
import { useT, type TKey } from '../../i18n';
import { dateTime, num, relTime } from '../../lib/format';
import { confirmDialog, haptic } from '../../lib/telegram';

const sections = ['stats', 'support', 'grant', 'users', 'payments', 'prices', 'searches', 'monitors', 'sessions'] as const;

export default function Admin() {
  const { t } = useT();
  const unread = useAdminStats().data?.support_unread ?? 0;
  return (
    <div className="page">
      <h1 className="page-title">{t('admin.title')}</h1>
      <div className="tabs-scroll">
        {sections.map((s) => (
          <NavLink
            key={s}
            to={`/admin/${s}`}
            className={({ isActive }) => `chip ${isActive ? 'on' : ''}`}
            style={{ display: 'inline-flex', alignItems: 'center' }}
          >
            {t(`admin.${s}` as TKey)}
            {s === 'support' && unread > 0 && <span className="chip-badge">{unread}</span>}
          </NavLink>
        ))}
      </div>
      <Routes>
        <Route index element={<Navigate to="stats" replace />} />
        <Route path="stats" element={<Stats />} />
        <Route path="support" element={<SupportList />} />
        <Route path="support/:uid" element={<SupportThreadView />} />
        <Route path="grant" element={<Grant />} />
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

function SupportList() {
  const { t, lang } = useT();
  const nav = useNavigate();
  const q = useAdminSupport();
  if (q.isPending) return <Loading rows={4} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data.items.length) return <Notice>{t('admin.supportEmpty')}</Notice>;
  return (
    <div className="list">
      {q.data.items.map((th) => (
        <button key={th.user.id} className="row" onClick={() => nav(`/admin/support/${th.user.id}`)}>
          <div className="row-icon">{(th.user.first_name || '?').slice(0, 1).toUpperCase()}</div>
          <div className="grow">
            <div className="title">
              {th.user.first_name || th.user.id}
              {th.user.username ? <span className="muted"> @{th.user.username}</span> : null}
            </div>
            <div className="sub" style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {th.last.from_admin ? t('admin.supportYou') : ''}
              {th.last.text} · {relTime(th.last.created_at, lang)}
            </div>
          </div>
          {th.unread > 0 && <span className="chip-badge">{th.unread}</span>}
          <IChevron className="chev" size={18} />
        </button>
      ))}
    </div>
  );
}

function SupportThreadView() {
  const { uid } = useParams();
  const id = Number(uid);
  const q = useAdminSupportThread(id);
  const answer = useAdminSupportAnswer(id);
  const toast = useToast();
  const errText = useErrorText();
  const qc = useQueryClient();
  useEffect(() => {
    if (q.isSuccess) qc.invalidateQueries({ queryKey: ['admin', 'stats'] }); // the thread is read now
  }, [q.isSuccess, qc]);
  if (q.isPending) return <Loading rows={3} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const u = q.data.user;
  return (
    <>
      <div className="card sup-peer">
        <b>{u.first_name || u.id}</b>
        <span className="muted">
          {u.username ? `@${u.username} · ` : ''}ID {u.id}
        </span>
      </div>
      <Chat
        adminView
        items={q.data.items}
        peerName={u.first_name || String(u.id)}
        sending={answer.isPending}
        onSend={(v) =>
          answer
            .mutateAsync(v)
            .then(() => q.refetch())
            .catch((e) => {
              toast(errText(e), 'error');
              throw e;
            })
        }
      />
    </>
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
          <div className="stat" key={k}>
            <div className="v">{num(v, lang)}</div>
            <div className="l">{t(k)}</div>
          </div>
        ))}
      </div>
      <div className="section-title">{t('admin.checker')}</div>
      {!c.checker_online && <Notice kind="err">{t('admin.checkerOffline')}</Notice>}
      <div className="card">
        <dl className="kv">
          <dt>{t('admin.sessions')}</dt>
          <dd>
            {c.sessions_active} / {c.sessions_cooldown} / {c.sessions_dead}
          </dd>
          <dt>{t('admin.capacity')}</dt>
          <dd>{num(c.capacity_per_hour, lang)}</dd>
          <dt>{t('admin.lag')}</dt>
          <dd style={{ color: c.monitor_lag_seconds > 300 ? 'var(--red)' : undefined }}>{Math.round(c.monitor_lag_seconds)} s</dd>
          <dt>{t('admin.fragmentOk')}</dt>
          <dd style={{ color: c.fragment_parser_ok == null ? undefined : c.fragment_parser_ok ? 'var(--green)' : 'var(--red)' }}>
            {c.fragment_parser_ok == null ? '—' : t(c.fragment_parser_ok ? 'admin.ok' : 'admin.broken')}
          </dd>
          {c.queue && (
            <>
              <dt>{t('admin.queue')}</dt>
              <dd>
                {c.queue.manual} / {c.queue.monitor} / {c.queue.search}
              </dd>
              <dt>{t('admin.flows')}</dt>
              <dd>{c.queue.search_flows}</dd>
            </>
          )}
          {c.fragment_lots != null && (
            <>
              <dt>{t('admin.lots')}</dt>
              <dd>{num(c.fragment_lots, lang)}</dd>
            </>
          )}
          {c.stock != null && (
            <>
              <dt>{t('admin.stock')}</dt>
              <dd>{num(c.stock, lang)}</dd>
            </>
          )}
        </dl>
      </div>
      {c.search && (
        <>
          <div className="section-title">{t('admin.engine')}</div>
          <div className="card">
            <dl className="kv">
              <dt />
              <dd className="muted">
                {t('admin.engineHour')} · {t('admin.engineDay')}
              </dd>
              {(
                [
                  ['admin.namesPerMin', (m: SearchMetrics) => m.per_minute],
                  ['admin.viaAccount', (m: SearchMetrics) => `${num(m.src_mtproto, lang)}${m.mtproto_share != null ? ` (${Math.round(m.mtproto_share * 100)}%)` : ''}`],
                  ['admin.viaTme', (m: SearchMetrics) => num(m.src_tme, lang)],
                  ['admin.viaFragment', (m: SearchMetrics) => num(m.src_fragment, lang)],
                  ['admin.skipped', (m: SearchMetrics) => `${num(m.skip_known, lang)} / ${num(m.skip_held, lang)}`],
                  ['admin.foundCount', (m: SearchMetrics) => num(m.found, lang)],
                  ['admin.floods', (m: SearchMetrics) => `${m.flood} / ${m.errors}`],
                  ['admin.warm', (m: SearchMetrics) => `${num(m.warm_checks ?? 0, lang)} / ${num(m.warm_free ?? 0, lang)} / ${num(m.stock_used ?? 0, lang)}`],
                ] as [TKey, (m: SearchMetrics) => string | number][]
              ).map(([k, f]) => (
                <Fragment key={k}>
                  <dt>{t(k)}</dt>
                  <dd>
                    {f(c.search!.hour)} · {f(c.search!.day)}
                  </dd>
                </Fragment>
              ))}
            </dl>
          </div>
        </>
      )}
      {c.probe && c.probe.length > 0 && (
        <>
          <div className="section-title">{t('admin.probe')}</div>
          <div className="card">
            {c.probe.map((p) => (
              <div key={p.id} className="hint mono">
                {t('admin.probeRow', { id: p.id, interval: p.interval, cap: p.cap, calm: p.calm_hours, floods: p.floods })}
                {p.last_flood && <div>{t('admin.probeFlood', { interval: p.last_flood.interval, cap: p.last_flood.cap })}</div>}
                {p.suggest && <div style={{ color: 'var(--green, #2fa84f)' }}>{t('admin.probeSuggest', p.suggest)}</div>}
              </div>
            ))}
          </div>
        </>
      )}
      {c.accounts && c.accounts.length > 0 && (
        <>
          <div className="section-title">{t('admin.accounts')}</div>
          <div className="card">
            {c.accounts.map((a) => (
              <div key={a.id} className="hint mono" style={{ color: a.dead ? 'var(--red)' : a.floods_1h ? 'var(--orange, #e8a33d)' : undefined }}>
                {t('admin.accountRow', {
                  id: a.id,
                  per_hour: a.per_hour,
                  interval: a.interval,
                  tokens: a.tokens == null ? '∞' : a.tokens,
                  floods_1h: a.floods_1h,
                  latency: a.latency_ms,
                })}
                {a.cap != null && t('admin.accountToday', { today: a.checks_today ?? 0, cap: a.cap })}
                {a.probe && ' 🧪'}
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}

const PRESETS = [10, 30, 50, 100, 175, 500];

function Grant() {
  const { t } = useT();
  const grant = useAdminGrant();
  const toast = useToast();
  const errText = useErrorText();
  const [user, setUser] = useState('');
  const [mode, setMode] = useState<'give' | 'take'>('give');
  const [amount, setAmount] = useState('10');
  const [notify, setNotify] = useState(true);
  const [last, setLast] = useState<{ r: AdminGrantResult; who: string } | null>(null);
  const key = useRef(newIdempotencyKey());

  const name = user.trim().replace(/^@+/, '');
  const n = Math.min(100000, Math.max(0, parseInt(amount, 10) || 0));
  const who = /^\d+$/.test(name) ? name : `@${name}`;
  const take = mode === 'take';
  // A new key whenever the form changes; a retry of the same form reuses it and is never applied twice.
  useEffect(() => {
    key.current = newIdempotencyKey();
  }, [name, n, mode]);

  async function submit() {
    if (!(await confirmDialog(t(take ? 'admin.takeConfirm' : 'admin.grantConfirm', { n, user: who })))) return;
    try {
      const r = await grant.mutateAsync({ user: name, amount: take ? -n : n, notify: notify && !take, key: key.current });
      haptic.success();
      setLast({ r, who: r.user.username ? `@${r.user.username}` : `${r.user.first_name} · ${r.user.id}` });
      toast(t('admin.grantDone'), 'success');
      setUser('');
    } catch (e) {
      haptic.error();
      toast(errText(e), 'error');
    }
  }

  return (
    <>
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="field">
          <label>{t('admin.grantUser')}</label>
          <div className="input-at">
            <input
              className="input"
              placeholder={t('admin.grantUserPh')}
              value={user}
              onChange={(e) => setUser(e.target.value)}
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
            />
          </div>
          <span className="hint">{t('admin.grantUserHint')}</span>
        </div>
        <Seg
          value={mode}
          onChange={setMode}
          options={[
            { v: 'give', l: t('admin.grantGive') },
            { v: 'take', l: t('admin.grantTake') },
          ]}
        />
        <div className="field">
          <label>{t('admin.grantAmount')}</label>
          <div className="chips">
            {PRESETS.map((p) => (
              <button key={p} type="button" className={`chip ${n === p ? 'on' : ''}`} onClick={() => (haptic.select(), setAmount(String(p)))}>
                {p}
              </button>
            ))}
          </div>
          <input
            className="input"
            type="number"
            inputMode="numeric"
            min={1}
            max={100000}
            value={amount}
            onChange={(e) => setAmount(e.target.value.replace(/\D/g, ''))}
          />
        </div>
        {!take && <Switch checked={notify} onChange={setNotify} label={t('admin.grantNotify')} />}
        <Button variant={take ? 'danger' : 'primary'} block disabled={!name || n < 1} loading={grant.isPending} onClick={submit}>
          {t(take ? 'admin.takeBtn' : 'admin.grantBtn', { n })}
        </Button>
      </div>
      {last && (
        <Notice kind={last.r.replay ? 'warn' : undefined}>
          <div>
            <b>{t('admin.grantResult', { user: last.who, balance: last.r.user.balance })}</b>
            <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
              {last.r.replay
                ? t('admin.grantReplay')
                : last.r.applied > 0 && notify
                  ? t(last.r.notified ? 'admin.grantNotified' : 'admin.grantNotNotified')
                  : `${last.r.applied > 0 ? '+' : ''}${last.r.applied}`}
            </div>
          </div>
        </Notice>
      )}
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
                  {u.id} · {u.balance} ⭐ · {u.monitor_slots} sl · {u.stars_spent} ⭐ · {relTime(u.last_seen_at ?? u.created_at, lang)}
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
  const [delta, setDelta] = useState('');
  if (!user) return null;

  async function run(action: 'block' | 'unblock' | 'balance' | 'slots') {
    let d: number | undefined;
    if (action === 'balance' || action === 'slots') {
      d = parseInt(delta, 10);
      if (!Number.isFinite(d) || d === 0) return toast(t('err.VALIDATION'), 'error');
    }
    try {
      await act.mutateAsync({ id: user!.id, action, delta: d, reason: reason || undefined });
      setDelta('');
      toast(t('admin.saved'), 'success');
      onClose();
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  return (
    <Sheet open onClose={onClose} title={`${user.first_name} · ${user.id}`}>
      <dl className="kv">
        <dt>{t('common.balance')}</dt>
        <dd>{user.balance}</dd>
        <dt>{t('monitor.slots')}</dt>
        <dd>{user.monitor_slots}</dd>
        <dt>Stars</dt>
        <dd>{user.stars_spent} ⭐</dd>
      </dl>
      <input
        className="input"
        inputMode="numeric"
        placeholder={t('admin.amount')}
        value={delta}
        onChange={(e) => setDelta(e.target.value.replace(/[^\d-]/g, ''))}
      />
      <div className="row-gap">
        <Button variant="secondary" loading={act.isPending} onClick={() => run('balance')}>
          {t('admin.adjust')}
        </Button>
        <Button variant="secondary" loading={act.isPending} onClick={() => run('slots')}>
          {t('admin.addSlots')}
        </Button>
      </div>
      {user.is_blocked ? (
        <Button variant="secondary" block loading={act.isPending} onClick={() => run('unblock')}>
          {t('admin.unblock')}
        </Button>
      ) : (
        <>
          <input className="input" placeholder={t('admin.blockReason')} value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button variant="danger" block loading={act.isPending} onClick={() => run('block')}>
            {t('admin.block')}
          </Button>
        </>
      )}
    </Sheet>
  );
}

function PayHealthCard() {
  const { t, lang } = useT();
  const q = useAdminPayHealth();
  const rec = useAdminReconcile();
  const toast = useToast();
  const errText = useErrorText();
  const w = q.data?.webhook;
  const last = q.data?.last_reconcile;
  const polling = w?.mode === 'polling';
  // in polling mode Telegram keeps no webhook: an empty URL is expected, a leftover one would block getUpdates
  const bad = !!w && (!!w.error || (polling ? !!w.url : !w.url || !!w.last_error_message));
  return (
    <div className={`card pay-health ${bad ? 'bad' : 'ok'}`}>
      <b>{t('admin.payHealth')}</b>
      {q.isPending ? (
        <span className="muted">…</span>
      ) : (
        <>
          <span className="st">
            <i />
            {w?.error ??
              (polling
                ? w?.url
                  ? t('admin.pollingBlocked')
                  : t('admin.pollingOk')
                : !w?.url
                  ? t('admin.webhookNoUrl')
                  : w.last_error_message
                    ? `${t('admin.webhookErr')}: ${w.last_error_message}`
                    : t('admin.webhookOk'))}
          </span>
          {!polling && w?.last_error_date && <small className="muted">{dateTime(w.last_error_date, lang)}</small>}
          {!!w?.pending_update_count && <small className="muted">{t('admin.webhookPending', { n: w.pending_update_count })}</small>}
          {last && <small className="muted">{t('admin.reconcileLast', { ago: relTime(new Date(last.at * 1000).toISOString(), lang), n: last.credited })}</small>}
        </>
      )}
      <Button
        size="sm"
        loading={rec.isPending}
        onClick={() =>
          rec.mutateAsync().then(
            (r) => toast(t('admin.reconcileDone', { seen: r.transactions_seen, n: r.credited }), r.credited ? 'success' : undefined),
            (e) => toast(errText(e), 'error'),
          )
        }
      >
        {t('admin.reconcile')}
      </Button>
    </div>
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
    <>
      <PayHealthCard />
      <div className="list">
      {q.data.items.map((p) => (
        <div className="row" key={p.id} style={{ cursor: 'default' }}>
          <div className="grow">
            <div className="title">
              {p.user_name} · {p.kind === 'slot' ? t('order.slot') : t('order.requests', { n: p.quantity })}
            </div>
            <div className="sub">
              {dateTime(p.paid_at ?? p.created_at, lang)} · {t(`order.status.${p.status}` as TKey)}
            </div>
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
    </>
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
      <input
        className="input"
        style={{ width: 96, height: 40 }}
        type="number"
        min={0}
        value={p[k] as number}
        onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })}
      />
    </div>
  );

  return (
    <>
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="field">
          <label>{t('admin.slotPrices')}</label>
          <input
            className="input"
            value={p.slot_prices.join(', ')}
            onChange={(e) =>
              setP({
                ...p,
                slot_prices: e.target.value
                  .split(/[,\s]+/)
                  .filter(Boolean)
                  .map(Number)
                  .filter((n) => Number.isFinite(n)),
              })
            }
          />
        </div>
        {numField('free_requests', 'admin.freeRequests')}
        {numField('referral_join_bonus', 'admin.refJoin')}
        {numField('referral_purchase_bonus', 'admin.refBuy')}
        {numField('search_target_default', 'admin.searchTarget')}
        {numField('check_price', 'admin.checkPrice')}
        {numField('theme_price', 'admin.themePrice')}
      </div>
      <div className="section-title">{t('admin.searchTiers')}</div>
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div className="row-gap hint">
          <span>{t('admin.searchMax')}</span>
          <span>{t('admin.price')}</span>
          <span style={{ flex: '0 0 40px' }} />
        </div>
        {p.search_tiers.map((x, i) => (
          <div className="row-gap" key={i}>
            <input
              className="input"
              type="number"
              min={10}
              value={x.depth}
              onChange={(e) => setP({ ...p, search_tiers: p.search_tiers.map((y, j) => (j === i ? { ...y, depth: Number(e.target.value) } : y)) })}
            />
            <input
              className="input"
              type="number"
              min={0}
              value={x.price}
              onChange={(e) => setP({ ...p, search_tiers: p.search_tiers.map((y, j) => (j === i ? { ...y, price: Number(e.target.value) } : y)) })}
            />
            <button
              className="btn ghost icon"
              style={{ flex: '0 0 40px', height: 48 }}
              disabled={p.search_tiers.length <= 1}
              onClick={() => setP({ ...p, search_tiers: p.search_tiers.filter((_, j) => j !== i) })}
            >
              ×
            </button>
          </div>
        ))}
        {p.search_tiers.length < 8 && (
          <Button variant="ghost" size="sm" onClick={() => setP({ ...p, search_tiers: [...p.search_tiers, { depth: 2000, price: 300 }] })}>
            + {t('admin.addTier')}
          </Button>
        )}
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
            <div className="title">
              {j.user_name} · {t(j.mode === 'generator' ? 'job.generator' : 'job.auto')}
            </div>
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
            <div className="title">
              @{m.username} <span className="muted">· {m.user_name}</span>
            </div>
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
  const remove = useRemoveSession();
  const toast = useToast();
  const errText = useErrorText();
  const [adding, setAdding] = useState(false);

  async function drop(id: number, phone: string) {
    if (!(await confirmDialog(t('admin.sessRemoveConfirm', { phone })))) return;
    try {
      await remove.mutateAsync(id);
      haptic.success();
    } catch (e) {
      toast(errText(e), 'error');
    }
  }

  if (q.isPending) return <Loading rows={3} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const live = q.data.filter((s) => s.status !== 'dead').length;
  return (
    <>
      <Notice>{t('admin.sessionsHint', { n: live })}</Notice>
      {adding ? (
        <AddSession onClose={() => setAdding(false)} />
      ) : (
        <Button block onClick={() => setAdding(true)}>
          <IPlus size={18} /> {t('admin.sessAdd')}
        </Button>
      )}
      {q.data.length > 0 && (
        <div className="list">
          {q.data.map((s) => (
            <div className="row" key={s.id} style={{ cursor: 'default' }}>
              <div className="grow">
                <div className="title mono">{s.phone_masked}</div>
                <div className="sub mono">
                  {s.checks_today} today{s.last_used_at && ` · ${relTime(s.last_used_at, lang)}`}
                  {s.cooldown_until && ` · FloodWait → ${dateTime(s.cooldown_until, lang)}`}
                </div>
                {s.last_error && <div className="hint error">{s.last_error}</div>}
              </div>
              <span className={`badge ${s.status === 'active' ? 'free' : s.status === 'cooldown' ? 'fragment_unknown' : 'error'}`}>{s.status}</span>
              <button className="btn ghost icon" aria-label={t('admin.sessRemove')} onClick={() => drop(s.id, s.phone_masked)}>
                <ITrash size={18} />
              </button>
            </div>
          ))}
        </div>
      )}
    </>
  );
}

/** Log a service account in: phone -> code from Telegram -> 2FA password (if the account has one). */
// Rendered inline on the page (not in a sheet): no fixed layers that jump when the keyboard opens or the
// app comes back from Telegram with the code. Progress survives a reload in the same Telegram session.
const LOGIN_KEY = 'uh-session-login';

function AddSession({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const login = useSessionLogin();
  const toast = useToast();
  const errText = useErrorText();
  const saved = (() => {
    try {
      return JSON.parse(sessionStorage.getItem(LOGIN_KEY) || 'null') as { step: 'code' | 'password'; flow: string; masked: string } | null;
    } catch {
      return null;
    }
  })();
  const [step, setStep] = useState<'phone' | 'code' | 'password'>(saved?.step ?? 'phone');
  const [flow, setFlow] = useState(saved?.flow ?? '');
  const [masked, setMasked] = useState(saved?.masked ?? '');
  const [value, setValue] = useState('');

  useEffect(() => {
    try {
      if (step === 'phone') sessionStorage.removeItem(LOGIN_KEY);
      else sessionStorage.setItem(LOGIN_KEY, JSON.stringify({ step, flow, masked }));
    } catch {
      /* storage blocked: progress just does not survive a reload */
    }
  }, [step, flow, masked]);

  const close = () => {
    try {
      sessionStorage.removeItem(LOGIN_KEY);
    } catch {
      /* ignore */
    }
    onClose();
  };

  async function next() {
    try {
      const r = await login.mutateAsync(step === 'phone' ? { phone: value } : { flow_id: flow, [step]: value });
      setValue('');
      if (r.flow_id) setFlow(r.flow_id);
      setMasked(r.phone_masked);
      if (r.next === 'done') {
        haptic.success();
        toast(t('admin.sessAdded', { phone: r.phone_masked }), 'success');
        if (r.has_username) toast(t('admin.sessHasUsername'), 'error');
        close();
      } else setStep(r.next);
    } catch (e) {
      haptic.error();
      if (e instanceof ApiError && (e.code === 'LOGIN_EXPIRED' || e.code === 'CODE_EXPIRED')) setStep('phone');
      toast(errText(e), 'error');
    }
  }

  const ready = step === 'phone' ? value.replace(/\D/g, '').length >= 7 : step === 'code' ? value.replace(/\D/g, '').length >= 5 : value.length > 0;
  return (
    <div className="card add-session" data-no-reload style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="add-session-head">
        <h3>{t('admin.sessAdd')}</h3>
        <button className="btn ghost icon" aria-label={t('common.cancel')} onClick={close}>
          <IX size={18} />
        </button>
      </div>
      <div className="steps" aria-hidden>
        {(['phone', 'code', 'password'] as const).map((s, i) => (
          <span key={s} className={['phone', 'code', 'password'].indexOf(step) >= i ? 'on' : ''} />
        ))}
      </div>
      {step === 'phone' && <Notice kind="warn">{t('admin.sessWarn')}</Notice>}
      <div className="field">
        <label>{t(step === 'phone' ? 'admin.sessPhone' : step === 'code' ? 'admin.sessCode' : 'admin.sessPassword')}</label>
        <input
          className="input"
          type={step === 'password' ? 'password' : 'text'}
          inputMode={step === 'password' ? undefined : step === 'code' ? 'numeric' : 'tel'}
          autoComplete="off"
          placeholder={step === 'phone' ? '+7 999 123-45-67' : step === 'code' ? '12345' : ''}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && ready && !login.isPending && next()}
        />
        <span className="hint">
          {step === 'phone' ? t('admin.sessPhoneHint') : step === 'code' ? t('admin.sessCodeHint', { phone: masked }) : t('admin.sessPasswordHint')}
        </span>
      </div>
      <Button block disabled={!ready} loading={login.isPending} onClick={next}>
        {t(step === 'phone' ? 'admin.sessSendCode' : 'admin.sessContinue')}
      </Button>
    </div>
  );
}
