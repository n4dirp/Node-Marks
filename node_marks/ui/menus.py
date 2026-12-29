"""Provide the Node Marks menus: the overlay button context menu, the compact
mode view-list menu, the scope switch menu, and the sidebar view-actions menu."""

from __future__ import annotations

from bpy.types import Menu

from ..core.helpers import _window_region, get_addon_preferences
from ..core.views import (
    _display_label,
    _is_current_view,
    _list_views,
    _scope_pair,
    _tree_categories,
    _tree_category_for_key,
    _tree_scene_filter,
    _view_category_icon,
    _view_subtype,
    _view_tree_label,
)
from ..ops.views import _SCOPE_ITEMS, _SHORTCUT_NUMBER_KEYS


def _count_label(label: str, count: int, show_counts: bool) -> str:
    """Return *label* with a ``(count)`` suffix when *show_counts* is on."""
    return f"{label} ({count})" if show_counts else label


class NODEMARKS_MT_actions_menu(Menu):
    bl_label = "Saved View"

    def draw(self, context):
        """Draw the active view's name, then its update, rename, reorder, and remove actions."""
        layout = self.layout

        layout.operator("nodemarks.update_view", text="Update View", icon="FILE_REFRESH")
        layout.separator()
        sub = layout.row()
        sub.operator_context = "INVOKE_DEFAULT"
        sub.operator("nodemarks.rename_view", text="Rename View", icon="GREASEPENCIL")
        layout.separator()
        layout.operator("nodemarks.sort_views", text="Sort All Views...", icon="SORTALPHA")
        layout.separator()
        layout.operator("nodemarks.delete_view", text="Remove View", icon="REMOVE")


class NODEMARKS_MT_view_list(Menu):
    """List the saved views of the current scope; picking one restores it."""

    bl_label = "Saved Views"

    def draw(self, context):
        """Draw one entry per listed view; each restores its view when picked."""
        layout = self.layout
        scene = context.scene
        space = getattr(context, "space_data", None)
        tree = getattr(space, "edit_tree", None) if space is not None else None
        preferences = get_addon_preferences(context)
        scope, tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
        views = _list_views(scene, tree, scope, tree_type)
        if not views:
            layout.label(text="No Saved Views", icon="INFO")
            return
        region = _window_region(getattr(context, "area", None))
        previous_tree = None
        for position, view in enumerate(views):
            if scope in ("SUB_TYPE", "SAME_TYPE", "ALL_TYPES"):
                # Global scopes mix trees: name each tree once as a heading
                # over its run of views, so the item labels stay short
                # enough to scan. The heading carries the sub-type icon the
                # tree explorer menu uses, instead of a text type prefix.
                tree_label = _view_tree_label(view)
                heading = (_view_subtype(view), tree_label)
                if heading != previous_tree:
                    if previous_tree is not None:
                        layout.separator()
                    layout.label(text=tree_label, icon=_view_category_icon(view))
                    previous_tree = heading
            label = _display_label(view, position, len(views))
            # The eye icon marks the view the editor currently frames
            icon_id = "RADIOBUT_ON" if (space is not None and _is_current_view(view, region, tree)) else "BLANK1"
            if position < len(_SHORTCUT_NUMBER_KEYS):
                # Call the shortcut operator with its keymap property, so
                # Blender draws the bound chord as the item suffix itself
                # (and follows rebinds).
                item = layout.operator("nodemarks.view_shortcut", text=label, icon=icon_id)
                item.number = position + 1
            else:
                item = layout.operator("nodemarks.restore_view_at", text=label, icon=icon_id)
                item.position = position


class NODEMARKS_MT_scope_menu(Menu):
    """List the saved-view scopes; picking one switches the list to it."""

    bl_label = "Views Scope"

    def draw(self, context):
        """Draw one entry per scope; the active scope carries the checkmark."""
        layout = self.layout
        space = getattr(context, "space_data", None)
        preferences = get_addon_preferences(context)
        settings = preferences.settings if preferences is not None else None
        scope, tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
        show_counts = settings.show_menu_counts if settings is not None else False
        tree = getattr(space, "edit_tree", None) if space is not None else None

        for value, label, _description in _SCOPE_ITEMS:
            count = len(_list_views(context.scene, tree, value, tree_type)) if show_counts else 0
            item = layout.operator(
                "nodemarks.set_scope",
                text=_count_label(label, count, show_counts),
                icon="RADIOBUT_ON" if value == scope else "RADIOBUT_OFF",
            )
            item.scope = value

        if settings is not None:
            # The target decides where the picks below land: this editor's own
            # scope, or the global default every editor without one follows.
            layout.separator()
            layout.prop(settings, "scope_apply_global", text="Apply to All Editors", toggle=True)


class NODEMARKS_MT_view_actions(Menu):
    bl_label = "View Actions"

    def draw(self, context):
        """Draw sort and removal actions for the shown views; each operator polls for its scope."""
        layout = self.layout

        layout.operator("nodemarks.sort_views", text="Sort All Views...", icon="SORTALPHA")
        layout.separator()
        layout.operator("nodemarks.remove_all_views", text="Remove All Listed Views", icon="REMOVE")
        layout.operator("nodemarks.remove_orphan_views", text="Remove Orphaned Views")
        layout.separator()
        layout.operator("nodemarks.purge_all_views", text="Purge All Views", icon="TRASH")


class NODEMARKS_MT_create_views(Menu):
    """List the file's node-tree groups; picking one saves a framed view of each."""

    bl_label = "Create Saved Views"

    def draw(self, context):
        """Draw one entry per tree group, plus an entry covering every tree."""
        layout = self.layout
        preferences = get_addon_preferences(context)
        settings = preferences.settings if preferences is not None else None
        show_counts = settings.show_menu_counts if settings is not None else False
        categories = _tree_categories(_tree_scene_filter(context.scene))

        sub = layout.row()
        sub.active = False
        sub.label(text="Create Saved Views:")
        layout.separator()

        if not categories:
            layout.label(text="No Node Trees", icon="INFO")
            return
        total = sum(len(entries) for _sub_type, _tree_type, _label, _icon, entries, _start in categories)
        item = layout.operator("nodemarks.create_views", text=_count_label("All Node Trees", total, show_counts))
        item.sub_type = ""
        layout.separator()
        for sub_type, _tree_type, label, _icon, entries, _start in categories:
            item = layout.operator("nodemarks.create_views", text=_count_label(label, len(entries), show_counts))
            item.sub_type = f"{sub_type[0]}:{sub_type[1]}"


def _draw_tree_entries(context, layout, entries, start_position):
    """Draw one operator per tree in *entries*.

    *start_position* is the index of the first entry in the flat tree list, so
    each operator's position matches the show_tree operator's lookup. The tree
    the editor currently shows carries the radio icon; the other items carry a
    blank icon so their text stays aligned — the category's icon belongs to its
    menu button or label.
    """
    space = getattr(context, "space_data", None)
    current = getattr(space, "edit_tree", None) if space is not None else None
    current_ptr = None
    if current is not None:
        try:
            current_ptr = current.as_pointer()
        except (AttributeError, ReferenceError):
            current_ptr = None
    for index, (name, tree) in enumerate(entries):
        try:
            is_current = current_ptr is not None and tree.as_pointer() == current_ptr
        except (AttributeError, ReferenceError):
            is_current = False
        icon = "RADIOBUT_ON" if is_current else "BLANK1"
        item = layout.operator("nodemarks.show_tree", text=name, icon=icon)
        item.position = start_position + index


class _TreeCategoryMenu(Menu):
    """Provide a base submenu listing one node-tree category's trees.

    Subclasses set ``_category_key`` to the sub-type they list; the tree menu
    opens one subclass per category present in the file.
    """

    _category_key = None

    def draw(self, context):
        """Draw the category's trees; picking one switches the editor to it."""
        entries, start = _tree_category_for_key(self._category_key, _tree_scene_filter(context.scene))
        _draw_tree_entries(context, self.layout, entries, start)


class NODEMARKS_MT_material_trees(_TreeCategoryMenu):
    """List the file's material node trees; picking one switches the editor to it."""

    bl_label = "Materials"
    _category_key = ("OWNER", "MATERIAL")


class NODEMARKS_MT_world_trees(_TreeCategoryMenu):
    """List the file's world node trees; picking one switches the editor to it."""

    bl_label = "Worlds"
    _category_key = ("OWNER", "WORLD")


class NODEMARKS_MT_light_trees(_TreeCategoryMenu):
    """List the file's light node trees; picking one switches the editor to it."""

    bl_label = "Lights"
    _category_key = ("OWNER", "LIGHT")


class NODEMARKS_MT_shader_trees(_TreeCategoryMenu):
    """List the file's standalone shader node trees; picking one switches the editor to it."""

    bl_label = "Shader"
    _category_key = ("TREE", "ShaderNodeTree")


class NODEMARKS_MT_geometry_trees(_TreeCategoryMenu):
    """List the file's geometry node trees; picking one switches the editor to it."""

    bl_label = "Geometry"
    _category_key = ("TREE", "GeometryNodeTree")


class NODEMARKS_MT_geometry_modifier_trees(_TreeCategoryMenu):
    """List the file's geometry node modifier trees; picking one switches the editor to it."""

    bl_label = "Modifiers"
    _category_key = ("GEOMETRY", "MODIFIER")


class NODEMARKS_MT_geometry_tool_trees(_TreeCategoryMenu):
    """List the file's geometry node tool trees; picking one switches the editor to it."""

    bl_label = "Tools"
    _category_key = ("GEOMETRY", "TOOL")


class NODEMARKS_MT_compositor_trees(_TreeCategoryMenu):
    """List the file's compositor node trees; picking one switches the editor to it."""

    bl_label = "Compositor"
    _category_key = ("TREE", "CompositorNodeTree")


class NODEMARKS_MT_texture_trees(_TreeCategoryMenu):
    """List the file's texture node trees; picking one switches the editor to it."""

    bl_label = "Texture"
    _category_key = ("TREE", "TextureNodeTree")


# Submenu class name for each tree sub-type key; the tree menu opens one per category.
_CATEGORY_SUBMENUS = {
    ("OWNER", "MATERIAL"): "NODEMARKS_MT_material_trees",
    ("OWNER", "WORLD"): "NODEMARKS_MT_world_trees",
    ("OWNER", "LIGHT"): "NODEMARKS_MT_light_trees",
    ("TREE", "ShaderNodeTree"): "NODEMARKS_MT_shader_trees",
    ("GEOMETRY", "MODIFIER"): "NODEMARKS_MT_geometry_modifier_trees",
    ("GEOMETRY", "TOOL"): "NODEMARKS_MT_geometry_tool_trees",
    ("TREE", "GeometryNodeTree"): "NODEMARKS_MT_geometry_trees",
    ("TREE", "CompositorNodeTree"): "NODEMARKS_MT_compositor_trees",
    ("TREE", "TextureNodeTree"): "NODEMARKS_MT_texture_trees",
}


class NODEMARKS_MT_tree_settings(Menu):
    """Provide settings for the node-tree menu."""

    bl_label = "Settings"

    def draw(self, context):
        """Draw the node-tree menu settings."""
        preferences = get_addon_preferences(context)
        settings = preferences.settings if preferences is not None else None
        if settings is None:
            return
        layout = self.layout
        layout.prop(settings, "all_tree_scenes", text="Trees from All Scenes", toggle=True)
        layout.prop(settings, "use_tree_submenus", text="Group into Submenus", toggle=True)


class NODEMARKS_MT_tree_menu(Menu):
    """List every node tree in the file; picking one switches the editor to it."""

    bl_label = "Node Trees"

    def draw(self, context):
        """Draw one entry per tree, or a submenu per category when there are several.

        A single category lists its trees directly; several categories each get
        a submenu labelled with the category, unless the Tree Submenus setting
        is off and every category lists inline. Submenus of the same tree type
        stay together, with a divider between tree types. The All Tree Scenes
        and Tree Submenus toggles close the menu and narrow or reshape its list.
        """
        layout = self.layout
        preferences = get_addon_preferences(context)
        settings = preferences.settings if preferences is not None else None
        use_submenus = settings.use_tree_submenus if settings is not None else True
        show_counts = settings.show_menu_counts if settings is not None else False
        categories = _tree_categories(_tree_scene_filter(context.scene))
        if not categories:
            layout.label(text="No Node Trees", icon="INFO")
            return
        if len(categories) == 1 or not use_submenus:
            # One category, or submenus off: list every category inline, with the
            # category icon on its label as the header.
            for _sub_type, _tree_type, label, icon, entries, start in categories:
                if start > 0:
                    layout.separator()
                layout.label(text=_count_label(label, len(entries), show_counts), icon=icon)
                _draw_tree_entries(context, layout, entries, start)
        else:
            # Several categories: a submenu per category, so the top level stays short.
            # A separator marks each change of tree type, keeping one type's sub-types together.
            previous_tree_type = None
            for sub_type, tree_type, label, icon, entries, start in categories:
                submenu_name = _CATEGORY_SUBMENUS.get(sub_type)
                if submenu_name is not None:
                    if previous_tree_type is not None and tree_type != previous_tree_type:
                        layout.separator()
                    layout.menu(submenu_name, text=_count_label(label, len(entries), show_counts), icon=icon)
                else:
                    # A category without a submenu class: list it inline, with the
                    # icon on the label as its header.
                    if start > 0:
                        layout.separator()
                    layout.label(text=_count_label(label, len(entries), show_counts), icon=icon)
                    _draw_tree_entries(context, layout, entries, start)
                previous_tree_type = tree_type
        if settings is not None:
            layout.separator()
            layout.menu("NODEMARKS_MT_tree_settings", text="Settings")


classes = (
    NODEMARKS_MT_actions_menu,
    NODEMARKS_MT_view_list,
    NODEMARKS_MT_scope_menu,
    NODEMARKS_MT_view_actions,
    NODEMARKS_MT_create_views,
    NODEMARKS_MT_material_trees,
    NODEMARKS_MT_world_trees,
    NODEMARKS_MT_light_trees,
    NODEMARKS_MT_shader_trees,
    NODEMARKS_MT_geometry_trees,
    NODEMARKS_MT_geometry_modifier_trees,
    NODEMARKS_MT_geometry_tool_trees,
    NODEMARKS_MT_compositor_trees,
    NODEMARKS_MT_texture_trees,
    NODEMARKS_MT_tree_settings,
    NODEMARKS_MT_tree_menu,
)
