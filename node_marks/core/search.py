"""Provide pure filtering logic for the saved-view search box.

Ported from Nodemap's type-list filter, trimmed to the substring match the
overlay search uses: no quick-filter chips and no matching options, just the
query normalization and the term match.
"""

from __future__ import annotations


def normalize_query(query: str) -> str:
    """Strip surrounding whitespace and lowercase the query."""
    return query.strip().lower()


def matches(query: str, text: str | tuple[str, ...]) -> bool:
    """Return True when any *text* term contains *query* as a substring.

    *query* is expected to be pre-normalized (see ``normalize_query``); an
    empty query never matches. A tuple *text* is matched term by term, each
    term lowercased for the case-insensitive match.
    """
    if not query:
        return False
    candidates = (text,) if isinstance(text, str) else text
    for candidate in candidates:
        if query in candidate.lower():
            return True
    return False
