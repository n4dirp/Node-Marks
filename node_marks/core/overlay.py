"""Provide pure overlay geometry and hit-target contracts.

The draw and modal layers share these types so hit testing stays independent
of Blender.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

Rect = tuple[float, float, float, float]


class HitKind(StrEnum):
    """Identify one overlay hit target.

    ``VIEW`` targets carry their list index; every other kind stands alone.
    ``GROUP`` is a tree card's band above a run of same-tree buttons and
    carries the run's start and length, so its drag lifts the whole group.
    ``STRIP`` is the clipped band the view buttons scroll in, and ``PANEL``
    the backdrop behind the whole row. ``TREE_CARD`` is the tree-name card
    beside the panel; its release click frames every node of the tree.
    ``TREE_CARD_PIN`` is the pin icon inside the card, ahead of the card in
    priority order; its release click unpins the tree instead.
    ``SEARCH`` is the search pill and ``SEARCH_CLEAR`` its clear-query
    button; the clear button sits inside the pill, so its entry leads the
    pill's in the priority order. ``COMPACT_TOGGLE`` is the button before
    the grip; its release click toggles Compact Mode. ``CREATE_VIEWS`` is
    the menu button flush beside the add button; its release click opens
    the create-saved-views menu.
    """

    VIEW = "view"
    GROUP = "group"
    GRIP = "grip"
    COMPACT_TOGGLE = "compact_toggle"
    ADD = "add"
    CREATE_VIEWS = "create_views"
    SCOPE = "scope"
    TREES = "trees"
    MENU = "menu"
    STRIP = "strip"
    PANEL = "panel"
    TREE_CARD = "tree_card"
    TREE_CARD_PIN = "tree_card_pin"
    SEARCH = "search"
    SEARCH_CLEAR = "search_clear"


@dataclass(frozen=True)
class HitEntry:
    """Store one hit target rect, in priority order (first match wins)."""

    kind: HitKind
    rect: Rect
    index: int | None = None
    # The run length of a GROUP hit: how many views its card's drag lifts.
    length: int = 1


@dataclass(frozen=True)
class OverlayFrame:
    """Publish the geometry one draw pass makes available to interaction."""

    hits: tuple[HitEntry, ...]
    panel_rect: Rect | None
    strip_rect: Rect | None


# One hovered or pressed target: its kind, plus the view index for VIEW.
HitTarget = tuple[HitKind, int | None]


def _view_index(target: HitTarget | None) -> int | None:
    """Return the view index *target* names, or None for other kinds and no target."""
    if target is not None and target[0] is HitKind.VIEW:
        return target[1]
    return None


def _target_of(entry: HitEntry) -> HitTarget:
    """Return the hover/press target *entry* names."""
    return (entry.kind, entry.index)


def _published_frame(state) -> OverlayFrame:
    """Return the current frame, falling back to legacy state fields."""
    if state.frame is not None:
        return state.frame
    strip_rect = next((entry.rect for entry in state.hits if entry.kind is HitKind.STRIP), None)
    return OverlayFrame(state.hits, state.panel_rect, strip_rect)


def _rect_contains(rect: Rect | None, mouse_x: float, mouse_y: float) -> bool:
    """Return True when (*mouse_x*, *mouse_y*) lies inside *rect* (False for a missing rect)."""
    if rect is None:
        return False
    x, y, width, height = rect
    return x <= mouse_x <= x + width and y <= mouse_y <= y + height


def _hit_test(entries: Sequence[HitEntry], mouse_x: float, mouse_y: float) -> HitEntry | None:
    """Return the first entry in *entries* under (*mouse_x*, *mouse_y*), or None.

    Entries are in priority order, so the first match wins. View and group
    entries only answer inside the strip entry's band when one is present, so
    a button or card scrolled past a cut edge never responds outside its
    visible slice.
    """
    strip_rect = next((entry.rect for entry in entries if entry.kind is HitKind.STRIP), None)
    for entry in entries:
        if (
            entry.kind in (HitKind.VIEW, HitKind.GROUP)
            and strip_rect is not None
            and not _rect_contains(strip_rect, mouse_x, mouse_y)
        ):
            continue
        if _rect_contains(entry.rect, mouse_x, mouse_y):
            return entry
    return None
