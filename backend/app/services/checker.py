"""Username checking: local rules -> MTProto account.checkUsername -> Fragment (docs §1.4).

Never invents a status: every result comes from a real Telegram/Fragment answer or from the
documented local syntax rules. Technical failures produce status "error" (or raise
CheckerUnavailable) so callers can refund.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass
from datetime import datetime

from telethon import errors as tle
from telethon.tl.functions.account import CheckUsernameRequest

from app.config import get_settings
from app.services import metrics, validation
from app.services.fragment import (
    BUYABLE,
    OWNED,
    FragmentClient,
    FragmentError,
    FragmentInfo,
)
from app.services.session_pool import NoSessionAvailable, SessionPool
from app.services.tme import TmeClient

log = logging.getLogger(__name__)

_DEAD_ERRORS = (
    tle.AuthKeyUnregisteredError,
    tle.AuthKeyDuplicatedError,
    tle.SessionRevokedError,
    tle.SessionExpiredError,
    tle.UserDeactivatedError,
    tle.UserDeactivatedBanError,
)


class CheckerUnavailable(Exception):
    def __init__(
        self,
        available_at: datetime | None,
        reason: str = 'no MTProto session available',
    ):
        super().__init__(reason)
        self.available_at = available_at


@dataclass
class Outcome:
    username: str
    status: str  # UStatus value
    source: str  # mtproto | fragment | local
    fragment: dict | None = None
    error_code: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self))


class Checker:
    def __init__(
        self,
        pool: SessionPool,
        fragment: FragmentClient,
        redis=None,
        tme: TmeClient | None = None,
    ):
        self.pool = pool
        self.fragment = fragment
        self.redis = redis
        self.tme = tme
        self.s = get_settings()

    async def check(
        self,
        username: str,
        priority: int,
        *,
        with_fragment: bool,
        max_wait: float,
        prefilter: bool = False,
        flow: str | None = None,
        weight: float = 1.0,
        fragment_first: bool = False,
    ) -> Outcome:
        """`flow`/`weight` place the call in the pool's fair queue (one flow per search).
        `fragment_first`: the name is a listed Fragment lot (from the lot index), so Fragment is
        asked first and an account is used only if Fragment does not know the name."""
        u = validation.normalize(username)
        if validation.issue(u):
            metrics.bump('src_local')
            return Outcome(u, 'invalid', 'local', error_code=f'LOCAL_{validation.issue(u).upper()}')

        cache_key = f'chk:{int(with_fragment)}:{u}'
        if self.redis is not None:
            cached = await self.redis.get(cache_key)
            if cached:
                metrics.bump('src_cache')
                return Outcome(**json.loads(cached))

        out = None
        if validation.collectible_only(u):
            out = await self._fragment_only(u)
        elif fragment_first:
            info = await self._fragment_for(u)
            if info is not None and info.status in BUYABLE:
                out = Outcome(u, 'fragment_available', 'fragment', info.to_dict())
            elif info is not None and info.status in OWNED:
                out = Outcome(u, 'fragment_sold', 'fragment', info.to_dict())
        if out is None and not validation.collectible_only(u):
            if prefilter and self.tme is not None and await self.tme.taken(u):
                # the public page shows a real profile/channel/bot: certainly taken, no account call spent
                out = Outcome(u, 'taken', 'tme')
            else:
                out = await self._mtproto(u, priority, with_fragment, max_wait, flow, weight)

        metrics.bump(f'src_{out.source}' if out.source in ('mtproto', 'tme', 'fragment', 'local') else 'src_mtproto')
        if out.status == 'error':
            metrics.bump('errors')
        if self.redis is not None and out.status != 'error':
            await self.redis.set(cache_key, out.to_json(), ex=self.s.check_cache_ttl)
        return out

    # ---------- Fragment-only (4-char collectibles) ----------
    async def _fragment_only(self, u: str) -> Outcome:
        try:
            info = await self.fragment.lookup(u)
        except FragmentError as e:
            return Outcome(u, 'error', 'fragment', error_code=f'FRAGMENT_{e}'[:60])
        if info.status in BUYABLE:
            return Outcome(u, 'fragment_available', 'fragment', info.to_dict())
        if info.status in OWNED:
            return Outcome(u, 'fragment_sold', 'fragment', info.to_dict())
        if info.status == 'unavailable':
            # 4-char names exist only as Fragment lots; not listed -> cannot be obtained
            return Outcome(u, 'invalid', 'fragment', info.to_dict(), error_code='NOT_ON_FRAGMENT')
        return Outcome(u, 'fragment_unknown', 'fragment', info.to_dict())

    async def _fragment_for(self, u: str) -> FragmentInfo | None:
        try:
            return await self.fragment.lookup(u)
        except FragmentError as e:
            log.warning('fragment lookup for %s failed: %s', u, e)
            return None

    # ---------- MTProto ----------
    async def _mtproto(self, u: str, priority: int, with_fragment: bool, max_wait: float, flow: str | None = None, weight: float = 1.0) -> Outcome:
        attempts = 0
        while True:
            attempts += 1
            if attempts > 6:
                return Outcome(u, 'error', 'mtproto', error_code='TOO_MANY_RETRIES')
            try:
                async with self.pool.acquire(priority, max_wait, flow, weight) as ps:
                    metrics.bump('mt_calls')
                    started = time.monotonic()
                    try:
                        ok = await asyncio.wait_for(ps.client(CheckUsernameRequest(u)), timeout=20)
                        await self.pool.record_use(ps, time.monotonic() - started)
                        result = 'free' if ok else 'taken'
                    except tle.FloodWaitError as e:
                        await self.pool.flood(ps, e.seconds)
                        continue
                    except tle.UsernamePurchaseAvailableError:
                        await self.pool.record_use(ps)
                        result = 'purchase'
                    except tle.UsernameOccupiedError:
                        await self.pool.record_use(ps)
                        result = 'taken'
                    except tle.UsernameInvalidError:
                        await self.pool.record_use(ps)
                        result = 'invalid'
                    except _DEAD_ERRORS as e:
                        await self.pool.mark_dead(ps, type(e).__name__)
                        continue
                    except tle.RPCError as e:
                        msg = (getattr(e, 'message', '') or type(e).__name__).upper()
                        seconds = getattr(e, 'seconds', None)
                        if 'FLOOD' in msg and seconds:
                            await self.pool.flood(ps, int(seconds))
                            continue
                        await self.pool.penalize(ps, 10, f'RPC {msg}')
                        return Outcome(u, 'error', 'mtproto', error_code=msg[:60])
                    except (TimeoutError, ConnectionError, OSError) as e:
                        await self.pool.penalize(ps, 30, f'network: {type(e).__name__}')
                        continue
            except NoSessionAvailable as e:
                raise CheckerUnavailable(e.available_at) from e
            break

        if result == 'free':
            return Outcome(u, 'free', 'mtproto')
        if result == 'invalid':
            return Outcome(u, 'invalid', 'mtproto', error_code='USERNAME_INVALID')
        if result == 'purchase':
            info = await self._fragment_for(u)
            if info is None or info.status == 'unknown':
                return Outcome(u, 'fragment_unknown', 'mtproto', info.to_dict() if info else None)
            if info.status in OWNED:
                return Outcome(u, 'fragment_sold', 'fragment', info.to_dict())
            return Outcome(u, 'fragment_available', 'fragment', info.to_dict())
        # taken
        if with_fragment:
            info = await self._fragment_for(u)
            if info is not None and info.status in OWNED:
                return Outcome(u, 'fragment_sold', 'fragment', info.to_dict())
            if info is not None and info.status in BUYABLE:
                # owned collectible listed for resale
                return Outcome(u, 'fragment_available', 'fragment', info.to_dict())
        return Outcome(u, 'taken', 'mtproto')
