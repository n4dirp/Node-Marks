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

    *scope_spec* is None when the scope button has no slot.
    """

    compact: bool
    show_list_menu: bool
    show_trees: bool
    show_button_labels: bool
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
    chip_gap: int
    widths: list[int]
    gaps: list[int]
    spans: list[tuple[int, int]]
    button_gap: int
    placeholder_label: str
    placeholder_sublabel: str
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
    trees_vertical: bool
    trees_label: str
    add_vertical: bool
    add_label: str
    add_gap: int
    add_text_w: int
    add_w: int
    menu_label: str
    menu_raw_label: str
    menu_chip_text: str
    menu_chip_w: int
    menu_chip_total: int
    menu_button_text: str
    menu_text_w: int
    menu_w: int
    menu_vertical: bool
    menu_is_current: bool
    # Search pill slot: width 0 when the box hides (setting off, Compact
    # Mode, or too little room), the slot carries the pill plus its gap.
    search_w: int
    search_slot_w: int
    icon_scale: float
    panel_w: int
    panel_h: int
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
    # The empty scope's message band at the strip's start; None when the scope
    # lists views or Compact Mode carries its own text.
    placeholder_rect: Rect | None
    add_rect: Rect
    grip_rect: Rect | None
    compact_rect: Rect | None
    icon_rect: Rect | None
    # Search pill rect and its clear-query button (None when the box hides or
    # no query narrows the list); the clear button leads the pill in hits.
    search_rect: Rect | None
    search_clear_rect: Rect | None
    # Hit targets in priority order (first match wins); see _hit_test.
    hits: tuple[HitEntry, ...]


def _arrow_group_w(widget_scale: float, icon_scale: float) -> int:
    """Return the pixel width of the centered icon+chevron group at both scales."""
    icon_w = round(BUTTON_ICON_SIZE * icon_scale)
    return icon_w + max(1, round(BUTTON_GAP * widget_scale)) + max(1, round(icon_w / 2))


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
    show_button_labels: bool = True,
    icon_scale: float | None = None,
    show_search_bar: bool = False,
    search_no_match: bool = False,
    tree_labels: Sequence[str] = (),
    show_compact_button: bool = True,
) -> OverlayLayout | None:
    """Return the measured row fitted into *available_w*, or None when nothing fits.

    *framed_position* and *framed_label* name the view the editor currently
    frames, for Compact Mode's list button; *tree_keys* groups the views by
    owning tree for the grouped scopes, and *tree_labels* aligns with the
    views to name each group. None means not even the pinned chrome fits, so
    the caller draws nothing. The side tree-name card draws outside the row
    and plays no part in this layout.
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
    chip_gap = round(6 * widget_scale)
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
    grip_w = (size if show_button_labels else round(icon_zone)) if show_grip else 0
    button_gap = round(BUTTON_GAP * widget_scale)
    view_gap = round(VIEW_BUTTON_GAP * widget_scale)
    grip_gap = button_gap if show_grip else 0
    # The Compact Mode toggle sits before the grip, sized like it, with a
    # separator in the gap before it like the tree explorer's.
    compact_w = (size if show_button_labels else round(icon_zone)) if show_compact_button else 0
    compact_sep_w = max(1, round(widget_scale)) if show_compact_button else 0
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
    icon_sublabel = {"TREE": "Current", "SUB_TYPE": "Sub", "SAME_TYPE": "Type", "ALL_TYPES": "All"}.get(scope)
    scope_spec: ButtonSpec | None = None
    icon_slot_w = 0
    icon_btn_w = 0
    if scope_icon_available and show_scope_button and icon_sublabel is not None:
        # Outside This Tree the glyph stacks over its label; the gap and text
        # size match the paint side so the widened box fits exactly.
        scope_vertical = scope != "TREE" and not compact
        if show_button_labels:
            # The scope button carries the down-arrow indicator like Blender's
            # menu buttons, so its slot reserves the arrow's width and gap.
            # The stacked variant keeps the small sub-label size like the other
            # stacked buttons; the beside variant reads at the full label size.
            scope_spec = ButtonSpec(
                chrome=ButtonChrome.MENU,
                content=ButtonContent.ICON_TEXT,
                label=icon_sublabel,
                icon="scope",
                arrow=True,
                icon_beside=not scope_vertical,
                icon_gap=2.0,
                text_font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE if scope_vertical else 1.0,
            )
            scope_text_w = round(content_width(scope_spec, widget_scale, measure))
            if scope_vertical:
                icon_btn_w = max(_arrow_group_w(widget_scale, icon_eff), scope_text_w) + 2 * padding
            else:
                icon_btn_w = round(icon_zone) + scope_text_w + menu_arrow_slot(widget_scale)
        else:
            scope_spec = ButtonSpec(chrome=ButtonChrome.MENU, content=ButtonContent.ICON, icon="scope", arrow=True)
            icon_btn_w = round(icon_zone) + menu_arrow_tail_slot(widget_scale)
        icon_slot_w = icon_btn_w + round(BUTTON_GAP * widget_scale)
    # The tree explorer button stacks its name under the glyph outside This
    # Tree, like the scope and save buttons; Compact Mode keeps it icon-only.
    trees_vertical = show_trees_button and not compact and scope != "TREE" and show_button_labels
    trees_label = "Trees" if trees_vertical else ""
    trees_w = 0
    trees_text_w = 0
    if show_trees_button:
        if trees_vertical:
            trees_text_w = round(
                content_width(
                    ButtonSpec(
                        content=ButtonContent.TEXT,
                        label=trees_label,
                        text_font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE,
                    ),
                    widget_scale,
                    measure,
                )
            )
            trees_w = max(_arrow_group_w(widget_scale, icon_eff), trees_text_w) + 2 * padding
        else:
            trees_w = (size if show_button_labels else round(icon_zone)) + menu_arrow_tail_slot(widget_scale)
    trees_sep_w = max(1, round(widget_scale)) if show_trees_button else 0
    trees_slot_w = trees_w + button_gap + trees_sep_w + button_gap if show_trees_button else 0
    add_vertical = show_button_labels and scope != "TREE" and not compact
    add_label = "Add" if show_button_labels and not compact and add_vertical else ""
    # Tighter than BUTTON_GAP: the icon and label read as one unit.
    add_gap = max(1, round(2 * widget_scale))
    add_text_w = 0
    if add_vertical:
        # Measure the label at the sublabel size it paints at stacked.
        add_text_w = round(
            content_width(
                ButtonSpec(
                    content=ButtonContent.TEXT,
                    label=add_label,
                    text_font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE,
                ),
                widget_scale,
                measure,
            )
        )
        add_w = max(round(icon_zone), add_text_w) + 2 * padding
    elif add_label:
        # Measure at the full font size so the box always fits the text.
        add_text_w = round(
            content_width(ButtonSpec(content=ButtonContent.TEXT, label=add_label), widget_scale, measure)
        )
        add_w = round(icon_zone) + add_gap + add_text_w + padding
    else:
        add_w = size if show_button_labels else round(icon_zone)
    # The compact list button names the framed view, or "Saved Views" when
    # the editor frames none; an empty scope leaves it icon-only, dimmed
    # like the non-compact list button. It widens for its label but never
    # past the room the dock leaves beside the pinned chrome (the truncation
    # order is handled below).
    menu_raw_label = ""
    menu_label = ""
    menu_chip_text = ""
    menu_button_text = ""
    menu_w = size if show_button_labels else round(icon_zone)
    menu_is_current = False
    # Stack the button text under the glyph outside This Tree, like the scope
    # and save buttons; This Tree keeps the glyph alone.
    menu_vertical = show_list_menu and scope != "TREE"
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
    elif show_list_menu and show_button_labels and menu_vertical:
        menu_button_text = "Views"
    menu_chip_target = size if show_button_labels else round(icon_zone)
    menu_chip_w = (
        max(_chip_height(menu_chip_target, chip_inset), round(measure(menu_chip_text, sub_font_size)) + 2 * chip_pad)
        if menu_chip_text
        else 0
    )
    menu_chip_total = menu_chip_w + (chip_gap if menu_chip_text else 0)
    menu_text_w = 0
    if menu_label:
        # Measure at the full font size, so the box always fits its text.
        menu_text_w = round(
            content_width(ButtonSpec(content=ButtonContent.TEXT, label=menu_label), widget_scale, measure)
        )
        menu_w = padding + menu_chip_total + menu_text_w + menu_arrow_slot(widget_scale)
    elif menu_button_text:
        # The stacked icon+text box: the glyph over the text outside This
        # Tree, like the scope and save buttons.
        menu_text_w = round(
            content_width(
                ButtonSpec(
                    content=ButtonContent.ICON_TEXT,
                    label=menu_button_text,
                    icon_beside=False,
                    icon_gap=2.0,
                    text_font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE,
                ),
                widget_scale,
                measure,
            )
        )
        menu_w = max(round(icon_zone), menu_text_w) + 2 * padding
    placeholder_label = ""
    placeholder_sublabel = ""
    if not compact and not views:
        if search_no_match:
            # The scope lists views but the search matches none: say so.
            placeholder_label = "No Matches"
        elif scope != "TREE" and show_button_labels:
            placeholder_label, placeholder_sublabel = "No", "Views"
        else:
            placeholder_label = ""
    placeholder_w = (
        round(
            content_width(
                ButtonSpec(
                    content=ButtonContent.TEXT,
                    label=placeholder_label,
                    sublabel=placeholder_sublabel or None,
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
    panel_h = size + 2 * padding

    # Compact Mode shows a single menu button: the search box hides there.
    search_w = 0
    search_slot_w = 0

    if compact:
        # The list button widens for its label but never past the room the
        # dock leaves: the label truncates to fit, falling back to the
        # icon-only square when even that does not fit.
        if menu_label:
            base_chrome_w = (
                2 * padding + size + trees_slot_w + button_gap + add_w + compact_gap + compact_w + grip_gap + grip_w
            )
            room_w = available_w - icon_slot_w - (base_chrome_w - size)
            if room_w < menu_w:
                text_budget = room_w - menu_arrow_slot(widget_scale) - padding - menu_chip_total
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
                        menu_w = padding + menu_chip_total + menu_text_w + menu_arrow_slot(widget_scale)
        chrome_w = (
            2 * padding + menu_w + trees_slot_w + button_gap + add_w + compact_gap + compact_w + grip_gap + grip_w
        )
        content_w = 0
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
    fit = _fit_row_width(available_w, chrome_w, icon_slot_w, content_w, tab_h)
    if fit is None:
        return None
    panel_w, strip_w, show_icon = fit
    if widths and strip_w <= 0:
        # No room left for even a sliver of the saved-view strip: the caller
        # keeps the overlay off rather than paint buttons over the editor.
        return None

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
        show_list_menu=show_list_menu,
        show_trees=show_trees_button,
        show_button_labels=show_button_labels,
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
        chip_gap=chip_gap,
        widths=widths,
        gaps=gaps,
        spans=spans,
        button_gap=button_gap,
        placeholder_label=placeholder_label,
        placeholder_sublabel=placeholder_sublabel,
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
        trees_vertical=trees_vertical,
        trees_label=trees_label,
        add_vertical=add_vertical,
        add_label=add_label,
        add_gap=add_gap,
        add_text_w=add_text_w,
        add_w=add_w,
        menu_label=menu_label,
        menu_raw_label=menu_raw_label,
        menu_chip_text=menu_chip_text,
        menu_chip_w=menu_chip_w,
        menu_chip_total=menu_chip_total,
        menu_button_text=menu_button_text,
        menu_text_w=menu_text_w,
        menu_w=menu_w,
        menu_vertical=menu_vertical,
        menu_is_current=menu_is_current,
        search_w=search_w,
        search_slot_w=search_slot_w,
        icon_scale=icon_eff,
        panel_w=panel_w,
        panel_h=panel_h,
        strip_w=strip_w,
        content_w=content_w,
        scroll_x=float(resolved_scroll_x),
        scroll_max=float(scroll_max),
    )


def _build_rects(layout: OverlayLayout, panel_x: float, panel_y: float, search_active: bool = False) -> OverlayRects:
    """Place a fitted *layout* at (*panel_x*, *panel_y*) and return its hit rects.

    *search_active* marks a live search query, so the pill's clear-query
    button joins the hits ahead of the pill.
    """
    button_y = panel_y + layout.padding
    # Hidden labels leave the chrome buttons as BUTTON_SIZE squares centered
    # in the row; with labels they fill the row height like the tabs.
    chrome_h = layout.size if layout.show_button_labels else round(layout.icon_zone)
    chrome_y = button_y if layout.show_button_labels else floor(button_y + (layout.size - chrome_h) / 2)
    left_x = panel_x + layout.padding
    trees_rect: Rect | None = None
    if layout.show_trees:
        trees_rect = (left_x, chrome_y, layout.trees_w, chrome_h)
        left_x += layout.trees_slot_w
    icon_rect = (left_x, chrome_y, layout.icon_btn_w, chrome_h) if layout.show_icon else None
    strip_x = left_x + (layout.icon_slot_w if layout.show_icon else 0)
    # The search pill sits after the scope button on the chrome buttons'
    # vertical band, so it centers with them as the panel height grows between
    # modes; the strip starts past its slot.
    search_rect: Rect | None = None
    search_clear_rect: Rect | None = None
    if layout.search_w:
        search_rect = (float(strip_x), float(chrome_y), float(layout.search_w), float(chrome_h))
        if search_active:
            search_clear_rect = _search_clear_rect(
                search_rect,
                round(BUTTON_ICON_SIZE * layout.icon_scale),
                round(SEARCH_ICON_INSET * layout.icon_scale),
            )
        strip_x += layout.search_slot_w
    # The empty scope's message sits flush at the strip's start, where the
    # view buttons would sit; it carries no hit target.
    placeholder_rect: Rect | None = None
    if layout.placeholder_w:
        placeholder_rect = (strip_x, chrome_y, layout.placeholder_w, chrome_h)
    grip_right = panel_x + layout.panel_w - layout.padding - layout.grip_w
    compact_right = grip_right - layout.grip_gap
    compact_rect = (
        (compact_right - layout.compact_w, chrome_y, layout.compact_w, chrome_h) if layout.compact_w else None
    )
    add_right = compact_right - layout.compact_w - layout.compact_gap
    add_rect = (add_right - layout.add_w, chrome_y, layout.add_w, chrome_h)
    menu_rect: Rect | None = None
    if not layout.compact and layout.show_list_menu:
        menu_rect = (add_rect[0] - layout.button_gap - layout.menu_w, chrome_y, layout.menu_w, chrome_h)
    rects: list[Rect] = []
    strip_rect: Rect | None = None
    if layout.compact:
        menu_rect = (strip_x, chrome_y, layout.menu_w, chrome_h)
    else:
        # The tabs top-align in the row; the shared tree-label row sits
        # under them in the grouped scopes.
        tab_y = button_y + (layout.size - layout.tab_h)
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
    # In the grouped scopes each tree card's band answers above its group's
    # buttons, carrying the run's start and length so its drag lifts the
    # whole group; the tabs follow, then the strip band and the backdrop.
    for start, length in layout.spans:
        first, last = rects[start], rects[start + length - 1]
        hits.append(
            HitEntry(
                HitKind.GROUP,
                (first[0], float(button_y), last[0] + last[2] - first[0], float(layout.group_label_h)),
                start,
                length,
            )
        )
    hits.extend(HitEntry(HitKind.VIEW, rect, index) for index, rect in enumerate(rects))
    if strip_rect is not None:
        hits.append(HitEntry(HitKind.STRIP, strip_rect))
    hits.append(HitEntry(HitKind.PANEL, panel_rect))
    return OverlayRects(
        panel_rect=panel_rect,
        button_y=button_y,
        rects=rects,
        strip_rect=strip_rect,
        menu_rect=menu_rect,
        trees_rect=trees_rect,
        placeholder_rect=placeholder_rect,
        add_rect=add_rect,
        grip_rect=grip_rect,
        compact_rect=compact_rect,
        icon_rect=icon_rect,
        search_rect=search_rect,
        search_clear_rect=search_clear_rect,
        hits=tuple(hits),
    )
