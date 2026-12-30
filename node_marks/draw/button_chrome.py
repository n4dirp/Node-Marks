"""Provide the reusable button chrome the overlay paints with.

``ButtonSpec`` describes one button; ``paint_button`` draws its box and the
content, with the interaction colors the caller resolves.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import floor

import blf

from ..core.chrome import ButtonChrome, ButtonContent, ChromeButtonDef
from ..core.constants import (
    BLF_SHADOW_OUTLINE,
    BUTTON_GAP,
    BUTTON_ICON_SIZE,
    BUTTON_LINE_GAP,
    BUTTON_SIZE,
    CHROME_SHADOW_COLOR,
    FONT_ID,
    FONT_SIZE,
    OUTLINE_WIDTH,
    PANEL_RADIUS_SCALE,
    SUB_LABEL_FONT_SIZE,
    TEXT_SHADOW_NONE,
    TREE_CARD_ICON_GAP,
)
from ..core.state import Rect
from ..core.theme import _alpha_mul, _color_contrast, _compute_outline_color
from .gpu_draw import (
    _draw_centered_text,
    _draw_filled_rounded_rect,
    _draw_rounded_rect_border,
    _draw_tinted_image,
)
from .icon_textures import _get_icon_texture

# Padding between the menu arrow and the button's right edge, in widget-scale
# units. Small, the way Blender's own menu buttons pad their arrow.
MENU_ARROW_PADDING: float = 2.0
# Padding between the menu arrow and a text button's label, in widget-scale
# units. Wider than the edge padding so the label and the indicator read as
# two separate pieces instead of crowding each other.
MENU_ARROW_TEXT_GAP: float = 4.0


@dataclass(frozen=True)
class ButtonSpec:
    """Describe one overlay button for the paint layer.

    *icon_beside* False stacks the glyph over the centered text instead of
    beside it; *border_alpha* scales the border for disabled buttons, whose
    colors Blender fades to half alpha; *arrow* paints the down-arrow
    indicator flush at the right edge, the way Blender's menu buttons place
    it.
    """

    chrome: ButtonChrome = ButtonChrome.TOOL
    content: ButtonContent = ButtonContent.ICON
    emboss: bool = True
    label: str = ""
    sublabel: str | None = None
    sublabel_icon: str | None = None
    icon: str | None = None
    icon_beside: bool = True
    icon_gap: float = 0.0
    text_font_scale: float = 1.0
    border_alpha: float = 1.0
    arrow: bool = False


@dataclass(frozen=True)
class ButtonTheme:
    """Store resolved button colors and metrics for one frame."""

    radius: float
    border_width: float
    tool_bg: tuple
    tool_border: tuple
    tool_pressed: tuple
    tool_text: tuple
    tool_text_selected: tuple
    menu_bg: tuple
    menu_border: tuple
    menu_pressed: tuple
    menu_text: tuple
    menu_text_selected: tuple
    regular_bg: tuple
    regular_border: tuple
    regular_selected: tuple
    regular_text: tuple
    regular_text_selected: tuple
    scroll_item: tuple
    search_bg: tuple
    search_bg_selected: tuple
    search_border: tuple
    search_text: tuple
    search_text_selected: tuple
    text_shadow_type: int
    text_shadow_color: tuple
    text_shadow_offset: tuple[int, int]
    panel_bg: tuple
    panel_border: tuple
    panel_radius: float


def _resolve_button_theme(colors: dict, scale: float) -> ButtonTheme:
    """Resolve themed tool/menu/regular-button and panel colors for one frame."""
    return ButtonTheme(
        radius=colors["widget_roundness"] * scale,
        border_width=OUTLINE_WIDTH * scale,
        tool_bg=colors["tool_inner"],
        tool_border=colors["tool_outline"],
        tool_pressed=colors["tool_selected"],
        tool_text=colors["tool_text"],
        tool_text_selected=colors["tool_text_selected"],
        menu_bg=colors["menu_inner"],
        menu_border=colors["menu_outline"],
        menu_pressed=colors["menu_selected"],
        menu_text=colors["menu_text"],
        menu_text_selected=colors["menu_text_selected"],
        regular_bg=colors["regular_inner"],
        regular_border=colors["regular_outline"],
        regular_selected=colors["regular_selected"],
        regular_text=colors["regular_text"],
        regular_text_selected=colors["regular_text_selected"],
        scroll_item=colors["scroll_item"],
        search_bg=colors["search_background"],
        search_bg_selected=colors["search_background_selected"],
        search_border=colors["search_outline"],
        search_text=colors["search_text"],
        search_text_selected=colors["search_text_selected"],
        text_shadow_type=colors["text_shadow_type"],
        text_shadow_color=colors["text_shadow_color"],
        text_shadow_offset=(
            int(colors["text_shadow_offset"][0] * scale),
            int(colors["text_shadow_offset"][1] * scale),
        ),
        panel_bg=colors["chrome_background"],
        panel_border=colors["background_border"],
        panel_radius=colors["panel_roundness"] * PANEL_RADIUS_SCALE * scale,
    )


def interaction_colors(pressed: bool, hovered: bool, theme: ButtonTheme, chrome: ButtonChrome) -> tuple[tuple, tuple]:
    """Return the (fill, text) pair for a button in its interaction state."""
    if chrome == ButtonChrome.REGULAR:
        base_fill, base_text = theme.regular_bg, theme.regular_text
        selected_fill, selected_text = theme.regular_selected, theme.regular_text_selected
    elif chrome == ButtonChrome.MENU:
        base_fill, base_text = theme.menu_bg, theme.menu_text
        selected_fill, selected_text = theme.menu_pressed, theme.menu_text_selected
    else:
        base_fill, base_text = theme.tool_bg, theme.tool_text
        selected_fill, selected_text = theme.tool_pressed, theme.tool_text_selected
    if pressed:
        return selected_fill, selected_text
    if hovered:
        return _color_contrast(base_fill, 1.15), base_text
    return base_fill, base_text


def palette_border(theme: ButtonTheme, chrome: ButtonChrome) -> tuple:
    """Return the border color *chrome*'s palette strokes button boxes with."""
    if chrome == ButtonChrome.REGULAR:
        return theme.regular_border
    if chrome == ButtonChrome.MENU:
        return theme.menu_border
    return theme.tool_border


def spec_for(def_: ChromeButtonDef, icon: str | None = None) -> ButtonSpec:
    """Return the ButtonSpec a chrome button's registry entry paints with.

    *icon* overrides the entry's glyph for buttons whose icon resolves per
    frame (the scope filter, the Compact Mode toggle).
    """
    return ButtonSpec(
        chrome=def_.chrome,
        content=def_.content,
        icon=def_.icon if icon is None else icon,
        arrow=def_.arrow,
        emboss=def_.emboss,
    )


def _label_font_sizes(scale: float, font_scale: float = 1.0) -> tuple[int, int]:
    """Return the (label, sublabel) font sizes for *scale* and *font_scale*."""
    base_font_size = max(1, int(FONT_SIZE * scale))
    font_size = max(1, round(base_font_size * font_scale))
    return font_size, max(1, round(SUB_LABEL_FONT_SIZE * scale))


def _measure_text(text: str, font_size: int) -> float:
    """Return the pixel width of *text* drawn at *font_size* via blf."""
    blf.size(FONT_ID, font_size)
    return blf.dimensions(FONT_ID, text)[0]


def content_width(spec: ButtonSpec, scale: float, measure: Callable[[str, int], float]) -> float:
    """Return the pixel width *spec*'s content occupies at *scale*.

    *measure* wraps ``blf`` (or a stand-in in tests), so the helper never
    touches ``bpy`` itself.
    """
    if spec.content == ButtonContent.ICON:
        return BUTTON_ICON_SIZE * scale
    font_size, sub_font_size = _label_font_sizes(scale, spec.text_font_scale)
    if spec.content == ButtonContent.TEXT:
        width = measure(spec.label, font_size)
        if spec.sublabel:
            sub_width = measure(spec.sublabel, sub_font_size)
            if spec.sublabel_icon:
                # The mode glyph sits beside the sublabel text, so the box
                # must carry its square and the gap between them too.
                sub_width += sub_font_size + max(1, round(2 * scale))
            width = max(width, sub_width)
        return width
    if not spec.icon_beside:
        return measure(spec.label, font_size)
    return max(1, round(spec.icon_gap * scale)) + measure(spec.label, font_size)


def _paint_add_bars(rect: Rect, color: tuple, scale: float) -> None:
    """Paint the save-icon fallback: two crossing bars centered in *rect*."""
    x, y, width, height = rect
    bar_w = max(2.0, round(3 * scale))
    bar_len = round(8 * scale)
    _draw_filled_rounded_rect(x + width / 2 - bar_len / 2, y + height / 2 - bar_w / 2, bar_len, bar_w, 0, color)
    _draw_filled_rounded_rect(x + width / 2 - bar_w / 2, y + height / 2 - bar_len / 2, bar_w, bar_len, 0, color)


def _paint_grip_dots(rect: Rect, color: tuple, scale: float) -> None:
    """Paint the move-grip fallback: six dots in two columns inside *rect*."""
    x, y, width, height = rect
    dot = max(2.0, round(3 * scale))
    step_x = round(5 * scale)
    step_y = round(5 * scale)
    origin_x = x + width / 2 - step_x / 2
    origin_y = y + height / 2 - step_y
    for row in range(3):
        for col in range(2):
            _draw_filled_rounded_rect(
                origin_x + col * step_x - dot / 2,
                origin_y + row * step_y - dot / 2,
                dot,
                dot,
                dot / 2,
                color,
            )


def _paint_menu_triangle(rect: Rect, color: tuple, scale: float) -> None:
    """Paint the menu-icon fallback: a down-pointing triangle stepped from bars."""
    x, y, width, height = rect
    steps = 4
    bar_h = max(1.0, round(2 * scale))
    step_w = round(10 * scale) / steps
    top_y = y + height / 2 + steps * bar_h / 2
    for step in range(steps):
        bar_w = step_w * (step + 1)
        _draw_filled_rounded_rect(x + width / 2 - bar_w / 2, top_y - (step + 1) * bar_h, bar_w, bar_h, 0, color)


# The glyph stand-ins painted when a texture is unavailable. The scope
# glyph has no fallback: a missing texture drops the scope button's slot
# instead.
_ICON_FALLBACKS: dict[str, Callable[[Rect, tuple, float], None]] = {
    "add": _paint_add_bars,
    "grip": _paint_grip_dots,
    "downarrow": _paint_menu_triangle,
}


# The arrow glyph fills half of its PNG's width, so the drawn canvas is twice
# the chevron's visual width.
_ARROW_CANVAS_RATIO: float = 2.0


def _menu_arrow_metrics(scale: float, icon_scale: float) -> tuple[int, int, int]:
    """Return the (drawn canvas size, chevron width, padding) of the menu arrow.

    The canvas draws at the interface scale like every other glyph, keeping
    the 2:1 texel map of the 32 px arrow PNG sharp instead of resampling it
    at fractional sizes; the chevron fills half of that canvas.
    """
    canvas = max(1, round(BUTTON_ICON_SIZE * icon_scale))
    chevron_w = max(1, round(canvas / _ARROW_CANVAS_RATIO))
    padding = max(1, round(MENU_ARROW_PADDING * scale))
    return canvas, chevron_w, padding


def menu_arrow_slot(scale: float) -> int:
    """Return the pixel width the right-edge menu arrow slot takes at *scale*.

    The slot pads the arrow twice: the wider text gap against the button's
    label, and the small padding at the button's right edge.
    """
    gap = max(1, round(MENU_ARROW_TEXT_GAP * scale))
    padding = max(1, round(MENU_ARROW_PADDING * scale))
    return gap + padding + max(1, round(BUTTON_ICON_SIZE * scale / _ARROW_CANVAS_RATIO))


def menu_arrow_tail_slot(scale: float) -> int:
    """Return the slot width an icon-only menu button reserves after its glyph.

    The arrow sits flush against the glyph — no padding between the button's
    icon and the arrow — so only the button's right edge keeps its padding.
    """
    padding = max(1, round(MENU_ARROW_PADDING * scale))
    return padding + max(1, round(BUTTON_ICON_SIZE * scale / _ARROW_CANVAS_RATIO))


def _paint_menu_arrow(rect: Rect, color: tuple, scale: float, icon_scale: float) -> None:
    """Paint the down-arrow indicator at *rect*'s right edge with small padding.

    The chevron fills half of the arrow PNG's width, so the canvas is drawn
    at twice the chevron's size and centered on the chevron's own box, at the
    interface scale Blender's menu buttons draw it. Callers reserve the
    content-side padding in the button's width (see menu_arrow_slot).
    """
    x, y, width, height = rect
    canvas, chevron_w, padding = _menu_arrow_metrics(scale, icon_scale)
    center_x = x + width - padding - chevron_w / 2
    center_y = y + height / 2
    texture = _get_icon_texture("downarrow")
    if texture is None:
        _paint_menu_triangle((center_x - chevron_w / 2, center_y - chevron_w / 2, chevron_w, chevron_w), color, scale)
        return
    _draw_tinted_image(
        floor(center_x - canvas / 2),
        floor(center_y - canvas / 2),
        canvas,
        texture,
        color,
    )


def icon_square(rect: Rect, scale: float) -> tuple[float, float, float, float]:
    """Return the icon square inside *rect*, vertically centered.

    The square is the standard button square capped by the rect height, so
    taller grouped-row buttons do not stretch it; the origin and centering
    floor so it lands on whole pixels as the panel moves.
    """
    x, y, _width, height = rect
    side = max(1, min(round(height), round(BUTTON_SIZE * scale)))
    return (floor(x), floor(y) + (round(height) - side) // 2, side, side)


def _fit_icon_scale(width: float, height: float, scale: float) -> float:
    """Clamp *scale* so a ``BUTTON_ICON_SIZE`` glyph still fits *width* by *height*."""
    return min(scale, width / BUTTON_ICON_SIZE, height / BUTTON_ICON_SIZE)


def _half_glyph_size(icon_scale: float | None, widget_scale: float) -> int:
    """Return the half-glyph draw size at the interface scale, falling back to the widget scale.

    Half of ``BUTTON_ICON_SIZE`` draws the 16 px icon textures at an exact
    2:1 ratio (8 px at scale 1), which stays sharp instead of resampling at
    a fractional size.
    """
    return max(1, round(BUTTON_ICON_SIZE / 2 * (icon_scale if icon_scale is not None else widget_scale)))


def _paint_glyph(rect: Rect, icon: str | None, color: tuple, scale: float) -> None:
    """Paint the icon *icon* centered in *rect*, or its fallback stand-in."""
    x, y, width, height = rect
    # Glyphs paint on whole pixels at a constant offset inside the rect:
    # floor the origin and centering, never round absolute positions —
    # round() flips parity as the panel moves one pixel, stepping the
    # glyph relative to its button while the fills glide smoothly.
    x, y = floor(x), floor(y)
    scale = _fit_icon_scale(width, height, scale)
    texture = _get_icon_texture(icon) if icon else None
    if texture is not None:
        draw_size = max(1, min(round(BUTTON_ICON_SIZE * scale), floor(width), floor(height)))
        _draw_tinted_image(
            floor(x + (width - draw_size) / 2),
            floor(y + (height - draw_size) / 2),
            draw_size,
            texture,
            color,
        )
        return
    fallback = _ICON_FALLBACKS.get(icon or "")
    if fallback is not None:
        fallback((x, y, width, height), color, scale)


def _resolve_text_shadow(theme: ButtonTheme, text_color: tuple) -> tuple:
    """Return (shadow_type, shadow_color, shadow_offset) for *text_color*.

    The themed shadow when configured, else an outline shadow so the text
    stays legible over bright nodes.
    """
    if theme.text_shadow_type != TEXT_SHADOW_NONE:
        return theme.text_shadow_type, theme.text_shadow_color, theme.text_shadow_offset
    return BLF_SHADOW_OUTLINE, _compute_outline_color(text_color), (0, 0)


def _draw_button_label(
    rect: Rect,
    label: str,
    text_color: tuple,
    theme: ButtonTheme,
    scale: float,
    sublabel: str | None = None,
    font_scale: float = 1.0,
    sublabel_icon: str | None = None,
    icon_scale: float | None = None,
    left_align: bool = False,
    label_icon: str | None = None,
    icon_left: bool = False,
) -> None:
    """Draw *label* centered in *rect*, with *sublabel* as a second line.

    *left_align* instead starts both lines at the rect's left edge.
    *label_icon* prefixes a single-line *label* at half the glyph size,
    separated by TREE_CARD_ICON_GAP UI pixels, so the 16 px mode texture
    draws at 8 px, an exact 2:1 ratio that stays sharp instead of
    resampling at a fractional size. *icon_left* instead hugs the icon at
    the rect's left edge and centers the label in the room after the icon
    and gap, so the two never overlap.
    POST_PIXEL coordinates run y-up, so the upper line sits above the
    center.
    """
    x, y, width, height = rect
    font_size, sub_font_size = _label_font_sizes(scale, font_scale)
    shadow_type, shadow_color, shadow_offset = _resolve_text_shadow(theme, text_color)
    center_x = x + width / 2
    center_y = y + height / 2
    # Left-aligned lines anchor their center half their measured width in
    # from the left edge, so every line starts flush at that edge.
    label_x = x + _measure_text(label, font_size) / 2 if left_align else center_x
    sublabel_x = x + _measure_text(sublabel, sub_font_size) / 2 if left_align and sublabel else center_x
    if not sublabel:
        if label_icon:
            gap = max(1, round(TREE_CARD_ICON_GAP * scale))
            icon_size = _half_glyph_size(icon_scale, scale)
            if icon_left:
                _paint_glyph(
                    (x, center_y - icon_size / 2, icon_size, icon_size),
                    label_icon,
                    text_color,
                    scale if icon_scale is None else icon_scale,
                )
                label_x = x + icon_size + gap + (width - icon_size - gap) / 2
            else:
                text_w = _measure_text(label, font_size)
                left = x if left_align else center_x - (icon_size + gap + text_w) / 2
                _paint_glyph(
                    (left, center_y - icon_size / 2, icon_size, icon_size),
                    label_icon,
                    text_color,
                    scale if icon_scale is None else icon_scale,
                )
                label_x = left + icon_size + gap + text_w / 2
        _draw_centered_text(
            FONT_ID,
            label,
            label_x,
            center_y,
            text_color,
            font_size,
            shadow_type=shadow_type,
            shadow_color=shadow_color,
            shadow_offset=shadow_offset,
        )
        return
    spacing = font_size + round(BUTTON_LINE_GAP * scale)
    _draw_centered_text(
        FONT_ID,
        label,
        label_x,
        center_y + spacing / 2,
        text_color,
        font_size,
        shadow_type=shadow_type,
        shadow_color=shadow_color,
        shadow_offset=shadow_offset,
    )
    sub_center_y = center_y - spacing / 2
    if sublabel_icon:
        gap = max(1, round(2 * scale))
        text_w = _measure_text(sublabel, sub_font_size)
        left = x if left_align else center_x - (sub_font_size + gap + text_w) / 2
        _paint_glyph(
            (left, sub_center_y - sub_font_size / 2, sub_font_size, sub_font_size),
            sublabel_icon,
            text_color,
            scale if icon_scale is None else icon_scale,
        )
        _draw_centered_text(
            FONT_ID,
            sublabel,
            left + sub_font_size + gap + text_w / 2,
            sub_center_y,
            text_color,
            sub_font_size,
            shadow_type=shadow_type,
            shadow_color=shadow_color,
            shadow_offset=shadow_offset,
        )
        return
    _draw_centered_text(
        FONT_ID,
        sublabel,
        sublabel_x,
        sub_center_y,
        text_color,
        sub_font_size,
        shadow_type=shadow_type,
        shadow_color=shadow_color,
        shadow_offset=shadow_offset,
    )


def _paint_content(
    rect: Rect, spec: ButtonSpec, theme: ButtonTheme, text: tuple, scale: float, icon_scale: float
) -> None:
    """Paint *spec*'s content inside *rect* with the *text* color."""
    x, y, width, height = rect
    if spec.content == ButtonContent.ICON:
        if spec.arrow:
            # The glyph keeps its square at the left while the arrow sits
            # flush against it: no padding between the button's icon and the
            # arrow, only the right edge keeps its padding.
            tail = menu_arrow_tail_slot(scale)
            square = icon_square((x, y, width - tail, height), scale)
            _paint_glyph(square, spec.icon, text, icon_scale)
            _paint_menu_arrow((square[0] + square[2], y, tail, height), text, scale, icon_scale)
        else:
            _paint_glyph(rect, spec.icon, text, icon_scale)
        return
    if spec.content == ButtonContent.TEXT:
        # An empty label with no sublabel paints nothing, leaving the box
        # bare for callers that composite their own content over it.
        if spec.label or spec.sublabel:
            _draw_button_label(
                rect,
                spec.label,
                text,
                theme,
                scale,
                spec.sublabel,
                sublabel_icon=spec.sublabel_icon,
                icon_scale=icon_scale,
            )
        return
    icon_gap = max(1, round(spec.icon_gap * scale))
    if spec.icon_beside:
        square = icon_square(rect, scale)
        _paint_glyph(square, spec.icon, text, icon_scale)
        font_size, _sub_font_size = _label_font_sizes(scale, spec.text_font_scale)
        label_w = _measure_text(spec.label, font_size)
        _draw_button_label(
            (square[0] + square[2] + icon_gap, y, label_w, height),
            spec.label,
            text,
            theme,
            scale,
            font_scale=spec.text_font_scale,
        )
        if spec.arrow:
            _paint_menu_arrow(rect, text, scale, icon_scale)
    else:
        # Stacked: with an arrow, the icon and the chevron form one horizontal
        # group centered in the button and the label centers independently
        # below it, so each element reads centered on the button's vertical
        # axis. Without one, the glyph stays flush left like the beside variant.
        zone_w = width
        icon_size = min(BUTTON_ICON_SIZE * icon_scale, zone_w)
        font_size, _sub_font_size = _label_font_sizes(scale, spec.text_font_scale)
        row_gap = max(1, round(spec.icon_gap * scale))
        block_h = icon_size + row_gap + font_size
        block_bottom = y + max(0.0, (height - block_h) / 2)
        icon_y = block_bottom + font_size + row_gap
        if icon_size <= height:
            icon_y = min(icon_y, y + height - icon_size)
        if spec.arrow:
            gap = max(1, round(BUTTON_GAP * scale))
            chevron_canvas = max(1, round(BUTTON_ICON_SIZE * icon_scale))
            chevron_w = max(1, round(chevron_canvas / _ARROW_CANVAS_RATIO))
            group_w = icon_size + gap + chevron_w
            icon_x = floor(x + (zone_w - group_w) / 2)
            _paint_glyph((icon_x, icon_y, icon_size, icon_size), spec.icon, text, icon_scale)
            chevron_cx = icon_x + icon_size + gap + chevron_w / 2
            chevron_cy = icon_y + icon_size / 2
            _paint_glyph(
                (
                    floor(chevron_cx - chevron_canvas / 2),
                    floor(chevron_cy - chevron_canvas / 2),
                    chevron_canvas,
                    chevron_canvas,
                ),
                "downarrow",
                text,
                icon_scale,
            )
        else:
            # Without an arrow the glyph centers with the label as one block:
            # the list menu button's glyph is the arrow itself.
            _paint_glyph((x + (zone_w - icon_size) / 2, icon_y, icon_size, icon_size), spec.icon, text, icon_scale)
        _draw_button_label(
            (x, block_bottom, zone_w, font_size), spec.label, text, theme, scale, font_scale=spec.text_font_scale
        )


def paint_button(
    rect: Rect,
    spec: ButtonSpec,
    theme: ButtonTheme,
    fill: tuple,
    text: tuple,
    scale: float,
    icon_scale: float,
) -> None:
    """Paint one button: its chrome, then its content.

    A flat (``emboss=False``) button paints its content alone; *fill* and
    *text* are the interaction colors the caller resolved.
    """
    x, y, width, height = rect
    if spec.emboss:
        border_width = theme.border_width
        shadow_offset = round(1 * scale)
        border = palette_border(theme, spec.chrome)
        if spec.border_alpha != 1.0:
            border = _alpha_mul(border, spec.border_alpha)
        _draw_filled_rounded_rect(
            x + theme.radius,
            y - shadow_offset,
            width - 2 * theme.radius,
            shadow_offset,
            0,
            _alpha_mul(CHROME_SHADOW_COLOR, spec.border_alpha),
        )
        _draw_rounded_rect_border(x, y, width, height, theme.radius, border, border_width)
        _draw_filled_rounded_rect(
            x + border_width,
            y + border_width,
            width - 2 * border_width,
            height - 2 * border_width,
            max(0.0, theme.radius - border_width),
            fill,
        )
    _paint_content(rect, spec, theme, text, scale, icon_scale)
