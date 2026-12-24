"""Provide theme-aware preview icons for the Node Marks UI.

Owns a previews collection populated on registration and cleared on
unregistration. The header button icon contrasts with the button theme:
light themes draw the dark glyph.
"""

from __future__ import annotations

import os

import bpy
from bpy.utils import previews

from .theme import _luminance, _theme_rgba

LIGHT_ICON = "NODEMARKS_ICON"
DARK_ICON = "NODEMARKS_ICON_DARK"
_LIGHT_ICON_FILE = "node_mark.png"
_DARK_ICON_FILE = "node_mark_dark.png"

# Light button backgrounds (luminance >= 0.5) need the dark glyph variant.
_DARK_ICON_LUMINANCE_THRESHOLD: float = 0.5

_previews = None
_icons: dict[str, bpy.types.ImagePreview] = {}


def _icon_dir() -> str:
    """Return the package directory containing the icon assets."""
    return os.path.dirname(os.path.dirname(__file__))


def _load_icons() -> None:
    """Load the light and dark logo icons into the preview registry."""
    global _previews
    if _previews is not None:
        return
    _previews = previews.new()
    icon_dir = os.path.join(_icon_dir(), "icons")
    _icons[LIGHT_ICON] = _previews.load(LIGHT_ICON, os.path.join(icon_dir, _LIGHT_ICON_FILE), "IMAGE")
    _icons[DARK_ICON] = _previews.load(DARK_ICON, os.path.join(icon_dir, _DARK_ICON_FILE), "IMAGE")


def _unload_icons() -> None:
    """Release the preview icons and clear the registry."""
    global _previews
    _icons.clear()
    if _previews is not None:
        previews.remove(_previews)
        _previews = None


def _node_mark_icon_id() -> int:
    """Return the logo icon id that contrasts with the current button theme.

    Returns 0 (drawn as no icon) when the previews are unavailable.
    """
    inner = _theme_rgba("user_interface.wcol_regular.inner", (0.329, 0.329, 0.329, 1.0))
    luminance = _luminance(inner)
    name = DARK_ICON if luminance >= _DARK_ICON_LUMINANCE_THRESHOLD else LIGHT_ICON
    preview = _icons.get(name)
    return preview.icon_id if preview is not None else 0
