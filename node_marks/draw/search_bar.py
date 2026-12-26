"""Paint the saved-view search pill in the overlay row.

The pill carries the magnifier glyph, the typed query (or its placeholder),
the text caret while focused, and the clear-query button once a query exists.
Its colors come from the theme's text widget palette, like Nodemap's search
field; the box, caret, and text scale with the widget scale while the glyphs
stay at the interface scale, like the rest of the row.
"""

from __future__ import annotations

from math import floor

import blf
import gpu

from ..core.constants import (
    BUTTON_ICON_SIZE,
    CHROME_SHADOW_COLOR,
    FONT_ID,
    FONT_SIZE,
    SEARCH_CARET_WIDTH,
    SEARCH_ICON_GAP,
    SEARCH_ICON_INSET,
    SEARCH_PLACEHOLDER,
    SEARCH_PLACEHOLDER_ALPHA,
)
from ..core.overlay import HitKind, Rect
from ..core.state import AreaState
from ..core.theme import _alpha_mul, _color_contrast
from .button_chrome import ButtonTheme, _measure_text, _paint_glyph
from .gpu_draw import _draw_filled_rounded_rect, _draw_rounded_rect_border


def _search_clear_rect(rect: Rect, icon_size: int, pad: float) -> Rect:
    """Return the clear-query button's square inside *rect*, flush at its right edge."""
    x, y, width, height = rect
    return (
        round(x + width - icon_size - pad),
        round(y + (height - icon_size) / 2),
        float(icon_size),
        float(icon_size),
    )


def paint_search_bar(
    rect: Rect,
    state: AreaState,
    theme: ButtonTheme,
    widget_scale: float,
    icon_scale: float,
    ui_scale: float,
) -> None:
    """Paint the search pill at *rect*, publishing its scrolled text origin.

    The pill hides by absence: callers pass its rect only while the search box
    shows. The query text clips to the pill and slides left while the focused
    caret would run past its right edge, so the caret stays visible; the
    scrolled origin lands on the state for the modal's click-to-caret mapping.
    """
    x, y, width, height = rect
    border_w = theme.border_width
    radius = theme.radius
    shadow_offset = round(1 * widget_scale)
    _draw_filled_rounded_rect(x + radius, y - shadow_offset, width - 2 * radius, shadow_offset, 0, CHROME_SHADOW_COLOR)

    hovered = state.hovered == (HitKind.SEARCH, None)
    focused = state.search_focused
    fill = theme.search_bg_selected if focused else theme.search_bg
    if hovered and not focused:
        fill = _color_contrast(fill, 1.15)
    # Border first on the full rect, then the fill inset by the border width
    # with the same roundness, like the row's buttons.
    _draw_rounded_rect_border(x, y, width, height, radius, theme.search_border, border_w)
    _draw_filled_rounded_rect(
        x + border_w,
        y + border_w,
        width - 2 * border_w,
        height - 2 * border_w,
        max(0.0, radius - border_w),
        fill,
    )

    query = state.search_query
    icon_size = round(BUTTON_ICON_SIZE * icon_scale)
    icon_inset = round(SEARCH_ICON_INSET * ui_scale)
    _paint_glyph((x + icon_inset, y, icon_size, height), "search", theme.search_text, icon_scale)

    clear_rect = None
    if query:
        clear_rect = _search_clear_rect(rect, icon_size, icon_inset)
    text_right = (clear_rect[0] if clear_rect is not None else x + width) - round(2 * ui_scale)

    font_size = max(1, int(FONT_SIZE * widget_scale))
    blf.size(FONT_ID, font_size)
    cap_height = blf.dimensions(FONT_ID, "A")[1]
    baseline = y + round((height - cap_height) / 2)
    text_x = x + icon_inset + icon_size + round(SEARCH_ICON_GAP * ui_scale)
    base_text_x = text_x
    text_start_x = float(base_text_x)
    caret_x = round(base_text_x)
    if focused and query:
        cursor = min(max(state.search_cursor, 0), len(query))
        prefix_width = _measure_text(query[:cursor], font_size)
        caret_unscrolled = base_text_x + prefix_width
        if caret_unscrolled > text_right:
            # Slide the text left so the caret stays visible instead of running
            # past the clip edge; moving back left slides it back right.
            text_start_x = round(base_text_x - (caret_unscrolled - text_right))
        caret_x = round(min(text_start_x + prefix_width, text_right))
    state.search_text_start_x = float(text_start_x)

    # Only the empty placeholder is dimmed: a typed query keeps the normal
    # text color after the field loses focus, so it does not read as disabled.
    text_color = theme.search_text_selected if query else _alpha_mul(theme.search_text, SEARCH_PLACEHOLDER_ALPHA)
    gpu.state.blend_set("ALPHA")
    # The pill has a solid fill behind its text: skip the shadow.
    blf.disable(FONT_ID, blf.SHADOW)
    blf.position(FONT_ID, floor(text_start_x), baseline, 0)
    blf.color(FONT_ID, *text_color)
    blf.enable(FONT_ID, blf.CLIPPING)
    blf.clipping(FONT_ID, int(base_text_x), int(y), int(text_right), int(y + height))
    blf.draw(FONT_ID, query if query else SEARCH_PLACEHOLDER)
    blf.disable(FONT_ID, blf.CLIPPING)
    # blf restores blending to NONE after drawing text; the caret and the
    # clear glyph below need it back.
    gpu.state.blend_set("ALPHA")

    if focused:
        _draw_filled_rounded_rect(
            caret_x,
            round(y),
            round(SEARCH_CARET_WIDTH * widget_scale),
            height,
            0,
            theme.regular_selected,
        )
    if clear_rect is not None:
        clear_hovered = state.hovered == (HitKind.SEARCH_CLEAR, None)
        clear_color = theme.search_text_selected if clear_hovered else theme.search_text
        _paint_glyph(clear_rect, "clear", clear_color, icon_scale)
