"""Cheap pre-filter for auto search: the public page https://t.me/<username>.

When the page shows a profile, channel, group or bot title, the name is certainly taken, so the
search skips the MTProto call. Anything else (no title, HTTP error, rate limit, unknown markup)
returns None and the name goes to the normal MTProto check. This filter can only say "taken";
it never says "free".
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

log = logging.getLogger(__name__)
UA = 'Mozilla/5.0 (compatible; UserHuntBot/1.0; +https://t.me/UserHuntApp)'


def is_taken_page(html: str) -> bool:
    """True only when the page carries a non-empty peer title (tgme_page_title)."""
    node = HTMLParser(html).css_first('.tgme_page_title')
    return bool(node and node.text(strip=True))


class TmeClient:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        concurrency: int = 6,
        timeout: float = 4.0,
    ):
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'},
            follow_redirects=False,
        )
        self._sem = asyncio.Semaphore(concurrency)
        self._paused_until = 0.0  # set after a rate limit / failure burst
        self._fails = 0

    async def close(self):
        await self._client.aclose()

    @property
    def paused(self) -> bool:
        return time.monotonic() < self._paused_until

    def _fail(self, why: str):
        self._fails += 1
        if self._fails >= 5:
            self._paused_until = time.monotonic() + 120
            self._fails = 0
            log.warning('t.me pre-filter paused for 2 min: %s', why)

    async def taken(self, username: str) -> bool | None:
        """True = certainly taken. None = unknown (check with MTProto)."""
        if self.paused:
            return None
        async with self._sem:
            try:
                r = await self._client.get(f'https://t.me/{username}')
            except httpx.HTTPError as e:
                self._fail(type(e).__name__)
                return None
        if r.status_code == 429:
            self._paused_until = time.monotonic() + 300
            log.warning('t.me rate limit: pre-filter paused for 5 min')
            return None
        if r.status_code != 200:
            self._fail(f'HTTP {r.status_code}')
            return None
        self._fails = 0
        return True if is_taken_page(r.text) else None
