"""Local Telegram username syntax rules (docs §1.2). No network, no charge."""

import re

_ALLOWED = re.compile(r'^[a-z0-9_]+$')
REGULAR_MIN = 5
COLLECTIBLE_MIN = 4
MAX_LEN = 32


def normalize(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r'^(https?://)?(t\.me|telegram\.me)/', '', s, flags=re.I)
    return s.lstrip('@').lower()


def issue(u: str, min_len: int = COLLECTIBLE_MIN) -> str | None:
    """Returns a short reason code or None when the username is syntactically valid."""
    if not u or not _ALLOWED.match(u):
        return 'chars'
    if len(u) < min_len:
        return 'short'
    if len(u) > MAX_LEN:
        return 'long'
    if not u[0].isalpha():
        return 'start'
    if u.endswith('_'):
        return 'end'
    if '__' in u:
        return 'double'
    return None


def is_valid(u: str, min_len: int = COLLECTIBLE_MIN) -> bool:
    return issue(u, min_len) is None


def collectible_only(u: str) -> bool:
    """Usernames shorter than 5 chars can only exist as Fragment collectibles."""
    return len(u) < REGULAR_MIN
