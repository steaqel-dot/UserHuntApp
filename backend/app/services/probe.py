"""Finding Telegram's real limits for account.checkUsername on a few accounts (Search Engine 2.0).

Telegram publishes no limits for this call; 4 s between calls and 400 a day are our own careful
guesses. The probe tunes PROBE_SESSIONS accounts (the newest ones, 1 by default), one small step at a time:

* every PROBE_STEP_MINUTES without a FloodWait, if the account really worked during the step
  (20+ calls), its interval drops by 0.25 s, down to PROBE_MIN_INTERVAL at most;
* if it used 90 % of its daily cap that day, the cap grows by 50, up to PROBE_MAX_CAP;
* a FloodWait records where it happened (interval, cap, checks that day), steps the account back
  (+0.5 s, cap -50, never below the normal settings) and freezes the probe for 6 hours. The pool's
  own flood handling (cooldown, slower pace, rest after 3 floods) works as for any account.

The probe never touches the other accounts. Once a probe account has stayed calm for 3 days, the
admin panel suggests its numbers for SESSION_MIN_INTERVAL / SESSION_DAILY_CAP; changing them for
everyone stays a human decision. State lives in Redis, so a restart continues where it stopped.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime

from app.config import get_settings
from app.services.session_pool import SessionPool

log = logging.getLogger(__name__)

KEY = 'probe:{}'
STEP_CAP = 50
STEP_INTERVAL = 0.25
BACK_INTERVAL = 0.5
FREEZE = 6 * 3600  # seconds without steps after a flood
SUGGEST_AFTER = 72 * 3600  # calm seconds before the numbers are suggested for every account
MIN_CALLS = 20  # calls a step needs to count


async def _load(redis, sid: int) -> dict | None:
    try:
        raw = await redis.get(KEY.format(sid))
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        return None


async def _save(redis, sid: int, st: dict):
    try:
        await redis.set(KEY.format(sid), json.dumps(st))
    except Exception:  # noqa: BLE001
        log.warning('probe state of session %s not saved', sid)


async def tick(pool: SessionPool, redis) -> list[dict]:
    """One step of the probe (called by the checker's maintenance loop). Returns its report."""
    s = get_settings()
    base_interval, base_cap = float(s.session_min_interval), int(s.session_daily_cap)
    live = sorted(pool.live(), key=lambda p: p.id)
    chosen = {p.id for p in live[-s.probe_sessions :]} if s.probe_sessions > 0 and base_interval > 0 else set()
    now = time.time()
    report = []
    for p in pool.sessions.values():
        if p.id not in chosen:
            if p.probe:  # no longer probed: back to the normal settings
                p.probe, p.cap, p.min_interval = False, 0, 0.0
                pool.setup(p)
            continue
        st = await _load(redis, p.id) or {
            'cap': base_cap,
            'interval': base_interval,
            'floods_seen': p.flood_total,
            'calls_at_step': p.calls,
            'last_step': now,
            'calm_since': now,
            'frozen_until': 0,
            'hints': [],
        }
        # counters live in memory: after a restart they start again from zero
        st['floods_seen'] = min(st['floods_seen'], p.flood_total)
        st['calls_at_step'] = min(st['calls_at_step'], p.calls)
        today = p.checks_today if p.checks_day == datetime.now(UTC).date() else 0
        if p.flood_total > st['floods_seen']:
            st['hints'] = [
                *st['hints'][-9:],
                {'at': datetime.now(UTC).isoformat(timespec='seconds'), 'interval': st['interval'], 'cap': st['cap'], 'checks_today': today},
            ]
            st['interval'] = round(min(60.0, st['interval'] + BACK_INTERVAL), 2)
            st['cap'] = max(base_cap, st['cap'] - STEP_CAP)
            st['floods_seen'] = p.flood_total
            st['calm_since'] = now
            st['frozen_until'] = now + FREEZE
            log.warning('probe: session %s flooded at %.2fs / cap %s; stepping back', p.id, st['hints'][-1]['interval'], st['hints'][-1]['cap'])
        elif now - st['last_step'] >= s.probe_step_minutes * 60 and now >= st['frozen_until']:
            if p.calls - st['calls_at_step'] >= MIN_CALLS:
                st['interval'] = round(max(float(s.probe_min_interval), st['interval'] - STEP_INTERVAL), 2)
            if today >= st['cap'] * 0.9 and st['cap'] < s.probe_max_cap:
                st['cap'] = min(int(s.probe_max_cap), st['cap'] + STEP_CAP)
            st['last_step'] = now
            st['calls_at_step'] = p.calls
        p.probe, p.cap, p.min_interval = True, int(st['cap']), float(st['interval'])
        pool.setup(p)
        await _save(redis, p.id, st)
        calm = now - st['calm_since']
        report.append(
            {
                'id': p.id,
                'cap': st['cap'],
                'interval': st['interval'],
                'calm_hours': round(calm / 3600, 1),
                'floods': len(st['hints']),
                'last_flood': st['hints'][-1] if st['hints'] else None,
                # calm for 3 days at these numbers: they look safe for every account
                'suggest': {'interval': st['interval'], 'cap': st['cap']}
                if calm >= SUGGEST_AFTER and (st['interval'] < base_interval or st['cap'] > base_cap)
                else None,
            }
        )
    return report
