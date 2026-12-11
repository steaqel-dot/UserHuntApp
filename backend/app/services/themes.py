"""Words for the «by meaning» generator: a theme typed by the user (in Russian or English) becomes
a short list of related English words, which the generator then bends into usernames.

Themes come from a small built-in dictionary (app/data/themes.json), so nothing depends on an
outside service. A word that matches no theme still works: it is transliterated and combined with
dictionary words that start the same way.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from app.services.words import words_by_len

_DATA = Path(__file__).resolve().parent.parent / 'data' / 'themes.json'
_EXTRA = _DATA.with_name('themes_extra.json')
MAX_WORDS = 24

_TR = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e', 'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y',
    'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f',
    'х': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}  # fmt: skip


def translit(s: str) -> str:
    return ''.join(_TR.get(c, c) for c in s.lower())


def _clean(s: str) -> str:
    return re.sub(r'[^a-z]', '', translit(s))


@lru_cache(maxsize=1)
def _themes() -> dict[str, dict]:
    themes = json.loads(_DATA.read_text('utf-8'))
    # more themes (Search Engine 2.0); the original ones keep their keys and aliases
    for key, t in json.loads(_EXTRA.read_text('utf-8')).items():
        themes.setdefault(key, t)
    return themes


@lru_cache(maxsize=1)
def _alias_index() -> dict[str, str]:
    idx: dict[str, str] = {}
    base = json.loads(_DATA.read_text('utf-8'))
    for key, t in base.items():
        for a in [key, *t['aliases']]:
            idx[a.lower().replace('ё', 'е')] = key
    for key, t in _themes().items():  # added themes never take over an alias of an original one
        if key in base:
            continue
        for a in [key, *t['aliases']]:
            idx.setdefault(a.lower().replace('ё', 'е'), key)
    return idx


def find_theme(q: str) -> str | None:
    """The built-in theme a query means: an exact alias, or a word that starts like one (кофейный → кофе)."""
    q = q.strip().lower().replace('ё', 'е')
    idx = _alias_index()
    if q in idx:
        return idx[q]
    for word in re.findall(r'[a-zа-я0-9]+', q):
        if word in idx:
            return idx[word]
    for word in re.findall(r'[a-zа-я]+', q):
        if len(word) >= 4:
            for alias, key in idx.items():
                if len(alias) >= 3 and (word.startswith(alias) or (alias.startswith(word) and len(word) >= 5)):
                    return key
    return None


def related(q: str) -> tuple[str | None, list[str]]:
    """(theme key or None, related latin words) for a user's query; empty when nothing usable."""
    key = find_theme(q)
    out: list[str] = []
    base = _clean(q)
    if key:
        out += _themes()[key]['words']
        if 3 <= len(base) <= 12 and not re.search('[а-я]', q.lower()):
            out.insert(0, base)  # an English word the user typed comes first
    elif 3 <= len(base) <= 12:
        out.append(base)
        stem = base[:4]
        for n in range(len(stem) + 1, 11):
            out += [w for w in words_by_len().get(n, ()) if w.startswith(stem) and w != base][:3]
    seen: set[str] = set()
    words = [w for w in out if 2 <= len(w) <= 12 and not (w in seen or seen.add(w))]
    return key, words[:MAX_WORDS]
