"""Fragment (fragment.com) collectible username lookup.

Fragment has no documented public API, so we read the public lot page
https://fragment.com/username/<name>. The parser relies on several independent signals
(status header text, tm-status-* classes, search-result rows). When none of them is
recognised we return status "unknown" and record a parser failure for the admin panel —
we never guess a status. Run `python -m app.cli selftest` after deploy to verify it live.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import asdict, dataclass

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from app.config import get_settings

log = logging.getLogger(__name__)
BASE = 'https://fragment.com'
UA = 'Mozilla/5.0 (compatible; UserHuntBot/1.0; +https://t.me/UserHuntApp)'

# text on the page -> normalised status
_TEXT_STATUS = [
    ('on auction', 'auction'),
    ('for sale', 'for_sale'),
    ('unavailable', 'unavailable'),
    ('not available', 'unavailable'),
    ('available', 'available'),
    ('sold', 'sold'),
    ('taken', 'taken'),
]
_CLASS_STATUS = {'tm-status-avail': 'available', 'tm-status-taken': 'taken', 'tm-status-unavail': 'unavailable'}

BUYABLE = {'available', 'auction', 'for_sale'}
OWNED = {'sold', 'taken'}


class FragmentError(Exception):
    """Network/HTTP problem talking to Fragment."""


class FragmentParseError(Exception):
    """Page fetched but its markup was not recognised."""


@dataclass
class FragmentInfo:
    status: str  # available | auction | for_sale | sold | taken | unavailable | unknown
    price_ton: str | None
    ends_at: str | None
    url: str

    def to_dict(self) -> dict:
        return asdict(self)


def _status_from_text(text: str) -> str | None:
    t = ' '.join(text.lower().split())
    for needle, status in _TEXT_STATUS:
        if needle in t:
            return status
    return None


def _status_from_node(node: Node) -> str | None:
    cls = node.attributes.get('class') or ''
    for c, st in _CLASS_STATUS.items():
        if c in cls:
            # avail can be "Available", "On auction" or "For sale" — refine by text
            if st == 'available':
                return _status_from_text(node.text()) or 'available'
            return _status_from_text(node.text()) or st
    return _status_from_text(node.text())


def _price(text: str) -> str | None:
    m = re.search(r'(\d[\d,\s]*(?:\.\d+)?)', text.replace('\xa0', ' '))
    if not m:
        return None
    return re.sub(r'[,\s]', '', m.group(1)) or None


def _first_price(root: Node | HTMLParser) -> str | None:
    for sel in ('.tm-section-bid-info .icon-ton', '.table-cell-value.tm-value.icon-ton', '.icon-ton'):
        for n in root.css(sel):
            p = _price(n.text())
            if p:
                return p
    return None


def parse_lot_page(html: str, username: str) -> FragmentInfo:
    """Parses https://fragment.com/username/<name>."""
    tree = HTMLParser(html)
    url = f'{BASE}/username/{username}'
    status = None
    for sel in ('.tm-section-header-status', '.tm-section-header [class*="tm-status-"]'):
        node = tree.css_first(sel)
        if node is not None:
            status = _status_from_node(node)
            if status:
                break
    if status is None:
        raise FragmentParseError('status element not found on lot page')

    # Make sure the page is about the requested name (guards against redirects to other lots).
    header = tree.css_first('.tm-section-header-domain') or tree.css_first('.tm-section-header h1') or tree.css_first('title')
    if header is not None:
        h = header.text().lower()
        if username not in h:
            raise FragmentParseError('lot page belongs to another username')

    ends_at = None
    if status == 'auction':
        t = tree.css_first('.tm-section-countdown-wrap time[datetime]') or tree.css_first('time[datetime]')
        if t is not None:
            ends_at = t.attributes.get('datetime')
    price = _first_price(tree) if status in BUYABLE | {'sold'} else None
    return FragmentInfo(status=status, price_ton=price, ends_at=ends_at, url=url)


def parse_search_page(html: str, username: str) -> FragmentInfo:
    """Parses https://fragment.com/?query=<name> (where Fragment redirects names that have no lot page)."""
    tree = HTMLParser(html)
    url = f'{BASE}/username/{username}'
    rows = tree.css('a.tm-row-selectable, tr.tm-row-selectable')
    table = tree.css_first('.tm-table') or tree.css_first('table')
    if not rows and table is None:
        raise FragmentParseError('search results table not found')
    for row in rows:
        href = row.attributes.get('href') or ''
        link = row if href else row.css_first('a[href]')
        href = (link.attributes.get('href') if link is not None else '') or ''
        if href.rstrip('/').lower().endswith(f'/username/{username}'):
            st_node = row.css_first('[class*="tm-status-"]') or row.css_first('.table-cell-status-thin')
            status = _status_from_node(st_node) if st_node is not None else None
            if not status:
                raise FragmentParseError('row without recognisable status')
            price = _first_price(row) if status in BUYABLE | {'sold'} else None
            return FragmentInfo(status=status, price_ton=price, ends_at=None, url=url)
    # A well-formed results page without this exact name: it is not a Fragment lot.
    return FragmentInfo(status='unavailable', price_ton=None, ends_at=None, url=url)


_LOT_NAME = re.compile(r'^/username/([a-z0-9_]{4,32})$')


def parse_listing(html: str) -> list[FragmentInfo]:
    """Parses a public listing page (https://fragment.com/?query=&filter=sale|auction&sort=...):
    the lots that can be bought right now. Raises FragmentParseError when the table is missing."""
    tree = HTMLParser(html)
    rows = tree.css('tr.tm-row-selectable')
    if not rows and tree.css_first('.tm-table') is None:
        raise FragmentParseError('listing table not found')
    out: dict[str, FragmentInfo] = {}
    for row in rows:
        link = row.css_first('a[href^="/username/"]')
        m = _LOT_NAME.match((link.attributes.get('href') or '').lower()) if link is not None else None
        if m is None:
            continue  # the "Show more" row and anything unexpected
        name = m.group(1)
        node = row.css_first('.wide-last-col [class*="tm-status-"]') or row.css_first('[class*="tm-status-"]')
        status = _status_from_node(node) if node is not None else None
        if status not in BUYABLE:
            continue
        t = row.css_first('time[datetime]')
        ends_at = t.attributes.get('datetime') if status == 'auction' and t is not None else None
        out[name] = FragmentInfo(status=status, price_ton=_first_price(row), ends_at=ends_at, url=f'{BASE}/username/{name}')
    return list(out.values())


class FragmentClient:
    def __init__(self, redis=None, client: httpx.AsyncClient | None = None):
        s = get_settings()
        self._redis = redis
        self._client = client or httpx.AsyncClient(
            timeout=s.fragment_timeout,
            headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'},
            follow_redirects=True,
        )
        self._sem = asyncio.Semaphore(3)
        self._ttl = s.fragment_cache_ttl

    async def close(self):
        await self._client.aclose()

    async def _mark(self, ok: bool):
        if self._redis is not None:
            await self._redis.set('fragment:last_ok' if ok else 'fragment:last_fail', int(time.time()))

    async def lookup(self, username: str) -> FragmentInfo:
        key = f'frag:{username}'
        if self._redis is not None:
            cached = await self._redis.get(key)
            if cached:
                return FragmentInfo(**json.loads(cached))
        info = await self._fetch(username)
        if self._redis is not None and info.status != 'unknown':
            await self._redis.set(key, json.dumps(info.to_dict()), ex=self._ttl)
        return info

    async def listing(self, query: str = '', filter_: str = 'sale', sort: str = 'price_asc') -> dict[str, FragmentInfo]:
        """One public listing page (up to ~500 lots): {username: info} of lots that can be bought now."""
        url = f'{BASE}/'
        params = {'query': query, 'filter': filter_, 'sort': sort}
        async with self._sem:
            for attempt in range(2):
                try:
                    r = await self._client.get(url, params=params)
                except httpx.HTTPError as e:
                    if attempt:
                        raise FragmentError(type(e).__name__) from e
                    await asyncio.sleep(2.0)
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    if attempt:
                        raise FragmentError(f'HTTP {r.status_code}')
                    await asyncio.sleep(3.0)
                    continue
                if r.status_code != 200:
                    raise FragmentError(f'HTTP {r.status_code}')
                try:
                    lots = parse_listing(r.text)
                except FragmentParseError as e:
                    log.warning('fragment listing parse failed (%s): %s', params, e)
                    await self._mark(False)
                    return {}
                await self._mark(True)
                return {i.url.rsplit('/', 1)[-1]: i for i in lots}
        return {}

    async def _fetch(self, username: str) -> FragmentInfo:
        url = f'{BASE}/username/{username}'
        last_exc: Exception | None = None
        async with self._sem:
            for attempt in range(3):
                try:
                    r = await self._client.get(url)
                except httpx.HTTPError as e:
                    last_exc = e
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    last_exc = FragmentError(f'HTTP {r.status_code}')
                    await asyncio.sleep(2.0 * (attempt + 1))
                    continue
                if r.status_code == 404:
                    return FragmentInfo('unavailable', None, None, url)
                if r.status_code != 200:
                    raise FragmentError(f'HTTP {r.status_code}')
                final_path = r.url.path.rstrip('/').lower()
                try:
                    if final_path == f'/username/{username}':
                        info = parse_lot_page(r.text, username)
                    else:
                        info = parse_search_page(r.text, username)
                except FragmentParseError as e:
                    log.warning('fragment parse failed for %s: %s', username, e)
                    await self._mark(False)
                    return FragmentInfo('unknown', None, None, url)
                await self._mark(True)
                return info
        raise FragmentError(str(last_exc) if last_exc else 'fragment unreachable')
