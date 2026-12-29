"""Select a short list for the Skill's final applicability check."""

import re
import unicodedata


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _valid_terms(terms: list[str]) -> bool:
    return isinstance(terms, list) and all(isinstance(t, str) and t.strip() for t in terms)


def _contains(text: str, term: str) -> bool:
    term = _normalize(term)
    # ASCII word boundaries let English touch Chinese without matching "table" in "stable".
    left = r"(?<!\w)" if re.match(r"\w", term[0], re.ASCII) else ""
    right = r"(?!\w)" if re.match(r"\w", term[-1], re.ASCII) else ""
    return re.search(left + re.escape(term) + right, text, re.ASCII) is not None


def match(task: str, candidates: list[dict], limit: int = 3) -> list[dict]:
    """Keep eligible candidates in input order. Every group needs a literal hit."""
    text = _normalize(task)
    if not text or limit <= 0:
        return []

    matches = []
    for item in candidates:
        if item.get("status") not in ("trial", "active"):
            continue
        when = item.get("when")
        groups = item.get("requires")
        exclude = item.get("exclude")
        if not isinstance(when, str) or not when.strip():
            continue
        if not isinstance(groups, list) or not groups:
            continue
        if not _valid_terms(exclude) or any(_contains(text, t) for t in exclude):
            continue
        if all(_valid_terms(group) and any(_contains(text, t) for t in group) for group in groups):
            matches.append(item)
            if len(matches) == limit:
                break
    return matches
