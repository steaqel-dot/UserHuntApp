"""Rare Score 1..100 — deterministic attractiveness estimate (docs §2.4).

It is a heuristic about how the name *looks*, not about availability or market price.
"""

from app.services.words import all_words

VOWELS = set('aeiouy')
_LEN_POINTS = {4: 45, 5: 38, 6: 28, 7: 18, 8: 10, 9: 6, 10: 3}


def _is_word(s: str) -> bool:
    return s in all_words()


def _two_words(s: str) -> bool:
    for i in range(3, len(s) - 2):
        if _is_word(s[:i]) and _is_word(s[i:]):
            return True
    return False


def _pronounceability(s: str) -> float:
    """Share of letter transitions that alternate vowel/consonant, penalising long consonant runs."""
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2:
        return 0.0
    alt = sum(1 for a, b in zip(letters, letters[1:]) if (a in VOWELS) != (b in VOWELS))
    run = longest = 0
    for c in letters:
        run = run + 1 if c not in VOWELS else 0
        longest = max(longest, run)
    score = alt / (len(letters) - 1)
    if longest >= 4:
        score *= 0.4
    elif longest == 3:
        score *= 0.75
    return score


def _repeat_bonus(s: str) -> int:
    if len(set(s)) == 1:
        return 15  # aaaaa
    if s == s[::-1]:
        return 10  # palindrome
    for p in (1, 2, 3):
        if len(s) >= 2 * p and len(s) % p == 0 and s == s[:p] * (len(s) // p):
            return 12  # ababab, abcabc
    if len(set(s)) <= 2:
        return 8
    return 0


def rare_score(username: str) -> int:
    u = username.lower()
    core = u.replace('_', '')
    score = 5.0
    score += _LEN_POINTS.get(len(u), 0 if len(u) > 10 else _LEN_POINTS[4])

    letters_only = core.isalpha()
    digits = sum(c.isdigit() for c in core)
    if letters_only:
        score += 8
        if _is_word(core):
            score += 25
        elif _two_words(core):
            score += 12
    else:
        stripped = core.rstrip('0123456789')
        trailing = len(core) - len(stripped)
        if trailing == digits:  # digits only at the end: word123
            score -= 4
            if _is_word(stripped):
                score += 14
        else:
            score -= 10
        if digits >= len(core) - 1:  # a12345 — collector style, neutral
            score += 4

    score -= 8 * u.count('_')
    score += _repeat_bonus(core)
    score += 10 * _pronounceability(core) if letters_only else 4 * _pronounceability(core)
    return max(1, min(100, round(score)))
