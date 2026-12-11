// Mirrors backend Pydantic schemas (docs/ARCHITECTURE.md §7).

export type UsernameStatus = 'free' | 'taken' | 'invalid' | 'fragment_available' | 'fragment_sold' | 'fragment_unknown' | 'error';

export type Lang = 'ru' | 'en';

export interface Me {
  id: number;
  first_name: string;
  username: string | null;
  photo_url: string | null;
  language: Lang;
  balance: number;
  monitor_slots: number;
  /** the premium «by meaning» generator is paid for */
  theme_unlocked?: boolean;
  monitors_used: number;
  favorites_count: number;
  /** Names found across all of the user's searches. */
  found_total: number;
  /** Support answers the user has not seen yet. */
  support_unread: number;
  referral_code: string;
  is_admin: boolean;
  is_blocked: boolean;
  can_notify: boolean;
  created_at: string;
  bot_username: string;
  mini_app_short_name: string;
}

export interface FragmentInfo {
  status: 'available' | 'auction' | 'for_sale' | 'sold' | 'taken' | 'unavailable' | 'unknown';
  price_ton: string | null;
  ends_at: string | null;
  url: string;
}

export interface UsernameCard {
  username: string;
  status: UsernameStatus | null; // null = never checked
  rare_score: number;
  collectible: boolean;
  fragment: FragmentInfo | null;
  checked_at: string | null;
  error_code: string | null;
  is_favorite: boolean;
  is_monitored: boolean;
}

export interface CheckResult {
  card: UsernameCard;
  charged: boolean; // false when request was refunded because of an error
  balance: number;
}

export type CharKind = 'letters' | 'digits' | 'mixed';

export interface SearchFilters {
  length_min: number;
  length_max: number;
  chars: CharKind;
  allow_underscore: boolean;
  starts_with: string;
  ends_with: string;
  contains: string;
  category: 'regular' | 'collectible' | 'all';
}

export type GeneratorPattern = 'word' | 'pronounceable' | 'repeat' | 'word_number' | 'short' | 'theme';

export interface CreateSearchBody {
  mode: 'auto' | 'generator';
  filters: SearchFilters;
  pattern?: GeneratorPattern;
  /** «by meaning»: what the names should be about */
  theme?: string;
  target: number;
  depth?: number;
}

/** Which words a theme turns into (preview for the «by meaning» generator). */
export interface ThemeWords {
  theme: string | null;
  words: string[];
}

export type JobStatus = 'queued' | 'running' | 'done' | 'cancelled' | 'failed';

export interface SearchJob {
  id: string;
  mode: 'auto' | 'generator';
  filters: SearchFilters;
  pattern: GeneratorPattern | null;
  status: JobStatus;
  checked: number;
  found: number;
  target: number;
  max_checks: number;
  error: string | null;
  waiting_until: string | null; // set while the search is paused
  waiting_reason: 'flood' | 'no_sessions' | 'errors' | null;
  created_at: string;
  finished_at: string | null;
  results: UsernameCard[];
  /** Last names the checker really checked for this search (newest first), only while active. */
  recent: { username: string; status: UsernameStatus }[];
  /** First few found names; filled in the search list only. */
  preview?: string[];
  /** Upper estimate of the seconds left at this search's fair share of the accounts (single search only). */
  eta_seconds?: number | null;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Monitor {
  id: number;
  username: string;
  last_status: UsernameStatus | null;
  last_checked_at: string | null;
  next_check_at: string | null;
  rare_score: number;
  fragment_price_ton: string | null;
  created_at: string;
}

export interface MonitorList {
  items: Monitor[];
  slots_total: number;
  slots_used: number;
  next_slot_price: number;
  can_notify: boolean;
}

export interface Shop {
  next_slot_price: number;
  slots_total: number;
  free_requests: number;
  check_price: number;
  /** one-time price of the premium «by meaning» generator */
  theme_price?: number;
  search_tiers: SearchTier[];
  referral_join_bonus: number;
  referral_purchase_bonus: number;
  custom_min?: number;
  custom_max?: number;
  /** Crypto top-ups: ⭐ per 1 GRAM / 1 USDT right now; null when off, a rate is null while unavailable. */
  crypto?: { gram: number | null; usdt: number | null } | null;
}

export interface SearchTier {
  depth: number;
  price: number;
}

export interface Order {
  id: string;
  kind: 'requests' | 'slot';
  quantity: number;
  price_stars: number;
  currency?: 'XTR' | 'TON' | 'USDT';
  amount_crypto?: string | null;
  status: 'created' | 'paid' | 'refunded' | 'expired';
  created_at: string;
  paid_at: string | null;
}

export interface CreatedOrder {
  order_id: string;
  invoice_link: string;
}

export interface LedgerEntry {
  id: number;
  delta: number;
  reason: string;
  created_at: string;
}

export interface Referrals {
  link_code: string;
  invited: number;
  purchased: number;
  earned: number;
  bonus_join: number;
  bonus_purchase: number;
  recent: { first_name: string; joined_at: string; purchased: boolean }[];
}

// ---- admin ----
export interface AdminStats {
  users_total: number;
  users_today: number;
  active_7d: number;
  stars_total: number;
  stars_30d: number;
  searches_today: number;
  checks_today: number;
  monitors_active: number;
  support_unread: number;
  checker: {
    sessions_active: number;
    sessions_cooldown: number;
    sessions_dead: number;
    capacity_per_hour: number;
    monitor_lag_seconds: number;
    fragment_parser_ok: boolean | null;
    checker_online: boolean;
    queue?: { manual: number; monitor: number; search: number; search_flows: number };
    accounts?: AdminAccount[];
    search?: { hour: SearchMetrics; day: SearchMetrics };
    fragment_lots?: number;
    probe?: AdminProbe[];
    stock?: number;
  };
}

export interface AdminProbe {
  id: number;
  cap: number;
  interval: number;
  calm_hours: number;
  floods: number;
  last_flood: { interval: number; cap: number; at: string; checks_today: number } | null;
  suggest: { interval: number; cap: number } | null;
}

export interface AdminAccount {
  id: number;
  interval: number;
  tokens: number | null;
  per_hour: number;
  calls: number;
  errors: number;
  floods: number;
  floods_1h: number;
  latency_ms: number;
  in_use: boolean;
  dead: boolean;
  cap?: number;
  probe?: boolean;
  checks_today?: number;
}

export interface SearchMetrics {
  minutes: number;
  names: number;
  per_minute: number;
  src_mtproto: number;
  src_tme: number;
  src_fragment: number;
  src_cache: number;
  skip_known: number;
  skip_held: number;
  found: number;
  flood: number;
  errors: number;
  warm_checks?: number;
  warm_free?: number;
  stock_used?: number;
  mtproto_share: number | null;
}

export interface AdminUser {
  id: number;
  first_name: string;
  username: string | null;
  balance: number;
  monitor_slots: number;
  is_blocked: boolean;
  is_admin: boolean;
  stars_spent: number;
  created_at: string;
  last_seen_at: string | null;
}

export interface AdminGrantResult {
  user: AdminUser;
  applied: number;
  replay: boolean;
  notified: boolean;
}

export interface AdminPayment extends Order {
  user_id: number;
  user_name: string;
  telegram_payment_charge_id: string | null;
}

export interface AdminSearch extends Omit<SearchJob, 'results'> {
  user_id: number;
  user_name: string;
}

export interface AdminMonitor extends Monitor {
  user_id: number;
  user_name: string;
}

export interface AdminPrices {
  slot_prices: number[]; // index 0 = 2nd slot; last value repeats
  free_requests: number;
  referral_join_bonus: number;
  referral_purchase_bonus: number;
  search_target_default: number;
  check_price: number;
  theme_price: number;
  search_tiers: SearchTier[];
}

export interface AdminSession {
  id: number;
  phone_masked: string;
  status: 'active' | 'cooldown' | 'dead';
  cooldown_until: string | null;
  checks_today: number;
  last_used_at: string | null;
  last_error: string | null;
}

export interface SupportMsg {
  id: number;
  from_admin: boolean;
  text: string;
  created_at: string;
  read: boolean;
}

export interface SupportChat {
  items: SupportMsg[];
  has_more: boolean;
}

export interface SupportPeer {
  id: number;
  first_name: string;
  username: string | null;
}

export interface SupportThread {
  user: SupportPeer;
  last: SupportMsg;
  unread: number;
}

export type CryptoAsset = 'gram' | 'usdt';

/** Stars credited by paid top-ups, in total and by how they were paid. */
export interface OrdersSummary {
  total: number;
  stars: number;
  gram: number;
  usdt: number;
}

/** Balances of the connected wallet (coins, and USD when the price is known). */
export interface TonWallet {
  address: string;
  gram: number;
  usdt: number;
  gram_usd: number | null;
  usdt_usd: number | null;
}

export interface TonOrder {
  order_id: string;
  stars: number;
  asset: CryptoAsset;
  amount: string;
  /** what the wallet sends, ready for TON Connect */
  messages: { address: string; amount: string; payload?: string }[];
  expires_at: string;
}
