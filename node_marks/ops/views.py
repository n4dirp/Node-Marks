"""Provide the operators that save, restore, rename, sort, and delete views, plus the overlay toggle."""

from __future__ import annotations

import logging

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Context, Operator

from .. import __package__ as base_package
from ..core.helpers import (
    _get_visible_rect,
    _window_region,
    auto_label_enabled,
    get_addon_preferences,
    redraw_node_editors,
)
from ..core.state import _state, _window_operators, clear_all_scope_overrides
from ..core.views import (
    _all_views,
    _apply_view_rect,
    _capture_current_view,
    _create_framed_view,
    _default_sort_by,
    _expand_rect_to_viewport,
    _find_matching_position,
    _frame_all_rect,
    _full_index,
    _is_current_view,
    _is_orphan_view,
    _list_views,
    _listed_full_index,
    _matching_view_message,
    _overlay_search_options,
    _overlay_search_query,
    _scope_pair,
    _show_tree,
    _show_view_tree,
    _sort_positions,
    _tree_category_for_key,
    _tree_entries,
    _tree_is_storable,
    _tree_scene_filter,
    _tree_views,
    _update_view_from_region,
    _view_belongs,
    _view_is_listed,
    _view_target_rect,
)

logger = logging.getLogger(base_package)

# Saved-view list scopes, shared by the scope preference, the scope menu, and
# the set-scope operator: (value, label, description).
_SCOPE_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("TREE", "Current Tree", "Show only the views saved for the active node tree"),
    (
        "SUB_TYPE",
        "Current Sub-Type",
        "Show views from every tree sharing the active tree's owner type, geometry node modifier or tool, or tree type",
    ),
    ("SAME_TYPE", "Current Type", "Show views from every tree matching the editor's tree type"),
    ("ALL_TYPES", "All Trees", "Show every saved view regardless of node tree type"),
)

# Sort criteria for the sort dialog, shared by the operator's Sort By property:
# (value, label, description). The dialog defaults to the current scope's
# previous fixed ordering, see ``_default_sort_by``.
_SORT_BY_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("LABEL", "View Name", "Sort by view name, case-insensitive"),
    ("TREE", "Node Tree Name", "Sort by node tree name, then by view name"),
    ("TREE_TYPE", "Tree Type", "Sort by sub-type, then by node tree name, then by view name"),
)


def _node_editor_context(context):
    """Return (area, space, region, tree) for the context Node Editor, or (None, None, None, None)."""
    area = context.area
    if area is None or area.type != "NODE_EDITOR":
        return None, None, None, None
    space = area.spaces.active
    if space is None:
        return None, None, None, None
    return area, space, _window_region(area), getattr(space, "edit_tree", None)


def _view_matches_scope(context, tree, view) -> bool:
    """Return True when *view* is actionable under the current list scope.

    Delegates the scope rule to ``_view_is_listed`` so the operators agree
    with the sidebar list.
    """
    preferences = get_addon_preferences(context)
    if preferences is None:
        return False
    space = getattr(context, "space_data", None)
    scope, tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
    return _view_is_listed(view, scope, tree, tree_type)


def _active_view(context, scene, tree):
    """Return (index, view) for the sidebar selection, or (-1, None) when stale.

    The index refers to the whole scene collection.
    """
    preferences = get_addon_preferences(context)
    if preferences is None or scene is None:
        return -1, None
    views = _all_views(scene)
    index = preferences.settings.active_view_index
    if not 0 <= index < len(views):
        return -1, None
    view = views[index]
    if not _view_matches_scope(context, tree, view):
        return -1, None
    return index, view


def _reveal_view_button(context, area, space, view) -> None:
    """Ask the next overlay draw to scroll *view*'s button into view.

    A view the current scope does not list reveals nothing.
    """
    if area is None or view is None:
        return
    preferences = get_addon_preferences(context)
    scope, tree_type = _scope_pair(preferences, space, area)
    scene = getattr(context, "scene", None)
    tree = getattr(space, "edit_tree", None)
    compact = preferences is not None and bool(preferences.settings.use_compact_mode)
    query = _overlay_search_query(preferences, area.as_pointer() if area is not None else None, compact)
    case_sensitive, exact_match = _overlay_search_options(preferences, compact)
    views = _list_views(
        scene, tree, scope, tree_type, query, case_sensitive=case_sensitive, exact_match=exact_match
    )
    for position, candidate in enumerate(views):
        try:
            if candidate.as_pointer() == view.as_pointer():
                _state(area.as_pointer()).reveal_index = position
                return
        except (AttributeError, ReferenceError):
            continue


class NODEMARKS_OT_save_view(Operator):
    """Save the current editor view for this tree, stored on the scene."""

    bl_idname = "nodemarks.save_view"
    bl_label = "Save Current View"
    bl_description = "Save the current editor view for the active node tree"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a storable tree and a scene."""
        _area, _space, region, tree = _node_editor_context(context)
        return _tree_is_storable(tree) and region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Capture the current viewport as a new saved view, unless one already matches it."""
        area, space, region, tree = _node_editor_context(context)
        scene = context.scene
        if tree is None or scene is None:
            return {"CANCELLED"}
        tree_views = _tree_views(scene, tree)
        position = _find_matching_position(tree_views, _get_visible_rect(region), region)
        if position >= 0:
            # The viewport already frames a saved view: select it instead of duplicating.
            preferences = get_addon_preferences(context)
            if preferences is not None:
                preferences.settings.active_view_index = _full_index(scene, tree, position)
            _reveal_view_button(context, area, space, tree_views[position])
            self.report({"INFO"}, _matching_view_message(tree_views, position))
            redraw_node_editors()
            return {"CANCELLED"}
        view = _capture_current_view(scene, tree, region, auto_label_enabled(context))
        if view is None:
            return {"CANCELLED"}
        preferences = get_addon_preferences(context)
        if preferences is not None:
            preferences.settings.active_view_index = len(_all_views(scene)) - 1
            if preferences.settings.use_sort_on_save:
                # Sort on Save reorders the scope's views around the new one;
                # the helper keeps the selection on it at its sorted slot.
                _sort_listed_views(context, scene, tree, space, preferences.settings.sort_on_save_by)
        if area is not None:
            # Scroll this editor's strip to the new button when it overflows.
            _reveal_view_button(context, area, space, view)
            if preferences is not None and preferences.settings.use_rename_after_save:
                try:
                    with context.temp_override(area=area, region=region, space_data=space):
                        bpy.ops.nodemarks.rename_view("INVOKE_DEFAULT")
                except RuntimeError as error:
                    logger.debug("rename after save: %s", error)
        redraw_node_editors()
        return {"FINISHED"}


def _selected_tree_entries(sub_type: str, scene):
    """Return the (display name, tree) entries the sub-type key selects.

    An empty *sub_type* selects every tree of the scene filter; a
    ``kind:value`` key selects one tree category, e.g. ``OWNER:MATERIAL``.
    """
    filtered = _tree_scene_filter(scene)
    if not sub_type:
        return _tree_entries(filtered)
    kind, _separator, value = sub_type.partition(":")
    if not kind or not value:
        return ()
    entries, _start = _tree_category_for_key((kind, value), filtered)
    return entries


class NODEMARKS_OT_create_views(Operator):
    """Save a view framing every node of each node tree in a group."""

    bl_idname = "nodemarks.create_views"
    bl_label = "Create Saved Views"
    bl_description = "Save a view framing all nodes of each node tree in the group"
    bl_options = {"REGISTER", "UNDO"}

    sub_type: StringProperty(
        name="Sub-Type",
        description="Tree category key selecting the trees to save views for, or empty for every tree",
        default="",
    )

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a viewport and a scene."""
        _area, _space, region, _tree = _node_editor_context(context)
        return region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Create a framed view for each listed tree, skipping trees already framed."""
        _area, space, region, tree = _node_editor_context(context)
        scene = context.scene
        if region is None or scene is None:
            return {"CANCELLED"}
        entries = _selected_tree_entries(self.sub_type, scene)
        if not entries:
            self.report({"INFO"}, "No Node Trees Found")
            return {"CANCELLED"}
        created = 0
        for _name, node_tree in entries:
            rect = _frame_all_rect(node_tree, region)
            if rect is None:
                # An empty tree frames nothing.
                continue
            # The viewport aspect decides the restored rect, so the stored
            # framing grows to it before the match test and the capture.
            rect = _expand_rect_to_viewport(rect, region)
            if _find_matching_position(_tree_views(scene, node_tree), rect, region) >= 0:
                # A tree a view already frames needs no second copy.
                continue
            if _create_framed_view(scene, node_tree, region, rect) is not None:
                created += 1
        if created == 0:
            self.report({"INFO"}, "No New Views Created")
            return {"CANCELLED"}
        preferences = get_addon_preferences(context)
        if preferences is not None and preferences.settings.use_sort_on_save:
            _sort_listed_views(context, scene, tree, space, preferences.settings.sort_on_save_by)
        plural = "" if created == 1 else "s"
        self.report({"INFO"}, f"Created {created} saved view{plural}")
        redraw_node_editors()
        return {"FINISHED"}


def _restore_view(context, area, space, region, view) -> bool:
    """Move the editor onto *view*'s framing, switching to its tree when needed.

    Return False when the view's tree no longer exists or the viewport did
    not land on its rect. The switch animates through the window's modal
    operator when one is running and the view stays in the current tree,
    else the view lands instantly.
    """
    # Resolved before the switch: once the editor shows the view's tree,
    # every restore looks same-tree.
    same_tree = _view_belongs(view, getattr(space, "edit_tree", None))
    if not _show_view_tree(area, space, view, context):
        return False
    target = _view_target_rect(view, region)
    if target is None:
        return False
    window_ptr = context.window.as_pointer() if context.window else 0
    op = _window_operators.get(window_ptr)
    anim = getattr(op, "_anim", None) if op is not None else None
    if anim is not None and anim.try_start(context, area, space, region, target, same_tree):
        _reveal_view_button(context, area, space, view)
        return True
    if anim is not None:
        # Cancel any in-flight animation so its timer cannot step back
        # to the previous target over this instant restore.
        anim._stop_editor_animation(context)
    if not _apply_view_rect(context, area, space, region, target):
        return False
    # Redraw so the overlay re-highlights the restored view as current,
    # and scroll the strip to its button when it overflows.
    redraw_node_editors()
    _reveal_view_button(context, area, space, view)
    return True


def _cycled_position(current: int, count: int, delta: int) -> int:
    """Return the list position *delta* steps from *current*, wrapping around.

    A *current* outside the list (no framed or selected view) lands on the
    first position going forward and the last going backward. Returns -1
    when the list is empty.
    """
    if count <= 0:
        return -1
    if not 0 <= current < count:
        return 0 if delta >= 0 else count - 1
    return (current + delta) % count


def _restore_relative_view(context, delta: int) -> bool:
    """Restore the saved view *delta* list positions from the current framing.

    The step starts from the view the editor currently frames, falling back
    to the sidebar selection when no listed view is framed. Return False
    when there is nothing to restore or the restore did not land.
    """
    area, space, region, tree = _node_editor_context(context)
    scene = context.scene
    if area is None or space is None or region is None or tree is None or scene is None:
        return False
    preferences = get_addon_preferences(context)
    scope, tree_type = _scope_pair(preferences, space, area)
    views = _list_views(scene, tree, scope, tree_type)
    if not views:
        return False
    current = -1
    visible = _get_visible_rect(region)
    if visible is not None:
        for position, view in enumerate(views):
            if _is_current_view(view, region, tree, visible):
                current = position
                break
    if current < 0:
        # No listed view is framed (the editor was panned by hand): step
        # from the sidebar selection instead.
        index, selected = _active_view(context, scene, tree)
        if selected is not None:
            current = _listed_position(context, scene, tree, space, index)
    target = _cycled_position(current, len(views), delta)
    if target < 0 or not _restore_view(context, area, space, region, views[target]):
        return False
    _select_listed_position(preferences, scene, tree, scope, tree_type, target)
    logger.debug("relative restore %+d: %r", delta, views[target].label)
    return True


class NODEMARKS_OT_restore_view(Operator):
    """Restore the selected saved view in the editor viewport."""

    bl_idname = "nodemarks.restore_view"
    bl_label = "Restore View"
    bl_description = "Move the editor viewport to the selected saved view"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a selected saved view."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        return view is not None

    def execute(self, context: Context) -> set[str]:
        """Apply the selected view's framing, switching the editor to its tree when needed."""
        area, space, region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        if view is None or not _restore_view(context, area, space, region, view):
            return {"CANCELLED"}
        return {"FINISHED"}


class NODEMARKS_OT_restore_view_at(Operator):
    """Restore the saved view at *position* in the current list scope."""

    bl_idname = "nodemarks.restore_view_at"
    bl_label = "Restore View"
    bl_description = "Move the editor viewport to the saved view at this list position"
    bl_options = {"INTERNAL"}

    position: IntProperty(name="Position", default=-1)

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a scene."""
        _area, _space, region, tree = _node_editor_context(context)
        return tree is not None and region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Restore the listed view at *position* and select it in the list."""
        area, space, region, tree = _node_editor_context(context)
        scene = context.scene
        if area is None or space is None or region is None or tree is None or scene is None:
            return {"CANCELLED"}
        preferences = get_addon_preferences(context)
        scope, tree_type = _scope_pair(preferences, space, area)
        views = _list_views(scene, tree, scope, tree_type)
        if not 0 <= self.position < len(views):
            return {"CANCELLED"}
        if not _restore_view(context, area, space, region, views[self.position]):
            return {"CANCELLED"}
        _select_listed_position(preferences, scene, tree, scope, tree_type, self.position)
        return {"FINISHED"}


class NODEMARKS_OT_restore_next_view(Operator):
    """Restore the next saved view in the shown list, wrapping at the end."""

    bl_idname = "nodemarks.restore_next_view"
    bl_label = "Restore Next View"
    bl_description = "Move the editor viewport to the next saved view in the shown list"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a scene."""
        _area, _space, region, tree = _node_editor_context(context)
        return tree is not None and region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Restore the view after the currently framed (or selected) one."""
        return {"FINISHED"} if _restore_relative_view(context, 1) else {"CANCELLED"}


class NODEMARKS_OT_restore_previous_view(Operator):
    """Restore the previous saved view in the shown list, wrapping at the start."""

    bl_idname = "nodemarks.restore_previous_view"
    bl_label = "Restore Previous View"
    bl_description = "Move the editor viewport to the previous saved view in the shown list"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a scene."""
        _area, _space, region, tree = _node_editor_context(context)
        return tree is not None and region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Restore the view before the currently framed (or selected) one."""
        return {"FINISHED"} if _restore_relative_view(context, -1) else {"CANCELLED"}


class NODEMARKS_OT_update_view(Operator):
    """Overwrite the selected saved view with the current editor view."""

    bl_idname = "nodemarks.update_view"
    bl_label = "Update View"
    bl_description = "Overwrite the selected saved view with the current editor view"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose viewport shows the selected view's tree."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        return view is not None and _view_belongs(view, tree)

    def execute(self, context: Context) -> set[str]:
        """Store the current viewport center and zoom into the selected view."""
        _area, _space, region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        if view is None or not _view_belongs(view, tree) or not _update_view_from_region(view, region):
            return {"CANCELLED"}
        # Redraw so the overlay re-highlights the updated view as current.
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_rename_view(Operator):
    """Rename the selected saved view through a dialog."""

    bl_idname = "nodemarks.rename_view"
    bl_label = "Set Label"
    bl_description = "Rename the selected saved view"
    bl_options = {"REGISTER", "UNDO"}

    new_label: StringProperty(name="Label", default="")

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a selected view."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        return view is not None

    def invoke(self, context: Context, _event):
        """Pre-fill the dialog with the selected view's label and open it."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        if view is None:
            return {"CANCELLED"}
        self.new_label = view.label
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context: Context) -> None:
        """Draw the label text field; the dialog's OK button runs execute."""
        self.layout.prop(self, "new_label", text="Label")

    def execute(self, context: Context) -> set[str]:
        """Store the entered text as the selected view's label."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        if view is None:
            return {"CANCELLED"}
        view.label = self.new_label.strip()
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_delete_view(Operator):
    """Delete the selected saved view for this tree."""

    bl_idname = "nodemarks.delete_view"
    bl_label = "Delete View"
    bl_description = "Delete a saved view for the active node tree"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor with a selected saved view."""
        _area, _space, _region, tree = _node_editor_context(context)
        _index, view = _active_view(context, context.scene, tree)
        return view is not None

    def execute(self, context: Context) -> set[str]:
        """Remove the selected view and clamp the selection onto a neighbour."""
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        if tree is None or scene is None:
            return {"CANCELLED"}
        views = _all_views(scene)
        index = _active_view(context, scene, tree)[0]
        if not 0 <= index < len(views):
            return {"CANCELLED"}
        scene.node_marks.remove(index)
        _repair_active_index(context, scene, tree, space, index)
        redraw_node_editors()
        return {"FINISHED"}


def _listed_slots(context, scene, tree, space) -> list[int]:
    """Return the collection indices of the views listed under the current scope."""
    preferences = get_addon_preferences(context)
    if preferences is None or scene is None:
        return []
    scope, tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
    return [index for index, view in enumerate(_all_views(scene)) if _view_is_listed(view, scope, tree, tree_type)]


def _listed_position(context, scene, tree, space, index: int) -> int:
    """Return *index*'s position among the listed views, or -1 when unlisted."""
    slots = _listed_slots(context, scene, tree, space)
    return slots.index(index) if index in slots else -1


def _select_listed_position(preferences, scene, tree, scope, tree_type, position: int) -> None:
    """Point the sidebar selection at the listed view at *position*, when it maps to a slot.

    Only a landed restore moves the selection, so a failed switch leaves the
    previous selection untouched.
    """
    if preferences is None:
        return
    index = _listed_full_index(scene, tree, scope, tree_type, position)
    if index >= 0:
        preferences.settings.active_view_index = index


def _repair_active_index(context, scene, tree, space, preferred: int) -> None:
    """Clamp the selection onto a listed neighbour after views were removed.

    When *preferred* is not listed, the nearest listed view below it wins,
    else the first listed view, else 0.
    """
    preferences = get_addon_preferences(context)
    if preferences is None:
        return
    slots = _listed_slots(context, scene, tree, space)
    if not slots:
        preferences.settings.active_view_index = 0
        return
    if preferred in slots:
        preferences.settings.active_view_index = preferred
        return
    below = [slot for slot in slots if slot < preferred]
    preferences.settings.active_view_index = below[-1] if below else slots[0]


def _move_active_view(context, delta: int) -> set[str]:
    """Move the selected view *delta* rows in the shown list, keeping the selection.

    The move swaps with the adjacent *listed* view's collection slot;
    swapping with an unlisted neighbour would leave the shown order and
    the shortcut numbering unchanged.
    """
    _area, space, _region, tree = _node_editor_context(context)
    scene = context.scene
    index, view = _active_view(context, scene, tree)
    if view is None:
        return {"CANCELLED"}
    slots = _listed_slots(context, scene, tree, space)
    position = slots.index(index) if index in slots else -1
    target_position = position + delta
    if position < 0 or not 0 <= target_position < len(slots):
        return {"CANCELLED"}
    target = slots[target_position]
    try:
        scene.node_marks.move(index, target)
    except (RuntimeError, TypeError, ValueError):
        return {"CANCELLED"}
    preferences = get_addon_preferences(context)
    if preferences is not None:
        preferences.settings.active_view_index = target
    redraw_node_editors()
    return {"FINISHED"}


class NODEMARKS_OT_move_view_up(Operator):
    """Move the selected saved view one row up in the list."""

    bl_idname = "nodemarks.move_view_up"
    bl_label = "Move View Up"
    bl_description = "Move the selected saved view up in the list"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a selected view that is not already first in the shown list."""
        _area, space, _region, tree = _node_editor_context(context)
        index, view = _active_view(context, context.scene, tree)
        return view is not None and _listed_position(context, context.scene, tree, space, index) > 0

    def execute(self, context: Context) -> set[str]:
        """Move the selected view up one row."""
        return _move_active_view(context, -1)


class NODEMARKS_OT_move_view_down(Operator):
    """Move the selected saved view one row down in the list."""

    bl_idname = "nodemarks.move_view_down"
    bl_label = "Move View Down"
    bl_description = "Move the selected saved view down in the list"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a selected view that is not already last in the shown list."""
        _area, space, _region, tree = _node_editor_context(context)
        index, view = _active_view(context, context.scene, tree)
        if view is None:
            return False
        slots = _listed_slots(context, context.scene, tree, space)
        return index in slots and slots.index(index) < len(slots) - 1

    def execute(self, context: Context) -> set[str]:
        """Move the selected view down one row."""
        return _move_active_view(context, 1)


class NODEMARKS_OT_reorder_view(Operator):
    """Move the saved view at one list position to another in the shown list."""

    bl_idname = "nodemarks.reorder_view"
    bl_label = "Reorder View"
    bl_description = "Move the saved view to another position in the shown list"
    bl_options = {"REGISTER", "UNDO"}

    source: IntProperty(name="Source", default=-1)
    target: IntProperty(name="Target", default=-1)

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose scope lists at least two views."""
        _area, space, _region, tree = _node_editor_context(context)
        return tree is not None and len(_listed_slots(context, context.scene, tree, space)) > 1

    def execute(self, context: Context) -> set[str]:
        """Move the view from *source* to *target*, keeping the selection on it.

        The listed positions map to their collection slots first, so views
        the scope hides keep their places and the move is one undo step.
        """
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        preferences = get_addon_preferences(context)
        if tree is None or scene is None or preferences is None:
            return {"CANCELLED"}
        slots = _listed_slots(context, scene, tree, space)
        if not 0 <= self.source < len(slots) or not 0 <= self.target < len(slots) or self.source == self.target:
            return {"CANCELLED"}
        source_slot, target_slot = slots[self.source], slots[self.target]
        try:
            scene.node_marks.move(source_slot, target_slot)
        except (RuntimeError, TypeError, ValueError):
            return {"CANCELLED"}
        # Keep the moved view selected at its new slot.
        preferences.settings.active_view_index = target_slot
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_reorder_view_group(Operator):
    """Move a tree's run of saved views to another position in the shown list."""

    bl_idname = "nodemarks.reorder_view_group"
    bl_label = "Reorder View Group"
    bl_description = "Move a tree's saved views to another position in the shown list"
    bl_options = {"REGISTER", "UNDO"}

    source: IntProperty(name="Source", default=-1)
    length: IntProperty(name="Length", default=1, min=1)
    target: IntProperty(name="Target", default=-1)

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose scope lists at least two views."""
        _area, space, _region, tree = _node_editor_context(context)
        return tree is not None and len(_listed_slots(context, context.scene, tree, space)) > 1

    def execute(self, context: Context) -> set[str]:
        """Move the group from *source* to *target*, keeping the selection on its view.

        *target* is the position the group's first view lands at once the
        group is out of its own slot, so the block keeps its order inside.
        The listed positions map to their collection slots first, so views
        the scope hides keep their places and the move is one undo step.
        """
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        preferences = get_addon_preferences(context)
        if tree is None or scene is None or preferences is None:
            return {"CANCELLED"}
        slots = _listed_slots(context, scene, tree, space)
        count = len(slots)
        length = self.length
        if not 0 <= self.source < count or not 0 <= self.source + length <= count:
            return {"CANCELLED"}
        if not 0 <= self.target <= count - length or self.target == self.source:
            return {"CANCELLED"}
        # The group steps out of its run and re-enters at *target* among the
        # remaining views, so the order maps each new listed position back to
        # the listed position whose data lands there.
        remaining = [
            position for position in range(count) if position < self.source or position >= self.source + length
        ]
        order = remaining[: self.target] + list(range(self.source, self.source + length)) + remaining[self.target :]
        _apply_listed_order(context, scene, tree, space, order)
        return {"FINISHED"}


def _apply_listed_order(context, scene, tree, space, order: list[int]) -> None:
    """Rewrite the scope's listed views into *order* within the scene collection.

    *order* maps each new listed position to the listed position whose view
    data lands there. Views the scope hides keep their collection slots, so
    the shown order and the shortcut numbering change while the hidden views
    do not. The selection follows the selected view to its new slot.
    """
    preferences = get_addon_preferences(context)
    views = _all_views(scene)
    slots = _listed_slots(context, scene, tree, space)
    listed = [views[index] for index in slots]
    # Snapshot the data before writing: the collection items are live
    # references, so overwriting a slot would corrupt later reads of it.
    snapshot = [
        (
            view.tree_name,
            view.owner_type,
            view.owner_name,
            view.ref_hint,
            view.label,
            view.center_x,
            view.center_y,
            view.zoom,
        )
        for view in listed
    ]
    # Keep the selected view selected: track where it lands in the slots.
    _active_index, active_view = _active_view(context, scene, tree)
    new_active_index = -1
    if active_view is not None:
        try:
            active_ptr = active_view.as_pointer()
            active_position = next(
                (pos for pos, item in enumerate(listed) if item.as_pointer() == active_ptr),
                -1,
            )
        except (AttributeError, ReferenceError):
            active_position = -1
        if active_position >= 0:
            for new_position, old_position in enumerate(order):
                if old_position == active_position:
                    new_active_index = slots[new_position]
                    break
    for new_position, old_position in enumerate(order):
        tree_name, owner_type, owner_name, ref_hint, label, center_x, center_y, zoom = snapshot[old_position]
        item = views[slots[new_position]]
        item.tree_name = tree_name
        item.owner_type = owner_type
        item.owner_name = owner_name
        item.ref_hint = ref_hint
        item.label = label
        item.center_x = center_x
        item.center_y = center_y
        item.zoom = zoom
    if preferences is not None and new_active_index >= 0:
        preferences.settings.active_view_index = new_active_index
    redraw_node_editors()


def _sort_listed_views(context, scene, tree, space, sort_by: str | None = None, reverse_order: bool = False) -> bool:
    """Reorder the views listed in the current scope within the scene collection.

    Views the scope hides keep their collection slots, so the shown order and
    the shortcut numbering change while the hidden views do not. The selection
    stays on the selected view at its new slot. A *sort_by* of None uses the
    current scope's default ordering. Return True when the order changed; a
    scope listing fewer than two views or already sorted changes nothing.
    """
    preferences = get_addon_preferences(context)
    if scene is None or preferences is None:
        return False
    scope, _tree_type = _scope_pair(preferences, space, getattr(context, "area", None))
    views = _all_views(scene)
    slots = _listed_slots(context, scene, tree, space)
    listed = [views[index] for index in slots]
    if len(listed) < 2:
        return False
    # Sort the listed views and map each back to its slot; views outside
    # the scope keep their positions in the collection.
    resolved = _default_sort_by(scope) if sort_by is None else sort_by
    order = _sort_positions(listed, resolved, reverse_order)
    if order == list(range(len(listed))):
        return False
    _apply_listed_order(context, scene, tree, space, order)
    return True


class NODEMARKS_OT_sort_views(Operator):
    """Choose how to sort the saved views shown in the current list scope."""

    bl_idname = "nodemarks.sort_views"
    bl_label = "Sort Views"
    bl_description = "Choose how to sort the saved views in the current scope"
    bl_options = {"REGISTER", "UNDO"}

    sort_by: EnumProperty(
        name="Sort By",
        description="The criterion the listed views sort by",
        items=_SORT_BY_ITEMS,
        default="LABEL",
    )
    reverse_order: BoolProperty(
        name="Reverse Order",
        description="Reverse the sorted order",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose scope lists at least two views."""
        _area, space, _region, tree = _node_editor_context(context)
        return tree is not None and len(_listed_slots(context, context.scene, tree, space)) > 1

    def invoke(self, context: Context, _event):
        """Pre-fill the dialog with the current scope's ordering and open it."""
        area, space, _region, tree = _node_editor_context(context)
        preferences = get_addon_preferences(context)
        if tree is None or context.scene is None or preferences is None:
            return {"CANCELLED"}
        scope, _tree_type = _scope_pair(preferences, space, area)
        self.sort_by = _default_sort_by(scope)
        self.reverse_order = False
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context: Context) -> None:
        """Draw the sort criterion and direction; the dialog's OK button runs execute."""
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "sort_by")
        layout.prop(self, "reverse_order")

    def execute(self, context: Context) -> set[str]:
        """Reorder the scope's listed views by the chosen criterion, keeping the selection."""
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        if tree is None or scene is None:
            return {"CANCELLED"}
        return (
            {"FINISHED"}
            if _sort_listed_views(context, scene, tree, space, self.sort_by, self.reverse_order)
            else {"CANCELLED"}
        )


class NODEMARKS_OT_remove_all_views(Operator):
    """Remove every saved view listed in the current scope (asks for confirmation first)."""

    bl_idname = "nodemarks.remove_all_views"
    bl_label = "Remove All Views"
    bl_description = "Remove every saved view shown in the current scope"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose scope lists at least one view."""
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        if tree is None or scene is None:
            return False
        return len(_listed_slots(context, scene, tree, space)) > 0

    def invoke(self, context: Context, event):
        """Ask for confirmation before removing the listed views."""
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context: Context) -> set[str]:
        """Remove the scope's listed views from the scene and reset the selection."""
        _area, space, _region, tree = _node_editor_context(context)
        scene = context.scene
        if tree is None or scene is None:
            return {"CANCELLED"}
        for index in reversed(_listed_slots(context, scene, tree, space)):
            scene.node_marks.remove(index)
        _repair_active_index(context, scene, tree, space, 0)
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_remove_orphan_views(Operator):
    """Remove every saved view whose node tree no longer exists (asks for confirmation first)."""

    bl_idname = "nodemarks.remove_orphan_views"
    bl_label = "Remove Orphaned Views"
    bl_description = "Remove saved views whose node tree was deleted from this scene"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll for a scene holding at least one view whose tree no longer exists."""
        scene = context.scene
        return scene is not None and any(_is_orphan_view(view) for view in _all_views(scene))

    def invoke(self, context: Context, event):
        """Ask for confirmation before removing the orphaned views."""
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context: Context) -> set[str]:
        """Remove the scene's orphaned views, keeping the selection on its view."""
        scene = context.scene
        if scene is None:
            return {"CANCELLED"}
        _area, space, _region, tree = _node_editor_context(context)
        preferences = get_addon_preferences(context)
        # Track the selected view by pointer: removing items shifts the
        # collection indices below them.
        active_ptr = None
        if preferences is not None:
            views = _all_views(scene)
            index = preferences.settings.active_view_index
            if 0 <= index < len(views):
                try:
                    active_ptr = views[index].as_pointer()
                except (AttributeError, ReferenceError):
                    active_ptr = None
        removed = 0
        for index in range(len(scene.node_marks) - 1, -1, -1):
            if _is_orphan_view(scene.node_marks[index]):
                scene.node_marks.remove(index)
                removed += 1
        if removed == 0:
            return {"CANCELLED"}
        if preferences is not None:
            new_index = -1
            if active_ptr is not None:
                try:
                    new_index = next(
                        (pos for pos, view in enumerate(scene.node_marks) if view.as_pointer() == active_ptr),
                        -1,
                    )
                except (AttributeError, ReferenceError):
                    new_index = -1
            if new_index >= 0:
                preferences.settings.active_view_index = new_index
            else:
                _repair_active_index(context, scene, tree, space, 0)
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_purge_all_views(Operator):
    """Remove every saved view from all scenes (asks for confirmation first)."""

    bl_idname = "nodemarks.purge_all_views"
    bl_label = "Purge All Views"
    bl_description = "Remove every saved view from all scenes"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Poll when any scene still holds a saved view."""
        return any(len(scene.node_marks) > 0 for scene in bpy.data.scenes)

    def invoke(self, context, event):
        """Ask for confirmation before purging every saved view."""
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        """Clear the saved views of every scene and reset the selection."""
        for scene in bpy.data.scenes:
            scene.node_marks.clear()
        _repair_active_index(context, context.scene, None, None, 0)
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_set_scope(Operator):
    """Switch the saved-view list scope shown by the overlay and sidebar."""

    bl_idname = "nodemarks.set_scope"
    bl_label = "Set Scope"
    bl_description = "Switch which saved views the list shows"
    bl_options = {"INTERNAL"}

    scope: EnumProperty(name="Scope", items=_SCOPE_ITEMS)

    def execute(self, context: Context) -> set[str]:
        """Set the scope for this editor, or for every editor when Apply to All Editors is on."""
        preferences = get_addon_preferences(context)
        if preferences is None:
            return {"CANCELLED"}
        settings = preferences.settings
        if settings.scope_apply_global:
            # Apply to every editor: the pick becomes the default and any scope
            # an editor set for itself is cleared so it follows the new default.
            cleared = clear_all_scope_overrides()
            if settings.view_scope == self.scope and cleared == 0:
                return {"CANCELLED"}
            settings.view_scope = self.scope
            logger.debug("scope menu: applied %s to all editors, cleared %d override(s)", self.scope, cleared)
            redraw_node_editors()
            return {"FINISHED"}
        area = context.area
        if area is None or area.type != "NODE_EDITOR":
            return {"CANCELLED"}
        scope, _tree_type = _scope_pair(preferences, area.spaces.active, area)
        if scope == self.scope:
            return {"CANCELLED"}
        _state(area.as_pointer()).scope = self.scope
        logger.debug("scope menu: switched editor to %s", self.scope)
        area.tag_redraw()
        return {"FINISHED"}


class NODEMARKS_OT_show_tree(Operator):
    """Switch the Node Editor to a node tree."""

    bl_idname = "nodemarks.show_tree"
    bl_label = "Show Node Tree"
    bl_description = "Switch the editor to this node tree"
    bl_options = {"INTERNAL"}

    position: IntProperty(name="Position", default=-1)

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor."""
        _area, space, _region, _tree = _node_editor_context(context)
        return space is not None

    def execute(self, context: Context) -> set[str]:
        """Point the editor at the listed tree and redraw when the switch lands."""
        area, space, _region, _tree = _node_editor_context(context)
        entries = _tree_entries(_tree_scene_filter(context.scene))
        if space is None or not 0 <= self.position < len(entries):
            return {"CANCELLED"}
        if not _show_tree(area, space, entries[self.position][1], context):
            return {"CANCELLED"}
        logger.debug("show tree: %s", entries[self.position][1].name)
        redraw_node_editors()
        return {"FINISHED"}


class NODEMARKS_OT_toggle_overlay(Operator):
    """Show or hide the saved-view overlay buttons in the Node Editor."""

    bl_idname = "nodemarks.toggle_overlay"
    bl_label = "Toggle Overlay"
    bl_description = "Show or hide the saved-view buttons in the Node Editor"
    bl_options = {"INTERNAL"}

    def execute(self, context: Context) -> set[str]:
        """Flip the overlay for the editor that raised the operator and redraw it."""
        area = context.area
        if area is None:
            return {"CANCELLED"}
        state = _state(area.as_pointer())
        state.enabled = not state.enabled
        if not state.enabled:
            # A hidden overlay must not keep dragging an invisible panel.
            state.clear_drag()
        area.tag_redraw()
        return {"FINISHED"}


# Row-number event types for the save/restore shortcut positions, in order.
_SHORTCUT_NUMBER_KEYS: tuple[str, ...] = (
    "ONE",
    "TWO",
    "THREE",
    "FOUR",
    "FIVE",
    "SIX",
    "SEVEN",
    "EIGHT",
    "NINE",
)


def _view_shortcut_items(keymap) -> dict[int, object]:
    """Return the ``nodemarks.view_shortcut`` items in *keymap*, keyed by number."""
    items: dict[int, object] = {}
    if keymap is None:
        return items
    for item in keymap.keymap_items:
        if item.idname != "nodemarks.view_shortcut":
            continue
        number = getattr(item.properties, "number", None)
        if number is not None:
            items[number] = item
    return items


# Extra default Node Editor bindings beyond the numbered shortcuts, matched
# with Ctrl+Alt: (idname, event type). The comma/period pair is unused by
# Blender's default keyconfig (checked against the default Node Editor and
# Window keymaps), so it steers clear of the period-comma bindings Blender
# ships elsewhere.
_EXTRA_KEYMAP_BINDINGS: tuple[tuple[str, str], ...] = (
    ("nodemarks.toggle_overlay", "Q"),
    ("nodemarks.restore_previous_view", "COMMA"),
    ("nodemarks.restore_next_view", "PERIOD"),
)


def _extra_keymap_items(keymap) -> dict[tuple[str, str], object]:
    """Return the extra default Node Marks bindings in *keymap*, keyed by (idname, event type)."""
    items: dict[tuple[str, str], object] = {}
    if keymap is None:
        return items
    for item in keymap.keymap_items:
        key = (item.idname, item.type)
        if key in _EXTRA_KEYMAP_BINDINGS:
            items[key] = item
    return items


def _add_binding(keymap, idname: str, key_type: str, number: int | None = None):
    """Create one Ctrl+Alt Node Editor binding for *idname* and track it for cleanup.

    *number* sets the shortcut position property for the save/restore operator.
    """
    from .. import addon_keymap_bindings

    item = keymap.keymap_items.new(idname, type=key_type, value="PRESS", ctrl=True, alt=True)
    if number is not None:
        item.properties["number"] = number
    addon_keymap_bindings.append((keymap, item))


class NODEMARKS_OT_view_shortcut(Operator):
    """Restore the saved view at this shortcut's list position, or save the current view."""

    bl_idname = "nodemarks.view_shortcut"
    bl_label = "Save/Restore View"
    bl_description = (
        "Restore the saved view at this shortcut's list position, or save the current view at the first unused position"
    )
    bl_options = {"INTERNAL"}

    number: IntProperty(name="Number", default=1, min=1, max=len(_SHORTCUT_NUMBER_KEYS))

    @classmethod
    def poll(cls, context):
        """Poll for a Node Editor whose viewport can be saved or restored."""
        _area, _space, region, tree = _node_editor_context(context)
        return tree is not None and region is not None and context.scene is not None

    def execute(self, context: Context) -> set[str]:
        """Restore position *number*, or save there when it is the first unused position."""
        area, space, region, tree = _node_editor_context(context)
        scene = context.scene
        if area is None or space is None or region is None or tree is None or scene is None:
            return {"CANCELLED"}
        preferences = get_addon_preferences(context)
        scope, tree_type = _scope_pair(preferences, space, area)
        views = _list_views(scene, tree, scope, tree_type)
        if self.number <= len(views):
            view = views[self.number - 1]
            # _restore_view switches trees itself and resolves same-tree
            # before the switch, so a cross-tree restore lands instantly
            # instead of animating through unrelated tree coordinates.
            if not _restore_view(context, area, space, region, view):
                return {"CANCELLED"}
            _select_listed_position(preferences, scene, tree, scope, tree_type, self.number - 1)
            logger.debug("shortcut %d: restored %r", self.number, view.label)
            return {"FINISHED"}
        if self.number == len(views) + 1:
            # Delegate to the sidebar Save operator so both paths share one
            # behavior: dedup select-and-reveal, list selection, Rename
            # After Save, and the undo step.
            try:
                with context.temp_override(area=area, region=region, space_data=space):
                    result = bpy.ops.nodemarks.save_view()
            except RuntimeError as error:
                logger.debug("shortcut %d: save_view failed: %s", self.number, error)
                return {"CANCELLED"}
            if "FINISHED" in result:
                logger.debug("shortcut %d: saved current view", self.number)
                return {"FINISHED"}
            logger.debug("shortcut %d: skipped, current view already saved", self.number)
            return {"CANCELLED"}
        logger.debug("shortcut %d: no view at this position", self.number)
        return {"CANCELLED"}


class NODEMARKS_OT_restore_keymap(Operator):
    """Restore the default Node Marks shortcut bindings."""

    bl_idname = "nodemarks.restore_keymap"
    bl_label = "Restore Default Shortcuts"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        """Return True when any default Node Marks binding is missing from the add-on keyconfig."""
        window_manager = context.window_manager
        addon_keyconfig = window_manager.keyconfigs.addon if window_manager else None
        if not addon_keyconfig:
            return False
        keymap = addon_keyconfig.keymaps.get("Node Editor")
        items = _view_shortcut_items(keymap)
        if any(number not in items for number in range(1, len(_SHORTCUT_NUMBER_KEYS) + 1)):
            return True
        extra = _extra_keymap_items(keymap)
        return any(key not in extra for key in _EXTRA_KEYMAP_BINDINGS)

    def execute(self, context: Context) -> set[str]:
        """Re-add any missing default bindings to the add-on keyconfig."""
        window_manager = context.window_manager
        addon_keyconfig = window_manager.keyconfigs.addon if window_manager else None
        if not addon_keyconfig:
            return {"CANCELLED"}
        keymap = addon_keyconfig.keymaps.get("Node Editor")
        if keymap is None:
            keymap = addon_keyconfig.keymaps.new(name="Node Editor", space_type="NODE_EDITOR")
        existing = _view_shortcut_items(keymap)
        for number, key_type in enumerate(_SHORTCUT_NUMBER_KEYS, start=1):
            if number in existing:
                continue
            _add_binding(keymap, "nodemarks.view_shortcut", key_type, number)
        existing_extra = _extra_keymap_items(keymap)
        for idname, key_type in _EXTRA_KEYMAP_BINDINGS:
            if (idname, key_type) in existing_extra:
                continue
            _add_binding(keymap, idname, key_type)
        return {"FINISHED"}


classes = (
    NODEMARKS_OT_save_view,
    NODEMARKS_OT_create_views,
    NODEMARKS_OT_restore_view,
    NODEMARKS_OT_restore_view_at,
    NODEMARKS_OT_restore_next_view,
    NODEMARKS_OT_restore_previous_view,
    NODEMARKS_OT_update_view,
    NODEMARKS_OT_rename_view,
    NODEMARKS_OT_delete_view,
    NODEMARKS_OT_move_view_up,
    NODEMARKS_OT_move_view_down,
    NODEMARKS_OT_reorder_view,
    NODEMARKS_OT_reorder_view_group,
    NODEMARKS_OT_sort_views,
    NODEMARKS_OT_remove_all_views,
    NODEMARKS_OT_remove_orphan_views,
    NODEMARKS_OT_purge_all_views,
    NODEMARKS_OT_set_scope,
    NODEMARKS_OT_show_tree,
    NODEMARKS_OT_toggle_overlay,
    NODEMARKS_OT_view_shortcut,
    NODEMARKS_OT_restore_keymap,
)
