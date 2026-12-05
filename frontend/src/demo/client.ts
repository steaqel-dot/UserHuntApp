// Demo-only stand-in for api/client.ts (vite --mode demo). Serves sample data from memory so the
// static preview works offline. Never bundled into the production app.
import type { AdminUser, Monitor, SearchJob, UsernameCard, UsernameStatus } from '../api/types';

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

function newIdempotencyKey() {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
export { newIdempotencyKey };

interface RequestOpts {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  idempotencyKey?: string | true;
  signal?: AbortSignal;
}

const now = Date.now();
const ago = (min: number) => new Date(now - min * 60_000).toISOString();
const later = (min: number) => new Date(Date.now() + min * 60_000).toISOString();

function score(u: string) {
  let s = 100 - Math.max(0, u.length - 4) * 9;
  if (/^[a-z]+$/.test(u)) s += 4;
  if (/(.)\1/.test(u)) s += 6;
  return Math.max(12, Math.min(99, s));
}

function card(username: string, status: UsernameStatus | null, extra: Partial<UsernameCard> = {}): UsernameCard {
  return {
    username,
    status,
    rare_score: score(username),
    collectible: status === 'fragment_available' || status === 'fragment_sold',
    fragment:
      status === 'fragment_available'
        ? { status: 'for_sale', price_ton: '1 250', ends_at: null, url: 'https://fragment.com/username/' + username }
        : null,
    checked_at: status ? ago(3) : null,
    error_code: null,
    is_favorite: false,
    is_monitored: false,
    ...extra,
  };
}

const THEME_PRICE = 149;

const me = {
  id: 777,
  first_name: 'Alex',
  username: 'alex',
  photo_url: null,
  language: 'ru' as const,
  balance: 740,
  monitor_slots: 5,
  theme_unlocked: false,
  monitors_used: 3,
  favorites_count: 4,
  found_total: 7,
  support_unread: 0,
  referral_code: 'a7k2m9qp',
  is_admin: true,
  is_blocked: false,
  can_notify: true,
  created_at: ago(60 * 24 * 40),
  bot_username: 'UserHuntBot',
  mini_app_short_name: 'app',
};

const favorites = new Map<string, UsernameCard>(
  [card('nordly', 'free'), card('qwixo', 'fragment_available'), card('lumex', 'taken'), card('vexar', 'free')].map((c) => [
    c.username,
    { ...c, is_favorite: true },
  ]),
);

const monitors: Monitor[] = [
  {
    id: 1,
    username: 'orbit',
    last_status: 'taken',
    last_checked_at: ago(4),
    next_check_at: later(11),
    rare_score: 88,
    fragment_price_ton: null,
    created_at: ago(9000),
  },
  {
    id: 2,
    username: 'kairo',
    last_status: 'fragment_available',
    last_checked_at: ago(9),
    next_check_at: later(6),
    rare_score: 81,
    fragment_price_ton: '980',
    created_at: ago(5000),
  },
  {
    id: 3,
    username: 'zento',
    last_status: 'taken',
    last_checked_at: ago(1),
    next_check_at: later(14),
    rare_score: 79,
    fragment_price_ton: null,
    created_at: ago(3000),
  },
];

const SYL = ['ka', 'lo', 'mi', 'ra', 'ze', 'no', 'vi', 'ta', 'ru', 'xo', 'ly', 'qu', 'fe', 'sa', 'do', 'ne'];
const rnd = <T>(a: T[]) => a[Math.floor(Math.random() * a.length)];
const genName = () => rnd(SYL) + rnd(SYL) + rnd(SYL).slice(0, 1) + (Math.random() < 0.4 ? rnd(SYL).slice(0, 1) : '');

interface Sim {
  job: SearchJob;
  started: number;
}
const jobs = new Map<string, Sim>();

function seedJob(id: string, done: boolean, minAgo: number): SearchJob {
  const results = ['velor', 'mirak', 'tazun', 'kolin', 'nexor'].map((u) => card(u, 'free'));
  return {
    id,
    mode: 'generator',
    pattern: 'pronounceable',
    filters: {
      length_min: 5,
      length_max: 7,
      chars: 'letters',
      allow_underscore: false,
      starts_with: '',
      ends_with: '',
      contains: '',
      category: 'regular',
    },
    status: done ? 'done' : 'running',
    checked: 214,
    found: 5,
    target: 5,
    max_checks: 500,
    error: null,
    waiting_until: null,
    waiting_reason: null,
    created_at: ago(minAgo),
    finished_at: ago(minAgo - 6),
    results,
    recent: [],
  };
}
jobs.set('d1', { job: seedJob('d1', true, 90), started: 0 });
jobs.set('d2', {
  job: { ...seedJob('d2', true, 60 * 26), mode: 'auto', pattern: null, results: [card('rixol', 'free'), card('zumak', 'free')], found: 2, target: 3 },
  started: 0,
});

function tick(sim: Sim) {
  const j = sim.job;
  if (j.status !== 'running') return j;
  const steps = Math.floor((Date.now() - sim.started) / 450);
  while (j.checked < steps && j.status === 'running') {
    const u = genName();
    const r = Math.random();
    const status: UsernameStatus = r < 0.1 ? 'free' : r < 0.17 ? 'fragment_sold' : 'taken';
    j.checked++;
    j.recent = [{ username: u, status }, ...j.recent].slice(0, 8);
    if (status === 'free' && !j.results.some((x) => x.username === u)) {
      j.results.push(card(u, 'free', { checked_at: new Date().toISOString() }));
      j.found++;
      if (j.found >= j.target) {
        j.status = 'done';
        j.finished_at = new Date().toISOString();
        j.recent = [];
      }
    }
  }
  return j;
}

const users: AdminUser[] = [
  {
    id: 777,
    first_name: 'Alex',
    username: 'alex',
    balance: 740,
    monitor_slots: 3,
    is_blocked: false,
    is_admin: true,
    stars_spent: 1450,
    created_at: ago(57600),
    last_seen_at: ago(1),
  },
  {
    id: 1002,
    first_name: 'Maria',
    username: 'maria_k',
    balance: 31,
    monitor_slots: 1,
    is_blocked: false,
    is_admin: false,
    stars_spent: 250,
    created_at: ago(9000),
    last_seen_at: ago(40),
  },
  {
    id: 1003,
    first_name: 'Ivan',
    username: 'ivanov',
    balance: 3,
    monitor_slots: 1,
    is_blocked: false,
    is_admin: false,
    stars_spent: 0,
    created_at: ago(2000),
    last_seen_at: ago(300),
  },
];

const sessions = [
  {
    id: 1,
    phone_masked: '+7•••••••337',
    status: 'active',
    cooldown_until: null as string | null,
    checks_today: 812,
    last_used_at: ago(0) as string | null,
    last_error: null as string | null,
  },
  {
    id: 2,
    phone_masked: '+7•••••••104',
    status: 'cooldown',
    cooldown_until: later(12),
    checks_today: 1203,
    last_used_at: ago(8),
    last_error: 'FLOOD_WAIT',
  },
];

const TIERS = [
  { depth: 100, price: 30 },
  { depth: 250, price: 60 },
  { depth: 500, price: 100 },
  { depth: 1000, price: 175 },
];

const page = <T>(items: T[]) => ({ items, next_cursor: null });
const wait = (ms = 220) => new Promise((r) => setTimeout(r, ms + Math.random() * 180));

let lastOrder = { q: 0, p: 0 };

// support chat: the demo «admin» answers a moment after the user writes
let supId = 100;
const support: { id: number; from_admin: boolean; text: string; created_at: string; read: boolean }[] = [];
const supportThreads = [
  { user: { id: 501, first_name: 'Мария', username: 'maria' }, msgs: [{ id: 1, from_admin: false, text: 'Пополнила баланс, но звёзды не пришли', created_at: ago(12), read: false }] },
  { user: { id: 502, first_name: 'Dan', username: null }, msgs: [{ id: 2, from_admin: false, text: 'Can I monitor more than 5 names?', created_at: ago(95), read: false }] },
];

function route(method: string, path: string, body: any): unknown {
  const [p, qs] = path.split('?');
  const q = new URLSearchParams(qs);
  const seg = p.split('/').filter(Boolean).map(decodeURIComponent);

  if (p === '/me') {
    if (method === 'PATCH') Object.assign(me, body);
    return { ...me, favorites_count: favorites.size, monitors_used: monitors.length, found_total: [...jobs.values()].reduce((n, s) => n + s.job.found, 0) };
  }
  if (p === '/me/notifications') return { ...me, can_notify: true };
  if (p === '/check') {
    const u = String(body.username).toLowerCase();
    me.balance -= 3;
    const st: UsernameStatus = u.length <= 4 ? 'fragment_available' : u.length % 3 === 0 ? 'taken' : 'free';
    return {
      card: card(u, st, { is_favorite: favorites.has(u), is_monitored: monitors.some((m) => m.username === u) }),
      charged: true,
      balance: me.balance,
    };
  }
  if (seg[0] === 'usernames') {
    const u = seg[1].toLowerCase();
    const f = favorites.get(u);
    const m = monitors.find((x) => x.username === u);
    return f ?? card(u, m?.last_status ?? (u.length <= 4 ? 'fragment_available' : 'free'), { is_monitored: !!m });
  }
  if (p === '/search/theme/unlock') {
    if (!me.theme_unlocked) {
      if (me.balance < THEME_PRICE) throw new ApiError(402, 'INSUFFICIENT_BALANCE', 'Not enough stars');
      me.balance -= THEME_PRICE;
      me.theme_unlocked = true;
    }
    return { theme_unlocked: true, balance: me.balance };
  }
  if (seg[0] === 'search') {
    if (method === 'POST' && seg.length === 1 && body.pattern === 'theme' && !me.theme_unlocked)
      throw new ApiError(403, 'THEME_LOCKED', 'Unlock the mode first');
    if (method === 'POST' && seg.length === 1) {
      const id = 'j' + Date.now();
      const job: SearchJob = {
        id,
        mode: body.mode,
        pattern: body.pattern ?? null,
        filters: body.filters,
        status: 'running',
        checked: 0,
        found: 0,
        target: body.target,
        max_checks: body.depth ?? 100,
        error: null,
        waiting_until: null,
        waiting_reason: null,
        created_at: new Date().toISOString(),
        finished_at: null,
        results: [],
        recent: [],
      };
      me.balance -= TIERS.find((x) => x.depth === body.depth)?.price ?? 30;
      jobs.set(id, { job, started: Date.now() });
      return job;
    }
    if (seg.length === 1) return page([...jobs.values()].map((s) => tick(s)).map((j) => ({ ...j, results: [], recent: [], preview: j.results.slice(0, 3).map((c) => c.username) })).reverse());
    const sim = jobs.get(seg[1]);
    if (!sim) throw new ApiError(404, 'NOT_FOUND', 'Not found');
    if (seg[2] === 'stop') {
      sim.job.status = 'cancelled';
      sim.job.finished_at = new Date().toISOString();
      sim.job.recent = [];
    }
    return tick(sim);
  }
  if (p === '/support') {
    if (method === 'POST') {
      const m = { id: ++supId, from_admin: false, text: String(body.text), created_at: new Date().toISOString(), read: false };
      support.push(m);
      if (support.filter((x) => !x.from_admin).length === 1)
        setTimeout(() => {
          m.read = true;
          support.push({ id: ++supId, from_admin: true, text: 'Здравствуйте! Уже смотрим — ответим здесь в течение пары минут.', created_at: new Date().toISOString(), read: false });
          me.support_unread = 1;
        }, 2500);
      return m;
    }
    me.support_unread = 0;
    const out = { items: support.map((x) => ({ ...x })), has_more: false };
    support.forEach((x) => x.from_admin && (x.read = true));
    return out;
  }
  if (p === '/admin/support') {
    return page(supportThreads.map((th) => ({ user: th.user, last: th.msgs[th.msgs.length - 1], unread: th.msgs.filter((m) => !m.from_admin && !m.read).length })));
  }
  if (seg[0] === 'admin' && seg[1] === 'support') {
    const th = supportThreads.find((x) => x.user.id === Number(seg[2]));
    if (!th) throw new ApiError(404, 'NOT_FOUND', 'Not found');
    if (method === 'POST') {
      const m = { id: ++supId, from_admin: true, text: String(body.text), created_at: new Date().toISOString(), read: false };
      th.msgs.push(m);
      return m;
    }
    const out = { user: th.user, items: th.msgs.map((x) => ({ ...x })), has_more: false };
    th.msgs.forEach((m) => !m.from_admin && (m.read = true));
    return out;
  }
  if (seg[0] === 'favorites') {
    if (method === 'POST') favorites.set(body.username, { ...card(body.username, 'free'), is_favorite: true });
    else if (method === 'DELETE') favorites.delete(seg[1]);
    return page([...favorites.values()]);
  }
  if (seg[0] === 'monitors') {
    if (method === 'POST') {
      const added: string[] = [];
      for (const u of body.usernames ?? [body.username]) {
        monitors.push({
          id: Date.now(),
          username: u,
          last_status: 'taken',
          last_checked_at: ago(0),
          next_check_at: later(15),
          rare_score: score(u),
          fragment_price_ton: null,
          created_at: ago(0),
        });
        added.push(u);
      }
      me.monitor_slots = Math.max(me.monitor_slots, monitors.length);
      return { added, skipped: [] };
    }
    if (method === 'DELETE')
      monitors.splice(
        monitors.findIndex((m) => m.username === seg[1]),
        1,
      );
    return { items: monitors, slots_total: me.monitor_slots, slots_used: monitors.length, next_slot_price: 75, can_notify: true };
  }
  if (p === '/shop')
    return {
      next_slot_price: 50 + Math.max(0, me.monitor_slots - 1) * 25,
      slots_total: me.monitor_slots,
      free_requests: 30,
      check_price: 3,
      theme_price: THEME_PRICE,
      search_tiers: TIERS,
      referral_join_bonus: 10,
      referral_purchase_bonus: 15,
      custom_min: 10,
      custom_max: 10000,
      crypto: { gram: 52.68, usdt: 66.56 },
    };
  if (p === '/themes') {
    const qq = (q.get('q') || '').toLowerCase();
    const T: Record<string, [string, string[]]> = {
      кофе: ['coffee', ['coffee', 'brew', 'bean', 'latte', 'mocha', 'roast', 'crema', 'java', 'barista', 'aroma']],
      крипта: ['crypto', ['crypto', 'coin', 'chain', 'block', 'token', 'hodl', 'satoshi', 'wallet', 'mint']],
      космос: ['space', ['space', 'star', 'nova', 'cosmo', 'orbit', 'galaxy', 'comet', 'luna', 'astro']],
    };
    const hit = Object.entries(T).find(([k]) => qq.startsWith(k.slice(0, 4)));
    const tr: Record<string, string> = { а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'e', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'h', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'sch', ы: 'y', э: 'e', ю: 'yu', я: 'ya' };
    const lat = [...qq].map((c) => tr[c] ?? c).join('').replace(/[^a-z]/g, '');
    return hit ? { theme: hit[1][0], words: hit[1][1] } : { theme: null, words: lat.length >= 3 ? [lat] : [] };
  }
  if (p === '/ton/wallet') return { address: 'UQAr9YLqnZHf4w7HIJyfujrw32EADu7saljfwv9tuE_01B-d', gram: 12.48, usdt: 0.41, gram_usd: 9.72, usdt_usd: 0.41 };
  if (p === '/ton/orders' && method === 'POST') {
    lastOrder = { q: body.stars, p: 0 };
    const [rate, step] = body.asset === 'usdt' ? [66.56, 100] : [52.68, 1000];
    const amount = String(Math.ceil((body.stars / rate) * step) / step);
    return { order_id: 'g' + Date.now(), stars: body.stars, asset: body.asset, amount, messages: [], expires_at: new Date(Date.now() + 1.2e6).toISOString() };
  }
  if (p === '/slots') {
    const price = 50 + Math.max(0, me.monitor_slots - 1) * 25;
    if (me.balance < price) throw new ApiError(402, 'INSUFFICIENT_BALANCE', 'Not enough stars');
    me.balance -= price;
    me.monitor_slots += 1;
    return { slots_total: me.monitor_slots, balance: me.balance };
  }
  if (p === '/orders' && method === 'POST') {
    lastOrder = { q: body.quantity, p: body.quantity };
    return { order_id: 'o' + Date.now(), invoice_link: 'demo' };
  }
  if (p === '/orders/summary') return { total: 1030, stars: 800, gram: 200, usdt: 30 };
  if (seg[0] === 'orders' && seg[1]) {
    me.balance += lastOrder.q;
    return { id: seg[1], kind: 'requests', quantity: lastOrder.q, price_stars: lastOrder.p, status: 'paid', created_at: ago(0), paid_at: ago(0) };
  }
  if (p === '/orders')
    return page([
      { id: 'o0', kind: 'requests', quantity: 200, price_stars: 0, currency: 'TON', amount_crypto: '3.797', status: 'paid', created_at: ago(20), paid_at: ago(20) },
      { id: 'o3', kind: 'requests', quantity: 30, price_stars: 0, currency: 'USDT', amount_crypto: '0.46', status: 'paid', created_at: ago(300), paid_at: ago(300) },
      { id: 'o1', kind: 'requests', quantity: 500, price_stars: 500, currency: 'XTR', status: 'paid', created_at: ago(1500), paid_at: ago(1500) },
      { id: 'o4', kind: 'requests', quantity: 50, price_stars: 50, currency: 'XTR', status: 'refunded', created_at: ago(1700), paid_at: ago(1700) },
      { id: 'o2', kind: 'requests', quantity: 300, price_stars: 300, currency: 'XTR', status: 'paid', created_at: ago(4000), paid_at: ago(4000) },
    ]);
  if (p === '/ledger')
    return page([
      { id: 6, delta: -60, reason: 'search', created_at: ago(90) },
      { id: 5, delta: -3, reason: 'check', created_at: ago(200) },
      { id: 4, delta: -75, reason: 'slot', created_at: ago(1000) },
      { id: 3, delta: 530, reason: 'purchase', created_at: ago(2900) },
      { id: 2, delta: 10, reason: 'referral_join', created_at: ago(6000) },
      { id: 1, delta: 30, reason: 'signup_bonus', created_at: ago(57600) },
    ]);
  if (p === '/referrals')
    return {
      link_code: me.referral_code,
      invited: 12,
      purchased: 4,
      earned: 100,
      bonus_join: 5,
      bonus_purchase: 10,
      recent: [
        { first_name: 'Maria', joined_at: ago(300), purchased: true },
        { first_name: 'Ivan', joined_at: ago(2000), purchased: false },
      ],
    };
  if (seg[0] === 'share') return { prepared_message_id: 'demo', image_url: '' };

  // ---- admin ----
  if (p === '/admin/stats')
    return {
      users_total: 3812,
      users_today: 46,
      active_7d: 1294,
      stars_total: 184_250,
      stars_30d: 31_400,
      searches_today: 318,
      checks_today: 21_904,
      monitors_active: 2411,
      support_unread: 2,
      checker: {
        sessions_active: 4,
        sessions_cooldown: 1,
        sessions_dead: 0,
        capacity_per_hour: 5400,
        monitor_lag_seconds: 38,
        fragment_parser_ok: true,
        checker_online: true,
      },
    };
  if (p === '/admin/users') {
    const s = (q.get('q') ?? '').toLowerCase();
    return page(users.filter((u) => !s || u.username?.includes(s) || String(u.id).includes(s)));
  }
  if (p === '/admin/grant') {
    const key = String(body.user).replace('@', '').toLowerCase();
    const u = users.find((x) => x.username === key || String(x.id) === key);
    if (!u) throw new ApiError(404, 'USER_NOT_FOUND', 'User not found');
    u.balance += body.amount;
    return { user: u, applied: body.amount, replay: false, notified: !!body.notify };
  }
  if (seg[0] === 'admin' && seg[1] === 'users') return users.find((u) => u.id === Number(seg[2]));
  if (p === '/admin/payments/health')
    return { webhook: { url: 'https://userhunt.onrender.com/api/telegram/webhook', pending_update_count: 0, last_error_message: null }, last_reconcile: { transactions_seen: 42, credited: 0, at: Math.floor(Date.now() / 1000) - 120 } };
  if (p === '/admin/payments/reconcile') return { transactions_seen: 42, credited: 0 };
  if (p === '/admin/payments')
    return page([
      {
        id: 'o1',
        kind: 'requests',
        quantity: 100,
        price_stars: 175,
        status: 'paid',
        created_at: ago(30),
        paid_at: ago(30),
        user_id: 1002,
        user_name: 'Maria',
        telegram_payment_charge_id: 'stxDemo',
      },
    ]);
  if (p === '/admin/searches') return page([...jobs.values()].map((s) => ({ ...s.job, user_id: 777, user_name: 'Alex' })));
  if (p === '/admin/monitors') return page(monitors.map((m) => ({ ...m, user_id: 777, user_name: 'Alex' })));
  if (p === '/admin/prices')
    return method === 'PUT'
      ? body
      : {
          slot_prices: [50, 75, 100],
          free_requests: 30,
          referral_join_bonus: 10,
          referral_purchase_bonus: 15,
          search_target_default: 5,
          check_price: 3,
          theme_price: THEME_PRICE,
          search_tiers: TIERS,
        };
  if (p === '/admin/sessions/login') return { flow_id: 'demo', next: 'code', phone_masked: '+799•••••' + String(body.phone).slice(-3) };
  if (p === '/admin/sessions/login/demo') {
    if (body.code) return { next: 'password', phone_masked: '+799•••••567' };
    sessions.push({
      id: sessions.length + 1,
      phone_masked: '+799•••••567',
      status: 'active',
      cooldown_until: null,
      checks_today: 0,
      last_used_at: null,
      last_error: null,
    });
    return { next: 'done', session_id: sessions.length, phone_masked: '+799•••••567', name: 'Checker', has_username: false };
  }
  if (seg[0] === 'admin' && seg[1] === 'sessions' && method === 'DELETE') {
    sessions.splice(
      sessions.findIndex((x) => x.id === Number(seg[2])),
      1,
    );
    return undefined;
  }
  if (p === '/admin/sessions') return sessions;
  return undefined;
}

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  await wait();
  // Clone so in-memory state never aliases cached query data.
  const r = route(opts.method ?? 'GET', path, opts.body);
  return (r === undefined ? r : structuredClone(r)) as T;
}
