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
