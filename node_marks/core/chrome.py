"""Provide the chrome-button registry and pure join-row geometry.

Every overlay chrome button declares its identity, palette, icon,
visibility setting, and group here; the layout and paint layers read the
table instead of hardcoding per-button constants. Buttons sharing a group
sit flush and paint as one joined box with a shared outline and seam lines,
the way a segmented control reads.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from .overlay import HitKind, Rect


class ButtonChrome(StrEnum):
    """Identifies the box style a button paints with.

    TOOL and TAB share the tool palette; MENU takes Blender's own menu
    palette and REGULAR the regular-widget palette. TAB's selected fill is
    driven by the current view rather than the press.
    """

    TOOL = "TOOL"
    MENU = "MENU"
    REGULAR = "REGULAR"
    TAB = "TAB"


class ButtonContent(StrEnum):
    """Identifies what a button paints inside its box."""

    ICON = "ICON"
    TEXT = "TEXT"
    ICON_TEXT = "ICON_TEXT"


@dataclass(frozen=True)
class ChromeButtonDef:
    """Describe one overlay chrome button; static data only, no behavior.

    *icon* None marks a button whose glyph resolves per frame (the scope
    filter, the Compact Mode toggle); the callers supply it. *group* names a
    run of buttons that sit flush and paint as one joined box: the run shares
    its outline and a seam line marks each internal boundary. *separator_before*
    and *separator_after* draw the thin divider in the gap ahead of or behind
    the button, like the Tree Explorer's trailing rule and the Compact
    toggle's leading one. *visibility* names the settings attribute that
    gates the button; None keeps it always on.
    """

    kind: HitKind
    label: str = ""
    icon: str | None = None
    chrome: ButtonChrome = ButtonChrome.TOOL
    content: ButtonContent = ButtonContent.ICON
    arrow: bool = False
    emboss: bool = True
    group: str | None = None
    separator_before: bool = False
    separator_after: bool = False
    visibility: str | None = None


CHROME_BUTTONS: dict[HitKind, ChromeButtonDef] = {
    HitKind.TREES: ChromeButtonDef(
        kind=HitKind.TREES,
        label="Tree Explorer",
        icon="trees",
        chrome=ButtonChrome.MENU,
        arrow=True,
        separator_after=True,
        visibility="show_trees_button",
    ),
    HitKind.SCOPE: ChromeButtonDef(
        kind=HitKind.SCOPE,
        label="Scope",
        chrome=ButtonChrome.MENU,
        arrow=True,
        visibility="show_scope_button",
    ),
    HitKind.MENU: ChromeButtonDef(
        kind=HitKind.MENU,
        label="Saved Views",
        icon="saved_views",
        chrome=ButtonChrome.MENU,
        arrow=True,
        visibility="show_list_menu_button",
    ),
    HitKind.ADD: ChromeButtonDef(
        kind=HitKind.ADD,
        label="Save View",
        icon="add",
        group="save",
    ),
    HitKind.CREATE_VIEWS: ChromeButtonDef(
        kind=HitKind.CREATE_VIEWS,
        icon="downarrow",
        chrome=ButtonChrome.MENU,
        group="save",
    ),
    HitKind.COMPACT_TOGGLE: ChromeButtonDef(
        kind=HitKind.COMPACT_TOGGLE,
        label="Compact Mode",
        chrome=ButtonChrome.TOOL,
        separator_before=True,
        visibility="show_compact_toggle",
    ),
    HitKind.GRIP: ChromeButtonDef(
        kind=HitKind.GRIP,
        label="Move",
        icon="grip",
        emboss=False,
        visibility="show_move_button",
    ),
}

# Draw order within the row: the left chrome first, then the right cluster.
CHROME_ORDER: tuple[HitKind, ...] = (
    HitKind.TREES,
    HitKind.SCOPE,
    HitKind.MENU,
    HitKind.ADD,
    HitKind.CREATE_VIEWS,
    HitKind.COMPACT_TOGGLE,
    HitKind.GRIP,
)


@dataclass(frozen=True)
class ChromeRow:
    """Store one joined chrome row: its member rects and the combined box rect."""

    members: tuple[tuple[HitKind, Rect], ...]
    rect: Rect


def chrome_button(kind: HitKind) -> ChromeButtonDef:
    """Return the registry entry for *kind*."""
    return CHROME_BUTTONS[kind]


def visible_chrome_buttons(settings) -> list[ChromeButtonDef]:
    """Return the defs whose visibility setting is on, in draw order."""
    visible: list[ChromeButtonDef] = []
    for kind in CHROME_ORDER:
        def_ = CHROME_BUTTONS[kind]
        if def_.visibility is None or bool(getattr(settings, def_.visibility, True)):
            visible.append(def_)
    return visible


def chrome_group_spans(defs: Sequence[ChromeButtonDef]) -> list[tuple[int, int]]:
    """Return ``(start, length)`` runs of consecutive same-group buttons.

    A lone grouped button forms no run; runs shorter than two members never
    join. Ungrouped buttons break the scan without ending a run.
    """
    spans: list[tuple[int, int]] = []
    start = 0
    while start < len(defs):
        group = defs[start].group
        if group is None:
            start += 1
            continue
        length = 1
        while start + length < len(defs) and defs[start + length].group == group:
            length += 1
        if length > 1:
            spans.append((start, length))
        start += length
    return spans


def joined_chrome_kinds(rows: Sequence[ChromeRow]) -> frozenset[HitKind]:
    """Return the button kinds covered by joined chrome rows."""
    kinds: set[HitKind] = set()
    for row in rows:
        kinds.update(kind for kind, _rect in row.members)
    return frozenset(kinds)


def row_fill_geometry(
    button_x: float,
    button_w: float,
    index: int,
    count: int,
    border_width: float,
    radius: float,
) -> tuple[float, float, tuple[float, float, float, float]]:
    """Return ``(fill_x, fill_width, radii)`` for one button's fill in a joined row.

    The fill is inset by *border_width* on the row's outer edges and by half
    of *border_width* at each seam, so the shared outline between adjacent
    buttons is centered. Only the row's external corners round; seam corners
    use ``border_width / 2`` to avoid overlapping fills. The radii order is
    (TL, TR, BR, BL), the per-corner shader's convention.
    """
    bw = border_width
    half_bw = bw / 2.0
    inner_radius = max(0.0, radius - bw)
    seam_radius = max(0.0, half_bw)

    left_inset = bw if index == 0 else half_bw
    right_inset = bw if index == count - 1 else half_bw
    fill_x = button_x + left_inset
    fill_width = button_w - left_inset - right_inset

    radii = [0.0, 0.0, 0.0, 0.0]
    if index == 0:
        radii[0] = inner_radius  # TL
        radii[3] = inner_radius  # BL
    if index == count - 1:
        radii[1] = inner_radius  # TR
        radii[2] = inner_radius  # BR
    if index > 0:
        radii[0] = seam_radius  # TL
        radii[3] = seam_radius  # BL
    if index < count - 1:
        radii[1] = seam_radius  # TR
        radii[2] = seam_radius  # BR

    return (fill_x, fill_width, (radii[0], radii[1], radii[2], radii[3]))
