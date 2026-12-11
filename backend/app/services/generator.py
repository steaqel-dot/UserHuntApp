"""Deterministic candidate stream for auto search and the generator.

Candidate #N for a given (seed, filters, pattern) is always the same, so a search job can be
resumed after a crash simply by skipping the first `cursor` candidates — no re-charging, no
duplicate checks (docs §2.5).
"""

from __future__ import annotations

import random
import re
import string
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise

from app.services import validation
from app.services.words import all_words, names, words_by_len, words_by_len_v2

LETTERS = string.ascii_lowercase
DIGITS = string.digits
VOWELS = 'aeiou'
CONSONANTS = 'bcdfghjklmnprstvzx'
# softer consonants read better in short names
NICE_CONSONANTS = 'bdklmnprstvz'

PATTERNS = ('word', 'pronounceable', 'repeat', 'word_number', 'short', 'theme')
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
    words: tuple[str, ...] = ()  # «by meaning»: related words the names are built from
    # learned from past checks (services/learning.py), fixed per job so a resumed job replays the same stream
    len_weights: tuple[tuple[int, float], ...] = ()  # how often each total length is drawn
    pron: float | None = None  # auto letters: share of pronounceable names (0.6 when not learned)
    # Search Engine 2.0, also fixed per job: strategy weights for auto letters (pron / rand / mut),
    # recently found free names that mutations start from, and listed Fragment lots checked first
    arms: tuple[tuple[str, float], ...] = ()
    seeds: tuple[str, ...] = ()
    lots: tuple[str, ...] = ()
    warm: tuple[str, ...] = ()  # names found free in idle time (the free stock), re-checked first
    gen: int = 1  # generator version: 2 adds Russian words, names, syllables and brand-like names

    @property
    def min_valid_len(self) -> int:
        return validation.REGULAR_MIN if self.category == 'regular' else validation.COLLECTIBLE_MIN

    @classmethod
    def from_filters(cls, filters: dict, mode: str, pattern: str | None) -> Spec:
        bias = filters.get('bias') or {}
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
            words=tuple(filters.get('words') or ()),
            len_weights=tuple((int(n), float(w)) for n, w in bias.get('len') or ()),
            pron=float(bias['pron']) if bias.get('pron') is not None else None,
            arms=tuple((str(a), float(w)) for a, w in bias.get('arms') or ()),
            seeds=tuple(bias.get('seeds') or ()),
            lots=tuple(filters.get('lots') or ()),
            warm=tuple(filters.get('warm') or ()),
            gen=int(filters.get('gen') or 1),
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
    if spec.mode == 'generator' and spec.pattern == 'theme' and not spec.words:
        return 'no words for this theme'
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


THEME_SUFFIXES = ('ly', 'io', 'ify', 'hub', 'ix', 'o', 'er', 'y', 'x', 'go', 'lab', 'zy', 'ex', 'ia', 'on', 'ka', 'ster', 'verse', 'land', 'club', 'pro', 'bot', 'ist')
THEME_PREFIXES = ('my', 'get', 'the', 'go', 'hey', 'its', 'im', 'top', 'mr', 'neo', 'just', 'real', 'its')


def _blend(rng: random.Random, w: str, v: str, n: int) -> str | None:
    """Two words joined on a shared letter: aroma + mocha -> aromocha, star + rocket -> starocket."""
    cuts = [(i, j) for i in range(2, len(w)) for j in range(len(v) - 1) if w[i] == v[j] and i + (len(v) - j) == n]
    if not cuts:
        return None
    i, j = rng.choice(cuts)
    return w[:i] + v[j:]


def _theme(rng: random.Random, n: int, words: tuple[str, ...], v2: bool = False) -> str | None:
    """A name of length n bent out of the theme's words: as is, with a suffix or prefix, two words
    joined or blended on a shared letter, cut short before a vowel ending, or spelled softer.
    None when no attempt fits the length."""
    if not words or n <= 0:
        return None
    for _ in range(30):
        w = rng.choice(words)
        op = rng.choices(range(11), weights=(3, 6, 3, 4, 4, 2, 2, 4, 3, 3, 2))[0] if v2 else rng.choices(range(7), weights=(3, 6, 3, 4, 4, 2, 2))[0]
        if op == 0:
            cand = w
        elif op == 1:
            cand = w + rng.choice(THEME_SUFFIXES)
        elif op == 2:
            cand = rng.choice(THEME_PREFIXES) + w
        elif op == 3:  # two words: brewbean, moonmint
            cand = w + rng.choice(words)
        elif op == 4:
            cand = _blend(rng, w, rng.choice(words), n) or ''
        elif op == 5:  # cut after a consonant, end on a vowel sound: coffee -> coffio, crypto -> cryptex
            tail = rng.choice(('o', 'a', 'y', 'io', 'ia', 'ix', 'ex', 'on', 'ly', 'zy'))
            k = n - len(tail)
            if not 4 <= k < len(w) or w[k - 1] in VOWELS:
                continue
            cand = w[:k] + tail
        elif op == 6:  # a softer spelling: c -> k, s -> z, ph -> f, er -> r
            cand = rng.choice((w.replace('c', 'k'), w.replace('s', 'z'), w.replace('ph', 'f'), w.replace('er', 'r')))
            if cand == w:
                continue
        elif op == 7:  # v2: the whole word + a brand ending of the exact length: brewio, moonra
            if len(w) >= n:
                continue
            cand = _fit(rng, w, n) or ''
        elif op == 8:  # v2: prefix + word (+ ending): getbrew, mybrewly
            stem = rng.choice(THEME_PREFIXES) + w
            if len(stem) > n:
                continue
            cand = _fit(rng, stem, n) or ''
        elif op == 9:  # v2: the start of one word + another word: coffbean, latmocha
            v = rng.choice(words)
            k = n - len(v)
            cand = w[:k] + v if 2 <= k < len(w) else ''
        else:  # v2: word + a short syllable: brewka, mintolo
            if not 1 <= n - len(w) <= 3:
                continue
            cand = _fit(rng, w, n) or w + _syllabic(rng, n - len(w))
        if len(cand) == n and cand.isalpha() and not re.search(r'(.)\1\1', cand) and not (v2 and re.search(r'[^aeiouy]{4}', cand)):
            return cand
    return None


# ---------- generator v2: more material and shapes (Search Engine 2.0) ----------
CLUSTERS = ('br', 'tr', 'kr', 'pr', 'dr', 'gr', 'st', 'sk', 'sp', 'bl', 'kl', 'pl', 'fl', 'gl', 'sl', 'sn', 'sm', 'zv', 'vl')
CODAS = ('n', 'r', 'l', 's', 'x', 'm', 'k', 't')
BRAND_SUFFIXES = ('io', 'ly', 'ify', 'ix', 'o', 'a', 'y', 'er', 'ex', 'on', 'go', 'zy', 'ra', 'na', 'ka', 'ko', 'mo', 'lo', 'ia', 'ova', 'ino', 'ik', 'ok', 'us', 'um', 'is')


def _syllabic(rng: random.Random, n: int) -> str:
    """Syllables like real names: mostly CV, sometimes a soft cluster (bra, sto) or a closing
    consonant (lun, mar): kastro, brilon, velmar."""
    out = ''
    while len(out) < n:
        r = rng.random()
        if r < 0.18 and len(out) + 3 <= n:
            out += rng.choice(CLUSTERS) + rng.choice(VOWELS)
        elif r < 0.33 and len(out) + 3 <= n and out[-1:] not in CODAS:
            out += rng.choice(NICE_CONSONANTS) + rng.choice(VOWELS) + rng.choice(CODAS)
        else:
            out += rng.choice(NICE_CONSONANTS) + rng.choice(VOWELS)
    out = out[:n]
    return out if not re.search(r'[^aeiou]{3}', out) else _pronounceable(rng, n)


def _fit(rng: random.Random, stem: str, n: int) -> str | None:
    """stem + a suffix of the exact length, or None."""
    rest = n - len(stem)
    if rest == 0:
        return stem
    if rest < 0:
        return None
    sufs = [x for x in (*BRAND_SUFFIXES, *THEME_SUFFIXES) if len(x) == rest]
    # vowel meets consonant at the joint (luna+ra, max+io), never two vowels (sasha+ia)
    soft = [x for x in sufs if not stem or (stem[-1] in VOWELS) != (x[0] in VOWELS)]
    pick = soft or [x for x in sufs if x[0] not in VOWELS]
    return stem + rng.choice(pick) if pick else None


def _word_v2(rng: random.Random, n: int, contains: str = '') -> str | None:
    """v2 words: dictionary words plus Russian words and names, as they are, joined, blended, or
    with a short suffix (zvezdaio -> no; zvezdy, maxly, lunara)."""
    if contains:
        return _word(rng, n, contains)
    pool = words_by_len_v2()
    for _ in range(30):
        op = rng.choices(range(5), weights=(35, 20, 15, 15, 15))[0]
        if op == 0:
            ws = pool.get(n)
            cand = rng.choice(ws) if ws else None
        elif op == 1 and n >= 6:
            k = rng.randint(3, n - 3)
            p1, p2 = pool.get(k), pool.get(n - k)
            cand = rng.choice(p1) + rng.choice(p2) if p1 and p2 else None
        elif op == 2:
            ws = [w for k in range(max(3, n - 4), n) for w in pool.get(k, ())[:: max(1, len(pool.get(k, ())) // 400)]]
            cand = _fit(rng, rng.choice(ws), n) if ws else None
        elif op == 3:
            nm = [x for x in names() if 3 <= len(x) < n]
            cand = _fit(rng, rng.choice(nm), n) if nm else None
        else:
            a, b = pool.get(rng.randint(4, 8)), pool.get(rng.randint(4, 8))
            cand = _blend(rng, rng.choice(a), rng.choice(b), n) if a and b else None
        if cand and len(cand) == n and cand.isalpha() and not re.search(r'(.)\1\1', cand):
            return cand
    return _word(rng, n)


def _brand(rng: random.Random, n: int) -> str:
    """Brand-like names for auto search: a word, name or syllable stem with a soft ending
    (lumio, vexa, kastro, solly)."""
    for _ in range(10):
        kind = rng.randrange(3)
        if kind == 0:
            pool = [w for k in range(3, n) for w in words_by_len_v2().get(k, ())[:: 7]]
            stem = rng.choice(pool) if pool else ''
        elif kind == 1:
            pool = [x for x in names() if len(x) < n]
            stem = rng.choice(pool) if pool else ''
        else:
            stem = _syllabic(rng, rng.randint(2, max(2, n - 2)))
        cand = _fit(rng, stem[: max(2, n - 2)], n)
        if cand and len(cand) == n:
            return cand
    return _syllabic(rng, n)


# ---------- mutations (Search Engine 2.0) ----------
_SIMILAR = {
    'b': 'pv', 'p': 'b', 'v': 'bw', 'w': 'v', 'd': 't', 't': 'd', 'g': 'k', 'k': 'cg', 'c': 'k', 'z': 's', 's': 'zc',
    'm': 'n', 'n': 'm', 'l': 'r', 'r': 'l', 'f': 'v', 'x': 'ks', 'q': 'k', 'j': 'g', 'h': 'x', 'y': 'i',
}  # fmt: skip


def mutate(rng: random.Random, seed: str, n: int) -> str:
    """A close relative of a name that was free recently: one or two small edits (another vowel,
    a similar-sounding consonant, two letters swapped, a doubled letter), fitted to length n."""
    s = ''.join(c for c in seed if c in LETTERS)
    if len(s) > n:
        s = s[:n]
    elif len(s) < n:
        s += _pronounceable(rng, n - len(s), start_vowel=bool(s) and s[-1] not in VOWELS)
    if n < 2:
        return s
    chars = list(s)
    for _ in range(rng.choice((1, 1, 2))):
        i = rng.randrange(n)
        op = rng.randrange(4)
        if op == 0 and chars[i] in VOWELS:
            chars[i] = rng.choice(VOWELS.replace(chars[i], ''))
        elif op == 1 and chars[i] in _SIMILAR:
            chars[i] = rng.choice(_SIMILAR[chars[i]])
        elif op == 2 and i + 1 < n:
            chars[i], chars[i + 1] = chars[i + 1], chars[i]
        elif i > 0:
            chars[i] = chars[i - 1]
        else:
            chars[i] = rng.choice(NICE_CONSONANTS if chars[i] not in VOWELS else VOWELS)
    return ''.join(chars)


def _is_close(u: str, seed: str) -> bool:
    if abs(len(u) - len(seed)) > 2:
        return False
    k = min(len(u), len(seed))
    return sum(a != b for a, b in zip(u[:k], seed[:k], strict=False)) <= 2


@lru_cache(maxsize=1)
def _stems() -> frozenset[str]:
    return frozenset(w for w in (*all_words(), *names()) if 3 <= len(w) <= 10)


def arm_of(u: str, spec: Spec) -> str | None:
    """Which auto-letters strategy most likely produced `u` (for learning which one pays off).
    An approximation: names close to a seed count as mutations."""
    if spec.mode != 'auto' or spec.chars != 'letters' or not spec.arms:
        return None
    body = u[len(spec.starts_with) : len(u) - len(spec.ends_with) if spec.ends_with else None]
    if spec.seeds and any(_is_close(body, sd) for sd in spec.seeds):
        return 'mut'
    if 'brand' in dict(spec.arms) and any(body[:n] in _stems() for n in range(3, len(body) - 1)):
        return 'brand'
    alt = len(body) > 1 and all((a in VOWELS) != (b in VOWELS) for a, b in pairwise(body))
    return 'pron' if alt else 'rand'


def fits_pattern(u: str, spec: Spec) -> bool:
    """For lots taken from the Fragment index: does the name look like what the chosen generator
    pattern would make? Auto search takes every lot that matches the filters."""
    if spec.mode != 'generator':
        return True
    p = spec.pattern
    core = u[len(spec.starts_with) : len(u) - len(spec.ends_with) if spec.ends_with else None]
    if p == 'theme':
        return any(w[:4] in u for w in spec.words if len(w) >= 4) or any(w in u for w in spec.words)
    if p == 'word':
        return core.isalpha() and core in all_words()
    if p == 'word_number':
        stem = core.rstrip(DIGITS)
        return stem != core and stem.isalpha()
    if p == 'repeat':
        return len(set(core)) <= max(2, len(core) // 2)
    if p == 'short':
        return len(u) == max(spec.length_min, spec.min_valid_len)
    return core.isalpha() and all((a in VOWELS) != (b in VOWELS) for a, b in pairwise(core))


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
    lens = [(n, w) for n, w in spec.len_weights if lo <= n <= hi and w > 0]
    # without learned weights the draw is exactly the original one, so older jobs resume unchanged
    total = rng.choices([n for n, _ in lens], [w for _, w in lens])[0] if lens else rng.randint(lo, hi)
    pre, suf = spec.starts_with, spec.ends_with
    n = total - len(pre) - len(suf)
    if n < 0:
        return None

    if spec.mode == 'generator':
        p = spec.pattern
        v2 = spec.gen >= 2
        if p == 'theme':
            body = _theme(rng, n, spec.words, v2) or ''
        elif p == 'word':
            body = (_word_v2(rng, n, spec.contains) if v2 else _word(rng, n, spec.contains)) or ''
        elif p == 'word_number':
            digits = min(n - 1, rng.choice((1, 1, 2))) if n > 1 else 0
            stem = (_word_v2(rng, n - digits) if v2 else _word(rng, n - digits)) or _pronounceable(rng, n - digits)
            body = stem + ''.join(rng.choice(DIGITS) for _ in range(digits))
        elif p == 'repeat':
            body = _repeat(rng, n)
        elif v2 and rng.random() < 0.5:  # pronounceable / short, v2: also syllables with soft clusters
            body = _syllabic(rng, n)
        else:  # pronounceable / short
            body = _pronounceable(rng, n, start_vowel=False if not pre else None)
    else:
        if spec.chars == 'letters' and spec.arms:
            arm = rng.choices([a for a, _ in spec.arms], [w for _, w in spec.arms])[0]
            if arm == 'mut' and spec.seeds:
                body = mutate(rng, rng.choice(spec.seeds), n)
            elif arm == 'brand':
                body = _brand(rng, n)
            elif arm == 'rand':
                body = _random_letters(rng, n)
            else:
                body = _pronounceable(rng, n)
        elif spec.chars == 'letters':
            body = _pronounceable(rng, n) if rng.random() < (0.6 if spec.pron is None else spec.pron) else _random_letters(rng, n)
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

    Listed Fragment lots frozen into the job (spec.lots) come first, then generated names.
    Stops when `max_stale` consecutive attempts produce nothing new (search space exhausted).
    """
    rng = random.Random(seed)
    seen: set[str] = set()
    for u in (*spec.lots, *spec.warm):
        if u not in seen and matches(u, spec) and fits_pattern(u, spec):
            seen.add(u)
            yield u
    stale = 0
    while stale < max_stale:
        u = _one(rng, spec)
        if u is None or u in seen or not matches(u, spec):
            stale += 1
            continue
        stale = 0
        seen.add(u)
        yield u


def capacity(seed: int, spec: Spec, limit: int) -> int:
    """How many names the stream of this seed really holds, counted up to `limit`.

    Narrow filters (a long prefix, «by meaning» on a short word list) can run out long before a
    deep search tier: this lets the API say so before anything is charged."""
    n = 0
    for _ in candidates(seed, spec):
        n += 1
        if n >= limit:
            break
    return n


def resume(seed: int, spec: Spec, cursor: int) -> Iterator[str]:
    """Stream positioned right after the first `cursor` candidates."""
    it = candidates(seed, spec)
    for _ in range(cursor):
        if next(it, None) is None:
            return iter(())
    return it
