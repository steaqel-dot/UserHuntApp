"""Pool of MTProto *user* sessions used for account.checkUsername (docs §3).

* every session has a minimum interval between calls and a daily cap; neither is ever exceeded;
* the daily cap is spread over the day: a session spends at most a burst (SESSION_BURST) at once,
  then refills at cap/24h, so the whole budget is not burnt in the first half hour;
* FLOOD_WAIT_X puts a session on cooldown for X seconds (+5 %) and makes its own interval longer
  (×1.5), which slowly returns to the configured minimum after 30 calm minutes; three floods within
  an hour rest the session for at least 30 minutes;
* revoked/banned sessions are marked dead and surfaced in the admin panel;
* callers wait in a fair queue: manual checks go first; monitoring and searches share the accounts
  by weight (weighted fair queuing): every search is its own flow, so a big search cannot starve
  a small one, and paying users' searches weigh double.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from telethon import TelegramClient
from telethon.sessions import StringSession

from app.config import get_settings
from app.db.models import MTProtoSession, SessionStatus
from app.db.session import sessionmaker
from app.services import metrics
from app.services.crypto import decrypt

log = logging.getLogger(__name__)

PRIORITY_MANUAL = 3
PRIORITY_MONITOR = 2
PRIORITY_SEARCH = 1
PRIORITY_WARM = 0  # filling the free-name stock: only budget nobody else wants, never ahead of anyone

MAX_INTERVAL = 60.0  # seconds: the adaptive interval never grows beyond this
CALM_AFTER = 1800.0  # seconds without a flood before the interval starts shrinking again
QUARANTINE = timedelta(minutes=30)  # rest after 3 floods within an hour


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
    # per-account limits set by the limit probe (services/probe.py); 0 = the configured ones
    cap: int = 0
    min_interval: float = 0.0
    probe: bool = False
    # adaptive pace (AIMD); 0 = use the configured minimum
    interval: float = 0.0
    last_flood: float = 0.0  # monotonic
    floods: deque = field(default_factory=lambda: deque(maxlen=10))  # monotonic times of recent floods
    # spreading the daily cap: token bucket (burst 0 = off)
    burst: float = 0.0
    refill: float = 0.0  # tokens per second
    tokens: float = -1.0  # -1 = full on first use
    tokens_at: float = 0.0
    # health numbers for the admin panel
    calls: int = 0
    errors: int = 0
    flood_total: int = 0
    latency_ms: float = 0.0  # moving average of answered calls

    def _tokens(self) -> float:
        if self.burst <= 0:
            return float('inf')
        now = time.monotonic()
        if self.tokens < 0:
            self.tokens, self.tokens_at = self.burst, now
        self.tokens = min(self.burst, self.tokens + (now - self.tokens_at) * self.refill)
        self.tokens_at = now
        return self.tokens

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
        tokens = self._tokens()
        if tokens < 1 and self.refill > 0:
            t = max(t, now + timedelta(seconds=(1 - tokens) / self.refill))
        return t

    def floods_last_hour(self) -> int:
        edge = time.monotonic() - 3600
        return sum(1 for x in self.floods if x >= edge)


@dataclass(eq=False)
class _Waiter:
    priority: int
    flow: str
    weight: float
    seq: int
    deadline: float  # monotonic
    fut: asyncio.Future


def _cls(priority: int) -> str:
    if priority >= PRIORITY_MANUAL:
        return 'manual'
    return 'monitor' if priority == PRIORITY_MONITOR else 'search' if priority == PRIORITY_SEARCH else 'warm'


class SessionPool:
    def __init__(self):
        self.s = get_settings()
        self.sessions: dict[int, PoolSession] = {}
        self._waiters: list[_Waiter] = []
        self._seq = itertools.count()
        self._vtime: dict[str, float] = {}  # weighted fair queuing: virtual time per flow
        self._flow_seen: dict[str, float] = {}
        self._timer: asyncio.TimerHandle | None = None
        self._last_reload = 0.0

    # ---------- lifecycle ----------
    def cap(self, ps: PoolSession) -> int:
        return ps.cap or self.s.session_daily_cap

    def base(self, ps: PoolSession) -> float:
        return ps.min_interval if ps.min_interval > 0 else self._base_interval()

    def setup(self, ps: PoolSession) -> PoolSession:
        """Applies the pacing settings to a session (also after the probe changed its limits)."""
        burst = float(self.s.session_burst)
        ps.burst = min(burst, float(self.cap(ps))) if burst > 0 else 0.0
        ps.refill = self.cap(ps) / 86400 if ps.burst > 0 else 0.0
        return ps

    def spare(self, ps: PoolSession, now: datetime | None = None) -> bool:
        """Budget nobody would use: the burst bucket is nearly full (its refill would be lost), or,
        without pacing, more than half of today's cap is still left."""
        now = now or _now()
        used = ps.checks_today if ps.checks_day == now.date() else 0
        if ps.burst > 0:
            return ps._tokens() >= ps.burst * 0.8 and used < self.cap(ps)
        return used < self.cap(ps) * 0.5

    def has_spare(self) -> bool:
        now = _now()
        return any(
            not p.in_use and (at := p.available_at(self.cap(p), now)) is not None and at <= now and self.spare(p, now) for p in self.live()
        )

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
            ps = self.setup(
                PoolSession(
                    id=row.id,
                    phone_masked=row.phone_masked,
                    client=None,
                    cooldown_until=row.cooldown_until if row.cooldown_until and row.cooldown_until > _now() else None,
                    checks_day=row.checks_day,
                    checks_today=row.checks_today,
                )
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
        self._dispatch()

    async def close(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for ps in self.sessions.values():
            if ps.client:
                await ps.client.disconnect()
        self.sessions.clear()

    # ---------- acquisition ----------
    def live(self) -> list[PoolSession]:
        return [p for p in self.sessions.values() if not p.dead and p.client is not None]

    def _base_interval(self) -> float:
        return max(0.0, float(self.s.session_min_interval))

    def next_available_at(self) -> datetime | None:
        times = [t for p in self.live() if (t := p.available_at(self.cap(p))) is not None]
        return min(times) if times else None

    @asynccontextmanager
    async def acquire(self, priority: int, max_wait: float, flow: str | None = None, weight: float = 1.0):
        """Waits for a session in the fair queue. `flow` groups the calls of one search (or of all
        monitoring); flows of the same class share the accounts in proportion to their weight."""
        loop = asyncio.get_running_loop()
        w = _Waiter(priority, flow or f'p{priority}', max(0.1, weight), next(self._seq), time.monotonic() + max_wait, loop.create_future())
        self._waiters.append(w)
        self._dispatch()
        try:
            picked: PoolSession = await w.fut
        except BaseException:
            if w.fut.done() and not w.fut.cancelled() and w.fut.exception() is None:
                self._release(w.fut.result())  # granted at the very moment the caller gave up
            raise
        finally:
            if w in self._waiters:
                self._waiters.remove(w)
        try:
            yield picked
        finally:
            self._release(picked)

    def _release(self, ps: PoolSession):
        ps.in_use = False
        self._dispatch()

    def _choose(self) -> _Waiter:
        """Manual checks strictly first; monitoring and searches by weighted fair queuing over flows;
        the free-name stock only when nobody else waits."""
        top = max(w.priority for w in self._waiters)
        if top >= PRIORITY_MANUAL:
            cands = [w for w in self._waiters if w.priority >= PRIORITY_MANUAL]
        elif top > PRIORITY_WARM:
            cands = [w for w in self._waiters if w.priority > PRIORITY_WARM]
        else:
            cands = self._waiters
        active = {w.flow for w in cands}
        floor = min((self._vtime[f] for f in active if f in self._vtime), default=0.0)
        for f in active:
            # a flow that was idle gets no credit for it: it starts level with the others
            self._vtime[f] = max(self._vtime.get(f, floor), floor)
        return min(cands, key=lambda w: (self._vtime[w.flow], w.seq))

    def _dispatch(self):
        """Hands free sessions to waiters; fails waiters that cannot be served in time; schedules
        the next wake-up. Called on every enqueue and release, and by its own timer."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._waiters = [w for w in self._waiters if not w.fut.done()]
        if not self._waiters:
            return
        now = _now()
        mono = time.monotonic()
        free = [p for p in self.live() if not p.in_use and (at := p.available_at(self.cap(p), now)) is not None and at <= now]
        while free and self._waiters:
            w = self._choose()
            fit = [p for p in free if self.spare(p, now)] if w.priority <= PRIORITY_WARM else free
            if not fit:
                break  # only stock filling waits, and no account has budget to spare
            p = min(fit, key=lambda p: (p.floods_last_hour(), p.checks_today if p.checks_day == now.date() else 0, p.id))
            free.remove(p)
            self._grant(w, p, mono)
        if not self._waiters:
            return
        nxt = self.next_available_at()
        for w in self._waiters:
            if nxt is None:
                w.fut.set_exception(NoSessionAvailable(None))
            elif mono >= w.deadline or (nxt - now).total_seconds() > w.deadline - mono:
                w.fut.set_exception(NoSessionAvailable(nxt))
        self._waiters = [w for w in self._waiters if not w.fut.done()]
        if not self._waiters:
            return
        wake = min(w.deadline for w in self._waiters) - mono
        idle = [t for p in self.live() if not p.in_use and (t := p.available_at(self.cap(p), now)) is not None and t > now]
        if idle:
            wake = min(wake, (min(idle) - now).total_seconds())
        self._timer = asyncio.get_running_loop().call_later(max(0.01, wake), self._dispatch)

    def _grant(self, w: _Waiter, p: PoolSession, mono: float):
        p.in_use = True
        p.next_free = mono + max(self.base(p), p.interval)
        if p.burst > 0:
            p._tokens()
            p.tokens -= 1
        self._vtime[w.flow] = self._vtime.get(w.flow, 0.0) + 1.0 / w.weight
        self._flow_seen[w.flow] = mono
        self._waiters.remove(w)
        w.fut.set_result(p)
        metrics.bump(f'grant_{_cls(w.priority)}')
        if len(self._flow_seen) > 200:  # forget flows that have been quiet for 10 minutes
            edge = mono - 600
            for f in [f for f, t in self._flow_seen.items() if t < edge]:
                self._flow_seen.pop(f, None)
                self._vtime.pop(f, None)

    def queue(self) -> dict:
        """Who is waiting right now, for the admin panel and the search ETA."""
        by: dict[str, int] = {'manual': 0, 'monitor': 0, 'search': 0, 'warm': 0}
        flows: set[str] = set()
        for w in self._waiters:
            if w.fut.done():
                continue
            by[_cls(w.priority)] += 1
            if w.priority == PRIORITY_SEARCH:
                flows.add(w.flow)
        return {**by, 'search_flows': len(flows)}

    # ---------- reporting ----------
    async def record_use(self, ps: PoolSession, latency: float | None = None):
        today = _now().date()
        if ps.checks_day != today:
            ps.checks_day, ps.checks_today = today, 0
        ps.checks_today += 1
        ps.calls += 1
        if latency is not None:
            ms = latency * 1000
            ps.latency_ms = ms if ps.latency_ms == 0 else ps.latency_ms * 0.9 + ms * 0.1
        base = self.base(ps)
        if base > 0 and ps.interval > base and time.monotonic() - ps.last_flood > CALM_AFTER:
            ps.interval = max(base, ps.interval * 0.97)  # slowly back to the configured pace
        values: dict = {'checks_day': today, 'checks_today': ps.checks_today, 'last_used_at': _now()}
        if ps.cooldown_until is not None and ps.cooldown_until <= _now():
            ps.cooldown_until = None
            values.update(status=SessionStatus.active, cooldown_until=None)
        await self._persist(ps.id, **values)

    async def flood(self, ps: PoolSession, seconds: int):
        mono = time.monotonic()
        ps.flood_total += 1
        ps.last_flood = mono
        ps.floods.append(mono)
        metrics.bump('flood')
        base = self.base(ps)
        if base > 0:
            ps.interval = min(MAX_INTERVAL, max(base, ps.interval) * 1.5)
        until = _now() + timedelta(seconds=int(seconds * 1.05) + 1)
        if ps.floods_last_hour() >= 3:
            until = max(until, _now() + QUARANTINE)  # this account is being pushed too hard: let it rest
        ps.cooldown_until = until
        log.warning('session %s FLOOD_WAIT %ss -> cooldown until %s (interval %.1fs)', ps.id, seconds, until, max(base, ps.interval))
        await self._persist(ps.id, status=SessionStatus.cooldown, cooldown_until=until, last_error=f'FLOOD_WAIT_{seconds}')

    async def penalize(self, ps: PoolSession, seconds: float, reason: str):
        ps.errors += 1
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

    def _per_hour(self, p: PoolSession, now: datetime) -> int:
        cap = self.cap(p)
        if p.dead or (p.cooldown_until and p.cooldown_until > now):
            return 0
        left = cap - (p.checks_today if p.checks_day == now.date() else 0)
        interval = max(self.base(p), p.interval)
        per_hour = int(3600 / interval) if interval > 0 else left
        if p.burst > 0:
            per_hour = min(per_hour, int(p._tokens() + p.refill * 3600))
        return max(0, min(per_hour, left))

    def capacity_per_hour(self) -> int:
        now = _now()
        return sum(self._per_hour(p, now) for p in self.live())

    def snapshot(self) -> list[dict]:
        """Health of every session for the admin panel."""
        now = _now()
        return [
            {
                'id': p.id,
                'interval': round(max(self.base(p), p.interval), 2),
                'cap': self.cap(p),
                'probe': p.probe,
                'checks_today': p.checks_today if p.checks_day == now.date() else 0,
                'tokens': None if p.burst <= 0 else round(p._tokens(), 1),
                'per_hour': self._per_hour(p, now),
                'calls': p.calls,
                'errors': p.errors,
                'floods': p.flood_total,
                'floods_1h': p.floods_last_hour(),
                'latency_ms': round(p.latency_ms),
                'in_use': p.in_use,
                'dead': p.dead,
            }
            for p in self.sessions.values()
        ]
