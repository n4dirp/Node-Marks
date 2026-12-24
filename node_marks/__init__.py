"""Register the Node Marks entry point.

Registers classes, the Scene saved-views collection, the header toggle
button, and the POST_PIXEL draw handler that paints the overlay buttons
and auto-starts the modal operator once per window.
"""

# SPDX-License-Identifier: GPL-3.0-or-later

import logging

import bpy
from bpy.props import CollectionProperty
from bpy.types import SpaceNodeEditor

from .core.icons import _load_icons, _unload_icons
from .core.state import _clear_states, _registration_state, _window_operators
from .core.views import (
    NODEMARKS_PG_saved_view,
    _clear_view_caches,
    _sync_views_on_file_event,
    sync_saved_views,
)
from .core.views import classes as view_classes
from .draw.gpu_draw import _clear_gpu_caches
from .draw.icon_textures import _clear_icon_textures
from .draw.overlay import draw_node_marks
from .ops.navigate import classes as modal_classes
from .ops.views import _EXTRA_KEYMAP_BINDINGS, _SHORTCUT_NUMBER_KEYS, _add_binding
from .ops.views import classes as view_op_classes
from .ui.menus import classes as menu_classes
from .ui.panels import classes as panel_classes
from .ui.panels import draw_node_marks_header_button
from .ui.preferences import _LOG_HANDLER_ATTR, _teardown_logger, _update_logger_from_prefs
from .ui.preferences import classes as prefs_classes

logger = logging.getLogger(__package__)
logger.propagate = False
# Install a tagged placeholder so an early log call cannot fall through to
# logging.lastResort; _update_logger_from_prefs owns and replaces it.
if not any(getattr(item, _LOG_HANDLER_ATTR, False) for item in logger.handlers):
    _null_handler = logging.NullHandler()
    setattr(_null_handler, _LOG_HANDLER_ATTR, True)
    logger.addHandler(_null_handler)

classes = (
    *view_classes,
    *prefs_classes,
    *view_op_classes,
    *modal_classes,
    *menu_classes,
    *panel_classes,
)

_draw_handler = None
addon_keymap_bindings: list[tuple[bpy.types.KeyMap, bpy.types.KeyMapItem]] = []


def _register_keymaps() -> None:
    """Register the default Node Editor bindings in the add-on keyconfig.

    The save/restore shortcuts and the Toggle Overlay binding live in
    Blender's keymap system, so users can rebind them like any shortcut.
    """
    window_manager = bpy.context.window_manager
    addon_keyconfig = window_manager.keyconfigs.addon if window_manager else None
    if not addon_keyconfig:
        return
    # keymaps.new returns the existing keymap when name, space type, and
    # region type line up, so repeated registration reuses it.
    keymap = addon_keyconfig.keymaps.new(name="Node Editor", space_type="NODE_EDITOR")
    for number, key_type in enumerate(_SHORTCUT_NUMBER_KEYS, start=1):
        _add_binding(keymap, "nodemarks.view_shortcut", key_type, number)
    for idname, key_type in _EXTRA_KEYMAP_BINDINGS:
        _add_binding(keymap, idname, key_type)


def _unregister_keymaps() -> None:
    """Remove all keymap items registered by this add-on."""
    for keymap, keymap_item in addon_keymap_bindings:
        try:
            keymap.keymap_items.remove(keymap_item)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymap_bindings.clear()


def _cancel_window_operators() -> None:
    """Stop every running modal operator so its animation timer is removed.

    Blender frees a running modal operator when its class unregisters
    without calling cancel(), so the operator's timer must be stopped here
    or it keeps firing after the add-on is gone.
    """
    for op in list(_window_operators.values()):
        try:
            op.cancel(bpy.context)
        except (RuntimeError, AttributeError, ReferenceError):
            logger.debug("unregister: modal operator cancel failed")


def _register_scene_views() -> None:
    """Attach the saved-views collection to Scene."""
    bpy.types.Scene.node_marks = CollectionProperty(type=NODEMARKS_PG_saved_view)


def _unregister_scene_views() -> None:
    """Detach the saved-views collection from Scene."""
    try:
        del bpy.types.Scene.node_marks
    except (AttributeError, RuntimeError):
        pass


def _register_view_handlers() -> None:
    """Refresh saved views when a file loads and before it is saved."""
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.save_pre):
        if _sync_views_on_file_event not in handlers:
            handlers.append(_sync_views_on_file_event)


def _unregister_view_handlers() -> None:
    """Remove the saved-view refresh handlers."""
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.save_pre):
        if _sync_views_on_file_event in handlers:
            handlers.remove(_sync_views_on_file_event)


def _sync_views_deferred() -> None:
    """Run the one-shot saved-views sync after registration completes.

    ``bpy.data`` is restricted while the add-on system registers extensions,
    so the sync cannot run inside ``register()``; a timer runs it once the
    restriction is lifted.
    """
    if _registration_state["done"]:
        sync_saved_views()


def _unregister_deferred_sync() -> None:
    """Drop the pending deferred sync timer, if any."""
    try:
        bpy.app.timers.unregister(_sync_views_deferred)
    except (ValueError, RuntimeError):
        pass


def register():
    """Register classes, the scene collection, the draw handler, and the header button."""
    global _draw_handler

    try:
        for cls in classes:
            bpy.utils.register_class(cls)

        _register_scene_views()
        _register_view_handlers()
        _load_icons()
        _update_logger_from_prefs()

        _draw_handler = SpaceNodeEditor.draw_handler_add(
            draw_node_marks,
            (),
            "WINDOW",
            "POST_PIXEL",
        )

        bpy.types.NODE_HT_header.append(draw_node_marks_header_button)

        _registration_state["done"] = True
        _register_keymaps()
        # The sync cannot run inside register(): the add-on system registers
        # extensions with bpy.data restricted. A timer runs it once the
        # restriction lifts, covering files opened before the add-on enabled.
        _unregister_deferred_sync()
        bpy.app.timers.register(_sync_views_deferred, first_interval=0.1)
    except Exception:
        # A first-run failure must not leave classes registered without
        # their draw handler. Unload whatever did get set up, then
        # re-raise so the failure is still reported.
        try:
            unregister()
        except Exception:
            logger.exception("register: rollback failed")
        raise


def unregister():
    """Unregister the running modals, keymaps, header button, draw handler, scene collection, and classes."""
    global _draw_handler

    # Before the classes unregister: Blender frees the modal instances
    # without calling cancel(), so the timers must stop here.
    _cancel_window_operators()
    _unregister_keymaps()

    if _draw_handler is not None:
        try:
            SpaceNodeEditor.draw_handler_remove(_draw_handler, "WINDOW")
        except (ValueError, RuntimeError):
            pass
        _draw_handler = None

    try:
        bpy.types.NODE_HT_header.remove(draw_node_marks_header_button)
    except (ValueError, RuntimeError):
        pass

    _unregister_view_handlers()
    _unregister_deferred_sync()
    _unregister_scene_views()

    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            logger.debug("unregister: %s was not registered", cls.__name__)

    _clear_states()
    _clear_view_caches()
    _clear_gpu_caches()
    _clear_icon_textures()
    _unload_icons()
    _teardown_logger()
    _registration_state["done"] = False
