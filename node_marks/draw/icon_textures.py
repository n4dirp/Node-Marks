"""Cache the GPU textures for the overlay icon glyphs.

Load each white-alpha PNG once, upload it, and drop the transient image
datablock.
"""

from __future__ import annotations

import logging
import os

import bpy
import gpu

from .. import __package__ as base_package

logger = logging.getLogger(base_package)

GRIP_FILE = "blender_icon_grip.png"
FULLSCREEN_ENTER_FILE = "blender_icon_fullscreen_enter.png"
FULLSCREEN_EXIT_FILE = "blender_icon_fullscreen_exit.png"
ADD_FILE = "blender_icon_add.png"
SEARCH_FILE = "blender_icon_viewzoom.png"
CLEAR_FILE = "blender_icon_x.png"
DOWN_ARROW_FILE = "blender_icon_downarrow_hlt.png"
SCOPE_FILE = "blender_icon_filter.png"
SCOPE_FILLED_FILE = "blender_icon_filter_filled.png"
TREES_FILE = "blender_icon_nodetree.png"
SAVED_VIEWS_FILE = "blender_icon_saved_views.png"
PINNED_FILE = "blender_icon_pinned.png"
MODE_SHADING_FILE = "blender_icon_shading_rendered.png"
MODE_GEOMETRY_FILE = "blender_icon_geometry_nodes.png"
MODE_GEOMETRY_MODIFIER_FILE = "blender_icon_modifier_data.png"
MODE_GEOMETRY_TOOL_FILE = "blender_icon_tool_settings.png"
MODE_COMPOSITING_FILE = "blender_icon_node_compositing.png"
MODE_TEXTURE_FILE = "blender_icon_node_texture.png"
MODE_MATERIAL_FILE = "blender_icon_material_data.png"
MODE_WORLD_FILE = "blender_icon_world_data.png"
MODE_LIGHT_FILE = "blender_icon_light_data.png"

ICON_FILES = {
    "add": ADD_FILE,
    "grip": GRIP_FILE,
    "fullscreen_enter": FULLSCREEN_ENTER_FILE,
    "fullscreen_exit": FULLSCREEN_EXIT_FILE,
    "search": SEARCH_FILE,
    "clear": CLEAR_FILE,
    "downarrow": DOWN_ARROW_FILE,
    "scope": SCOPE_FILE,
    "scope_filled": SCOPE_FILLED_FILE,
    "trees": TREES_FILE,
    "saved_views": SAVED_VIEWS_FILE,
    "pinned": PINNED_FILE,
    "mode_shading": MODE_SHADING_FILE,
    "mode_geometry": MODE_GEOMETRY_FILE,
    "mode_geometry_modifier": MODE_GEOMETRY_MODIFIER_FILE,
    "mode_geometry_tool": MODE_GEOMETRY_TOOL_FILE,
    "mode_compositing": MODE_COMPOSITING_FILE,
    "mode_texture": MODE_TEXTURE_FILE,
    "mode_material": MODE_MATERIAL_FILE,
    "mode_world": MODE_WORLD_FILE,
    "mode_light": MODE_LIGHT_FILE,
}

_textures: dict[str, gpu.types.GPUTexture] = {}
# Files that failed to load, remembered so a missing or corrupt glyph is
# not retried (stat + load) for every glyph on every frame.
_missing_textures: set[str] = set()


def _icon_path(filename: str) -> str:
    """Return the absolute path of an icon asset."""
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "icons", filename)


def _remove_icon_image(image) -> None:
    """Remove a transient icon image so it never appears in Image selectors."""
    try:
        bpy.data.images.remove(image)
    except (RuntimeError, ReferenceError):
        pass


def _load_texture(filename: str):
    """Load *filename* as a GPU texture, or return None when unavailable."""
    path = _icon_path(filename)
    if not os.path.isfile(path):
        logger.debug("icon_textures: missing icon file %s", filename)
        return None
    try:
        image = bpy.data.images.load(path, check_existing=False)
    except (RuntimeError, OSError) as error:
        logger.debug("icon_textures: cannot load %s: %s", filename, error)
        return None
    try:
        texture = gpu.texture.from_image(image)
    except (RuntimeError, AttributeError, TypeError) as error:
        logger.debug("icon_textures: cannot create texture for %s: %s", filename, error)
        texture = None
    _remove_icon_image(image)
    return texture


def _texture_for(filename: str):
    """Return the cached GPU texture for *filename*, loading it on first use."""
    texture = _textures.get(filename)
    if texture is None:
        if filename in _missing_textures:
            return None
        texture = _load_texture(filename)
        if texture is None:
            _missing_textures.add(filename)
            return None
        _textures[filename] = texture
    return texture


def _get_icon_texture(key: str):
    """Return the cached GPU texture for icon key *key*, or None when unavailable."""
    filename = ICON_FILES.get(key)
    if filename is None:
        logger.debug("icon_textures: unknown icon key %s", key)
        return None
    return _texture_for(filename)


def _clear_icon_textures() -> None:
    """Drop cached icon textures."""
    for texture in _textures.values():
        try:
            texture.free()
        except (AttributeError, RuntimeError):
            pass
    _textures.clear()
    _missing_textures.clear()
