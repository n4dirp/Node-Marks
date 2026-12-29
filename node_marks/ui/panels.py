"""Draw the Node Marks sidebar panel and its saved-view UIList."""

from __future__ import annotations

from bpy.types import Panel, UIList

from ..core.helpers import _window_region, get_addon_preferences
from ..core.icons import _node_mark_icon_id
from ..core.state import _state
from ..core.views import _is_current_view, _list_views, _scope_pair, _view_is_listed, _view_tree_icon, _view_tree_label
from ..ops.views import _SCOPE_ITEMS, _active_view


def _edit_tree(context):
    """Return the edit tree of the context Node Editor, or None."""
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", None) != "NODE_EDITOR":
        return None
    return getattr(space, "edit_tree", None)


def _in_node_editor(context) -> bool:
    """Return True when the context is a Node Editor, with or without a tree."""
    space = getattr(context, "space_data", None)
    return space is not None and getattr(space, "type", None) == "NODE_EDITOR"


def _scope_label(scope: str) -> str:
    """Return the display label for *scope* from the shared scope items."""
    for value, label, _description in _SCOPE_ITEMS:
        if value == scope:
            return label
    return scope


class NODEMARKS_UL_saved_views(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_index, flt_flags):
        # The eye icon marks the view the editor currently frames, like the
        # overlay's current-button highlight; every other row keeps the
        # transparent BLANK1 icon so the labels stay aligned.
        space = getattr(context, "space_data", None)
        region = _window_region(getattr(context, "area", None))
        tree = getattr(space, "edit_tree", None) if space is not None else None
        icon_id = "RADIOBUT_ON" if space is not None and _is_current_view(item, region, tree) else "BLANK1"

        row = layout.row(align=True)
        row.label(text="", icon=icon_id)
        row.prop(item, "label", text="", emboss=False, expand=True)

        preferences = get_addon_preferences(context)
        if preferences is not None:
            scope, _tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
            if scope in ("SUB_TYPE", "SAME_TYPE", "ALL_TYPES"):
                # Grouped rows mix trees, so name the tree each view belongs to;
                # under the All Tree Types scope its editor mode icon marks the row.
                sub = row.row(align=True)
                sub.active = False
                if scope == "ALL_TYPES":
                    sub.label(text=_view_tree_label(item), icon=_view_tree_icon(item))
                else:
                    sub.label(text=_view_tree_label(item))

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        space = getattr(context, "space_data", None)
        tree = getattr(space, "edit_tree", None)
        preferences = get_addon_preferences(context)
        scope, tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
        flt_flags = []
        filter_text = self.filter_name.casefold().strip() if self.filter_name else ""

        for item in items:
            if not _view_is_listed(item, scope, tree, tree_type):
                flt_flags.append(0)
            elif filter_text and filter_text not in item.label.casefold():
                flt_flags.append(0)
            else:
                flt_flags.append(self.bitflag_filter_item)

        return flt_flags, []


def _panel_inputs(context):
    """Return (settings, scene, tree) for the panel, any of them None when unavailable."""
    preferences = get_addon_preferences(context)
    settings = preferences.settings if preferences is not None else None
    return settings, context.scene, _edit_tree(context)


def _panel_is_active(context) -> bool:
    """Return True when the editor's overlays make the panel's controls active."""
    space = context.space_data
    if space is None:
        return False
    overlay = getattr(space, "overlay", None)
    return overlay is not None and overlay.show_overlays


class _NodeMarksPanel(Panel):
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Node Marks"

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor."""
        return _in_node_editor(context)

    def _draw_setup(self, context):
        """Configure the panel layout and return its settings, or None when unavailable."""
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.active = _panel_is_active(context)
        preferences = get_addon_preferences(context)
        return preferences.settings if preferences is not None else None


class NODEMARKS_PT_panel(_NodeMarksPanel):
    bl_label = "Node Marks"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        row = layout.row(heading="Switch Editor")
        row.menu("NODEMARKS_MT_tree_menu", text="Node Trees", icon="NODETREE")
        row = layout.row(align=True)
        row.operator("nodemarks.save_view", text="Save View", icon="ADD")
        row.menu("NODEMARKS_MT_create_views", text="", icon="DOWNARROW_HLT")


class NODEMARKS_PT_saved_views(_NodeMarksPanel):
    bl_label = "Saved Views"
    bl_parent_id = "NODEMARKS_PT_panel"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.active = _panel_is_active(context)

        settings, scene, tree = _panel_inputs(context)
        if settings is None or scene is None:
            return

        preferences = get_addon_preferences(context)
        scope, tree_type = _scope_pair(preferences, context.space_data, context.area)

        sub = layout.row(heading="Scope")
        sub.menu("NODEMARKS_MT_scope_menu", text=_scope_label(scope))

        col = layout.column()
        row = col.row()
        row.template_list(
            "NODEMARKS_UL_saved_views",
            "",
            scene,
            "node_marks",
            settings,
            "active_view_index",
            rows=5,
        )

        visible = _list_views(scene, tree, scope, tree_type)
        if scope == "SUB_TYPE":
            empty_text = "No saved views of this sub-type"
        elif scope == "SAME_TYPE":
            empty_text = "No saved views of this tree type"
        elif scope == "ALL_TYPES":
            empty_text = "No saved views"
        else:
            empty_text = "No saved views in this tree"
        # The selection index refers to the whole scene collection; a view
        # left selected from another scope or tree does not count as active.
        has_active = _active_view(context, scene, tree)[1] is not None

        col = row.column(align=True)
        actions = col.column(align=True)
        sub = actions.column(align=True)
        sub.active = has_active
        sub.operator("nodemarks.delete_view", text="", icon="REMOVE")
        actions.menu("NODEMARKS_MT_view_actions", text="", icon="DOWNARROW_HLT")

        actions.separator()
        actions.operator("nodemarks.move_view_up", text="", icon="TRIA_UP")
        actions.operator("nodemarks.move_view_down", text="", icon="TRIA_DOWN")

        # Tree- and scene-wide actions gate themselves through their polls,
        # so the menu stays reachable without a selection.
        # col.separator()

        if not visible:
            layout.label(text=empty_text, icon="INFO")
        else:
            row = layout.row(align=True)
            row.menu("NODEMARKS_MT_view_list", text="", icon="RADIOBUT_ON")
            row.operator("nodemarks.restore_view", text="Restore View")
            layout.operator("nodemarks.update_view", text="Update View", icon="FILE_REFRESH")


class NODEMARKS_PT_view_details(_NodeMarksPanel):
    """Show the selected saved view's editable label, center, and zoom, plus its read-only reference strings."""

    bl_label = "View Details"
    bl_parent_id = "NODEMARKS_PT_saved_views"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        settings, scene, tree = _panel_inputs(context)
        return (
            settings is not None
            and scene is not None
            and tree is not None
            and _active_view(context, scene, tree)[1] is not None
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.active = _panel_is_active(context)

        settings, scene, tree = _panel_inputs(context)
        if settings is None or scene is None or tree is None:
            return

        view = _active_view(context, scene, tree)[1]
        if view is None:
            layout.label(text="No view selected", icon="INFO")
            return

        layout.prop(view, "label")
        sub = layout.column(align=True)
        sub.prop(view, "center_x")
        sub.prop(view, "center_y", text="Y")
        layout.prop(view, "zoom")

        if view.tree_name or view.owner_type or view.owner_name:
            sub = layout.column(heading="Reference", align=True)
            sub.active = False
            if view.tree_name:
                sub.prop(view, "tree_name")
            if view.owner_type:
                sub.prop(view, "owner_type")
            if view.owner_name:
                sub.prop(view, "owner_name")


class NODEMARKS_PT_overlay(_NodeMarksPanel):
    bl_label = "Overlay"
    bl_parent_id = "NODEMARKS_PT_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)
        enabled = state.enabled

        col = layout.column()
        col.operator(
            "nodemarks.toggle_overlay",
            text="Node Marks Overlay",
            depress=enabled,
            icon_value=_node_mark_icon_id(),
        )

        col.separator(factor=0.5)
        col.prop(settings, "show_by_default", text="Show by Default")
        col.prop(settings, "show_header_button", text="Header Button")


class NODEMARKS_PT_appearance(_NodeMarksPanel):
    """Draw the overlay appearance controls."""

    bl_label = "Interface"
    bl_parent_id = "NODEMARKS_PT_overlay"
    # bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)

        col = layout.column()
        col.enabled = state.enabled
        col.prop(settings, "use_compact_mode", text="Compact Mode")


class NODEMARKS_PT_position(_NodeMarksPanel):
    bl_label = "Position"
    bl_parent_id = "NODEMARKS_PT_appearance"

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)

        col = layout.column()
        col.enabled = state.enabled
        col.prop(settings, "dock_mode", text="Dock Mode")
        if settings.dock_mode == "CORNER":
            col.prop(settings, "corner_position", text="Corner")
        elif settings.dock_mode == "EDGE":
            col.prop(settings, "edge_position", text="Edge")
        else:
            sub = col.column(align=True)
            sub.prop(settings, "offset_x", text="Offset X")
            sub.prop(settings, "offset_y", text="Y")
            col.prop(settings, "use_snap_to_borders", text="Snap to Borders")

        # The option only moves the panel while this editor shows the
        # context path breadcrumb, so it dims when the path is hidden.
        overlay = getattr(context.space_data, "overlay", None)
        row = col.row(heading="Reserve Space")
        row.active = overlay is not None and bool(getattr(overlay, "show_context_path", False))
        row.prop(settings, "use_reserve_context_path_space", text="Context Path")


class NODEMARKS_PT_objects(_NodeMarksPanel):
    """Draw the overlay button and element visibility controls."""

    bl_label = "Objects"
    bl_parent_id = "NODEMARKS_PT_appearance"

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)
        layout.enabled = state.enabled

        col = layout.column(align=True)
        col.prop(settings, "show_trees_button", text="Tree Explorer")
        col.prop(settings, "show_tree_name", text="Current Tree")
        col.prop(settings, "show_scope_button", text="Views Scope")

        col.prop(settings, "show_index_cards", text="Index Cards")

        sub = col.column()
        sub.active = not settings.use_compact_mode
        sub.prop(settings, "show_search_bar", text="Search Box")

        sub.prop(settings, "show_list_menu_button", text="View List")

        col.prop(settings, "show_compact_toggle", text="Compact Toggle")
        col.prop(settings, "show_move_button", text="Move Handle")


class NODEMARKS_PT_size(_NodeMarksPanel):
    """Draw the overlay scale and width controls."""

    bl_label = "Size"
    bl_parent_id = "NODEMARKS_PT_appearance"

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)

        col = layout.column()
        col.enabled = state.enabled
        col.prop(settings, "overlay_layout", text="Layout")
        col = col.column(align=True)
        col.prop(settings, "widget_scale", text="Scale")
        col.prop(settings, "max_width", text="Max Width")
        col.prop(settings, "max_button_width", text="Tabs Width")


class NODEMARKS_PT_colors(_NodeMarksPanel):
    """Draw the overlay panel and group card color controls."""

    bl_label = "Colors"
    bl_parent_id = "NODEMARKS_PT_appearance"

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout
        area = context.area
        state = _state(area.as_pointer() if area is not None else None)
        layout.enabled = state.enabled

        col = layout.column()
        row = col.row(heading="Background")
        row.prop(settings, "use_custom_header_color", text="")
        sub = row.row()
        sub.active = settings.use_custom_header_color
        sub.prop(settings, "header_color", text="")

        sub = layout.column(heading="Group Cards", align=True)
        sub.prop(settings, "shader_material_card_color", text="Material")
        sub.prop(settings, "shader_world_card_color", text="World")
        sub.prop(settings, "shader_light_card_color", text="Light")
        sub.prop(settings, "geometry_card_color", text="Geometry")
        sub.prop(settings, "compositor_card_color", text="Compositor")
        sub.prop(settings, "texture_card_color", text="Texture")


class NODEMARKS_PT_options(_NodeMarksPanel):
    bl_label = "Options"
    bl_parent_id = "NODEMARKS_PT_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        settings = self._draw_setup(context)
        if settings is None:
            return
        layout = self.layout

        sub = layout.column(heading="Saving Views", align=True)
        sub.prop(settings, "use_auto_labels", text="Auto Labels")
        sub.prop(settings, "use_rename_after_save", text="Set Label")
        sub.prop(settings, "use_sort_on_save", text="Sort Views")
        if settings.use_sort_on_save:
            sub.prop(settings, "sort_on_save_by", text="Sort By")

        if settings.show_search_bar:
            sub = layout.column(heading="Search", align=True)
            sub.prop(settings, "search_case_sensitive", text="Case Sensitive")
            sub.prop(settings, "search_exact_match", text="Exact Match")

        sub = layout.column(heading="Menus")
        sub.prop(settings, "show_menu_counts", text="Item Counts")

        layout.prop(settings, "view_drag_action", text="Drag View")
        layout.prop(settings, "use_animations", text="Animation Effects")


def draw_node_marks_header_button(self, context) -> None:
    """Append the overlay toggle button to the Node Editor header."""
    area = context.area
    if area is None or area.type != "NODE_EDITOR":
        return
    preferences = get_addon_preferences(context)
    if preferences is None:
        return
    settings = preferences.settings
    if not settings.show_header_button:
        return
    editor_space = context.space_data
    if editor_space is None:
        return
    state = _state(area.as_pointer())
    overlay = getattr(editor_space, "overlay", None)
    row = self.layout.row(align=True)
    row.active = overlay is not None and overlay.show_overlays
    row.operator(
        "nodemarks.toggle_overlay",
        text="",
        depress=state.enabled,
        icon_value=_node_mark_icon_id(),
    )


classes = (
    NODEMARKS_UL_saved_views,
    NODEMARKS_PT_panel,
    NODEMARKS_PT_saved_views,
    NODEMARKS_PT_view_details,
    NODEMARKS_PT_overlay,
    NODEMARKS_PT_appearance,
    NODEMARKS_PT_objects,
    NODEMARKS_PT_position,
    NODEMARKS_PT_size,
    NODEMARKS_PT_colors,
    NODEMARKS_PT_options,
)
