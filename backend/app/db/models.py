from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _enum(e: type[enum.Enum], name: str):
    return Enum(e, name=name, values_callable=lambda x: [i.value for i in x])


class UStatus(str, enum.Enum):
    free = 'free'
    taken = 'taken'
    invalid = 'invalid'
    fragment_available = 'fragment_available'
    fragment_sold = 'fragment_sold'
    fragment_unknown = 'fragment_unknown'
    error = 'error'


class LedgerReason(str, enum.Enum):
    signup_bonus = 'signup_bonus'
    purchase = 'purchase'
    search = 'search'
    check = 'check'
    refund = 'refund'
    referral_join = 'referral_join'
    referral_purchase = 'referral_purchase'
    admin_adjust = 'admin_adjust'
    slot = 'slot'  # monitoring slot paid from the balance
    premium = 'premium'  # «by meaning» generator unlocked for good


class OrderKind(str, enum.Enum):
    requests = 'requests'
    slot = 'slot'


class OrderStatus(str, enum.Enum):
    created = 'created'
    paid = 'paid'
    refunded = 'refunded'
    expired = 'expired'


class JobStatus(str, enum.Enum):
    queued = 'queued'
    running = 'running'
    done = 'done'
    cancelled = 'cancelled'
    failed = 'failed'


class SessionStatus(str, enum.Enum):
    active = 'active'
    cooldown = 'cooldown'
    dead = 'dead'


TS = DateTime(timezone=True)


class User(Base):
    __tablename__ = 'users'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # Telegram user id
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str] = mapped_column(String(128), default='')
    photo_url: Mapped[str | None] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(2), default='ru')
    balance: Mapped[int] = mapped_column(Integer, default=0)
    monitor_slots: Mapped[int] = mapped_column(Integer, default=1)
    slots_purchased: Mapped[int] = mapped_column(Integer, default=0)
    theme_unlocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    referral_code: Mapped[str] = mapped_column(String(16), unique=True)
    referred_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='SET NULL'))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    block_reason: Mapped[str | None] = mapped_column(String(256))
    can_notify: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)

    __table_args__ = (CheckConstraint('balance >= 0', name='balance_non_negative'), Index('ix_users_referred_by', 'referred_by'))


class Ledger(Base):
    __tablename__ = 'ledger'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[LedgerReason] = mapped_column(_enum(LedgerReason, 'ledger_reason'))
    ref_type: Mapped[str | None] = mapped_column(String(32))
    ref_id: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Product(Base):
    __tablename__ = 'products'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer)
    price_stars: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Setting(Base):
    __tablename__ = 'settings'

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | int | str] = mapped_column(JSONB)


class Order(Base):
    __tablename__ = 'orders'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    kind: Mapped[OrderKind] = mapped_column(_enum(OrderKind, 'order_kind'))
    product_id: Mapped[int | None] = mapped_column(Integer, ForeignKey('products.id', ondelete='SET NULL'))
    quantity: Mapped[int] = mapped_column(Integer)
    price_stars: Mapped[int] = mapped_column(Integer)
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, 'order_status'), default=OrderStatus.created)
    invoice_link: Mapped[str | None] = mapped_column(String(512))
    telegram_payment_charge_id: Mapped[str | None] = mapped_column(Text, unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    # 'XTR' = Telegram Stars invoice; 'TON' = transfer from the user's wallet (TON Connect)
    currency: Mapped[str] = mapped_column(String(8), default='XTR', server_default='XTR')
    amount_nano: Mapped[int | None] = mapped_column(BigInteger)  # TON due, at the rate quoted on creation
    pay_comment: Mapped[str | None] = mapped_column(String(32), unique=True)  # identifies the transfer
    expires_at: Mapped[datetime | None] = mapped_column(TS)  # the quote's validity
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    paid_at: Mapped[datetime | None] = mapped_column(TS)
    refunded_at: Mapped[datetime | None] = mapped_column(TS)


class SearchJob(Base):
    __tablename__ = 'search_jobs'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    mode: Mapped[str] = mapped_column(String(16))  # auto | generator
    pattern: Mapped[str | None] = mapped_column(String(32))
    filters: Mapped[dict] = mapped_column(JSONB)
    seed: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus, 'job_status'), default=JobStatus.queued)
    cursor: Mapped[int] = mapped_column(Integer, default=0)  # candidates consumed from the deterministic stream
    # names of the block starting at `cursor` already handled (bit i = stream position cursor+i):
    # the checker ranks each block and checks its best names first, so a pause can stop mid-block
    done_mask: Mapped[int] = mapped_column(BigInteger, default=0, server_default='0')
    checked: Mapped[int] = mapped_column(Integer, default=0)  # real Telegram/Fragment checks done
    found: Mapped[int] = mapped_column(Integer, default=0)
    target: Mapped[int] = mapped_column(Integer)
    max_checks: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    waiting_until: Mapped[datetime | None] = mapped_column(TS)
    waiting_reason: Mapped[str | None] = mapped_column(String(32))  # flood | no_sessions | errors
    heartbeat_at: Mapped[datetime | None] = mapped_column(TS)
    last_progress_at: Mapped[datetime | None] = mapped_column(TS)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)

    __table_args__ = (Index('ix_search_jobs_user_created', 'user_id', 'created_at'), Index('ix_search_jobs_status', 'status'))


class Check(Base):
    """Every real check ever made (audit trail; source of truth for statuses shown to users)."""

    __tablename__ = 'checks'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[UStatus] = mapped_column(_enum(UStatus, 'ustatus'))
    source: Mapped[str] = mapped_column(String(16))  # mtproto | fragment | local | cache
    fragment: Mapped[dict | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    checked_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())

    __table_args__ = (Index('ix_checks_checked_at', 'checked_at'),)


class UsernameState(Base):
    """Last known status per username."""

    __tablename__ = 'usernames'

    username: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_status: Mapped[UStatus] = mapped_column(_enum(UStatus, 'ustatus'))
    last_check_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('checks.id', ondelete='CASCADE'))
    fragment: Mapped[dict | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    checked_at: Mapped[datetime] = mapped_column(TS)

    __table_args__ = (
        Index('ix_usernames_last_check_id', 'last_check_id'),
        Index('ix_usernames_status_checked', 'last_status', 'checked_at'),  # learning, the free-name stock
    )


class FragmentLot(Base):
    """Lots seen on Fragment's public listing pages (the lot index of Search Engine 2.0).
    A hint only: every lot is looked up on its own page before a user is shown it."""

    __tablename__ = 'fragment_lots'

    username: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # available | auction | for_sale
    price_ton: Mapped[str | None] = mapped_column(String(32))
    ends_at: Mapped[str | None] = mapped_column(String(40))
    seen_at: Mapped[datetime] = mapped_column(TS)

    __table_args__ = (Index('ix_fragment_lots_seen_at', 'seen_at'),)


class SearchResult(Base):
    __tablename__ = 'search_results'

    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('search_jobs.id', ondelete='CASCADE'), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(32))
    check_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('checks.id', ondelete='CASCADE'))

    __table_args__ = (Index('ix_search_results_check_id', 'check_id'),)


class SupportMessage(Base):
    """One support chat per user: the user's questions and the admins' answers."""

    __tablename__ = 'support_messages'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    from_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    admin_id: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(TS)  # read by the other side

    __table_args__ = (Index('ix_support_user_id', 'user_id', 'id'),)


class Favorite(Base):
    __tablename__ = 'favorites'

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    username: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Monitor(Base):
    __tablename__ = 'monitors'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    username: Mapped[str] = mapped_column(String(32))
    last_status: Mapped[UStatus | None] = mapped_column(_enum(UStatus, 'ustatus'))
    last_price_ton: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    last_checked_at: Mapped[datetime | None] = mapped_column(TS)
    next_check_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())

    __table_args__ = (
        UniqueConstraint('user_id', 'username', name='uq_monitor_user_username'),
        Index('ix_monitors_due', 'active', 'next_check_at'),
        Index('ix_monitors_username', 'username'),
    )


class MonitorEvent(Base):
    __tablename__ = 'monitor_events'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    monitor_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('monitors.id', ondelete='CASCADE'), index=True)
    old_status: Mapped[str | None] = mapped_column(String(32))
    new_status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    notified_at: Mapped[datetime | None] = mapped_column(TS)
    notify_error: Mapped[str | None] = mapped_column(String(256))


class MTProtoSession(Base):
    __tablename__ = 'mtproto_sessions'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone_masked: Mapped[str] = mapped_column(String(32))
    session_enc: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[SessionStatus] = mapped_column(_enum(SessionStatus, 'session_status'), default=SessionStatus.active)
    cooldown_until: Mapped[datetime | None] = mapped_column(TS)
    checks_day: Mapped[date | None] = mapped_column(Date)
    checks_today: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
