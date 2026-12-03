"""Pool of MTProto *user* sessions used for account.checkUsername (docs §3).

* every session has a minimum interval between calls and a daily cap;
* FLOOD_WAIT_X puts a session on cooldown for X seconds (+5 %) and the caller retries on another;
* revoked/banned sessions are marked dead and surfaced in the admin panel;
* callers have priorities: manual checks > monitoring > auto search.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from telethon import TelegramClient
from telethon.sessions import StringSession

from app.config import get_settings
from app.db.models import MTProtoSession, SessionStatus
from app.db.session import sessionmaker
from app.services.crypto import decrypt

log = logging.getLogger(__name__)

PRIORITY_MANUAL = 3
PRIORITY_MONITOR = 2
PRIORITY_SEARCH = 1


class NoSessionAvailable(Exception):
    """No session can serve the call within the allowed wait."""

    def __init__(self, available_at: datetime | None):
        super().__init__(f'no MTProto session available (next at {available_at})')
        self.available_at = available_at  # None = there are no live sessions at all


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class PoolSession:
    id: int
    phone_masked: str
    client: TelegramClient | None
    next_free: float = 0.0  # monotonic
    cooldown_until: datetime | None = None
    checks_day: date | None = None
    checks_today: int = 0
    dead: bool = False
    in_use: bool = False
    meta: dict = field(default_factory=dict)

    def available_at(self, cap: int, now: datetime | None = None) -> datetime | None:
        """Wall-clock moment the session can be used again (== now if free right now), None if dead."""
        if self.dead:
            return None
        now = now or _now()
        t = now + timedelta(seconds=max(0.0, self.next_free - time.monotonic()))
        if self.cooldown_until and self.cooldown_until > t:
            t = self.cooldown_until
        if self.checks_day == now.date() and self.checks_today >= cap:
            tomorrow = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
            t = max(t, tomorrow)
        return t


class SessionPool:
    def __init__(self):
        self.s = get_settings()
        self.sessions: dict[int, PoolSession] = {}
        self._lock = asyncio.Lock()
        self._waiting: dict[int, int] = {PRIORITY_MANUAL: 0, PRIORITY_MONITOR: 0, PRIORITY_SEARCH: 0}
        self._last_reload = 0.0

    # ---------- lifecycle ----------
    async def reload(self, force: bool = False):
        """Loads new sessions from the DB (added with `python -m app.cli add-session`)."""
        if not force and time.monotonic() - self._last_reload < 60:
            return
        self._last_reload = time.monotonic()
        async with sessionmaker()() as db:
            rows = (await db.execute(select(MTProtoSession).where(MTProtoSession.status != SessionStatus.dead))).scalars().all()
        for row in rows:
            if row.id in self.sessions:
                ps = self.sessions[row.id]
                ps.cooldown_until = row.cooldown_until if (row.cooldown_until or _now()) > _now() else None
                continue
            ps = PoolSession(
                id=row.id,
                phone_masked=row.phone_masked,
                client=None,
                cooldown_until=row.cooldown_until if row.cooldown_until and row.cooldown_until > _now() else None,
                checks_day=row.checks_day,
                checks_today=row.checks_today,
            )
            try:
                client = TelegramClient(
                    StringSession(decrypt(row.session_enc)),
                    self.s.tg_api_id,
                    self.s.tg_api_hash,
                    flood_sleep_threshold=0,  # never sleep silently inside Telethon: we schedule ourselves
                    receive_updates=False,
                    device_model='UserHunt checker',
                )
                await client.connect()
                if not await client.is_user_authorized():
                    await client.disconnect()
                    await self.mark_dead(ps, 'not authorized (session revoked)')
                    continue
                ps.client = client
                self.sessions[row.id] = ps
                log.info('MTProto session %s (%s) ready', row.id, row.phone_masked)
            except Exception as e:  # noqa: BLE001 — one bad session must not stop the pool
                log.exception('session %s failed to start', row.id)
                await self._persist(row.id, last_error=f'start failed: {e}'[:250])
        # drop sessions removed from DB / marked dead elsewhere
        live_ids = {r.id for r in rows}
        for sid in list(self.sessions):
            if sid not in live_ids:
                ps = self.sessions.pop(sid)
                if ps.client:
                    await ps.client.disconnect()

    async def close(self):
        for ps in self.sessions.values():
            if ps.client:
                await ps.client.disconnect()
        self.sessions.clear()

    # ---------- acquisition ----------
    def live(self) -> list[PoolSession]:
        return [p for p in self.sessions.values() if not p.dead and p.client is not None]

    def next_available_at(self) -> datetime | None:
        times = [t for p in self.live() if (t := p.available_at(self.s.session_daily_cap)) is not None]
        return min(times) if times else None

    def _higher_waiting(self, priority: int) -> bool:
        return any(n > 0 for p, n in self._waiting.items() if p > priority)

    @asynccontextmanager
    async def acquire(self, priority: int, max_wait: float):
        deadline = time.monotonic() + max_wait
        self._waiting[priority] += 1
        try:
            while True:
                async with self._lock:
                    picked = self._pick(priority)
                    if picked is not None:
                        picked.in_use = True
                        picked.next_free = time.monotonic() + self.s.session_min_interval
                        break
                    nxt = self.next_available_at()
                if nxt is None:
                    raise NoSessionAvailable(None)
                wait = (nxt - _now()).total_seconds()
                if time.monotonic() + max(wait, 0) > deadline:
                    raise NoSessionAvailable(nxt)
                await asyncio.sleep(min(max(wait, 0.05), 0.5))
        finally:
            self._waiting[priority] -= 1
        try:
            yield picked
        finally:
            picked.in_use = False

    def _pick(self, priority: int) -> PoolSession | None:
        if self._higher_waiting(priority):
            return None
        now = _now()
        best = None
        for p in self.live():
            if p.in_use:
                continue
            at = p.available_at(self.s.session_daily_cap, now)
            if at is None or at > now:
                continue
            if best is None or p.checks_today < best.checks_today:
                best = p
        return best

    # ---------- reporting ----------
    async def record_use(self, ps: PoolSession):
        today = _now().date()
        if ps.checks_day != today:
            ps.checks_day, ps.checks_today = today, 0
        ps.checks_today += 1
        values: dict = {'checks_day': today, 'checks_today': ps.checks_today, 'last_used_at': _now()}
        if ps.cooldown_until is not None and ps.cooldown_until <= _now():
            ps.cooldown_until = None
            values.update(status=SessionStatus.active, cooldown_until=None)
        await self._persist(ps.id, **values)

    async def flood(self, ps: PoolSession, seconds: int):
        until = _now() + timedelta(seconds=int(seconds * 1.05) + 1)
        ps.cooldown_until = until
        log.warning('session %s FLOOD_WAIT %ss -> cooldown until %s', ps.id, seconds, until)
        await self._persist(ps.id, status=SessionStatus.cooldown, cooldown_until=until, last_error=f'FLOOD_WAIT_{seconds}')

    async def penalize(self, ps: PoolSession, seconds: float, reason: str):
        ps.next_free = time.monotonic() + seconds
        await self._persist(ps.id, last_error=reason[:250])

    async def mark_dead(self, ps: PoolSession, reason: str):
        ps.dead = True
        log.error('session %s is dead: %s', ps.id, reason)
        await self._persist(ps.id, status=SessionStatus.dead, last_error=reason[:250])
        if ps.client:
            try:
                await ps.client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    async def _persist(self, sid: int, **values):
        try:
            async with sessionmaker()() as db:
                await db.execute(update(MTProtoSession).where(MTProtoSession.id == sid).values(**values))
                await db.commit()
        except Exception:  # noqa: BLE001 — bookkeeping must not break checks
            log.exception('failed to persist session %s state', sid)

    def capacity_per_hour(self) -> int:
        cap = self.s.session_daily_cap
        total = 0
        now = _now()
        for p in self.live():
            if p.cooldown_until and p.cooldown_until > now:
                continue
            left = cap - (p.checks_today if p.checks_day == now.date() else 0)
            per_hour = int(3600 / self.s.session_min_interval) if self.s.session_min_interval > 0 else left
            total += max(0, min(per_hour, left))
        return total
