"""Provide pure filtering logic for the saved-view search box."""

from __future__ import annotations


def normalize_query(query: str, *, case_sensitive: bool = False) -> str:
    """Strip surrounding whitespace, lowercasing unless *case_sensitive*."""
    stripped = query.strip()
    return stripped if case_sensitive else stripped.lower()


def matches(
    query: str,
    text: str | tuple[str, ...],
    *,
    exact_match: bool = False,
    case_sensitive: bool = False,
) -> bool:
    """Return True when any *text* term matches *query*.

    *query* is expected to be pre-normalized with ``normalize_query`` using
    the same *case_sensitive* setting; an empty query never matches. By
    default a term matches when it contains *query* as a substring. With
    *exact_match*, the query must equal the whole term. Matching ignores
    case unless *case_sensitive* is set.
    """
    if not query:
        return False
    candidates = (text,) if isinstance(text, str) else text
    for candidate in candidates:
        candidate_text = candidate if case_sensitive else candidate.lower()
        if exact_match:
            if candidate_text.strip() == query:
                return True
        elif query in candidate_text:
            return True
    return False
