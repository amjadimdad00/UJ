"""Local (free, instant) blocked-phrase matching. No API calls."""

import re
import unicodedata
from collections.abc import Iterable

_ZERO_WIDTH = dict.fromkeys(
    map(ord, "​‌‍‎‏⁠﻿­"), None
)
_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)
_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def _normalize_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH).casefold()
    text = text.translate(_LEET)
    return _NON_ALNUM.sub(" ", text).split()


def _merge_single_letter_runs(tokens: list[str]) -> tuple[list[str], list[str]]:
    """Join runs of 3+ single-letter tokens ("f u c k" -> "fuck").

    Returns (merged tokens, the joined runs). The runs are also returned on their own so a
    phrase hidden between stray letters ("x f u c k x") can still be found."""
    merged: list[str] = []
    runs: list[str] = []
    run: list[str] = []
    for token in tokens + [""]:
        if len(token) == 1:
            run.append(token)
            continue
        if len(run) >= 3:
            joined = "".join(run)
            merged.append(joined)
            runs.append(joined)
        else:
            merged.extend(run)
        run = []
        if token:
            merged.append(token)
    return merged, runs


def normalize_for_matching(text: str) -> str:
    """Lowercase, undo leetspeak, strip punctuation, and rejoin spaced-out letters.

    "B 4 D  W.O.R.D!!" -> "badword"; "hello, world" -> "hello world".
    """
    merged, _ = _merge_single_letter_runs(_normalize_tokens(text))
    return " ".join(merged)


def _phrase_pattern(phrase: str, *, whole_word: bool = True) -> re.Pattern[str] | None:
    words = normalize_for_matching(phrase).split()
    if not words:
        return None
    parts = []
    for word in words:
        pieces = []
        i = 0
        while i < len(word):
            j = i
            while j < len(word) and word[j] == word[i]:
                j += 1
            count = j - i
            char = re.escape(word[i])
            # "ass" -> a+s{2,} so stretched spellings match but "as" does not.
            pieces.append(f"{char}{{{count},}}" if count > 1 else f"{char}+")
            i = j
        parts.append("".join(pieces))
    if not whole_word:
        return re.compile("".join(parts))
    return re.compile(r"(?<![0-9a-z])" + r"\s+".join(parts) + r"(?![0-9a-z])")


def find_blocked_phrase(text: str, phrases: Iterable[str]) -> str | None:
    """Return the first configured phrase found in text (whole-word match), else None."""
    merged, runs = _merge_single_letter_runs(_normalize_tokens(text))
    normalized = " ".join(merged)
    if not normalized:
        return None
    for phrase in phrases:
        pattern = _phrase_pattern(phrase)
        if pattern is None:
            continue
        if pattern.search(normalized):
            return phrase
        if runs:
            loose = _phrase_pattern(phrase, whole_word=False)
            if loose is not None and any(loose.search(run) for run in runs):
                return phrase
    return None
