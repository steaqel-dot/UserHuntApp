from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / 'data' / 'words.txt'


@lru_cache
def all_words() -> frozenset[str]:
    return frozenset(w for w in _PATH.read_text().split() if w)


@lru_cache
def words_by_len() -> dict[int, tuple[str, ...]]:
    out: dict[int, list[str]] = {}
    for w in sorted(all_words()):
        out.setdefault(len(w), []).append(w)
    return {k: tuple(v) for k, v in out.items()}


_DATA = Path(__file__).resolve().parent.parent / 'data'


@lru_cache
def extra_words() -> frozenset[str]:
    """Russian words in Latin letters and first names: material of the v2 generator only, so the
    streams of searches created before it stay exactly the same."""
    out: set[str] = set()
    for f in ('words_ru.txt', 'names.txt'):
        out.update(w for w in (_DATA / f).read_text().split() if w)
    return frozenset(out)


@lru_cache
def names() -> tuple[str, ...]:
    return tuple(sorted(w for w in (_DATA / 'names.txt').read_text().split() if w))


@lru_cache
def words_by_len_v2() -> dict[int, tuple[str, ...]]:
    out: dict[int, list[str]] = {}
    for w in sorted(all_words() | extra_words()):
        out.setdefault(len(w), []).append(w)
    return {k: tuple(v) for k, v in out.items()}
