"""Compute the overlay row layout: measurements, fit, and hit rects.

``_compute_layout`` measures every button, fits the row into the width the
dock leaves, and resolves scrolling, without touching Blender: callers pass
the saved views, their group keys, and a text measurement function. The
POST_PIXEL handler in ``overlay.py`` supplies those from the node editor and
paints the result; ``_build_rects`` then places the fitted row at a panel
origin so the same layout serves hit testing in the modal operator.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import ceil, floor

from ..core.buttons import _chip_height, _fit_row_width, _group_gaps, _group_spans, _reveal_scroll, _scroll_clamp
from ..core.chrome import (
    CHROME_BUTTONS,
    CHROME_ORDER,
    ChromeRow,
    chrome_button,
    chrome_group_spans,
)
from ..core.constants import (
    BUTTON_GAP,
    BUTTON_GROUP_GAP,
    BUTTON_ICON_SIZE,
    BUTTON_LINE_GAP,
    BUTTON_PADDING,
    BUTTON_SIZE,
    BUTTON_TEXT_PADDING,
    FONT_SIZE,
    GROUP_CARD_HEIGHT,
    GROUP_CARD_LABEL_INSET,
    SEARCH_BAR_MAX_WIDTH,
    SEARCH_BAR_MIN_WIDTH,
    SEARCH_ICON_INSET,
    SUB_LABEL_FONT_SIZE,
    TREE_CARD_ICON_GAP,
    VIEW_BUTTON_GAP,
    VIEW_IDX_CHIP_INSET,
)
from ..core.overlay import HitEntry, HitKind, Rect
from .button_chrome import (
    ButtonChrome,
    ButtonContent,
    ButtonSpec,
    _half_glyph_size,
    _measure_text,
    content_width,
    menu_arrow_slot,
    menu_arrow_tail_slot,
)
from .search_bar import _search_clear_rect

Measure = Callable[[str, int], float]

ADD_LABEL = chrome_button(HitKind.ADD).label


def _button_label(view, index: int) -> str:
    """Return the text painted on a view's button: its label, else its list position (the shortcut number)."""
    label = view.label.strip()
    if label:
        return label
    return str(index + 1)


def _truncate_label(text: str, max_width: float, font_size: int, measure: Measure | None = None) -> str:
    """Return *text* shortened with an ellipsis to fit *max_width* pixels at *font_size*."""
    if measure is None:
        measure = _measure_text
    if measure(text, font_size) <= max_width:
        return text
    if measure("…", font_size) > max_width:
        # Even the ellipsis alone busts the budget: an empty label lets
        # callers fall back (the compact menu drops to its icon square).
        return ""
    truncated = text
    while truncated and measure(truncated + "…", font_size) > max_width:
        truncated = truncated[:-1]
    return truncated + "…"


@dataclass(frozen=True)
class OverlayLayout:
    """Store one frame's measured overlay row, before placement.

    *scope_spec* is None when the scope button has no slot. *two_rows* moves
    every chrome button into a toolbar band above the saved-view band, which
    then spans the panel's full width.
    """

    compact: bool
    two_rows: bool
    show_list_menu: bool
    show_trees: bool
    show_icon: bool
    show_grip: bool
    scope: str
    font_size: int
    sub_font_size: int
    text_padding: int
    tab_h: int
    group_label_gap: int
    group_label_h: int
    size: int
    padding: int
    labels: list[str]
    tab_specs: list[ButtonSpec]
    chip_texts: list[str]
    chip_widths: list[int]
    widths: list[int]
    gaps: list[int]
    spans: list[tuple[int, int]]
    button_gap: int
    placeholder_label: str
    placeholder_w: int
    grip_w: int
    grip_gap: int
    compact_w: int
    compact_gap: int
    compact_sep_w: int
    icon_slot_w: int
    icon_btn_w: int
    icon_zone: float
    scope_spec: ButtonSpec | None
    trees_w: int
    trees_sep_w: int
    trees_slot_w: int
    add_w: int
    # The create-views menu button sits flush after the add button, an
    # icon square wide with no gap between the two.
    create_w: int
    add_label: str
    menu_label: str
    menu_raw_label: str
    menu_chip_text: str
    menu_chip_w: int
    menu_chip_total: int
    menu_text_w: int
    menu_w: int
    menu_is_current: bool
    # Search pill slot: width 0 when the box hides (setting off, Compact
    # Mode, or too little room), the slot carries the pill plus its gap.
    search_w: int
    search_slot_w: int
    icon_scale: float
    panel_w: int
    panel_h: int
    row_gap: int
    chrome_min_w: int
    strip_w: int
    content_w: int
    scroll_x: float
    scroll_max: float


@dataclass(frozen=True)
class OverlayRects:
    """Store the placed hit rects for one frame at a panel origin."""

    panel_rect: Rect
    button_y: float
    rects: list[Rect]
    strip_rect: Rect | None
    menu_rect: Rect | None
    trees_rect: Rect | None
    # The no-matches message band at the strip's start; None when the search
    # matches a view, the scope is empty, or Compact Mode carries its own text.
    placeholder_rect: Rect | None
    add_rect: Rect
    # The create-views menu button, flush against the add button's right edge.
    create_rect: Rect
    grip_rect: Rect | None
    compact_rect: Rect | None
    icon_rect: Rect | None
    # Search pill rect and its clear-query button (None when the box hides or
    # no query narrows the list); the clear button leads the pill in hits.
    search_rect: Rect | None
    search_clear_rect: Rect | None
    # Hit targets in priority order (first match wins); see _hit_test.
    hits: tuple[HitEntry, ...]
    # Joined chrome rows: runs of grouped buttons placed flush and painted as
    # one box with shared seams (see core/chrome.py).
    joined_chrome: tuple[ChromeRow, ...] = ()


def _group_card_width(label: str, sub_font_size: int, widget_scale: float, icon_scale: float, measure: Measure) -> int:
    """Return the width a group card needs to paint *label* whole.

    The label width carries the painted inset on both sides plus the mode
    icon and its gap, reserved whether or not the tree has an icon, matching
    the budget the group-label paint truncates to. A short view name thus
    cannot leave its tree's card narrower than the tree name it carries.
    """
    icon_size = _half_glyph_size(icon_scale, widget_scale)
    icon_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale))
    return ceil(measure(label, sub_font_size)) + 2 * GROUP_CARD_LABEL_INSET + icon_size + icon_gap


def _compute_layout(
    views: Sequence,
    tree_keys: Sequence[int],
    scope: str,
    compact: bool,
    show_list_menu: bool,
    show_scope_button: bool,
    show_move_button: bool,
    scope_icon_available: bool,
    widget_scale: float,
    max_button_width: float,
    available_w: int,
    framed_position: int | None,
    framed_label: str,
    scroll_x: float,
    reveal_index: int | None,
    measure: Measure,
    show_trees_button: bool = False,
    show_index_cards: bool = True,
    icon_scale: float | None = None,
    show_search_bar: bool = False,
    search_no_match: bool = False,
    tree_labels: Sequence[str] = (),
    show_compact_button: bool = True,
    two_rows: bool = False,
) -> OverlayLayout | None:
    """Return the measured row fitted into *available_w*, or None when nothing fits.

    *framed_position* and *framed_label* name the view the editor currently
    frames, for Compact Mode's list button; *tree_keys* groups the views by
    owning tree for the grouped scopes, and *tree_labels* aligns with the
    views to name each group. None means not even the pinned chrome fits, so
    the caller draws nothing. The side tree-name card draws outside the row
    and plays no part in this layout. *two_rows* moves every chrome button
    into a toolbar band above the saved views, which then spans the full
    panel width; Compact Mode ignores it and keeps its single band. With
    nothing to list and no placeholder message, the empty view band collapses
    and the row stays single even under Two Rows.
    """
    font_size = max(1, int(FONT_SIZE * widget_scale))
    sub_font_size = max(1, round(SUB_LABEL_FONT_SIZE * widget_scale))
    icon_eff = widget_scale if icon_scale is None else icon_scale
    # The width cap bounds the whole button, so the label keeps only the room
    # left after the padding drawn on either side of it.
    text_padding = round(BUTTON_TEXT_PADDING * widget_scale)
    label_limit = max(1.0, max_button_width * widget_scale - 2 * text_padding)
    grouped = scope in ("SUB_TYPE", "SAME_TYPE", "ALL_TYPES") and not compact
    labels: list[str] = []
    if not compact:
        labels = [
            _truncate_label(_button_label(view, index), label_limit, font_size, measure)
            for index, view in enumerate(views)
        ]

    tab_h = round(BUTTON_SIZE * widget_scale)
    group_label_gap = max(1, round(BUTTON_LINE_GAP * widget_scale))
    group_label_h = max(1, round(GROUP_CARD_HEIGHT * widget_scale))
    size = tab_h + (group_label_gap + group_label_h if grouped else 0)
    # The icon zone keeps the standard square even when the grouped row is
    # taller, so icon margins match the single-line buttons.
    icon_zone = min(size, BUTTON_SIZE * widget_scale)
    padding = round(BUTTON_PADDING * widget_scale)
    tab_specs = [ButtonSpec(chrome=ButtonChrome.TAB, content=ButtonContent.TEXT, label=label) for label in labels]
    # A view saved without a label already paints its number, so those tabs
    # skip the chip instead of repeating it. Hiding the cards empties every
    # chip, which shrinks the tabs and drops the paint downstream.
    if show_index_cards:
        chip_texts = [str(index + 1) if label != str(index + 1) else "" for index, label in enumerate(labels)]
    else:
        chip_texts = ["" for _label in labels]
    chip_pad = round(3 * widget_scale)
    chip_inset = round(VIEW_IDX_CHIP_INSET * widget_scale)
    # The chip never narrows below its height, so a single digit stays square.
    chip_h = _chip_height(tab_h, chip_inset)
    chip_widths = [
        max(chip_h, round(measure(text, sub_font_size)) + 2 * chip_pad) if text else 0 for text in chip_texts
    ]
    widths_list = []
    for spec, chip_text, chip_w in zip(tab_specs, chip_texts, chip_widths):
        # The chip leads at its inset; the text keeps the text padding beside
        # the chip and at the trailing edge.
        left_w = (chip_inset + chip_w + text_padding) if chip_text else text_padding
        widths_list.append(max(tab_h, left_w + round(content_width(spec, widget_scale, measure)) + text_padding))
    widths = widths_list
    show_grip = bool(show_move_button)
    grip_w = round(icon_zone) if show_grip else 0
    button_gap = round(BUTTON_GAP * widget_scale)
    view_gap = round(VIEW_BUTTON_GAP * widget_scale)
    grip_gap = button_gap if show_grip else 0
    # The Compact Mode toggle sits before the grip, sized like it, with a
    # separator in the gap before it like the tree explorer's.
    compact_def = chrome_button(HitKind.COMPACT_TOGGLE)
    compact_w = round(icon_zone) if show_compact_button else 0
    compact_sep_w = max(1, round(widget_scale)) if show_compact_button and compact_def.separator_before else 0
    compact_gap = button_gap + compact_sep_w + button_gap if show_compact_button else 0
    # Outside This Tree, same-tree neighbors pull closer so the wider gap
    # marks a change of tree.
    gaps: list[int] = []
    spans: list[tuple[int, int]] = []
    if widths:
        if scope == "TREE" or len(tree_keys) != len(widths):
            gaps = [view_gap] * (len(widths) - 1)
        else:
            group_gap = max(1, round(BUTTON_GROUP_GAP * widget_scale))
            gaps = _group_gaps(list(tree_keys), view_gap, group_gap)
            spans = _group_spans(list(tree_keys))
    if grouped and spans and len(tree_labels) == len(widths):
        # A short-named run leaves its card too narrow for the tree name:
        # share the deficit across the run's buttons so the card fits the
        # name whole. The Tabs Width cap bounds view labels only, so a card
        # may pass it when the name needs the room.
        for start, length in spans:
            label = tree_labels[start]
            if not label:
                continue
            required_w = _group_card_width(label, sub_font_size, widget_scale, icon_eff, measure)
            card_w = sum(widths[start : start + length]) + sum(gaps[start : start + length - 1])
            deficit = required_w - card_w
            if deficit <= 0:
                continue
            share, remainder = divmod(deficit, length)
            for offset in range(length):
                widths[start + offset] += share + (1 if offset < remainder else 0)
    # The scope button anchors the row's start; a missing texture drops the slot.
    scope_def = chrome_button(HitKind.SCOPE)
    scope_spec: ButtonSpec | None = None
    icon_slot_w = 0
    icon_btn_w = 0
    if scope_icon_available and show_scope_button and scope in ("TREE", "SUB_TYPE", "SAME_TYPE", "ALL_TYPES"):
        # A filled filter marks a restricted scope; All Types keeps the outline.
        scope_spec = ButtonSpec(
            chrome=scope_def.chrome,
            content=scope_def.content,
            icon="scope" if scope == "ALL_TYPES" else "scope_filled",
            arrow=scope_def.arrow,
        )
        icon_tail = menu_arrow_tail_slot(widget_scale) if scope_def.arrow else 0
        icon_btn_w = round(icon_zone) + icon_tail
        icon_slot_w = icon_btn_w + round(BUTTON_GAP * widget_scale)
    trees_def = chrome_button(HitKind.TREES)
    trees_tail = menu_arrow_tail_slot(widget_scale) if trees_def.arrow else 0
    trees_w = round(icon_zone) + trees_tail if show_trees_button else 0
    trees_sep_w = max(1, round(widget_scale)) if show_trees_button and trees_def.separator_after else 0
    trees_slot_w = trees_w + button_gap + trees_sep_w + button_gap if show_trees_button else 0
    add_w = round(icon_zone)
    # The create-views button pairs with the add button: an icon square
    # flush against it, carrying no gap of its own.
    create_w = round(icon_zone)
    add_label = ""
    if not views and not search_no_match:
        labelled_w = round(icon_zone) + button_gap + round(measure(ADD_LABEL, font_size)) + text_padding
        # Keep only the room the pinned chrome minimum leaves: a narrower
        # dock falls back to the icon-only button instead of hiding the panel.
        if compact:
            menu_min_w = size + button_gap
        elif show_list_menu:
            # The View List button reserves its right-edge arrow tail.
            menu_min_w = round(icon_zone) + menu_arrow_tail_slot(widget_scale) + button_gap
        else:
            menu_min_w = 0
        min_panel_w = (
            2 * padding
            + trees_slot_w
            + menu_min_w
            + labelled_w
            + create_w
            + compact_gap
            + compact_w
            + grip_gap
            + grip_w
        )
        if available_w >= min_panel_w:
            add_label = ADD_LABEL
            add_w = labelled_w
    # The compact list button names the framed view, or "Saved Views" when
    # the editor frames none; an empty scope leaves it icon-only, dimmed
    # like the non-compact list button. It widens for its label but never
    # past the room the dock leaves beside the pinned chrome (the truncation
    # order is handled below).
    menu_raw_label = ""
    menu_label = ""
    menu_chip_text = ""
    # The non-compact View List button pairs its glyph with a right-edge arrow
    # like the Tree Explorer button, so it reserves the arrow tail; Compact Mode
    # recomputes its width for the label or keeps the bare icon square.
    menu_w = round(icon_zone) + menu_arrow_tail_slot(widget_scale) if not compact else round(icon_zone)
    menu_is_current = False
    if compact and views:
        if framed_position is not None:
            index_text = str(framed_position + 1)
            framed_name = framed_label.strip()
            if framed_name:
                menu_raw_label = framed_name
                # The index chip follows the Index Cards setting, like the tabs.
                if show_index_cards:
                    menu_chip_text = index_text
            else:
                # A view saved without a label paints its index as the name.
                menu_raw_label = index_text
            menu_is_current = True
        else:
            menu_raw_label = "Saved Views"
        menu_label = menu_raw_label
    menu_chip_target = round(icon_zone)
    menu_chip_w = (
        max(_chip_height(menu_chip_target, chip_inset), round(measure(menu_chip_text, sub_font_size)) + 2 * chip_pad)
        if menu_chip_text
        else 0
    )
    # The compact list button's chip leads like a tab's: inset from the
    # button's edge, then the text padding before the label.
    menu_chip_total = menu_chip_w + (text_padding if menu_chip_text else 0)
    menu_left = chip_inset if menu_chip_text else text_padding
    menu_text_w = 0
    if menu_label:
        # Measure at the full font size, so the box always fits its text.
        menu_text_w = round(
            content_width(ButtonSpec(content=ButtonContent.TEXT, label=menu_label), widget_scale, measure)
        )
        menu_w = menu_left + menu_chip_total + menu_text_w + menu_arrow_slot(widget_scale)
    placeholder_label = ""
    if not compact and not views:
        if search_no_match:
            # The scope lists views but the search matches none: say so.
            placeholder_label = "No Matches"
    placeholder_w = (
        round(
            content_width(
                ButtonSpec(
                    content=ButtonContent.TEXT,
                    label=placeholder_label,
                    text_font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE,
                ),
                widget_scale,
                measure,
            )
        )
        + 2 * text_padding
        if placeholder_label
        else 0
    )
    # Two Rows moves every chrome button into a toolbar band above the saved
    # views, which then spans the panel's full width; Compact Mode keeps its
    # single band regardless.
    two_rows = two_rows and not compact
    if not widths and not placeholder_w:
        # Nothing to list and no message to show: the view band would be dead
        # space under the toolbar, so the panel collapses to its chrome row.
        size = tab_h
        two_rows = False
    row_gap = button_gap if two_rows else 0
    toolbar_h = round(icon_zone) if two_rows else 0
    panel_h = size + 2 * padding + (row_gap + toolbar_h if two_rows else 0)

    # Compact Mode shows a single menu button: the search box hides there.
    search_w = 0
    search_slot_w = 0

    if compact:
        # The list button widens for its label but never past the room the
        # dock leaves: the label truncates to fit, falling back to the
        # icon-only square when even that does not fit.
        if menu_label:
            base_chrome_w = (
                2 * padding
                + size
                + trees_slot_w
                + button_gap
                + add_w
                + create_w
                + compact_gap
                + compact_w
                + grip_gap
                + grip_w
            )
            room_w = available_w - icon_slot_w - (base_chrome_w - size)
            if room_w < menu_w:
                text_budget = room_w - menu_arrow_slot(widget_scale) - menu_left - menu_chip_total
                if text_budget < font_size:
                    menu_label = ""
                    menu_w = size
                else:
                    menu_label = _truncate_label(menu_raw_label, float(text_budget), font_size, measure)
                    if not menu_label:
                        menu_w = size
                    else:
                        menu_text_w = round(
                            content_width(
                                ButtonSpec(content=ButtonContent.TEXT, label=menu_label), widget_scale, measure
                            )
                        )
                        menu_w = menu_left + menu_chip_total + menu_text_w + menu_arrow_slot(widget_scale)
        chrome_w = (
            2 * padding
            + menu_w
            + trees_slot_w
            + button_gap
            + add_w
            + create_w
            + compact_gap
            + compact_w
            + grip_gap
            + grip_w
        )
        content_w = 0
    elif two_rows:
        content_w = sum(widths) + sum(gaps)
        # The toolbar band carries every chrome button: the left group (trees,
        # scope) anchors the start, the right group (list menu, add, compact
        # toggle, grip) the end, and the saved-view strip takes the panel's
        # full width on its own band below. The search pill sits one gap after
        # the left group at that toolbar width; only a wider strip centers it
        # on the panel (see _build_rects).
        list_menu_w = menu_w + button_gap if show_list_menu else 0
        toolbar_left_w = trees_slot_w + icon_slot_w
        toolbar_right_w = list_menu_w + add_w + create_w + compact_gap + compact_w + grip_gap + grip_w
        # The left slot already ends with the gap to the pill (the icon slot's
        # trailing gap, or the trees slot's divider gap), so only the gap
        # before the right group is added here.
        room = available_w - 2 * padding - button_gap - toolbar_left_w - toolbar_right_w
        min_slot = round(SEARCH_BAR_MIN_WIDTH * widget_scale)
        if show_search_bar and room >= min_slot:
            search_w = min(round(SEARCH_BAR_MAX_WIDTH * widget_scale), room)
        if search_w:
            toolbar_min_w = 2 * padding + toolbar_left_w + search_w + button_gap + toolbar_right_w
        else:
            toolbar_min_w = 2 * padding + toolbar_left_w + toolbar_right_w
        if icon_slot_w and toolbar_min_w > available_w:
            # The scope button yields its slot when the toolbar busts the dock.
            icon_slot_w = 0
            toolbar_left_w = trees_slot_w
            if search_w:
                toolbar_min_w = 2 * padding + toolbar_left_w + search_w + button_gap + toolbar_right_w
            else:
                toolbar_min_w = 2 * padding + toolbar_left_w + toolbar_right_w
        if toolbar_min_w > available_w:
            return None
        panel_w = min(available_w, max(toolbar_min_w, content_w + 2 * padding, placeholder_w + 2 * padding))
        strip_w = panel_w - 2 * padding
        show_icon = icon_slot_w > 0
        chrome_min_w = toolbar_min_w
    else:
        content_w = sum(widths) + sum(gaps)
        # A gap separates the strip from the pinned chrome after it (the
        # list menu button, or the save button without one); with no views
        # there is no strip to separate. The list menu carries the gap after
        # it, before the save button, the same way.
        strip_gap = button_gap if widths else 0
        placeholder_slot_w = placeholder_w + button_gap if placeholder_w else 0
        list_menu_w = menu_w + button_gap if show_list_menu else 0
        # The search slot takes the room the dock leaves past the pinned
        # chrome, the icon slot, and one button of strip; the pill hides below
        # its minimum width instead of squeezing the strip away, and clamps
        # at its maximum width.
        base_chrome = (
            2 * padding
            + trees_slot_w
            + strip_gap
            + placeholder_slot_w
            + list_menu_w
            + add_w
            + create_w
            + compact_gap
            + compact_w
            + grip_gap
            + grip_w
        )
        search_w = 0
        search_slot_w = 0
        if show_search_bar:
            required_strip = tab_h if widths else 0
            room = available_w - base_chrome - icon_slot_w - required_strip
            min_slot = round(SEARCH_BAR_MIN_WIDTH * widget_scale) + button_gap
            if room >= min_slot:
                search_w = min(round(SEARCH_BAR_MAX_WIDTH * widget_scale), room - button_gap)
                search_slot_w = search_w + button_gap
        chrome_w = base_chrome + search_slot_w

    if not two_rows:
        fit = _fit_row_width(available_w, chrome_w, icon_slot_w, content_w, tab_h)
        if fit is None:
            return None
        panel_w, strip_w, show_icon = fit
        chrome_min_w = panel_w - strip_w
    if widths and strip_w <= 0:
        # No room left for even a sliver of the saved-view strip: the caller
        # keeps the overlay off rather than paint buttons over the editor.
        return None
    if widths and content_w < strip_w:
        # The panel is wider than the buttons need (the two-rows toolbar):
        # share the spare width equally so the row fills the strip instead
        # of leaving dead space after the last button.
        share, remainder = divmod(strip_w - content_w, len(widths))
        for index in range(len(widths)):
            widths[index] += share + (1 if index < remainder else 0)
        content_w = strip_w
    if two_rows and placeholder_w:
        # The empty band's message spans the strip like an expanded button
        # would, instead of sitting as a small chip at its start.
        placeholder_w = max(placeholder_w, strip_w)

    if compact:
        resolved_scroll_x = 0.0
        scroll_max = 0.0
    else:
        resolved_scroll_x, scroll_max = _scroll_clamp(scroll_x, content_w, strip_w)
        if reveal_index is not None:
            # A view was just saved or restored: bring its button into view.
            resolved_scroll_x = _reveal_scroll(resolved_scroll_x, scroll_max, widths, gaps, strip_w, reveal_index)

    return OverlayLayout(
        compact=compact,
        two_rows=two_rows,
        show_list_menu=show_list_menu,
        show_trees=show_trees_button,
        show_icon=show_icon,
        show_grip=show_grip,
        scope=scope,
        font_size=font_size,
        sub_font_size=sub_font_size,
        text_padding=text_padding,
        tab_h=tab_h,
        group_label_gap=group_label_gap,
        group_label_h=group_label_h,
        size=size,
        padding=padding,
        labels=labels,
        tab_specs=tab_specs,
        chip_texts=chip_texts,
        chip_widths=chip_widths,
        widths=widths,
        gaps=gaps,
        spans=spans,
        button_gap=button_gap,
        placeholder_label=placeholder_label,
        placeholder_w=placeholder_w,
        grip_w=grip_w,
        grip_gap=grip_gap,
        compact_w=compact_w,
        compact_gap=compact_gap,
        compact_sep_w=compact_sep_w,
        icon_slot_w=icon_slot_w,
        icon_btn_w=icon_btn_w,
        icon_zone=icon_zone,
        scope_spec=scope_spec,
        trees_w=trees_w,
        trees_sep_w=trees_sep_w,
        trees_slot_w=trees_slot_w,
        add_w=add_w,
        create_w=create_w,
        add_label=add_label,
        menu_label=menu_label,
        menu_raw_label=menu_raw_label,
        menu_chip_text=menu_chip_text,
        menu_chip_w=menu_chip_w,
        menu_chip_total=menu_chip_total,
        menu_text_w=menu_text_w,
        menu_w=menu_w,
        menu_is_current=menu_is_current,
        search_w=search_w,
        search_slot_w=search_slot_w,
        icon_scale=icon_eff,
        panel_w=panel_w,
        panel_h=panel_h,
        row_gap=row_gap,
        chrome_min_w=chrome_min_w,
        strip_w=strip_w,
        content_w=content_w,
        scroll_x=float(resolved_scroll_x),
        scroll_max=float(scroll_max),
    )


def _combined_rect(rects: Sequence[Rect]) -> Rect:
    """Return the bounding rect covering every rect in *rects*."""
    x0 = min(rect[0] for rect in rects)
    y0 = min(rect[1] for rect in rects)
    x1 = max(rect[0] + rect[2] for rect in rects)
    y1 = max(rect[1] + rect[3] for rect in rects)
    return (x0, y0, x1 - x0, y1 - y0)


def _joined_chrome_rows(rects: dict[HitKind, Rect]) -> tuple[ChromeRow, ...]:
    """Return the joined chrome rows the placed rects cover, in draw order.

    Consecutive registry defs sharing a group form one row when every member
    has a placed rect; a run missing a member breaks instead of joining.
    """
    defs = [CHROME_BUTTONS[kind] for kind in CHROME_ORDER if kind in rects]
    rows: list[ChromeRow] = []
    for start, length in chrome_group_spans(defs):
        run = defs[start : start + length]
        members = tuple((def_.kind, rects[def_.kind]) for def_ in run)
        rows.append(ChromeRow(members=members, rect=_combined_rect([rects[def_.kind] for def_ in run])))
    return tuple(rows)


def _build_rects(layout: OverlayLayout, panel_x: float, panel_y: float, search_active: bool = False) -> OverlayRects:
    """Place a fitted *layout* at (*panel_x*, *panel_y*) and return its hit rects.

    *search_active* marks a live search query, so the pill's clear-query
    button joins the hits ahead of the pill.
    """
    button_y = panel_y + layout.padding
    chrome_h = round(layout.icon_zone)
    # The view band centers the chrome squares. In Two Rows the chrome moves to
    # a toolbar band above the views, while the placeholder stays in the view
    # band where the buttons sit.
    view_y = floor(button_y + (layout.size - chrome_h) / 2)
    chrome_y = button_y + layout.size + layout.row_gap if layout.two_rows else view_y
    left_x = panel_x + layout.padding
    trees_rect: Rect | None = None
    if layout.show_trees:
        trees_rect = (left_x, chrome_y, layout.trees_w, chrome_h)
        left_x += layout.trees_slot_w
    icon_rect = (left_x, chrome_y, layout.icon_btn_w, chrome_h) if layout.show_icon else None
    search_rect: Rect | None = None
    search_clear_rect: Rect | None = None
    if layout.two_rows:
        # The toolbar spans the panel: the left group anchors the start and
        # the right group the end. The search pill sits one gap after the left
        # group when the toolbar sets the panel width, and centers on the
        # panel only when a wider view strip stretches it past that width,
        # clamped to keep its gap from both groups.
        strip_x = panel_x + layout.padding
        if layout.search_w:
            toolbar_left_w = layout.trees_slot_w + (layout.icon_slot_w if layout.show_icon else 0)
            toolbar_right_w = (
                (layout.menu_w + layout.button_gap if layout.show_list_menu else 0)
                + layout.add_w
                + layout.create_w
                + layout.compact_gap
                + layout.compact_w
                + layout.grip_gap
                + layout.grip_w
            )
            # The left slot ends with its trailing gap, so the pill starts there.
            min_x = panel_x + layout.padding + toolbar_left_w
            if layout.panel_w > layout.chrome_min_w:
                centered_x = round(panel_x + (layout.panel_w - layout.search_w) / 2)
                max_x = (
                    panel_x + layout.panel_w - layout.padding - toolbar_right_w - layout.button_gap - layout.search_w
                )
                search_x = min(max(centered_x, min_x), max_x)
            else:
                search_x = min_x
            search_rect = (search_x, chrome_y, float(layout.search_w), float(chrome_h))
            if search_active:
                search_clear_rect = _search_clear_rect(
                    search_rect,
                    round(BUTTON_ICON_SIZE * layout.icon_scale),
                    round(SEARCH_ICON_INSET * layout.icon_scale),
                )
    else:
        strip_x = left_x + (layout.icon_slot_w if layout.show_icon else 0)
        # The search pill sits after the scope button on the chrome band, so it
        # centers with them; the strip starts past its slot.
        if layout.search_w:
            search_rect = (float(strip_x), float(chrome_y), float(layout.search_w), float(chrome_h))
            if search_active:
                search_clear_rect = _search_clear_rect(
                    search_rect,
                    round(BUTTON_ICON_SIZE * layout.icon_scale),
                    round(SEARCH_ICON_INSET * layout.icon_scale),
                )
            strip_x += layout.search_slot_w
    # The no-matches message sits flush at the strip's start, where the
    # view buttons would sit; it carries no hit target.
    placeholder_rect: Rect | None = None
    if layout.placeholder_w:
        placeholder_rect = (strip_x, view_y, layout.placeholder_w, chrome_h)
    grip_right = panel_x + layout.panel_w - layout.padding - layout.grip_w
    compact_right = grip_right - layout.grip_gap
    compact_rect = (
        (compact_right - layout.compact_w, chrome_y, layout.compact_w, chrome_h) if layout.compact_w else None
    )
    # The create-views button pairs flush with the add button: its right edge
    # takes the spot the add button used to hold before the compact group.
    pair_right = compact_right - layout.compact_w - layout.compact_gap
    create_rect = (pair_right - layout.create_w, chrome_y, layout.create_w, chrome_h)
    add_rect = (create_rect[0] - layout.add_w, chrome_y, layout.add_w, chrome_h)
    menu_rect: Rect | None = None
    if not layout.compact and layout.show_list_menu:
        menu_rect = (add_rect[0] - layout.button_gap - layout.menu_w, chrome_y, layout.menu_w, chrome_h)
    rects: list[Rect] = []
    strip_rect: Rect | None = None
    if layout.compact:
        menu_rect = (strip_x, chrome_y, layout.menu_w, chrome_h)
    else:
        # The tabs bottom-align in the row; the shared tree-card band sits
        # above them in the grouped scopes.
        tab_y = button_y
        button_x = strip_x - layout.scroll_x
        for index, width in enumerate(layout.widths):
            rects.append((button_x, tab_y, width, layout.tab_h))
            if index < len(layout.gaps):
                button_x += width + layout.gaps[index]
        strip_rect = (
            (float(strip_x), float(button_y), float(layout.strip_w), float(layout.size)) if layout.widths else None
        )
    grip_rect = (
        (panel_x + layout.panel_w - layout.padding - layout.grip_w, chrome_y, layout.grip_w, chrome_h)
        if layout.show_grip
        else None
    )
    panel_rect = (panel_x, panel_y, layout.panel_w, layout.panel_h)
    # Priority order: pinned chrome first, then the view tabs, the strip band
    # they scroll in, and the panel backdrop last.
    hits: list[HitEntry] = []
    if grip_rect is not None:
        hits.append(HitEntry(HitKind.GRIP, grip_rect))
    if compact_rect is not None:
        hits.append(HitEntry(HitKind.COMPACT_TOGGLE, compact_rect))
    if menu_rect is not None:
        hits.append(HitEntry(HitKind.MENU, menu_rect))
    if icon_rect is not None:
        hits.append(HitEntry(HitKind.SCOPE, icon_rect))
    if trees_rect is not None:
        hits.append(HitEntry(HitKind.TREES, trees_rect))
    # The clear button leads the pill: it sits inside the pill's rect.
    if search_clear_rect is not None:
        hits.append(HitEntry(HitKind.SEARCH_CLEAR, search_clear_rect))
    if search_rect is not None:
        hits.append(HitEntry(HitKind.SEARCH, search_rect))
    hits.append(HitEntry(HitKind.ADD, add_rect))
    hits.append(HitEntry(HitKind.CREATE_VIEWS, create_rect))
    # In the grouped scopes each tree card's band sits above its group's
    # buttons and answers ahead of them, carrying the run's start and length
    # so its drag lifts the whole group; the tabs follow, then the strip band
    # and the backdrop.
    for start, length in layout.spans:
        first, last = rects[start], rects[start + length - 1]
        hits.append(
            HitEntry(
                HitKind.GROUP,
                (
                    first[0],
                    float(button_y + layout.size - layout.group_label_h),
                    last[0] + last[2] - first[0],
                    float(layout.group_label_h),
                ),
                start,
                length,
            )
        )
    hits.extend(HitEntry(HitKind.VIEW, rect, index) for index, rect in enumerate(rects))
    if strip_rect is not None:
        hits.append(HitEntry(HitKind.STRIP, strip_rect))
    hits.append(HitEntry(HitKind.PANEL, panel_rect))
    # The grouped chrome buttons sit flush; the registry's group names over
    # the placed rects name the joined rows the paint layer draws as one box.
    chrome_rects: dict[HitKind, Rect] = {HitKind.ADD: add_rect, HitKind.CREATE_VIEWS: create_rect}
    if trees_rect is not None:
        chrome_rects[HitKind.TREES] = trees_rect
    if icon_rect is not None:
        chrome_rects[HitKind.SCOPE] = icon_rect
    if menu_rect is not None:
        chrome_rects[HitKind.MENU] = menu_rect
    if compact_rect is not None:
        chrome_rects[HitKind.COMPACT_TOGGLE] = compact_rect
    if grip_rect is not None:
        chrome_rects[HitKind.GRIP] = grip_rect
    return OverlayRects(
        panel_rect=panel_rect,
        button_y=button_y,
        rects=rects,
        strip_rect=strip_rect,
        menu_rect=menu_rect,
        trees_rect=trees_rect,
        placeholder_rect=placeholder_rect,
        add_rect=add_rect,
        create_rect=create_rect,
        grip_rect=grip_rect,
        compact_rect=compact_rect,
        icon_rect=icon_rect,
        search_rect=search_rect,
        search_clear_rect=search_clear_rect,
        hits=tuple(hits),
        joined_chrome=_joined_chrome_rows(chrome_rects),
    )
