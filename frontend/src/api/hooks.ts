import { useMutation, useQuery, useQueryClient, useInfiniteQuery } from '@tanstack/react-query';
import { api, newIdempotencyKey } from './client';
import type {
  AdminMonitor,
  AdminPayment,
  AdminPrices,
  AdminSearch,
  AdminSession,
  AdminStats,
  AdminUser,
  CheckResult,
  CreateSearchBody,
  CreatedOrder,
  Lang,
  LedgerEntry,
  Me,
  MonitorList,
  Order,
  Page,
  Referrals,
  SearchJob,
  Shop,
  UsernameCard,
  AdminGrantResult,
  SupportChat,
  SupportMsg,
  SupportPeer,
  SupportThread,
  TonWallet,
  OrdersSummary,
  ThemeWords,
} from './types';

export const qk = {
  me: ['me'] as const,
  card: (u: string) => ['card', u] as const,
  job: (id: string) => ['job', id] as const,
  jobs: ['jobs'] as const,
  favorites: ['favorites'] as const,
  monitors: ['monitors'] as const,
  shop: ['shop'] as const,
  orders: ['orders'] as const,
  ledger: ['ledger'] as const,
  referrals: ['referrals'] as const,
  tonWallet: (a: string) => ['ton-wallet', a] as const,
};

/** What the connected TON wallet holds; refreshed every 30 s while shown. */
export const useTonBalance = (address: string | null | undefined) =>
  useQuery({
    queryKey: qk.tonWallet(address ?? ''),
    queryFn: () => api<TonWallet>(`/ton/wallet?address=${encodeURIComponent(address!)}`),
    enabled: !!address,
    staleTime: 15_000,
    refetchInterval: 30_000,
    retry: 1,
  });

// ---------- user ----------
export const useMe = () => useQuery({ queryKey: qk.me, queryFn: () => api<Me>('/me'), staleTime: 15_000 });

export function useSetLanguage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (language: Lang) => api<Me>('/me', { method: 'PATCH', body: { language } }),
    onSuccess: (me) => qc.setQueryData(qk.me, me),
  });
}

// ---------- checks & cards ----------
export function useCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (username: string) => api<CheckResult>('/check', { method: 'POST', body: { username }, idempotencyKey: newIdempotencyKey() }),
    onSuccess: (r) => {
      qc.setQueryData(qk.card(r.card.username), r.card);
      qc.setQueryData<Me | undefined>(qk.me, (m) => (m ? { ...m, balance: r.balance } : m));
      qc.invalidateQueries({ queryKey: qk.ledger });
    },
  });
}

export const useCard = (username: string) =>
  useQuery({
    queryKey: qk.card(username),
    queryFn: () => api<UsernameCard>(`/usernames/${encodeURIComponent(username)}`),
    enabled: !!username,
  });

// ---------- search jobs ----------
export function useCreateSearch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: CreateSearchBody; key: string }) => api<SearchJob>('/search', { method: 'POST', body, idempotencyKey: key }),
    onSuccess: (job) => {
      qc.setQueryData(qk.job(job.id), job);
      qc.invalidateQueries({ queryKey: qk.me });
      qc.invalidateQueries({ queryKey: qk.jobs });
    },
  });
}

export const useJob = (id: string) => {
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.job(id),
    queryFn: async () => {
      const prev = qc.getQueryData<SearchJob>(qk.job(id))?.status;
      const job = await api<SearchJob>(`/search/${id}`);
      // a finished search may have refunded stars: refresh the balance
      if (prev && prev !== job.status && (job.status === 'done' || job.status === 'failed')) qc.invalidateQueries({ queryKey: qk.me });
      return job;
    },
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === 'queued' || s === 'running' ? 1500 : false;
    },
  });
};

export function useStopJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<SearchJob>(`/search/${id}/stop`, { method: 'POST' }),
    onSuccess: (job) => {
      qc.setQueryData(qk.job(job.id), job);
      qc.invalidateQueries({ queryKey: qk.jobs });
    },
  });
}

export const useJobs = (enabled = true) =>
  useInfiniteQuery({
    queryKey: qk.jobs,
    enabled,
    initialPageParam: '',
    queryFn: ({ pageParam }) => api<Page<SearchJob>>(`/search?limit=20${pageParam ? `&cursor=${pageParam}` : ''}`),
    getNextPageParam: (p) => p.next_cursor ?? undefined,
    // keep the home timeline's progress live while a search runs
    refetchInterval: (q) => (q.state.data?.pages[0]?.items.some((j) => j.status === 'queued' || j.status === 'running') ? 4000 : false),
  });

// ---------- favorites ----------
export const useFavorites = () => useQuery({ queryKey: qk.favorites, queryFn: () => api<Page<UsernameCard>>('/favorites?limit=200') });

export function useToggleFavorite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ username, on }: { username: string; on: boolean }) =>
      on
        ? api<void>('/favorites', { method: 'POST', body: { username } })
        : api<void>(`/favorites/${encodeURIComponent(username)}`, { method: 'DELETE' }),
    onSuccess: (_r, { username, on }) => {
      qc.setQueryData<UsernameCard | undefined>(qk.card(username), (c) => (c ? { ...c, is_favorite: on } : c));
      qc.invalidateQueries({ queryKey: qk.favorites });
      qc.invalidateQueries({ queryKey: qk.me });
    },
  });
}

// ---------- monitoring ----------
export const useMonitors = () => useQuery({ queryKey: qk.monitors, queryFn: () => api<MonitorList>('/monitors'), refetchInterval: 60_000 });

export function useAddMonitors() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (usernames: string[]) =>
      api<{ added: string[]; skipped: { username: string; reason: string }[] }>('/monitors', {
        method: 'POST',
        body: { usernames },
      }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: qk.monitors });
      qc.invalidateQueries({ queryKey: qk.me });
      r.added.forEach((u) => qc.setQueryData<UsernameCard | undefined>(qk.card(u), (c) => (c ? { ...c, is_monitored: true } : c)));
    },
  });
}

export function useRemoveMonitor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (username: string) => api<void>(`/monitors/${encodeURIComponent(username)}`, { method: 'DELETE' }),
    onSuccess: (_r, u) => {
      qc.invalidateQueries({ queryKey: qk.monitors });
      qc.invalidateQueries({ queryKey: qk.me });
      qc.setQueryData<UsernameCard | undefined>(qk.card(u), (c) => (c ? { ...c, is_monitored: false } : c));
    },
  });
}

export function useEnableNotifications() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Me>('/me/notifications', { method: 'POST' }),
    onSuccess: (me) => {
      qc.setQueryData(qk.me, me);
      qc.invalidateQueries({ queryKey: qk.monitors });
    },
  });
}

// ---------- shop & payments ----------
export const useShop = () => useQuery({ queryKey: qk.shop, queryFn: () => api<Shop>('/shop') });

/** One more monitoring slot, paid from the balance. */
export function useBuySlot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (key: string) => api<{ slots_total: number; balance: number }>('/slots', { method: 'POST', body: {}, idempotencyKey: key }),
    onSettled: () => {
      for (const k of [qk.me, qk.shop, qk.monitors, qk.ledger]) qc.invalidateQueries({ queryKey: k });
    },
  });
}

export const useCreateOrder = () =>
  useMutation({
    mutationFn: (body: { kind: 'requests'; quantity: number }) => api<CreatedOrder>('/orders', { method: 'POST', body, idempotencyKey: true }),
  });

export const useOrder = (id: string | null) =>
  useQuery({
    queryKey: ['order', id],
    queryFn: () => api<Order>(`/orders/${id}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.status === 'created' ? 1500 : false),
  });

export const useOrders = () => useQuery({ queryKey: qk.orders, queryFn: () => api<Page<Order>>('/orders?limit=100') });

/** Words the «by meaning» generator would use for a theme. */
/** Unlocks the premium «by meaning» generator for good; paid once from the balance. */
export function useUnlockTheme() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<{ theme_unlocked: boolean; balance: number }>('/search/theme/unlock', { method: 'POST', body: {} }),
    onSettled: () => {
      for (const k of [qk.me, qk.ledger]) qc.invalidateQueries({ queryKey: k });
    },
  });
}

export const useThemeWords = (q: string) =>
  useQuery({
    queryKey: ['themes', q],
    queryFn: () => api<ThemeWords>(`/themes?q=${encodeURIComponent(q)}`),
    enabled: q.trim().length >= 2,
    staleTime: 600_000,
    placeholderData: (prev) => prev,
  });

export const useOrdersSummary = () => useQuery({ queryKey: [...qk.orders, 'summary'], queryFn: () => api<OrdersSummary>('/orders/summary') });

export const useLedger = () => useQuery({ queryKey: qk.ledger, queryFn: () => api<Page<LedgerEntry>>('/ledger?limit=100') });

// ---------- referrals & share ----------
export const useReferrals = () => useQuery({ queryKey: qk.referrals, queryFn: () => api<Referrals>('/referrals') });

export const usePrepareShare = () =>
  useMutation({
    mutationFn: (username: string) =>
      api<{ prepared_message_id: string; image_url: string }>(`/share/${encodeURIComponent(username)}`, {
        method: 'POST',
      }),
  });

// ---------- admin ----------
export const useAdminStats = () =>
  useQuery({ queryKey: ['admin', 'stats'], queryFn: () => api<AdminStats>('/admin/stats'), refetchInterval: 30_000 });

export const useAdminUsers = (q: string) =>
  useQuery({
    queryKey: ['admin', 'users', q],
    queryFn: () => api<Page<AdminUser>>(`/admin/users?limit=50&q=${encodeURIComponent(q)}`),
  });

export function useAdminGrant() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, ...body }: { user: string; amount: number; notify: boolean; key: string }) =>
      api<AdminGrantResult>('/admin/grant', { method: 'POST', body, idempotencyKey: key }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin'] }),
  });
}

export function useAdminUserAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action, ...body }: { id: number; action: 'block' | 'unblock' | 'balance' | 'slots'; delta?: number; reason?: string }) =>
      api<AdminUser>(`/admin/users/${id}/${action}`, { method: 'POST', body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
  });
}

export const useAdminPayments = () =>
  useQuery({ queryKey: ['admin', 'payments'], queryFn: () => api<Page<AdminPayment>>('/admin/payments?limit=100') });

export function useAdminRefund() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (orderId: string) => api<AdminPayment>(`/admin/payments/${orderId}/refund`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'payments'] }),
  });
}

export const useAdminSearches = () =>
  useQuery({
    queryKey: ['admin', 'searches'],
    queryFn: () => api<Page<AdminSearch>>('/admin/searches?limit=100'),
    refetchInterval: 10_000,
  });

export const useAdminMonitors = () =>
  useQuery({ queryKey: ['admin', 'monitors'], queryFn: () => api<Page<AdminMonitor>>('/admin/monitors?limit=200') });

export const useAdminPrices = () => useQuery({ queryKey: ['admin', 'prices'], queryFn: () => api<AdminPrices>('/admin/prices') });

export function useSaveAdminPrices() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (p: AdminPrices) => api<AdminPrices>('/admin/prices', { method: 'PUT', body: p }),
    onSuccess: (p) => {
      qc.setQueryData(['admin', 'prices'], p);
      qc.invalidateQueries({ queryKey: qk.shop });
    },
  });
}

export interface SessionLoginStep {
  next: 'code' | 'password' | 'done';
  flow_id?: string;
  phone_masked: string;
  session_id?: number;
  name?: string;
  has_username?: boolean;
}

export function useSessionLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (a: { phone: string } | { flow_id: string; code?: string; password?: string }) =>
      'phone' in a
        ? api<SessionLoginStep>('/admin/sessions/login', { method: 'POST', body: { phone: a.phone } })
        : api<SessionLoginStep>(`/admin/sessions/login/${a.flow_id}`, { method: 'POST', body: { code: a.code, password: a.password } }),
    onSuccess: (r) => {
      if (r.next === 'done') qc.invalidateQueries({ queryKey: ['admin', 'sessions'] });
    },
  });
}

export function useRemoveSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<void>(`/admin/sessions/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'sessions'] }),
  });
}

export const useAdminSessions = () =>
  useQuery({
    queryKey: ['admin', 'sessions'],
    queryFn: () => api<AdminSession[]>('/admin/sessions'),
    refetchInterval: 15_000,
  });

// ---------- support chat
export const useSupport = () =>
  useQuery({ queryKey: ['support'], queryFn: () => api<SupportChat>('/support'), refetchInterval: 6000 });

export function useSendSupport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) => api<SupportMsg>('/support', { method: 'POST', body: { text } }),
    onSuccess: (m) => {
      qc.setQueryData<SupportChat>(['support'], (c) => (c ? { ...c, items: [...c.items.filter((x) => x.id !== m.id), m] } : c));
      qc.invalidateQueries({ queryKey: ['support'] });
    },
  });
}

export const useAdminSupport = () =>
  useQuery({ queryKey: ['admin', 'support'], queryFn: () => api<Page<SupportThread>>('/admin/support?limit=100'), refetchInterval: 10_000 });

export const useAdminSupportThread = (userId: number) =>
  useQuery({
    queryKey: ['admin', 'support', userId],
    queryFn: () => api<SupportChat & { user: SupportPeer }>(`/admin/support/${userId}`),
    refetchInterval: 6000,
  });

export function useAdminSupportAnswer(userId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) => api<SupportMsg>(`/admin/support/${userId}`, { method: 'POST', body: { text } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'support'] }),
  });
}

export interface PayHealth {
  webhook: { mode?: 'polling' | 'webhook'; url?: string; pending_update_count?: number; last_error_date?: string | null; last_error_message?: string | null; error?: string };
  last_reconcile: { transactions_seen: number; credited: number; at: number } | null;
}

export const useAdminPayHealth = () =>
  useQuery({ queryKey: ['admin', 'payhealth'], queryFn: () => api<PayHealth>('/admin/payments/health'), refetchInterval: 60_000 });

export function useAdminReconcile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<{ transactions_seen: number; credited: number }>('/admin/payments/reconcile', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin', 'payhealth'] });
      qc.invalidateQueries({ queryKey: ['admin', 'payments'] });
    },
  });
}
