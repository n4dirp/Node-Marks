"""Resolve Blender theme colors for the overlay button chrome.

The button row follows the node editor theme (wcol_tool colors and
regular widget roundness) instead of fixed colors, so the buttons match
native Blender chrome.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import bpy

from .constants import (
    CARD_HIGHLIGHT_MIX,
    CARD_HOVER_MIX,
    CARD_PRESSED_MIX,
    GROUP_TEXT_LUMINANCE_THRESHOLD,
    TEXT_LUMINANCE_B,
    TEXT_LUMINANCE_G,
    TEXT_LUMINANCE_R,
    TEXT_OUTLINE_ALPHA,
    TEXT_OUTLINE_LUMINANCE_THRESHOLD,
    TEXT_SHADOW_COLOR_FALLBACK,
    TEXT_SHADOW_OFFSET_FALLBACK,
    TEXT_SHADOW_TYPE_FALLBACK,
)


def _alpha_mul(color: Sequence[float], alpha: float) -> tuple[float, ...]:
    """Return RGBA with the original alpha multiplied by alpha."""
    source_alpha = float(color[3]) if len(color) > 3 else 1.0
    return (float(color[0]), float(color[1]), float(color[2]), source_alpha * float(alpha))


def _srgb_channel(channel: float) -> float:
    """Convert one linear channel value to sRGB space."""
    channel = float(channel)
    if channel <= 0.0031308:
        return 12.92 * channel
    return 1.055 * channel ** (1.0 / 2.4) - 0.055


def _linear_to_srgb(color: Sequence[float]) -> tuple[float, ...]:
    """Return RGBA with the RGB channels converted from linear to sRGB space.

    Blender stores ``Material.diffuse_color`` in linear space while the card
    pipeline paints sRGB gamma values, so a material color converts before it
    joins the tints; the alpha passes through unchanged.
    """
    source_alpha = float(color[3]) if len(color) > 3 else 1.0
    return (_srgb_channel(color[0]), _srgb_channel(color[1]), _srgb_channel(color[2]), source_alpha)


def _color_contrast(color: tuple[float, ...], factor: float = 0.85) -> tuple[float, ...]:
    """Darken or lighten the RGB channels by *factor*, resetting alpha to opaque.

    The opaque reset is deliberate: hover and dim fills stay solid even
    when the theme color they derive from is translucent.
    """
    return (float(color[0] * factor), float(color[1] * factor), float(color[2] * factor), 1.0)


def _theme_value(path: str):
    """Return the raw theme value at dotted *path*, or None when unavailable."""
    prefs = bpy.context.preferences
    if not prefs.themes:
        return None
    value: Any = prefs.themes[0]
    try:
        for path_part in path.split("."):
            value = getattr(value, path_part)
    except AttributeError:
        return None
    return value


def _theme(path: str, default: tuple[float, ...]) -> tuple[float, ...]:
    """Resolve a dotted theme attribute path to a color tuple, falling back to default."""
    value = _theme_value(path)
    if value is None:
        return default
    try:
        return tuple(value)
    except TypeError:
        return default


def _theme_number(path: str, default: Any, cast: Callable[[Any], Any]) -> Any:
    """Resolve a dotted theme attribute path through *cast*, falling back to *default*."""
    value = _theme_value(path)
    if value is None:
        return default
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def _theme_float(path: str, default: float) -> float:
    """Resolve a dotted theme attribute path to a float value, falling back to default."""
    return _theme_number(path, default, float)


def _luminance(color: Sequence[float]) -> float:
    """Return the Rec. 709 luminance of *color*'s RGB channels."""
    return color[0] * TEXT_LUMINANCE_R + color[1] * TEXT_LUMINANCE_G + color[2] * TEXT_LUMINANCE_B


def _compute_outline_color(color: tuple[float, ...]) -> tuple[float, ...]:
    """Return a contrasting black or white outline color for text.

    The outline alpha follows the text alpha, so outlined text fades
    together with the text instead of leaving a glyph halo behind.
    """
    luminance = _luminance(color)
    alpha = TEXT_OUTLINE_ALPHA * (float(color[3]) if len(color) > 3 else 1.0)
    if luminance > TEXT_OUTLINE_LUMINANCE_THRESHOLD:
        return (0.0, 0.0, 0.0, alpha)
    return (1.0, 1.0, 1.0, alpha)


RGB = tuple[float, float, float]
RGBA = tuple[float, float, float, float]
Color = RGB | RGBA


def _contrasting_color(color: Color, backdrop: Color | None = None) -> RGBA:
    """Return opaque black or white based on the composited color's luminance.

    Without *backdrop* the color's own RGB decides: compositing a color
    over itself leaves the RGB unchanged whatever its alpha.
    """
    if len(color) == 4:
        r, g, b, alpha = color
    else:
        r, g, b = color
        alpha = 1.0

    backdrop_color = color if backdrop is None else backdrop
    inv_alpha = 1.0 - alpha

    r = r * alpha + backdrop_color[0] * inv_alpha
    g = g * alpha + backdrop_color[1] * inv_alpha
    b = b * alpha + backdrop_color[2] * inv_alpha

    luminance = _luminance((r, g, b))

    return (0.0, 0.0, 0.0, 1.0) if luminance >= GROUP_TEXT_LUMINANCE_THRESHOLD else (1.0, 1.0, 1.0, 1.0)


def _group_label_text_color(card_color: Color, panel_bg: Color) -> RGBA:
    """Return a contrasting text color for a group card."""
    return _contrasting_color(card_color, panel_bg)


def _highlight_card_color(color: Color, mix: float = CARD_HIGHLIGHT_MIX) -> RGBA:
    """Return *color* mixed toward white by *mix* for a highlighted group card."""
    alpha = float(color[3]) if len(color) > 3 else 1.0
    return (
        float(color[0]) + (1.0 - float(color[0])) * mix,
        float(color[1]) + (1.0 - float(color[1])) * mix,
        float(color[2]) + (1.0 - float(color[2])) * mix,
        alpha,
    )


def _group_card_color(
    color: Color, *, is_active: bool = False, is_hovered: bool = False, is_pressed: bool = False
) -> RGBA:
    """Return *color* brightened for a group card's interaction state.

    A press reads strongest and the shown tree's card next; a hover brightens
    by less on its own and compounds on the active brightening, so each state
    keeps its own tint.
    """
    if is_pressed:
        return _highlight_card_color(color, CARD_PRESSED_MIX)
    card_color = _highlight_card_color(color, 0.0)
    if is_active:
        card_color = _highlight_card_color(card_color, CARD_HIGHLIGHT_MIX)
    if is_hovered:
        card_color = _highlight_card_color(card_color, CARD_HOVER_MIX)
    return card_color


def _theme_int(path: str, default: int) -> int:
    """Resolve a dotted theme attribute path to an int value, falling back to default."""
    return _theme_number(path, default, int)


def _theme_opaque(path: str, default: tuple[float, ...]) -> tuple[float, float, float, float]:
    """Resolve a dotted theme attribute path to an RGBA tuple with the alpha forced to 1.0."""
    color = _theme_rgba(path, default)
    return (float(color[0]), float(color[1]), float(color[2]), 1.0)


def _theme_rgba(path: str, default: tuple[float, ...]) -> tuple[float, ...]:
    """Resolve a dotted theme attribute path to an RGBA tuple, ensuring 4 channels."""
    result = _theme(path, default)
    if len(result) == 3:
        return result + (1.0,)
    return result


def _get_node_editor_theme_colors(settings: Any = None) -> dict[str, Any]:
    """Return the theme colors the button chrome paints with."""
    if settings is not None and settings.use_custom_header_color:
        chrome_background = tuple(settings.header_color)
    else:
        chrome_background = _theme_opaque("node_editor.space.header", (0.1, 0.1, 0.1, 1.0))
    return {
        # Tool buttons: the style of the frame-action row this row mirrors.
        "tool_inner": _theme_rgba("user_interface.wcol_tool.inner", (0.329, 0.329, 0.329, 1.0)),
        "tool_selected": _theme_rgba("user_interface.wcol_tool.inner_sel", (0.28, 0.45, 0.7, 1.0)),
        "tool_outline": _theme_rgba("user_interface.wcol_tool.outline", (0.239, 0.239, 0.239, 1.0)),
        "tool_text": _theme_rgba("user_interface.wcol_tool.text", (0.902, 0.902, 0.902, 1.0)),
        "tool_text_selected": _theme_rgba("user_interface.wcol_tool.text_sel", (1.0, 1.0, 1.0, 1.0)),
        # Menu buttons: the palette Blender's own menus paint with
        # (Preferences > Themes > User Interface > Menu).
        "menu_inner": _theme_rgba("user_interface.wcol_menu.inner", (0.275, 0.275, 0.549, 1.0)),
        "menu_selected": _theme_rgba("user_interface.wcol_menu.inner_sel", (0.28, 0.45, 0.7, 0.7)),
        "menu_outline": _theme_rgba("user_interface.wcol_menu.outline", (0.239, 0.239, 0.239, 1.0)),
        "menu_text": _theme_rgba("user_interface.wcol_menu.text", (0.902, 0.902, 0.902, 1.0)),
        "menu_text_selected": _theme_rgba("user_interface.wcol_menu.text_sel", (1.0, 1.0, 1.0, 1.0)),
        # Snap indicator bars while a move drag is latched to a dock, and
        # the on/off fill of the REGULAR button chrome.
        "regular_selected": _theme_rgba("user_interface.wcol_regular.inner_sel", (0.28, 0.45, 0.7, 1.0)),
        # Regular buttons: the widget palette the REGULAR chrome maps to.
        "regular_inner": _theme_rgba("user_interface.wcol_regular.inner", (0.329, 0.329, 0.329, 1.0)),
        "regular_outline": _theme_rgba("user_interface.wcol_regular.outline", (0.239, 0.239, 0.239, 1.0)),
        "regular_text": _theme_rgba("user_interface.wcol_regular.text", (0.902, 0.902, 0.902, 1.0)),
        "regular_text_selected": _theme_rgba("user_interface.wcol_regular.text_sel", (1.0, 1.0, 1.0, 1.0)),
        # Scroll indicator thumb: the theme's scroll item color, the same
        # palette Blender's own scrollbars paint with.
        "scroll_item": _theme_rgba("user_interface.wcol_scroll.item", (0.329, 0.329, 0.329, 1.0)),
        # Search pill: the text widget palette Nodemap paints its search field
        # with, matching Blender's own search fields.
        "search_background": _theme_rgba("user_interface.wcol_text.inner", (0.114, 0.114, 0.114, 1.0)),
        "search_background_selected": _theme_rgba("user_interface.wcol_text.inner_sel", (0.094, 0.094, 0.094, 1.0)),
        "search_outline": _theme_rgba("user_interface.wcol_text.outline", (0.239, 0.239, 0.239, 1.0)),
        "search_text": _theme_rgba("user_interface.wcol_text.text", (0.902, 0.902, 0.902, 1.0)),
        "search_text_selected": _theme_rgba("user_interface.wcol_text.text_sel", (1.0, 1.0, 1.0, 1.0)),
        # Roundness: widget roundness in UI units, scaled to pixels.
        "widget_roundness": _theme_float("user_interface.wcol_regular.roundness", 0.4) * 12,
        "panel_roundness": _theme_float("user_interface.panel_roundness", 0.4) * 12,
        "chrome_background": chrome_background,
        "background_border": _theme_rgba("user_interface.wcol_toolbar_item.outline", (1.0, 1.0, 1.0, 0.08)),
        # UI text shadow (offset in UI units; the draw side scales it).
        "text_shadow_type": _theme_int("user_interface.text_shadow_type", TEXT_SHADOW_TYPE_FALLBACK),
        "text_shadow_offset": _theme("user_interface.text_shadow_offset", TEXT_SHADOW_OFFSET_FALLBACK),
        "text_shadow_color": _theme_rgba("user_interface.text_shadow_color", TEXT_SHADOW_COLOR_FALLBACK),
    }
