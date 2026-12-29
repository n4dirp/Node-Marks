"""Node Marks preferences and logging infrastructure."""

from __future__ import annotations

import logging

from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty
from bpy.types import AddonPreferences, PropertyGroup

from .. import __package__ as base_package
from ..core.constants import (
    DEFAULT_MAX_BUTTON_WIDTH,
    DEFAULT_MAX_WIDGET_WIDTH,
    MIN_MAX_BUTTON_WIDTH,
    MIN_MAX_WIDGET_WIDTH,
    TRACE_LEVEL,
)
from ..core.helpers import get_addon_preferences, redraw_node_editors
from ..ops.views import (
    _EXTRA_KEYMAP_BINDINGS,
    _SCOPE_ITEMS,
    _SHORTCUT_NUMBER_KEYS,
    _SORT_BY_ITEMS,
    _extra_keymap_items,
    _view_shortcut_items,
)

logging.addLevelName(TRACE_LEVEL, "TRACE")


def _trace_logger(self, msg, *args, **kwargs) -> None:
    if self.isEnabledFor(TRACE_LEVEL):
        self._log(TRACE_LEVEL, msg, args, **kwargs)


logging.Logger.trace = _trace_logger

_LOG_HANDLER_ATTR = "_node_marks_owned_handler"


def _update_logger_from_prefs() -> None:
    """Configure the logger based on user preferences (opt-in logging)."""
    # Reinstall the TRACE level and Logger.trace in case _teardown_logger
    # removed them on a previous disable: register and re-enable share
    # this module, so the import-time installs cannot be assumed.
    logging.addLevelName(TRACE_LEVEL, "TRACE")
    if getattr(logging.Logger, "trace", None) is not _trace_logger:
        logging.Logger.trace = _trace_logger
    logger = logging.getLogger(base_package)
    # Remove only the handlers installed here. A host or debug session may
    # have attached its own, including an MCP log-capture handler.
    for handler in [item for item in logger.handlers if getattr(item, _LOG_HANDLER_ATTR, False)]:
        logger.removeHandler(handler)

    enabled = False
    level = "INFO"
    try:
        prefs = get_addon_preferences()
        enabled = prefs.use_logging
        level = prefs.logging_level
    except (KeyError, AttributeError, ReferenceError):
        pass

    # The package logger stays isolated: propagation off in both branches,
    # so a root-logging setup cannot emit every record twice.
    logger.propagate = False

    if not enabled:
        handler: logging.Handler = logging.NullHandler()
        setattr(handler, _LOG_HANDLER_ATTR, True)
        logger.addHandler(handler)
        logger.setLevel(logging.WARNING)
        return

    level_map = {"INFO": logging.INFO, "DEBUG": logging.DEBUG, "TRACE": TRACE_LEVEL}
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    setattr(handler, _LOG_HANDLER_ATTR, True)
    logger.addHandler(handler)
    # A stale stored level outside the enum falls back to INFO instead
    # of raising during registration.
    logger.setLevel(level_map.get(level, logging.INFO))


def _teardown_logger() -> None:
    """Remove the handler, level name, and trace method installed here.

    Best-effort: anything already gone or replaced by a host is left alone.
    """
    logger = logging.getLogger(base_package)
    for handler in [item for item in logger.handlers if getattr(item, _LOG_HANDLER_ATTR, False)]:
        logger.removeHandler(handler)
    logger.setLevel(logging.NOTSET)
    if getattr(logging.Logger, "trace", None) is _trace_logger:
        delattr(logging.Logger, "trace")
    level_to_name = getattr(logging, "_levelToName", None)
    if isinstance(level_to_name, dict):
        level_to_name.pop(TRACE_LEVEL, None)
    name_to_level = getattr(logging, "_nameToLevel", None)
    if isinstance(name_to_level, dict):
        name_to_level.pop("TRACE", None)


def _refresh_logger(self, context) -> None:
    """Refresh the logger configuration after a logging preference change."""
    _update_logger_from_prefs()


def _update_redraw(self, context) -> None:
    """Redraw the Node Editor for a display-only preference change."""
    redraw_node_editors()


class NODEMARKS_PG_settings(PropertyGroup):
    """Store Node Marks settings."""

    show_by_default: BoolProperty(
        name="Show by Default",
        description="Show the saved-view overlay in newly opened Node Editors",
        default=False,
    )

    show_header_button: BoolProperty(
        name="Header Button",
        description="Show the Node Marks toggle button in the Node Editor header",
        default=True,
        update=_update_redraw,
    )

    show_scope_button: BoolProperty(
        name="Scope Button",
        description="Show the scope button in the overlay widget",
        default=False,
        update=_update_redraw,
    )

    show_search_bar: BoolProperty(
        name="Search Box",
        description="Show a search box in the overlay widget that filters the saved views by view name and tree name",
        default=False,
        update=_update_redraw,
    )

    search_case_sensitive: BoolProperty(
        name="Case Sensitive",
        description="Match the search box query against view and tree names with case preserved",
        default=False,
        update=_update_redraw,
    )

    search_exact_match: BoolProperty(
        name="Exact Match",
        description="Match the search box query only when it equals a whole view or tree name",
        default=False,
        update=_update_redraw,
    )

    use_animations: BoolProperty(
        name="Animations",
        description="Animate switching between saved views of the active node tree",
        default=True,
    )

    view_drag_action: EnumProperty(
        name="Drag Action",
        description="What dragging a saved-view button in the overlay does; Alt+drag inverts it",
        items=[
            ("REORDER", "Reorder", "Move the dragged view button in the list"),
            ("SWITCH", "Switch", "Switch the editor to each view the drag passes over"),
        ],
        default="SWITCH",
    )

    use_auto_labels: BoolProperty(
        name="Auto Labels",
        description="Generate view names dynamically from the nodes visible in the editor",
        default=True,
    )

    use_rename_after_save: BoolProperty(
        name="Rename After Save",
        description="Open the rename dialog after saving a new view",
        default=False,
    )

    use_sort_on_save: BoolProperty(
        name="Sort on Save",
        description="Sort the saved views after saving a new view",
        default=False,
    )

    sort_on_save_by: EnumProperty(
        name="Sort By",
        description="Criterion used to sort the saved views when Sort on Save is on",
        items=_SORT_BY_ITEMS,
        default="LABEL",
    )

    show_move_button: BoolProperty(
        name="Move Handle",
        description="Show a handle for repositioning the overlay panel",
        default=True,
        update=_update_redraw,
    )

    show_compact_toggle: BoolProperty(
        name="Compact Toggle",
        description="Show a button switching the overlay between the view buttons and Compact Mode",
        default=True,
        update=_update_redraw,
    )

    show_list_menu_button: BoolProperty(
        name="List Menu Button",
        description="Show a menu button listing the saved views",
        default=False,
        update=_update_redraw,
    )

    show_trees_button: BoolProperty(
        name="Tree Explorer",
        description="Show a menu button listing every node tree in the file",
        default=True,
        update=_update_redraw,
    )

    all_tree_scenes: BoolProperty(
        name="All Tree Scenes",
        description="Include node trees from all scenes in the Tree Explorer",
        default=False,
    )

    use_tree_submenus: BoolProperty(
        name="Tree Submenus",
        description="Open a submenu per tree category; un-check to list every category in one menu",
        default=False,
    )

    show_menu_counts: BoolProperty(
        name="Menu Counts",
        description="Show count values beside tree categories in the tree menu and saved-view counts in the scope menu",
        default=True,
    )

    show_tree_name: BoolProperty(
        name="Tree Name",
        description="Show the shown tree's name in a card beside the overlay widget, clicking it frames every node",
        default=True,
        update=_update_redraw,
    )

    show_index_cards: BoolProperty(
        name="Index Cards",
        description="Show the list position card on the saved-view buttons in the overlay",
        default=True,
        update=_update_redraw,
    )

    use_compact_mode: BoolProperty(
        name="Compact Mode",
        description="Show a single menu button instead of the saved-view buttons",
        default=False,
        update=_update_redraw,
    )

    overlay_layout: EnumProperty(
        name="Overlay Layout",
        description="Arrange the overlay's buttons and saved views in rows",
        items=(
            ("SINGLE_ROW", "Single Row", "Chrome buttons and saved views share one row"),
            ("TWO_ROWS", "Two Rows", "Chrome buttons in a toolbar row above the saved views"),
        ),
        default="SINGLE_ROW",
        update=_update_redraw,
    )

    widget_scale: FloatProperty(
        name="Widget Scale",
        description="Scale the overlay buttons relative to the interface scale",
        default=1.0,
        min=0.5,
        max=3.0,
        soft_min=0.85,
        soft_max=2.0,
        step=1,
        precision=2,
        update=_update_redraw,
    )

    max_button_width: IntProperty(
        name="Max Button Width",
        description="Widest a saved-view button grows before its label truncates",
        default=DEFAULT_MAX_BUTTON_WIDTH,
        min=MIN_MAX_BUTTON_WIDTH,
        soft_min=80,
        soft_max=600,
        step=10,
        subtype="PIXEL",
        update=_update_redraw,
    )

    max_width: IntProperty(
        name="Max Width",
        description="Widest the overlay widget grows before its saved-view buttons scroll",
        default=DEFAULT_MAX_WIDGET_WIDTH,
        min=MIN_MAX_WIDGET_WIDTH,
        soft_max=DEFAULT_MAX_WIDGET_WIDTH,
        step=50,
        subtype="PIXEL",
        update=_update_redraw,
    )

    use_custom_header_color: BoolProperty(
        name="Custom Header Color",
        description="Use a custom color for the overlay panel",
        default=False,
        update=_update_redraw,
    )

    header_color: FloatVectorProperty(
        name="Header Color",
        description="Color of the overlay panel",
        default=(0.188, 0.188, 0.188, 0.9),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    shader_material_card_color: FloatVectorProperty(
        name="Shader Material Color",
        description="Tint of the group card in material shader trees",
        default=(0.8, 0.4, 0.4392, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    shader_world_card_color: FloatVectorProperty(
        name="Shader World Color",
        description="Tint of the group card in world shader trees",
        default=(0.8, 0.4, 0.4392, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    shader_light_card_color: FloatVectorProperty(
        name="Shader Light Color",
        description="Tint of the group card in light shader trees",
        default=(0.0796, 0.687, 0.5344, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    geometry_card_color: FloatVectorProperty(
        name="Geometry Card Color",
        description="Tint of the group card in geometry nodes trees",
        default=(0.4549, 0.6353, 1.0, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    compositor_card_color: FloatVectorProperty(
        name="Compositor Card Color",
        description="Tint of the group card in compositor trees",
        default=(0.8, 0.8, 0.8, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    texture_card_color: FloatVectorProperty(
        name="Texture Card Color",
        description="Tint of the group card in texture trees",
        default=(0.8, 0.4, 0.4392, 0.8),
        size=4,
        min=0.0,
        max=1.0,
        subtype="COLOR_GAMMA",
        update=_update_redraw,
    )

    dock_mode: EnumProperty(
        name="Dock Mode",
        description="How to dock the overlay panel in the editor",
        items=[
            ("CORNER", "Corner", "Dock to one of the four corners"),
            ("EDGE", "Edge", "Dock along one of the four edges"),
            ("FREE", "Free", "Place the panel anywhere by dragging"),
        ],
        default="EDGE",
        update=_update_redraw,
    )

    corner_position: EnumProperty(
        name="Corner",
        description="Which corner to dock the panel in",
        items=[
            ("TOP_LEFT", "Top-Left", "Dock in the top-left corner"),
            ("TOP_RIGHT", "Top-Right", "Dock in the top-right corner"),
            ("BOTTOM_LEFT", "Bottom-Left", "Dock in the bottom-left corner"),
            ("BOTTOM_RIGHT", "Bottom-Right", "Dock in the bottom-right corner"),
        ],
        default="TOP_LEFT",
        update=_update_redraw,
    )

    edge_position: EnumProperty(
        name="Edge",
        description="Which edge to dock the panel along",
        items=[
            ("TOP_BORDER", "Top", "Dock along the top edge"),
            ("BOTTOM_BORDER", "Bottom", "Dock along the bottom edge"),
        ],
        default="TOP_BORDER",
        update=_update_redraw,
    )

    offset_x: IntProperty(
        name="Offset X",
        description="Horizontal offset from the default dock position, in pixels",
        default=0,
        subtype="PIXEL",
        update=_update_redraw,
    )

    offset_y: IntProperty(
        name="Offset Y",
        description="Vertical offset from the default dock position, in pixels",
        default=0,
        subtype="PIXEL",
        update=_update_redraw,
    )

    use_snap_to_borders: BoolProperty(
        name="Snap to Borders",
        description="Snap the panel to editor borders and corners",
        default=True,
        update=_update_redraw,
    )

    use_reserve_context_path_space: BoolProperty(
        name="Reserve Context Path Space",
        description="Keep the overlay panel below the context path breadcrumb",
        default=False,
        update=_update_redraw,
    )

    view_scope: EnumProperty(
        name="Scope",
        description="Default scope for the saved-view list; editors without their own scope follow it",
        items=_SCOPE_ITEMS,
        default="ALL_TYPES",
        update=_update_redraw,
    )

    scope_apply_global: BoolProperty(
        name="Apply to All Editors",
        description="Apply the scope chosen in the overlay to every editor instead of just the current one",
        default=False,
    )

    # Active row of the sidebar UIList. Lives here so the list, panels, and
    # operators share one selection per user rather than per tree.
    active_view_index: IntProperty(name="Active View", default=0, update=_update_redraw)


def _find_shortcut_item(keyconfig, keymap_name: str, number: int):
    """Return ``(keymap, item)`` for shortcut *number* in *keyconfig*, or None."""
    if keyconfig is None:
        return None
    keymap = keyconfig.keymaps.get(keymap_name)
    if keymap is None:
        return None
    keymap_item = _view_shortcut_items(keymap).get(number)
    if keymap_item is None:
        return None
    return keymap, keymap_item


def _find_extra_item(keyconfig, keymap_name: str, idname: str, key_type: str):
    """Return ``(keymap, item)`` for an extra binding in *keyconfig*, or None."""
    if keyconfig is None:
        return None
    keymap = keyconfig.keymaps.get(keymap_name)
    if keymap is None:
        return None
    keymap_item = _extra_keymap_items(keymap).get((idname, key_type))
    if keymap_item is None:
        return None
    return keymap, keymap_item


def _find_first_binding(find, user_keyconfig, addon_keyconfig, *args):
    """Return ``(keyconfig, keymap, item)`` from whichever keyconfig holds the binding.

    The user keyconfig holds the binding actually matched, so it is tried
    first; the add-on keyconfig supplies the registered default.
    """
    for keyconfig in (user_keyconfig, addon_keyconfig):
        found = find(keyconfig, *args)
        if found is not None:
            return keyconfig, *found
    return None


def _draw_shortcuts(layout, context) -> None:
    """Draw the add-on's default Node Editor shortcuts from the active keymap."""
    window_manager = context.window_manager
    if window_manager is None:
        return
    try:
        from rna_keymap_ui import draw_kmi
    except ImportError:
        layout.label(text="Shortcut editor unavailable", icon="INFO")
        return
    addon_keyconfig = window_manager.keyconfigs.addon
    user_keyconfig = window_manager.keyconfigs.user
    col = layout.column(align=True)
    missing = False

    def draw_row(binding) -> bool:
        """Draw one keymap item's row; return False when *binding* is missing."""
        if binding is None:
            return False
        keyconfig, keymap, keymap_item = binding
        row = col.row(align=True)
        row.use_property_split = False
        draw_kmi([], keyconfig, keymap, keymap_item, row, 0)
        return True

    for idname, key_type in _EXTRA_KEYMAP_BINDINGS:
        binding = _find_first_binding(
            _find_extra_item, user_keyconfig, addon_keyconfig, "Node Editor", idname, key_type
        )
        if not draw_row(binding):
            missing = True
    for number in range(1, len(_SHORTCUT_NUMBER_KEYS) + 1):
        binding = _find_first_binding(_find_shortcut_item, user_keyconfig, addon_keyconfig, "Node Editor", number)
        if not draw_row(binding):
            missing = True
    if missing:
        col.operator("nodemarks.restore_keymap", text="Restore Default Shortcuts")


class NODEMARKS_AddonPreferences(AddonPreferences):
    """Store add-on preferences for Node Marks."""

    bl_idname = base_package

    settings: PointerProperty(type=NODEMARKS_PG_settings)

    use_logging: BoolProperty(
        name="Console Logging",
        description="Output add-on log messages to the console",
        default=False,
        update=_refresh_logger,
    )

    logging_level: EnumProperty(
        name="Log Level",
        items=[
            ("INFO", "Info", "Major events and state changes"),
            ("DEBUG", "Debug", "Detailed operational information"),
            ("TRACE", "Verbose", "Performance timing and cache operations"),
        ],
        default="INFO",
        update=_refresh_logger,
    )

    def draw(self, context):
        """Draw the preferences page: the shortcut bindings and logging options."""
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        layout.label(text="Shortcuts")
        _draw_shortcuts(layout, context)

        layout.separator()

        layout.label(text="Development")
        row = layout.row(heading="Console Logging")
        row.prop(self, "use_logging", text="")
        sub = row.row()
        sub.active = self.use_logging
        sub.prop(self, "logging_level", text="")


classes = (NODEMARKS_PG_settings, NODEMARKS_AddonPreferences)
