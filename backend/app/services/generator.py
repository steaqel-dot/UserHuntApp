"""Deterministic candidate stream for auto search and the generator.

Candidate #N for a given (seed, filters, pattern) is always the same, so a search job can be
resumed after a crash simply by skipping the first `cursor` candidates — no re-charging, no
duplicate checks (docs §2.5).
"""

from __future__ import annotations

import random
import string
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache

from app.services import validation
from app.services.words import words_by_len

LETTERS = string.ascii_lowercase
DIGITS = string.digits
VOWELS = 'aeiou'
CONSONANTS = 'bcdfghjklmnprstvzx'
# softer consonants read better in short names
NICE_CONSONANTS = 'bdklmnprstvz'

PATTERNS = ('word', 'pronounceable', 'repeat', 'word_number', 'short')
CHARS = ('letters', 'digits', 'mixed')
CATEGORIES = ('regular', 'collectible', 'all')


@dataclass(frozen=True)
class Spec:
    length_min: int
    length_max: int
    chars: str = 'letters'
    allow_underscore: bool = False
    starts_with: str = ''
    ends_with: str = ''
    contains: str = ''
    category: str = 'regular'
    mode: str = 'auto'  # auto | generator
    pattern: str | None = None

    @property
    def min_valid_len(self) -> int:
        return validation.REGULAR_MIN if self.category == 'regular' else validation.COLLECTIBLE_MIN

    @classmethod
    def from_filters(cls, filters: dict, mode: str, pattern: str | None) -> Spec:
        return cls(
            length_min=int(filters['length_min']),
            length_max=int(filters['length_max']),
            chars=filters.get('chars', 'letters'),
            allow_underscore=bool(filters.get('allow_underscore', False)),
            starts_with=filters.get('starts_with', '') or '',
            ends_with=filters.get('ends_with', '') or '',
            contains=filters.get('contains', '') or '',
            category=filters.get('category', 'regular'),
            mode=mode,
            pattern=pattern,
        )


def spec_problem(spec: Spec) -> str | None:
    """Validates that the filters can produce at least something. Returns a message or None."""
    lo = max(spec.length_min, spec.min_valid_len)
    if spec.length_max < lo or spec.length_max > validation.MAX_LEN:
        return 'length range is impossible'
    fixed = len(spec.starts_with) + len(spec.ends_with) + len(spec.contains)
    if fixed > spec.length_max:
        return 'prefix/suffix/contains are longer than the maximum length'
    for part in (spec.starts_with, spec.ends_with, spec.contains):
        if part and any(c not in LETTERS + DIGITS + '_' for c in part):
            return 'only a-z, 0-9 and _ are allowed'
    if spec.starts_with and not spec.starts_with[0].isalpha():
        return 'username must start with a letter'
    if spec.ends_with.endswith('_'):
        return 'username cannot end with _'
    if spec.chars not in CHARS or spec.category not in CATEGORIES:
        return 'invalid filter value'
    if spec.mode == 'generator' and spec.pattern not in PATTERNS:
        return 'invalid pattern'
    return None


def matches(u: str, spec: Spec) -> bool:
    if validation.issue(u, spec.min_valid_len):
        return False
    if not (spec.length_min <= len(u) <= spec.length_max):
        return False
    if spec.starts_with and not u.startswith(spec.starts_with):
        return False
    if spec.ends_with and not u.endswith(spec.ends_with):
        return False
    if spec.contains and spec.contains not in u:
        return False
    if '_' in u and not spec.allow_underscore and '_' not in (spec.starts_with + spec.ends_with + spec.contains):
        return False
    if spec.mode == 'auto':
        free_part = u[len(spec.starts_with) : len(u) - len(spec.ends_with) if spec.ends_with else None]
        if spec.chars == 'letters' and any(c.isdigit() for c in free_part):
            return False
        if spec.chars == 'digits':
            body = free_part.rstrip(DIGITS)
            if any(c.isdigit() for c in body):
                return False
    return True


# ---------- building blocks ----------
def _pronounceable(rng: random.Random, n: int, start_vowel: bool | None = None) -> str:
    if n <= 0:
        return ''
    vowel = rng.random() < 0.35 if start_vowel is None else start_vowel
    out = []
    for _ in range(n):
        out.append(rng.choice(VOWELS if vowel else (NICE_CONSONANTS if rng.random() < 0.8 else CONSONANTS)))
        vowel = not vowel
    return ''.join(out)


def _random_letters(rng: random.Random, n: int) -> str:
    return ''.join(rng.choice(LETTERS) for _ in range(n))


def _repeat(rng: random.Random, n: int) -> str:
    if n <= 0:
        return ''
    kind = rng.randrange(5)
    a, b = rng.choice(NICE_CONSONANTS), rng.choice(VOWELS)
    if kind == 0:  # ababa
        return ''.join(a if i % 2 == 0 else b for i in range(n))
    if kind == 1:  # palindrome
        half = _pronounceable(rng, (n + 1) // 2)
        return (half + half[::-1][n % 2 :])[:n] if n > 1 else half
    if kind == 2:  # abcabc
        unit = _pronounceable(rng, rng.choice((2, 3)))
        return (unit * (n // len(unit) + 1))[:n]
    if kind == 3:  # xxyxx
        c = rng.choice(LETTERS)
        mid = rng.choice(LETTERS)
        s = [c] * n
        s[n // 2] = mid
        return ''.join(s)
    return rng.choice(LETTERS) * n  # aaaaa


@lru_cache(maxsize=256)
def _words_containing(n: int, part: str) -> tuple[str, ...]:
    return tuple(w for w in words_by_len().get(n, ()) if part in w)


def _word(rng: random.Random, n: int, contains: str = '') -> str | None:
    if contains:
        pool = _words_containing(n, contains)
        if pool:
            return rng.choice(pool)
        # no dictionary word fits: wrap the required part with pronounceable letters
        rest = n - len(contains)
        if rest < 0:
            return None
        left = rng.randint(0, rest)
        return _pronounceable(rng, left) + contains + _pronounceable(rng, rest - left)
    pool = words_by_len().get(n)
    if pool and (n < 6 or rng.random() < 0.7):
        return rng.choice(pool)
    if n >= 6:  # two words joined
        for _ in range(30):
            k = rng.randint(3, n - 3)
            p1, p2 = words_by_len().get(k), words_by_len().get(n - k)
            if p1 and p2:
                return rng.choice(p1) + rng.choice(p2)
    return rng.choice(pool) if pool else None


def _insert(s: str, part: str, rng: random.Random) -> str:
    if not part:
        return s
    pos = rng.randint(0, max(0, len(s) - len(part)))
    return (s[:pos] + part + s[pos + len(part) :])[: max(len(s), len(part))]


def _one(rng: random.Random, spec: Spec) -> str | None:
    lo = max(spec.length_min, spec.min_valid_len)
    hi = spec.length_max
    if spec.pattern == 'short' and spec.mode == 'generator':
        hi = lo
    total = rng.randint(lo, hi)
    pre, suf = spec.starts_with, spec.ends_with
    n = total - len(pre) - len(suf)
    if n < 0:
        return None

    if spec.mode == 'generator':
        p = spec.pattern
        if p == 'word':
            body = _word(rng, n, spec.contains) or ''
        elif p == 'word_number':
            digits = min(n - 1, rng.choice((1, 1, 2))) if n > 1 else 0
            body = (_word(rng, n - digits) or _pronounceable(rng, n - digits)) + ''.join(rng.choice(DIGITS) for _ in range(digits))
        elif p == 'repeat':
            body = _repeat(rng, n)
        else:  # pronounceable / short
            body = _pronounceable(rng, n, start_vowel=False if not pre else None)
    else:
        if spec.chars == 'letters':
            body = _pronounceable(rng, n) if rng.random() < 0.6 else _random_letters(rng, n)
        elif spec.chars == 'digits':
            d = min(n - 1, rng.choice((1, 2, 2, 3))) if n > 1 else 0
            if pre and n >= 1 and d == n - 1 and n > 1:
                d = n  # allow full digit tail when the prefix supplies the leading letter
            body = (_pronounceable(rng, n - d) if rng.random() < 0.6 else _random_letters(rng, n - d)) + ''.join(
                rng.choice(DIGITS) for _ in range(d)
            )
        else:
            body = ''.join(rng.choice(LETTERS + DIGITS) for _ in range(n))

    if spec.contains and spec.contains not in body and len(spec.contains) <= len(body):
        body = _insert(body, spec.contains, rng)
    if spec.allow_underscore and len(body) >= 3 and rng.random() < 0.3:
        i = rng.randint(1, len(body) - 2)
        body = body[:i] + '_' + body[i + 1 :]
    return pre + body + suf


def candidates(seed: int, spec: Spec, max_stale: int = 4000) -> Iterator[str]:
    """Infinite-ish deterministic stream of unique candidates matching `spec`.

    Stops when `max_stale` consecutive attempts produce nothing new (search space exhausted).
    """
    rng = random.Random(seed)
    seen: set[str] = set()
    stale = 0
    while stale < max_stale:
        u = _one(rng, spec)
        if u is None or u in seen or not matches(u, spec):
            stale += 1
            continue
        stale = 0
        seen.add(u)
        yield u


def resume(seed: int, spec: Spec, cursor: int) -> Iterator[str]:
    """Stream positioned right after the first `cursor` candidates."""
    it = candidates(seed, spec)
    for _ in range(cursor):
        if next(it, None) is None:
            return iter(())
    return it
