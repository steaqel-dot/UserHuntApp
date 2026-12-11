import hashlib
import os
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """All secrets live only in the server environment (.env), never in the frontend."""

    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    # --- Telegram bot ---
    bot_token: str = Field(..., description='Token from @BotFather')
    bot_username: str = ''  # empty = resolved from the token via getMe at startup
    mini_app_short_name: str = ''  # t.me/<bot>/<short_name>; empty = main Mini App (t.me/<bot>?startapp=)
    webhook_secret: str = Field(..., min_length=16, description='Secret for X-Telegram-Bot-Api-Secret-Token')
    # How the bot receives updates (payments, /start, support replies): 'polling' asks Telegram itself
    # from the always-on web service and needs no public URL; 'webhook' lets Telegram call /api/telegram/webhook.
    bot_mode: Literal['polling', 'webhook'] = 'polling'
    # Bot API server; empty = api.telegram.org (set it to a local Bot API server or a test stub)
    telegram_api_url: str = ''
    # HTTPS origin where the Mini App is served. On Render it defaults to RENDER_EXTERNAL_URL.
    public_url: str = ''
    admin_ids: Annotated[list[int], NoDecode] = []
    # Where the Mini App frontend lives if it is hosted separately (e.g. GitHub Pages).
    # Used for the bot menu button; defaults to PUBLIC_URL.
    mini_app_url: str = ''
    # Origins allowed to call the API from a browser (CORS), e.g. https://user.github.io
    cors_origins: Annotated[list[str], NoDecode] = []
    init_data_max_age: int = 24 * 3600

    # --- GRAM / USDT top-ups through TON Connect (off when TON_WALLET is set empty) ---
    ton_wallet: str = 'UQAr9YLqnZHf4w7HIJyfujrw32EADu7saljfwv9tuE_01B-d'  # receives GRAM and USDT; empty = off
    ton_network: Literal['mainnet', 'testnet'] = 'mainnet'
    toncenter_api_key: str = ''  # optional: lifts toncenter's 1 request/second limit
    toncenter_url: str = ''  # empty = toncenter.com for the network above
    star_usd: float = 0.015  # what one ⭐ of balance is worth in USD; TON's market price is converted with it
    ton_quote_ttl: int = 20 * 60  # seconds a quoted TON amount stays valid

    # --- MTProto (my.telegram.org -> API development tools) ---
    tg_api_id: int = 0
    tg_api_hash: str = ''
    session_encryption_key: str = Field('', description='Fernet key: python -m app.cli gen-key')

    # --- storage ---
    database_url: str = 'postgresql+asyncpg://userhunt:userhunt@localhost:5432/userhunt'
    redis_url: str = 'redis://localhost:6379/0'
    frontend_dist: str = ''  # built Mini App (frontend/dist) served by the API itself, e.g. on Render
    media_dir: str = '/var/lib/userhunt/media'

    # --- checker tuning (see docs/ARCHITECTURE.md §3) ---
    session_min_interval: float = 4.0  # seconds between two calls on one MTProto session
    session_daily_cap: int = 400  # checks per session per day
    # spreading the daily cap: a session spends at most this many checks at once, then refills at
    # cap/24h (0 = off: the whole cap can go in one burst, as before Search Engine 2.0)
    session_burst: int = 100
    search_parallel: int = 6  # names one auto search checks at the same time
    search_hold_hours: int = 24  # a name a search found free is not handed to other users for this long
    fragment_index_minutes: int = 30  # how often the Fragment lot index is refreshed (0 = off)
    # free-name stock: idle account budget checks likely names ahead; a search re-checks them first
    warm_target: int = 2000  # fresh free names to keep in stock (0 = off)
    warm_fresh_hours: int = 6  # a stock name older than this is not used
    # limit probe: the newest PROBE_SESSIONS accounts look for Telegram's real limits, step by step
    probe_sessions: int = 1  # 0 = off
    probe_min_interval: float = 2.0
    probe_max_cap: int = 800
    probe_step_minutes: int = 60
    check_cache_ttl: int = 60
    fragment_cache_ttl: int = 600
    fragment_timeout: float = 10.0
    monitor_interval: int = 300  # 5 minutes
    manual_check_timeout: float = 45.0
    search_fail_after_hours: float = 6.0
    checks_retention_days: int = 90  # the check log keeps this many days; 0 keeps everything

    @field_validator('admin_ids', mode='before')
    @classmethod
    def _split_ids(cls, v):
        if isinstance(v, str):
            return [int(x) for x in v.replace(' ', '').split(',') if x]
        if isinstance(v, int):
            return [v]
        return v

    @field_validator('cors_origins', mode='before')
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            # an origin has no path: "https://user.github.io/UserHuntApp/" -> "https://user.github.io"
            out = []
            for x in v.replace(' ', '').split(','):
                if x:
                    parts = x.split('/')
                    out.append('/'.join(parts[:3]) if x.startswith('http') else x)
            return out
        return v

    @field_validator('database_url', mode='after')
    @classmethod
    def _asyncpg_url(cls, v: str) -> str:
        # Render/Heroku-style URLs (postgres://, postgresql://) -> SQLAlchemy asyncpg driver
        for prefix in ('postgres://', 'postgresql://'):
            if v.startswith(prefix):
                return 'postgresql+asyncpg://' + v[len(prefix) :]
        return v

    @property
    def webhook_token(self) -> str:
        """Telegram allows only [A-Za-z0-9_-] in secret_token; Render's generated values are base64."""
        return hashlib.sha256(self.webhook_secret.encode()).hexdigest()

    @property
    def public_origin(self) -> str:
        url = self.public_url or os.environ.get('RENDER_EXTERNAL_URL', '')
        if not url:
            raise RuntimeError('PUBLIC_URL is not set')
        return url.rstrip('/')

    @property
    def mini_app_origin_url(self) -> str:
        return (self.mini_app_url or self.public_origin).rstrip('/') + ('/' if self.mini_app_url else '')

    def mini_app_link(self, start_param: str | None = None) -> str:
        base = f'https://t.me/{self.bot_username}'
        if self.mini_app_short_name:
            base += f'/{self.mini_app_short_name}'
        return f'{base}?startapp={start_param}' if start_param else base


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
