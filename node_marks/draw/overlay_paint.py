"""Paint a prepared Node Marks overlay frame.

The draw entry point prepares layout, colors, and runtime state; this module
owns the GPU painting pass and its reusable paint helpers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import floor

import gpu

from ..core.buttons import _chip_height, _scroll_thumb_metrics, _span_is_skipped
from ..core.chrome import chrome_button, joined_chrome_kinds, row_fill_geometry
from ..core.constants import (
    BUTTON_ICON_SIZE,
    CHROME_SHADOW_COLOR,
    DEFAULT_MAX_WIDGET_WIDTH,
    FONT_ID,
    FONT_SIZE,
    GROUP_CARD_LABEL_INSET,
    PANEL_OUTLINE_DIM,
    SCROLL_BAR_ALPHA,
    SCROLL_BAR_HEIGHT,
    SCROLL_BAR_THUMB_MIN,
    SCROLL_FADE_WIDTH,
    SUB_LABEL_FONT_SIZE,
    TREE_CARD_ICON_GAP,
    TREE_CHIP_TEXT_ALPHA,
    VIEW_IDX_CHIP_INSET,
)
from ..core.overlay import HitKind, Rect, _view_index
from ..core.position import (
    _current_position,
    _get_margins,
    _get_safe_bounds,
    _max_width_bound_xs,
    _snap_sides_for,
)
from ..core.state import AreaState
from ..core.theme import (
    _alpha_mul,
    _group_card_color,
    _group_label_text_color,
)
from ..core.views import _tree_mode_color, _view_mode_color, _view_mode_texture, _view_tree, _view_tree_label
from .button_chrome import (
    ButtonChrome,
    ButtonContent,
    ButtonSpec,
    ButtonTheme,
    _draw_button_label,
    _half_glyph_size,
    _measure_text,
    _paint_glyph,
    _paint_menu_arrow,
    _resolve_text_shadow,
    icon_square,
    interaction_colors,
    paint_button,
    palette_border,
    spec_for,
)
from .gpu_draw import (
    _begin_scissor,
    _draw_centered_text,
    _draw_dashed_vline,
    _draw_filled_rounded_rect,
    _draw_filled_rounded_rect_varying,
    _draw_horizontal_fade,
    _draw_rounded_rect_border,
    _end_scissor,
)
from .icon_textures import _get_icon_texture
from .layout import OverlayLayout, OverlayRects, _truncate_label
from .search_bar import paint_search_bar

_MAX_WIDTH_BOUND_DASH = 4.0
_MAX_WIDTH_BOUND_GAP = 3.0
_MAX_WIDTH_BOUND_THICKNESS = 1.0


@dataclass(frozen=True)
class OverlayPaintColors:
    """Store prepared interaction colors for one overlay paint pass."""

    fills: list
    texts: list
    currents: list[bool]
    preview_fills: list
    preview_texts: list
    preview_currents: list[bool]
    # Interaction colors per chrome button, keyed by hit kind; the registry
    # (core/chrome.py) drives which buttons get one.
    chrome_fills: dict
    chrome_texts: dict
    add_disabled: bool


@dataclass(frozen=True)
class OverlayPaintFrame:
    """Store the prepared inputs for one overlay paint pass."""

    settings: object
    space: object
    area: object
    region: object
    tree: object
    views: list
    scope_view_present: bool
    state: AreaState
    layout: OverlayLayout
    placed: OverlayRects
    panel_rect: Rect
    tree_card_rect: Rect | None
    tree_card_text: str
    tree_card_icon: str
    tree_pinned: bool
    preview_layout: OverlayLayout | None
    preview_views: list
    preview_placed: OverlayRects | None
    theme: ButtonTheme
    ui_scale: float
    widget_scale: float
    icon_scale: float
    compact: bool
    colors: OverlayPaintColors


def _chip_metrics(widget_scale: float, target_h: float) -> tuple[float, float]:
    """Return the index chip's height and the label font scale it paints at.

    Paint at the exact sublabel size the chip was measured at; the raw ratio
    loses a pixel at common scales. The height leaves the chip inset on both
    sides of *target_h*, so the chip centers with the same inset above and
    below inside its button.
    """
    chip_h = _chip_height(target_h, round(VIEW_IDX_CHIP_INSET * widget_scale))
    label_font_size = max(1, int(FONT_SIZE * widget_scale))
    return chip_h, max(1, round(SUB_LABEL_FONT_SIZE * widget_scale)) / label_font_size


def _group_label_icon(view) -> str | None:
    """Return the available overlay icon for *view*'s tree."""
    icon = _view_mode_texture(view)
    return icon if icon and _get_icon_texture(icon) is not None else None


def _paint_tab(
    rect: Rect,
    spec: ButtonSpec,
    fill: tuple,
    text: tuple,
    is_current: bool,
    chip_text: str,
    chip_w: int,
    chip_filled: bool,
    chip_h: float,
    chip_font_scale: float,
    text_padding: int,
    theme: ButtonTheme,
    widget_scale: float,
    icon_scale: float,
    chip_highlight: bool = False,
) -> None:
    """Paint one saved-view tab: its chrome, list-index chip, and label."""
    paint_button(
        rect,
        ButtonSpec(chrome=spec.chrome, content=ButtonContent.TEXT, label=""),
        theme,
        fill,
        text,
        widget_scale,
        icon_scale,
    )
    x, y, width, height = rect
    # A button widened past its label for its tree's card centers the label
    # in the room after the chip, splitting the extra room on both sides of
    # the label; the chip itself keeps its inset.
    font_size = max(1, int(FONT_SIZE * widget_scale))
    chip_inset = round(VIEW_IDX_CHIP_INSET * widget_scale) if chip_text else 0
    leading_w = chip_inset + chip_w + text_padding if chip_text else text_padding
    natural_w = leading_w + _measure_text(spec.label, font_size) + text_padding
    shift = max(0.0, (width - natural_w) / 2)
    label_x = x + text_padding + shift
    if chip_text:
        # The chip leads the button at its inset; the text keeps the text
        # padding beside it and at the trailing edge.
        chip_x = x + chip_inset
        # Floor so the chip keeps a constant offset in its button as the panel moves.
        chip_y = floor(y + height / 2 - chip_h / 2)
        chip_radius = max(1.0, theme.radius * 0.9)
        chip_color = text if is_current or chip_highlight else _alpha_mul(text, 0.65)
        if chip_filled:
            # Single-digit shortcuts keep the filled inset; positions past nine outline the chip.
            chip_fill = (0.0, 0.0, 0.0, 0.35) if is_current else (0.0, 0.0, 0.0, 0.45)
            _draw_filled_rounded_rect(chip_x, chip_y, chip_w, chip_h, chip_radius, chip_fill)
        else:
            _draw_rounded_rect_border(chip_x, chip_y, chip_w, chip_h, chip_radius, _alpha_mul(chip_color, 0.15), 1.0)
        _draw_button_label(
            (chip_x, chip_y, chip_w, chip_h),
            chip_text,
            chip_color,
            theme,
            widget_scale,
            font_scale=chip_font_scale,
        )
        label_x = chip_x + chip_w + text_padding + shift
    _draw_button_label(
        (label_x, y, width - (label_x - x) - text_padding, height),
        spec.label,
        text,
        theme,
        widget_scale,
        left_align=True,
    )


def _paint_group_cards(
    rects,
    spans,
    views,
    settings,
    theme: ButtonTheme,
    card_y: float,
    group_label_h: float,
    tree_ptr: int,
    hovered_group: int | None = None,
    pressed_group: int | None = None,
    skip_indices: Sequence[int] = (),
) -> None:
    """Paint a mode-tinted card above each tree's run of buttons.

    The card spans its group's buttons so the shared label centers inside it.
    Fill and text colors are inverted: the card fills with the label's
    contrasting color and the label paints in the mode tint. The card for
    the editor's shown tree outlines in its text color instead of the dimmed
    tool outline; a hovered or pressed card brightens its fill, so each state
    reads apart. A span lying entirely within *skip_indices* stays empty,
    opening the dragged group's landing gap; a span the group merges with
    keeps its card so the neighboring run stays marked while the block
    follows the cursor.
    """
    card_radius = max(1.0, theme.radius * 0.9)
    for start, length in spans:
        if _span_is_skipped((start, length), skip_indices):
            continue
        first, last = rects[start], rects[start + length - 1]
        card_x = first[0]
        card_w = last[0] + last[2] - card_x
        group_tree = _view_tree(views[start])
        is_active = group_tree is not None and group_tree.as_pointer() == tree_ptr
        base_color = _view_mode_color(views[start], settings)
        # fill_color = _alpha_mul(_group_label_text_color(base_color, theme.panel_bg), 0.8)
        card_color = _group_card_color(
            base_color,
            is_hovered=start == hovered_group,
            is_pressed=start == pressed_group,
        )
        border_color = base_color if is_active else _alpha_mul(theme.tool_border, 0.5)
        _draw_filled_rounded_rect(card_x, card_y, card_w, group_label_h, card_radius, _alpha_mul(card_color, 0.1))
        _draw_rounded_rect_border(card_x, card_y, card_w, group_label_h, card_radius, border_color, 0.5)


def _paint_tab_buttons(
    rects,
    specs,
    fills,
    texts,
    currents,
    theme: ButtonTheme,
    widget_scale: float,
    icon_scale: float,
    chip_texts,
    chip_widths,
    text_padding: int,
    hovered_index,
    skip_indices: Sequence[int] = (),
) -> None:
    """Paint each saved-view tab with its list-index chip.

    *skip_indices* leaves slots unpainted, opening the gap of a reflowed row
    while the dragged button or group follows the cursor.
    """
    for index, (rect, spec, fill, text, is_current, chip_text, chip_w) in enumerate(
        zip(rects, specs, fills, texts, currents, chip_texts, chip_widths)
    ):
        if index in skip_indices:
            continue
        chip_h, chip_font_scale = _chip_metrics(widget_scale, rect[3])
        _paint_tab(
            rect,
            spec,
            fill,
            text,
            is_current,
            chip_text,
            chip_w,
            index < 9,
            chip_h,
            chip_font_scale,
            text_padding,
            theme,
            widget_scale,
            icon_scale,
            chip_highlight=(index == hovered_index),
        )


def _paint_group_labels(
    rects,
    spans,
    views,
    theme: ButtonTheme,
    widget_scale: float,
    label_y: float,
    label_h: float,
    settings,
    vis_x0: float | None = None,
    vis_x1: float | None = None,
    skip_indices: Sequence[int] = (),
    icon_scale: float | None = None,
    tree_ptr: int = 0,
) -> None:
    """Paint the shared tree label above each run of same-tree buttons.

    *vis_x0* and *vis_x1* bound the strip's visible band while it is clipped;
    the label then centers inside the part of its card that stays on screen,
    so a group whose buttons run past the cut edge does not hide its text
    off the clipped side. Labels paint in the base tint, inverted against
    the card fill, so they stay steady as the card brightens for hover and
    press. A span lying entirely within *skip_indices*
    stays unlabeled, like its card; a span the group merges with keeps its
    label.
    """
    sub_font_size = max(1, round(SUB_LABEL_FONT_SIZE * widget_scale))
    label_font_size = max(1, int(FONT_SIZE * widget_scale))
    # The label paints at exactly the sublabel size it was measured at,
    # like the index chips (see _paint_tab_buttons).
    font_scale = sub_font_size / label_font_size
    for start, length in spans:
        if _span_is_skipped((start, length), skip_indices):
            continue
        first, last = rects[start], rects[start + length - 1]
        gap = GROUP_CARD_LABEL_INSET
        group_x = first[0] + gap
        group_right = last[0] + last[2] - gap
        if vis_x0 is not None:
            group_x = max(group_x, vis_x0)
            group_right = min(group_right, vis_x1)
        group_w = group_right - group_x
        if group_w <= 0.0:
            continue
        icon = _group_label_icon(views[start])
        icon_size = _half_glyph_size(icon_scale, widget_scale) if icon else 0
        icon_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale)) if icon else 0
        text_budget = max(0.0, float(group_w) - icon_size - icon_gap)
        text = _truncate_label(_view_tree_label(views[start]), text_budget, sub_font_size, _measure_text)
        if not text:
            continue
        text_color = _view_mode_color(views[start], settings)
        _draw_button_label(
            (group_x, label_y, group_w, label_h),
            text,
            text_color,
            theme,
            widget_scale,
            font_scale=font_scale,
            icon_scale=icon_scale,
            label_icon=icon,
            icon_left=True,
        )


def _paint_dragged_group(
    rects,
    views,
    start: int,
    length: int,
    preview_x: float,
    preview_y: float,
    settings,
    theme: ButtonTheme,
    widget_scale: float,
    icon_scale: float,
    tab_specs,
    chip_texts,
    chip_widths,
    text_padding: int,
    group_label_h: float,
    group_label_gap: int,
    tab_h: int,
) -> None:
    """Paint the lifted tree group: its card band over its run of buttons.

    The block keeps the group's laid-out shape — the card on top, the tabs
    under it at their offsets — and follows the cursor at its grab point,
    like the single button's lifted copy.
    """
    first, last = rects[start], rects[start + length - 1]
    card_x = first[0]
    card_w = last[0] + last[2] - card_x
    card_radius = max(1.0, theme.radius * 0.9)
    base_color = _view_mode_color(views[start], settings)
    card_color = _group_card_color(base_color, is_pressed=True)
    shadow_offset = round(1 * widget_scale)
    # The shadow falls beneath the tabs, the block's bottom edge.
    tab_y = preview_y - group_label_gap - tab_h
    _draw_filled_rounded_rect(
        preview_x + theme.radius,
        tab_y - shadow_offset,
        card_w - 2 * theme.radius,
        shadow_offset,
        0,
        CHROME_SHADOW_COLOR,
    )
    _draw_filled_rounded_rect(preview_x, preview_y, card_w, group_label_h, card_radius, card_color)
    _draw_rounded_rect_border(
        preview_x, preview_y, card_w, group_label_h, card_radius, _alpha_mul(theme.tool_border, 0.5), 0.5
    )
    sub_font_size = max(1, round(SUB_LABEL_FONT_SIZE * widget_scale))
    label_font_size = max(1, int(FONT_SIZE * widget_scale))
    icon = _group_label_icon(views[start])
    icon_size = _half_glyph_size(icon_scale, widget_scale) if icon else 0
    icon_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale)) if icon else 0
    text_budget = max(0.0, float(card_w) - icon_size - icon_gap)
    text = _truncate_label(_view_tree_label(views[start]), text_budget, sub_font_size, _measure_text)
    if text:
        # The label's contrast comes from the card's base tint, so the lifted
        # card's press brightening never flips its color.
        text_color = _alpha_mul(_group_label_text_color(base_color, theme.panel_bg), 0.8)
        _draw_button_label(
            (preview_x, preview_y, card_w, group_label_h),
            text,
            text_color,
            theme,
            widget_scale,
            font_scale=sub_font_size / label_font_size,
            icon_scale=icon_scale,
            label_icon=icon,
            icon_left=True,
        )
    drag_fill, drag_text = interaction_colors(True, True, theme, ButtonChrome.TAB)
    chip_h, chip_font_scale = _chip_metrics(widget_scale, tab_h)
    for offset in range(length):
        index = start + offset
        rect = rects[index]
        _paint_tab(
            (preview_x + rect[0] - card_x, tab_y, rect[2], rect[3]),
            tab_specs[index],
            drag_fill,
            drag_text,
            False,
            chip_texts[index],
            chip_widths[index],
            index < 9,
            chip_h,
            chip_font_scale,
            text_padding,
            theme,
            widget_scale,
            icon_scale,
            chip_highlight=True,
        )


def _paint_tree_card(
    rect: Rect,
    text: str,
    icon: str,
    pinned: bool,
    theme: ButtonTheme,
    widget_scale: float,
    icon_scale: float,
    font_size: int,
    card_pad: int,
    base_color,
    highlight: bool = False,
    pin_highlight: bool = False,
    is_pressed: bool = False,
) -> None:
    """Paint the tree-name card: a tree-card-tinted card beside the widget.

    The card carries the tree's mode tint and dimmed tool outline, like the
    group cards above view runs, and sits outside the row so a name of a
    different length never shifts the row's buttons. The tree type icon hugs
    the left inset and the pin icon hugs the right inset as the state marker,
    with the tree name centered in the room between them, dimmed as quiet
    text; the fill brightens and the text lights up under the cursor or while
    the click is held, like the other interactive chrome. The pin is a button
    of its own: it lights up at full strength while hovered or held, and its
    release unpins the tree.
    """
    x, y, width, height = rect
    _draw_rounded_rect_border(
        x - 1,
        y - 1,
        width + 2,
        height + 2,
        theme.panel_radius,
        CHROME_SHADOW_COLOR,
        0.5 * widget_scale,
    )
    _draw_filled_rounded_rect(
        x,
        y,
        width,
        height,
        theme.panel_radius,
        _group_card_color(base_color, is_hovered=highlight and not is_pressed, is_pressed=is_pressed),
    )
    _draw_rounded_rect_border(x, y, width, height, theme.panel_radius, _alpha_mul(theme.tool_border, 0.5), 0.5)
    text_alpha = 1.0 if highlight else TREE_CHIP_TEXT_ALPHA
    value_color = _alpha_mul(_group_label_text_color(base_color, theme.panel_bg), text_alpha)
    value_shadow = _resolve_text_shadow(theme, value_color)
    center_y = y + height / 2
    # The type icon hugs the left padding inset and the pin hugs the right
    # one; the name centers in the room between them so it never touches
    # either marker.
    icon_size = max(1, round(BUTTON_ICON_SIZE * icon_scale)) if icon else 0
    icon_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale)) if icon else 0
    pin_size = max(1, round(BUTTON_ICON_SIZE * icon_scale)) if pinned else 0
    pin_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale)) if pinned else 0
    if icon:
        _paint_glyph(
            (x + card_pad, center_y - icon_size / 2, icon_size, icon_size),
            icon,
            value_color,
            icon_scale,
        )
    if pinned:
        pin_alpha = 1.0 if pin_highlight else TREE_CHIP_TEXT_ALPHA
        pin_color = _alpha_mul(_group_label_text_color(base_color, theme.panel_bg), pin_alpha)
        _paint_glyph(
            (x + width - card_pad - pin_size, center_y - pin_size / 2, pin_size, pin_size),
            "pinned",
            pin_color,
            icon_scale,
        )
    text_left = x + card_pad + icon_size + icon_gap
    text_right = x + width - card_pad - pin_size - pin_gap
    _draw_centered_text(FONT_ID, text, (text_left + text_right) / 2, center_y, value_color, font_size, *value_shadow)


def _paint_divider(rect: Rect, sep_w: int, theme: ButtonTheme, gap: int) -> None:
    """Paint the thin divider line trailing a chrome button's slot."""
    inset = gap
    height = max(1.0, float(rect[3]) - 2 * inset)
    _draw_filled_rounded_rect(
        floor(rect[0] + rect[2] + inset),
        float(rect[1]) + inset,
        float(sep_w),
        height,
        0,
        _alpha_mul(theme.panel_border, PANEL_OUTLINE_DIM),
    )


def _draw_moving_panel(rect: Rect, theme: ButtonTheme, scale: float) -> None:
    """Draw the darkened panel fill and thicker border shown while moving."""
    x, y, width, height = rect
    _draw_filled_rounded_rect(x, y, width, height, theme.panel_radius, (0, 0, 0, 0.4))
    _draw_rounded_rect_border(x, y, width, height, theme.panel_radius, theme.panel_border, 1.5 * scale)


def _draw_edge_bars(rect: Rect, side_colors: dict, scale: float, padding: float) -> None:
    """Draw full-edge indicator bars on the given sides of *rect*."""
    if not side_colors:
        return
    panel_x, panel_y, panel_w, panel_h = rect
    thickness = 1.5 * scale
    inset = 0.5 * scale
    x_margin = panel_x + padding
    y_margin = panel_y + padding
    w_bar = panel_w - 2.0 * padding
    h_bar = panel_h - 2.0 * padding
    x_right = panel_x + panel_w - inset - thickness
    y_top = panel_y + panel_h - inset - thickness
    edges = {
        "top": (x_margin, y_top, w_bar, thickness),
        "bottom": (x_margin, panel_y, w_bar, thickness),
        "left": (panel_x, y_margin, thickness, h_bar),
        "right": (x_right, y_margin, thickness, h_bar),
    }
    for side, edge_rect in edges.items():
        if (fill_color := side_colors.get(side)) is not None:
            _draw_filled_rounded_rect(*edge_rect, 0, fill_color)


def _draw_max_width_bounds(settings, ui_scale, space, area, region, panel_rect, theme, widget_scale) -> None:
    """Draw the dashed lines marking where the panel's Max Width ends.

    The dashes expose the cap's invisible position while an edge resize drag
    runs, following the cursor as the limit moves; the hover edge bar and
    cursor carry the affordance before the grab. Compact Mode cannot resize
    the panel, so it draws nothing.
    """
    if settings is None or settings.use_compact_mode:
        return
    corner = _current_position(settings)
    safe = _get_safe_bounds(area, region)
    reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
    margins = _get_margins(space, corner, ui_scale, reserve)
    cap_px = float(getattr(settings, "max_width", DEFAULT_MAX_WIDGET_WIDTH)) * ui_scale
    left_x, right_x = _max_width_bound_xs(panel_rect, corner, safe, margins, cap_px, ui_scale)
    color = _alpha_mul(theme.tool_text_selected, 0.5)
    y0, y1 = panel_rect[1], panel_rect[1] + panel_rect[3]
    thickness = _MAX_WIDTH_BOUND_THICKNESS * widget_scale
    dash = _MAX_WIDTH_BOUND_DASH * widget_scale
    gap = _MAX_WIDTH_BOUND_GAP * widget_scale
    for x_pos in (left_x, right_x):
        if x_pos is not None:
            _draw_dashed_vline(x_pos, y0, y1, color, thickness, dash, gap)


def _paint_strip_fades(rect: Rect, veil_color: tuple, scroll_x: float, scroll_max: float, scale: float) -> None:
    """Fade the cut edges of the scrolled strip into the panel backdrop.

    The strip is clipped mid-button while it overflows, so the panel color
    ramps in over the cut buttons: the row reads as continuing under the
    chrome instead of ending in a hard cut. Only edges actually cut off
    are veiled, and each veil reaches one pixel past the clip so the
    sliver the clip's anti-aliasing slack leaves behind is covered too.
    """
    if scroll_max <= 0.0:
        return
    x, y, width, height = rect
    fade_w = min(round(SCROLL_FADE_WIDTH * scale), int(width))
    if fade_w <= 0 or height <= 0:
        return
    left_cut = scroll_x > 0.5
    right_cut = scroll_x < scroll_max - 0.5
    if left_cut:
        _draw_horizontal_fade(x - 1.0, y, fade_w + 1.0, height, veil_color, stronger_at_right=False)
    if right_cut:
        _draw_horizontal_fade(x + width - fade_w, y, fade_w + 1.0, height, veil_color, stronger_at_right=True)


def _paint_scroll_bar(
    strip_rect: Rect,
    content_w: float,
    padding: int,
    scroll_x: float,
    scroll_max: float,
    theme: ButtonTheme,
    widget_scale: float,
) -> None:
    """Paint the visual-only scroll indicator beneath the clipped strip.

    The bar sits in the panel's padding band under the buttons and mirrors the
    edge fades: the thumb spans the visible share of the buttons and slides
    with the scroll offset. It carries no hit target.
    """
    track_x, strip_y, track_w, _strip_h = strip_rect
    bar_h = max(1.0, round(SCROLL_BAR_HEIGHT * widget_scale))
    # y grows upward: the bar sits in the padding band below the strip's
    # bottom edge, centered between the buttons and the panel's bottom edge.
    bar_y = round(strip_y - (float(padding) + bar_h / 2) / 2.0)
    radius = 0
    # _draw_filled_rounded_rect(
    #     track_x, bar_y, float(track_w), bar_h, radius, _alpha_mul(theme.panel_border, PANEL_OUTLINE_DIM * 0.2)
    # )
    thumb_w, thumb_offset = _scroll_thumb_metrics(
        float(track_w), content_w, scroll_x, scroll_max, SCROLL_BAR_THUMB_MIN * widget_scale
    )
    if thumb_w > 0.0:
        _draw_filled_rounded_rect(
            round(track_x + thumb_offset),
            bar_y,
            round(thumb_w),
            bar_h,
            radius,
            _alpha_mul(theme.scroll_item, SCROLL_BAR_ALPHA),
        )


def paint_panel(frame: OverlayPaintFrame) -> None:
    """Paint the panel backdrop, shadow, and outline."""
    panel_rect = frame.panel_rect
    theme = frame.theme
    state = frame.state
    panel_x, panel_y = panel_rect[0], panel_rect[1]
    # The rect's size, not the layout's: during a Compact Mode resize the
    # backdrop eases between the two modes while the layout is already the
    # target mode's.
    panel_w, panel_h = panel_rect[2], panel_rect[3]
    _draw_rounded_rect_border(
        panel_x - 1,
        panel_y - 1,
        panel_w + 2,
        panel_h + 2,
        theme.panel_radius,
        CHROME_SHADOW_COLOR,
        0.5 * frame.ui_scale,
    )
    _draw_filled_rounded_rect(panel_x, panel_y, panel_w, panel_h, theme.panel_radius, theme.panel_bg)
    if not state.dragging:
        # The outline reads at full strength while the cursor hovers the panel
        # or works it, and recedes elsewhere, so the frame stops competing
        # with the node content. A move drag draws its own border instead.
        border_color = theme.panel_border
        if not state.over_panel and not state.resizing:
            border_color = _alpha_mul(border_color, PANEL_OUTLINE_DIM)
        _draw_rounded_rect_border(
            panel_x,
            panel_y,
            panel_w,
            panel_h,
            theme.panel_radius,
            border_color,
            theme.border_width,
        )


def paint_strip(frame: OverlayPaintFrame) -> None:
    """Paint the clipped, scrollable saved-view strip."""
    layout = frame.layout
    placed = frame.placed
    state = frame.state
    colors = frame.colors
    theme = frame.theme
    widget_scale = frame.widget_scale
    icon_scale = frame.icon_scale
    tree = frame.tree
    views = frame.views
    settings = frame.settings
    preview_layout = frame.preview_layout
    preview_views = frame.preview_views
    preview_placed = frame.preview_placed
    strip_rect = placed.strip_rect
    scroll_x = layout.scroll_x
    scroll_max = layout.scroll_max
    rects = placed.rects
    button_y = placed.button_y
    spans = layout.spans
    group_label_h = layout.group_label_h
    # The card band tops the view band, one gap above the bottom-aligned tabs.
    card_y = float(button_y + layout.size - group_label_h)
    tab_specs = layout.tab_specs
    chip_texts = layout.chip_texts
    chip_widths = layout.chip_widths
    text_padding = layout.text_padding

    # The strip clips to its band with a pixel of slack so strokes and
    # anti-aliasing stay whole at the cut edges; the fades cover the sliver.
    clipped = strip_rect is not None and scroll_max > 0.0
    clip = None
    clip_x0: float | None = None
    clip_x1: float | None = None
    if clipped:
        shadow_offset = round(1 * widget_scale)
        clip_rect = (
            strip_rect[0] - 1.0,
            strip_rect[1] - shadow_offset - 1.0,
            strip_rect[2] + 2.0,
            strip_rect[3] + shadow_offset + 2.0,
        )
        clip = _begin_scissor(clip_rect)
        if clip is not None:
            # Only clamp the labels when the scissor actually took: without
            # it nothing is cut and the cards paint past the strip unclipped.
            clip_x0, clip_x1 = clip_rect[0], clip_rect[0] + clip_rect[2]
    # The reflowed preview row paints in place of the real one while the drag
    # runs; the lifted button's own slot stays unpainted, opening the gap.
    paint_views = preview_views if preview_layout is not None else views
    paint_rects = preview_placed.rects if preview_placed is not None else rects
    paint_spans = preview_layout.spans if preview_layout is not None else spans
    paint_fills = colors.preview_fills if preview_layout is not None else colors.fills
    paint_texts = colors.preview_texts if preview_layout is not None else colors.texts
    paint_currents = colors.preview_currents if preview_layout is not None else colors.currents
    paint_specs = preview_layout.tab_specs if preview_layout is not None else tab_specs
    paint_chip_texts = preview_layout.chip_texts if preview_layout is not None else chip_texts
    paint_chip_widths = preview_layout.chip_widths if preview_layout is not None else chip_widths
    hovered_index = None if preview_layout is not None else _view_index(state.hovered)
    hovered_group = (
        None
        if preview_layout is not None or state.hovered is None or state.hovered[0] is not HitKind.GROUP
        else state.hovered[1]
    )
    pressed_group = (
        None
        if preview_layout is not None or state.pressed is None or state.pressed[0] is not HitKind.GROUP
        else state.pressed[1]
    )
    # The editor's tree may be missing while a grouped scope still lists
    # views; no tree can then be the highlighted one.
    tree_ptr = tree.as_pointer() if tree is not None else 0
    # The reflowed row leaves the dragged item's slots open: one for a
    # button, the whole run for a group. A button drag opens only its own
    # button slot — the tree's card and label stay in place — while a card
    # drag lifts the whole run, card and tabs together, so its card and label
    # hide with it.
    button_skip: list[int] = []
    card_skip: list[int] = []
    if preview_layout is not None and state.reorder_target is not None:
        target = state.reorder_target
        dragged_span = list(range(target, target + state.reorder_length))
        button_skip = dragged_span
        if state.reorder_card:
            card_skip = dragged_span
    try:
        if paint_spans:
            _paint_group_cards(
                paint_rects,
                paint_spans,
                paint_views,
                settings,
                theme,
                card_y,
                float(group_label_h),
                tree_ptr,
                hovered_group,
                pressed_group,
                card_skip,
            )
        _paint_tab_buttons(
            paint_rects,
            paint_specs,
            paint_fills,
            paint_texts,
            paint_currents,
            theme,
            widget_scale,
            icon_scale,
            paint_chip_texts,
            paint_chip_widths,
            text_padding,
            hovered_index,
            button_skip,
        )
        if paint_spans:
            # The shared tree labels scroll with the strip inside the clip.
            # Pass the clip band so a group cut off at the edge keeps its
            # label centered in the part of the card that stays visible.
            _paint_group_labels(
                paint_rects,
                paint_spans,
                paint_views,
                theme,
                widget_scale,
                card_y,
                float(group_label_h),
                settings,
                clip_x0,
                clip_x1,
                card_skip,
                icon_scale=icon_scale,
                tree_ptr=tree_ptr,
            )
    finally:
        _end_scissor(clip)
    if clipped:
        _paint_strip_fades(strip_rect, theme.panel_bg, scroll_x, scroll_max, widget_scale)
        _paint_scroll_bar(
            strip_rect,
            layout.content_w,
            layout.padding,
            scroll_x,
            scroll_max,
            theme,
            widget_scale,
        )


def paint_chrome(frame: OverlayPaintFrame) -> None:
    """Paint the scope, tree card, placeholder, tree, and menu chrome."""
    layout = frame.layout
    placed = frame.placed
    state = frame.state
    colors = frame.colors
    theme = frame.theme
    widget_scale = frame.widget_scale
    icon_scale = frame.icon_scale
    compact = frame.compact

    if layout.show_icon and layout.scope_spec is not None:
        paint_button(
            placed.icon_rect,
            layout.scope_spec,
            theme,
            colors.chrome_fills[HitKind.SCOPE],
            colors.chrome_texts[HitKind.SCOPE],
            widget_scale,
            icon_scale,
        )
    if frame.tree_card_rect is not None:
        # The card lights up under the cursor or while its click is held; its
        # release frames every node of the tree the card names.
        card_highlight = state.hovered == (HitKind.TREE_CARD, None) or state.pressed == (HitKind.TREE_CARD, None)
        pin_highlight = state.hovered == (HitKind.TREE_CARD_PIN, None) or state.pressed == (HitKind.TREE_CARD_PIN, None)
        _paint_tree_card(
            frame.tree_card_rect,
            frame.tree_card_text,
            frame.tree_card_icon,
            frame.tree_pinned,
            theme,
            widget_scale,
            icon_scale,
            layout.font_size,
            layout.padding,
            _tree_mode_color(frame.tree, frame.settings),
            card_highlight,
            pin_highlight,
            is_pressed=state.pressed == (HitKind.TREE_CARD, None),
        )
    placeholder_rect = placed.placeholder_rect
    if placeholder_rect is not None:
        # The empty scope's message paints as a disabled card, half alpha and
        # a half-strength border like the Save button's disabled state, where
        # the view buttons would sit. The box paints bare and the label
        # composites over it at the sublabel size.
        card_fill, card_text = interaction_colors(False, False, theme, ButtonChrome.TAB)
        card_text_color = _alpha_mul(card_text, 0.5)
        paint_button(
            placeholder_rect,
            ButtonSpec(chrome=ButtonChrome.TAB, content=ButtonContent.TEXT, label="", border_alpha=0.5),
            theme,
            _alpha_mul(card_fill, 0.5),
            card_text_color,
            widget_scale,
            icon_scale,
        )
        _draw_button_label(
            placeholder_rect,
            layout.placeholder_label,
            card_text_color,
            theme,
            widget_scale,
            None,
            font_scale=SUB_LABEL_FONT_SIZE / FONT_SIZE,
        )
    trees_rect = placed.trees_rect
    if trees_rect is not None:
        _paint_divider(trees_rect, layout.trees_sep_w, theme, layout.button_gap)
        # The tree explorer button opens the node tree list menu.
        paint_button(
            trees_rect,
            spec_for(chrome_button(HitKind.TREES)),
            theme,
            colors.chrome_fills[HitKind.TREES],
            colors.chrome_texts[HitKind.TREES],
            widget_scale,
            icon_scale,
        )
    menu_rect = placed.menu_rect
    if menu_rect is not None and not compact:
        # An empty scope leaves the button nothing to list: it washes out
        # like the disabled save button over the panel backdrop, but the
        # press still opens the menu's "No Saved Views" message. A filtered
        # list still has views to show, so the button stays lit.
        list_fill, list_text = colors.chrome_fills[HitKind.MENU], colors.chrome_texts[HitKind.MENU]
        if not frame.scope_view_present:
            list_fill = _alpha_mul(list_fill, 0.5)
            list_text = _alpha_mul(list_text, 0.5)
        paint_button(
            menu_rect,
            # The saved-views glyph with a right-edge arrow, like the Tree
            # Explorer button; the glyph stands for the saved-view list.
            spec_for(chrome_button(HitKind.MENU)),
            theme,
            list_fill,
            list_text,
            widget_scale,
            icon_scale,
        )
    elif menu_rect is not None:
        # An empty scope leaves the button nothing to list: it washes out
        # like the disabled non-compact list button over the panel backdrop,
        # but the press still opens the menu's "No Saved Views" message.
        menu_fill, menu_text = colors.chrome_fills[HitKind.MENU], colors.chrome_texts[HitKind.MENU]
        if not frame.scope_view_present:
            menu_fill = _alpha_mul(menu_fill, 0.5)
            menu_text = _alpha_mul(menu_text, 0.5)
        paint_button(
            menu_rect,
            ButtonSpec(chrome=ButtonChrome.MENU, content=ButtonContent.TEXT, label=""),
            theme,
            menu_fill,
            menu_text,
            widget_scale,
            icon_scale,
        )
        if layout.menu_label:
            # The chip leads like a tab's: inset from the button's edge, with
            # the text padding on both sides of the label (the arrow slot
            # closes the right side).
            chip_inset = round(VIEW_IDX_CHIP_INSET * widget_scale) if layout.menu_chip_text else 0
            label_x = (
                menu_rect[0] + chip_inset + layout.menu_chip_w + layout.text_padding
                if layout.menu_chip_text
                else menu_rect[0] + layout.text_padding
            )
            if layout.menu_chip_text:
                chip_x = menu_rect[0] + chip_inset
                chip_h, chip_font_scale = _chip_metrics(widget_scale, menu_rect[3])
                chip_y = floor(menu_rect[1] + menu_rect[3] / 2 - chip_h / 2)
                chip_radius = max(1.0, theme.radius * 0.9)
                chip_filled = layout.menu_chip_text.isdigit() and int(layout.menu_chip_text) < 9
                chip_highlight = state.hovered == (HitKind.MENU, None) or state.pressed == (HitKind.MENU, None)
                chip_color = menu_text if layout.menu_is_current or chip_highlight else _alpha_mul(menu_text, 0.65)
                if chip_filled:
                    chip_fill = (0.0, 0.0, 0.0, 0.35) if layout.menu_is_current else (0.0, 0.0, 0.0, 0.45)
                    _draw_filled_rounded_rect(chip_x, chip_y, layout.menu_chip_w, chip_h, chip_radius, chip_fill)
                else:
                    _draw_rounded_rect_border(
                        chip_x, chip_y, layout.menu_chip_w, chip_h, chip_radius, _alpha_mul(chip_color, 0.15), 1.0
                    )
                _draw_button_label(
                    (chip_x, chip_y, layout.menu_chip_w, chip_h),
                    layout.menu_chip_text,
                    chip_color,
                    theme,
                    widget_scale,
                    font_scale=chip_font_scale,
                )
            _draw_button_label(
                (label_x, menu_rect[1], layout.menu_text_w, menu_rect[3]),
                layout.menu_label,
                menu_text,
                theme,
                widget_scale,
                left_align=True,
            )
            # The arrow closes the box at the right edge, like Blender's menu
            # buttons, at the same small padding the chrome buttons use.
            _paint_menu_arrow(menu_rect, menu_text, widget_scale, icon_scale)
        else:
            _paint_glyph(menu_rect, "downarrow", menu_text, icon_scale)


def paint_chrome_rows(frame: OverlayPaintFrame) -> None:
    """Paint joined chrome rows as one box with shared seams.

    A group's buttons sit flush: the row paints one outline around the run,
    each member's fill inset by half the border width at the seams so the
    shared outline centers between them, and a seam line marks each internal
    boundary. The outline takes its palette from the first member; the
    members' own fills keep their palettes.
    """
    placed = frame.placed
    if not placed.joined_chrome:
        return
    theme = frame.theme
    widget_scale = frame.widget_scale
    border_width = theme.border_width
    shadow_offset = round(1 * widget_scale)
    for row in placed.joined_chrome:
        members = row.members
        border_color = palette_border(theme, chrome_button(members[0][0]).chrome)
        x, y, width, height = row.rect
        _draw_filled_rounded_rect(
            x + theme.radius,
            y - shadow_offset,
            width - 2 * theme.radius,
            shadow_offset,
            0,
            CHROME_SHADOW_COLOR,
        )
        _draw_rounded_rect_border(x, y, width, height, theme.radius, border_color, border_width)
        for index, (kind, rect) in enumerate(members):
            fill_x, fill_w, radii = row_fill_geometry(rect[0], rect[2], index, len(members), border_width, theme.radius)
            _draw_filled_rounded_rect_varying(
                fill_x,
                y + border_width,
                fill_w,
                height - 2 * border_width,
                radii,
                frame.colors.chrome_fills[kind],
            )
        # A seam line at each internal boundary, snapped to whole pixels: the
        # border width can fall below one pixel, and a sub-pixel seam lands
        # between fragment centers where anti-aliasing fades it away.
        for index in range(1, len(members)):
            seam_x = members[index][1][0]
            seam_x0 = round(seam_x - border_width / 2.0)
            seam_y0 = round(y + border_width)
            seam_w = max(1.0, round(seam_x + border_width / 2.0) - seam_x0)
            seam_h = max(1.0, round(y + height - border_width) - seam_y0)
            _draw_filled_rounded_rect(seam_x0, seam_y0, seam_w, seam_h, 0, border_color)


def paint_add_button(frame: OverlayPaintFrame) -> None:
    """Paint the pinned Add button's box, unless a joined row owns it.

    The add button groups with the create-views button: when that pair paints
    as one joined box, the row draws the chrome and this pass skips it; the
    glyph and label still paint over the row's fill below.
    """
    colors = frame.colors
    if HitKind.ADD in joined_chrome_kinds(frame.placed.joined_chrome):
        return
    paint_button(
        frame.placed.add_rect,
        ButtonSpec(
            chrome=ButtonChrome.TOOL,
            content=ButtonContent.TEXT,
            label="",
            border_alpha=0.5 if colors.add_disabled else 1.0,
        ),
        frame.theme,
        colors.chrome_fills[HitKind.ADD],
        colors.chrome_texts[HitKind.ADD],
        frame.widget_scale,
        frame.icon_scale,
    )


def paint_create_button(frame: OverlayPaintFrame) -> None:
    """Paint the create-views menu button flush beside the Add button.

    It opens a menu, so it paints with the menu palette the other
    menu-opening buttons use rather than the tool palette. Inside a joined
    row the box belongs to the row: only the glyph paints here, over the
    row's shared fill.
    """
    placed = frame.placed
    def_ = chrome_button(HitKind.CREATE_VIEWS)
    if HitKind.CREATE_VIEWS in joined_chrome_kinds(placed.joined_chrome):
        _paint_glyph(
            icon_square(placed.create_rect, frame.widget_scale),
            def_.icon,
            frame.colors.chrome_texts[HitKind.CREATE_VIEWS],
            frame.icon_scale,
        )
        return
    paint_button(
        placed.create_rect,
        spec_for(def_),
        frame.theme,
        frame.colors.chrome_fills[HitKind.CREATE_VIEWS],
        frame.colors.chrome_texts[HitKind.CREATE_VIEWS],
        frame.widget_scale,
        frame.icon_scale,
    )


def paint_move_resize(frame: OverlayPaintFrame) -> None:
    """Paint move-drag and width-resize feedback."""
    layout = frame.layout
    state = frame.state
    theme = frame.theme
    panel_rect = frame.panel_rect
    padding = layout.padding
    if state.dragging:
        # The moving overlay smothers the chrome drawn so far; the grip
        # is repainted last below to stay visible.
        _draw_moving_panel(panel_rect, theme, frame.widget_scale)
        if state.snapped_position and (snap_sides := _snap_sides_for(state.snapped_position)):
            _draw_edge_bars(
                panel_rect, {side: theme.regular_selected for side in snap_sides}, frame.widget_scale, padding
            )
    if state.resize_side:
        # The grabbed (or hovered) edge bar; the warn color marks a drag
        # sitting clamped at a width limit. No smother here: the strip
        # reflowing live is the resize feedback.
        bar_color = theme.regular_selected if state.resize_clamped else _alpha_mul(theme.tool_text_selected, 0.5)
        _draw_edge_bars(panel_rect, {state.resize_side: bar_color}, frame.widget_scale, padding)
    if state.resizing:
        # The boundary lines give the running drag its width feedback; the
        # hover edge bar and cursor carry the affordance before the grab.
        _draw_max_width_bounds(
            frame.settings,
            frame.ui_scale,
            frame.space,
            frame.area,
            frame.region,
            panel_rect,
            theme,
            frame.widget_scale,
        )


def paint_add_content(frame: OverlayPaintFrame) -> None:
    """Paint the Add button's glyph and, on an empty scope, its label after drag feedback."""
    layout = frame.layout
    add_rect = frame.placed.add_rect
    add_text = frame.colors.chrome_texts[HitKind.ADD]
    add_icon = chrome_button(HitKind.ADD).icon
    if not layout.add_label:
        _paint_glyph(add_rect, add_icon, add_text, frame.icon_scale)
        return
    square = icon_square(add_rect, frame.widget_scale)
    _paint_glyph(square, add_icon, add_text, frame.icon_scale)
    label_x = square[0] + square[2] + layout.button_gap
    _draw_button_label(
        (label_x, add_rect[1], add_rect[0] + add_rect[2] - label_x - layout.text_padding, add_rect[3]),
        layout.add_label,
        add_text,
        frame.theme,
        frame.widget_scale,
        left_align=True,
    )


def paint_compact_toggle(frame: OverlayPaintFrame) -> None:
    """Paint the Compact Mode toggle before the move grip.

    The glyph names the mode the click enters: exit (shrink) while the full
    row shows, enter (expand) while Compact Mode shows its single button.
    """
    compact_rect = frame.placed.compact_rect
    if compact_rect is not None:
        if frame.layout.compact_sep_w:
            # The divider trails the create-views button, the pair's right end.
            _paint_divider(frame.placed.create_rect, frame.layout.compact_sep_w, frame.theme, frame.layout.button_gap)
        paint_button(
            compact_rect,
            spec_for(
                chrome_button(HitKind.COMPACT_TOGGLE),
                icon="fullscreen_enter" if frame.compact else "fullscreen_exit",
            ),
            frame.theme,
            frame.colors.chrome_fills[HitKind.COMPACT_TOGGLE],
            frame.colors.chrome_texts[HitKind.COMPACT_TOGGLE],
            frame.widget_scale,
            frame.icon_scale,
        )


def paint_grip(frame: OverlayPaintFrame) -> None:
    """Paint the flat move grip after the moving panel."""
    state = frame.state
    theme = frame.theme
    grip_rect = frame.placed.grip_rect
    if grip_rect is not None:
        # The move handle is flat: no box, just the glyph, which lightens
        # on hover and drag.
        grip_color = (
            theme.tool_text_selected if (state.dragging or state.hovered == (HitKind.GRIP, None)) else theme.tool_text
        )
        paint_button(
            grip_rect,
            spec_for(chrome_button(HitKind.GRIP)),
            theme,
            grip_color,
            grip_color,
            frame.widget_scale,
            frame.icon_scale,
        )


def paint_reorder(frame: OverlayPaintFrame) -> None:
    """Paint the lifted button or tree group during drag-reorder."""
    layout = frame.layout
    colors = frame.colors
    state = frame.state
    theme = frame.theme
    widget_scale = frame.widget_scale
    icon_scale = frame.icon_scale
    rects = frame.placed.rects
    if state.reorder_dragging and state.reorder_index is not None and state.reorder_preview is not None:
        # The lifted button or group paints over everything, past the strip's
        # clip, at its grab point with its shadow; the drop slot stays inside
        # the strip's clip above with the buttons.
        index = state.reorder_index
        preview_x, preview_y = state.reorder_preview
        if state.reorder_card and index + state.reorder_length <= len(rects):
            _paint_dragged_group(
                rects,
                frame.views,
                index,
                state.reorder_length,
                preview_x,
                preview_y,
                frame.settings,
                theme,
                widget_scale,
                icon_scale,
                layout.tab_specs,
                layout.chip_texts,
                layout.chip_widths,
                layout.text_padding,
                layout.group_label_h,
                layout.group_label_gap,
                layout.tab_h,
            )
        elif 0 <= index < len(rects):
            source_rect = rects[index]
            drag_rect = (preview_x, preview_y, source_rect[2], source_rect[3])
            shadow_offset = round(1 * widget_scale)
            _draw_filled_rounded_rect(
                preview_x + theme.radius,
                preview_y - shadow_offset,
                drag_rect[2] - 2 * theme.radius,
                shadow_offset,
                0,
                CHROME_SHADOW_COLOR,
            )
            drag_fill, drag_text = interaction_colors(True, True, theme, ButtonChrome.TAB)
            chip_h, chip_font_scale = _chip_metrics(widget_scale, source_rect[3])
            _paint_tab(
                drag_rect,
                layout.tab_specs[index],
                drag_fill,
                drag_text,
                bool(colors.currents) and colors.currents[index],
                layout.chip_texts[index],
                layout.chip_widths[index],
                index < 9,
                chip_h,
                chip_font_scale,
                layout.text_padding,
                theme,
                widget_scale,
                icon_scale,
                chip_highlight=True,
            )


def paint_overlay(frame: OverlayPaintFrame) -> None:
    """Paint one prepared overlay frame in the original layer order."""
    # Restore the blend mode on the way out: the text painter leaves
    # ALPHA on, and later POST_PIXEL handlers expect their own state.
    try:
        previous_blend = gpu.state.blend_get()
    except (AttributeError, RuntimeError):
        previous_blend = None
    gpu.state.blend_set("ALPHA")
    paint_panel(frame)
    # While a panel resize runs, the contents already describe the target
    # mode and its full-size layout, so clip them to the easing panel (plus
    # the tree card beside it) until the rects meet.
    clip = None
    if frame.state.panel_animating:
        clip_rect = frame.panel_rect
        if frame.tree_card_rect is not None:
            card = frame.tree_card_rect
            x0 = min(clip_rect[0], card[0])
            y0 = min(clip_rect[1], card[1])
            x1 = max(clip_rect[0] + clip_rect[2], card[0] + card[2])
            y1 = max(clip_rect[1] + clip_rect[3], card[1] + card[3])
            clip_rect = (x0, y0, x1 - x0, y1 - y0)
        clip = _begin_scissor(clip_rect)
    paint_strip(frame)
    paint_chrome(frame)
    paint_chrome_rows(frame)
    if frame.placed.search_rect is not None:
        paint_search_bar(
            frame.placed.search_rect,
            frame.state,
            frame.theme,
            frame.widget_scale,
            frame.icon_scale,
            frame.ui_scale,
        )
    paint_add_button(frame)
    paint_move_resize(frame)
    paint_add_content(frame)
    paint_create_button(frame)
    paint_compact_toggle(frame)
    paint_grip(frame)
    _end_scissor(clip)
    paint_reorder(frame)
    if previous_blend is not None:
        gpu.state.blend_set(previous_blend)
