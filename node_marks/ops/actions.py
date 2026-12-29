"""Provide saved-view actions for the overlay interaction framework.

The modal operator routes events; this dispatcher keeps menu, view, and
reorder actions separate from event dispatch.
"""

from __future__ import annotations

import logging

import bpy

from .. import __package__ as base_package
from ..core.buttons import _group_insertion_index, _insertion_index
from ..core.helpers import _get_visible_rect, _get_widget_scale, get_addon_preferences
from ..core.overlay import HitKind, _hit_test, _published_frame, _rect_contains
from ..core.views import (
    _apply_view_rect,
    _find_framed_position,
    _frame_all_rect,
    _list_views,
    _listed_full_index,
    _overlay_search_options,
    _overlay_search_query,
    _scope_pair,
    _show_view_tree,
    _view_belongs,
    _view_target_rect,
)

logger = logging.getLogger(base_package)


def _call_editor_op(context, area, space, region, invoke, action: str) -> None:
    """Run *invoke* under this editor's context override, logging failures under *action*."""
    try:
        with context.temp_override(area=area, region=region, space_data=space):
            invoke()
    except RuntimeError as error:
        logger.debug("%s: %s", action, error)


class OverlayActionDispatcher:
    """Dispatch overlay commands with explicit gesture controllers."""

    __slots__ = ("_anim", "_reorder", "_scroll")

    def __init__(self, animation, reorder, scroll) -> None:
        """Initialize actions with the controllers owned by the modal operator."""
        self._anim = animation
        self._reorder = reorder
        self._scroll = scroll

    def _select_listed_view(self, context, area, space, tree, position: int) -> bool:
        """Select the view at listed *position* in the sidebar collection.

        *position* indexes the listed views, so map through
        ``_listed_full_index`` before touching the scene collection. Returns
        False when it names no listed view.
        """
        case_sensitive, exact_match = self._search_options(context)
        index = _listed_full_index(
            context.scene,
            tree,
            *self._scope(context, space, area),
            position,
            self._query(context, area),
            case_sensitive=case_sensitive,
            exact_match=exact_match,
        )
        if index < 0:
            return False
        preferences = get_addon_preferences(context)
        if preferences is not None:
            preferences.settings.active_view_index = index
        return True

    def _select_framed_view(self, context, area, space, region, tree, state) -> None:
        """Select the listed view the editor frames, when one is framed.

        Used before the actions menu opens so its actions apply to the
        framed view rather than an unrelated sidebar selection. While a
        switch animation runs, the animation's target rect decides.
        """
        case_sensitive, exact_match = self._search_options(context)
        views = _list_views(
            context.scene,
            tree,
            *self._scope(context, space, area),
            self._query(context, area),
            case_sensitive=case_sensitive,
            exact_match=exact_match,
        )
        visible = state.anim_target_rect if state.view_animating else _get_visible_rect(region)
        position = _find_framed_position(views, region, tree, visible)
        if position >= 0:
            self._select_listed_view(context, area, space, tree, position)

    def _open_actions_menu(self, context, area, space, region, tree, position: int) -> None:
        """Select the view at *position* in the overlay row and open its menu."""
        if not self._select_listed_view(context, area, space, tree, position):
            return
        self._open_menu(context, area, space, region, "NODEMARKS_MT_actions_menu", "actions")

    def _open_menu(self, context, area, space, region, name: str, action: str) -> None:
        """Open menu *name* for this editor, logging failures under *action*."""
        _call_editor_op(context, area, space, region, lambda: bpy.ops.wm.call_menu(name=name), f"{action} menu")

    def _run_rename_view(self, context, area, space, region, tree, position: int) -> None:
        """Select the view at *position* in the overlay row and rename it."""
        if not self._select_listed_view(context, area, space, tree, position):
            return
        _call_editor_op(
            context, area, space, region, lambda: bpy.ops.nodemarks.rename_view("INVOKE_DEFAULT"), "rename view"
        )

    def _run_delete_view(self, context, area, space, region, tree, position: int) -> None:
        """Select the view at *position* in the overlay row and delete it."""
        if not self._select_listed_view(context, area, space, tree, position):
            return
        _call_editor_op(context, area, space, region, lambda: bpy.ops.nodemarks.delete_view(), "delete view")

    def _run_save_view(self, context, area, space, region) -> None:
        """Run the sidebar Save Current View operator for this editor."""
        _call_editor_op(context, area, space, region, lambda: bpy.ops.nodemarks.save_view(), "save_view button")

    def _toggle_compact_mode(self, context) -> None:
        """Flip Compact Mode in the settings the toggle button names."""
        preferences = get_addon_preferences(context)
        if preferences is not None:
            settings = preferences.settings
            settings.use_compact_mode = not settings.use_compact_mode

    def _unpin_tree(self, context, area, space, region) -> None:
        """Unpin the editor's tree via the tree chip's pin button."""
        if space is not None and getattr(space, "pin", False):
            space.pin = False

    def _focus_tree(self, context, area, space, region, tree) -> None:
        """Frame every node of the tree the editor shows, eased like a restore.

        The tree-name card's release click lands here: the editor already
        shows the card's tree, so the sweep stays same-tree and animates when
        animations are on. An empty tree frames nothing, like the operator.
        """
        if tree is None:
            return
        rect = _frame_all_rect(tree, region)
        if rect is not None:
            self._switch_to_view(context, area, space, region, rect, same_tree=True)

    def _focus_group_tree(self, context, area, space, region, position: int) -> None:
        """Show the tree a grouped scope's tree card names and frame its nodes.

        A plain click on the tree card focuses the tree: the editor switches
        to it, then frames every node of it. The sweep animates only when the
        focus stays within the tree the editor already shows; a cross-tree
        focus lands instantly, since rects from different trees share no
        meaningful sweep.
        """
        case_sensitive, exact_match = self._search_options(context)
        views = _list_views(
            context.scene,
            getattr(space, "edit_tree", None),
            *self._scope(context, space, area),
            self._query(context, area),
            case_sensitive=case_sensitive,
            exact_match=exact_match,
        )
        if not 0 <= position < len(views):
            return
        view = views[position]
        same_tree = _view_belongs(view, getattr(space, "edit_tree", None))
        if not _show_view_tree(area, space, view, context):
            return
        rect = _frame_all_rect(getattr(space, "edit_tree", None), region)
        if rect is not None:
            self._switch_to_view(context, area, space, region, rect, same_tree=same_tree)

    def _run_reorder_view(self, context, area, space, region, source: int, target: int) -> None:
        """Move the view at *source* to *target* in the shown list."""
        _call_editor_op(
            context,
            area,
            space,
            region,
            lambda: bpy.ops.nodemarks.reorder_view(source=source, target=target),
            "reorder view",
        )

    def _run_reorder_group(self, context, area, space, region, source: int, length: int, target: int) -> None:
        """Move the tree group at *source* to *target* in the shown list."""
        _call_editor_op(
            context,
            area,
            space,
            region,
            lambda: bpy.ops.nodemarks.reorder_view_group(source=source, length=length, target=target),
            "reorder view group",
        )

    def _insertion_at(self, state, mouse_x: float) -> int | None:
        """Return the list position the dragged button lands at under *mouse_x*.

        The position counts the buttons whose centers sit left of the cursor,
        whatever the cursor's height, so the strip reflows while the drag runs
        above or below the buttons; None when the list is empty.
        """
        frame = _published_frame(state)
        view_rects = [entry.rect for entry in frame.hits if entry.kind is HitKind.VIEW]
        if not view_rects:
            return None
        return _insertion_index(mouse_x, view_rects, len(view_rects))

    def _group_insertion_at(self, state, mouse_x: float, start: int, length: int) -> int | None:
        """Return the listed position the dragged group lands at under *mouse_x*.

        The group's own buttons do not count toward the position, so the
        block lands beside the button outside its run that the cursor sits
        past, and can take the last slot; None when no other buttons remain.
        """
        frame = _published_frame(state)
        view_rects = [
            entry.rect
            for entry in frame.hits
            if entry.kind is HitKind.VIEW and entry.index is not None and not start <= entry.index < start + length
        ]
        if not view_rects:
            return None
        return _group_insertion_index(mouse_x, view_rects)

    def _target_at(self, state, mouse_x: float) -> int | None:
        """Return the drop position the running drag lands at under *mouse_x*."""
        index = self._reorder.index
        if index is None:
            return None
        length = self._reorder.length
        if length > 1:
            return self._group_insertion_at(state, mouse_x, index, length)
        return self._insertion_at(state, mouse_x)

    def _begin_reorder(self, state, mouse_x: float, mouse_y: float) -> None:
        """Start the drag-reorder when the armed press crosses the click threshold."""
        index = self._reorder.index
        length = self._reorder.length
        from_card = self._reorder.from_card
        if index is None:
            self._reorder.clear()
            return
        frame = _published_frame(state)
        if from_card:
            # A lone group spanning the whole list has nowhere to land: the
            # session cancels on the drift instead of lifting, leaving its
            # plain click behind for the release.
            view_count = sum(1 for entry in frame.hits if entry.kind is HitKind.VIEW)
            if length >= view_count:
                self._reorder.clear()
                return
        # A card press lifts its card band even for a single-view run, so the
        # source rect is the card's; a button press lifts just its tab.
        kind = HitKind.GROUP if from_card else HitKind.VIEW
        source_rect = next(
            (entry.rect for entry in frame.hits if entry.kind is kind and entry.index == index),
            None,
        )
        if source_rect is None:
            self._reorder.clear()
            return
        self._reorder.activate(source_rect)
        state.reorder_dragging = True
        state.reorder_index = index
        state.reorder_length = length
        state.reorder_card = from_card
        state.reorder_preview = self._reorder.preview(mouse_x, mouse_y)
        state.reorder_target = self._target_at(state, mouse_x)

    def _update_reorder(self, context, state, mouse_x: float, mouse_y: float) -> None:
        """Track the running drag-reorder: live gap, preview, and edge auto-scroll.

        The insertion position follows the cursor X wherever it sits, so the
        strip reflows while the drag runs above or below the buttons; the
        auto-scroll only happens while the drag stays in the panel, near a
        cut edge, so buttons past the cut remain reachable.
        """
        frame = _published_frame(state)
        state.reorder_target = self._target_at(state, mouse_x)
        state.reorder_preview = self._reorder.preview(mouse_x, mouse_y)
        if frame.panel_rect is None or not _rect_contains(frame.panel_rect, mouse_x, mouse_y):
            return
        strip_rect = next((entry.rect for entry in frame.hits if entry.kind is HitKind.STRIP), None)
        if strip_rect is None:
            return
        preferences = get_addon_preferences(context)
        widget_scale = _get_widget_scale(preferences.settings if preferences is not None else None)
        self._scroll.edge_scroll(state, mouse_x, strip_rect[0], strip_rect[0] + strip_rect[2], widget_scale)

    def _update_switch_drag(self, context, area, space, region, tree, state, mouse_x: float, mouse_y: float) -> None:
        """Frame each view button the held switch-drag crosses onto.

        A button frames once as the drag crosses onto it: moving within the
        same button frames nothing, so a slow scrub animates between views
        without re-stepping the one already under the cursor. The lit press
        and hover follow the crossing, so the framed button and the held
        button stay the same one instead of lighting two at once.
        """
        if self._reorder.index is None:
            return
        frame = _published_frame(state)
        hit = _hit_test(frame.hits, mouse_x, mouse_y)
        if hit is None or hit.kind is not HitKind.VIEW or hit.index is None:
            return
        if hit.index == self._reorder.scrubbed:
            return
        self._reorder.mark_scrubbed(hit.index)
        state.pressed = (HitKind.VIEW, hit.index)
        state.hovered = (HitKind.VIEW, hit.index)
        self._restore_at(context, area, space, region, tree, hit.index)

    def _update_card_drag(self, context, area, space, region, state, mouse_x: float, mouse_y: float) -> None:
        """Focus each tree card the held switch-drag crosses onto.

        A card focuses once as the drag crosses onto it: moving within the
        same card focuses nothing, so a slow scrub animates between trees
        without re-stepping the one already under the cursor. The lit press
        and hover follow the crossing, so the focused card and the held card
        stay the same one instead of lighting two at once.
        """
        if self._reorder.index is None:
            return
        frame = _published_frame(state)
        hit = _hit_test(frame.hits, mouse_x, mouse_y)
        if hit is None or hit.kind is not HitKind.GROUP or hit.index is None:
            return
        if hit.index == self._reorder.scrubbed:
            return
        self._reorder.mark_scrubbed(hit.index)
        state.pressed = (HitKind.GROUP, hit.index)
        state.hovered = (HitKind.GROUP, hit.index)
        self._focus_group_tree(context, area, space, region, hit.index)

    def _finish_reorder(self, context, area, space, region, state, commit: bool) -> None:
        """Commit or cancel the running drag-reorder and clear its state.

        The drop commits the move when the release landed inside the panel;
        a release elsewhere cancels it, leaving the order untouched.
        """
        source = self._reorder.index
        length = self._reorder.length
        target = state.reorder_target
        if commit and source is not None and target is not None and target != source:
            if length > 1:
                self._run_reorder_group(context, area, space, region, source, length, target)
            else:
                self._run_reorder_view(context, area, space, region, source, target)
        self._reorder.clear()
        if state.pressed is not None and state.pressed[0] in (HitKind.VIEW, HitKind.GROUP):
            state.pressed = None
        state.clear_reorder()
        area.tag_redraw()

    def _switch_to_view(self, context, area, space, region, rect, same_tree: bool = True) -> None:
        """Move the editor viewport onto *rect*, eased when the restore stays in-tree."""
        if rect is None:
            return
        if self._anim.try_start(context, area, space, region, rect, same_tree):
            return
        # The instant path must cancel any in-flight animation first, or
        # its timer keeps stepping toward the previous target and
        # overrides this switch when it next ticks.
        self._anim._stop_editor_animation(context)
        _apply_view_rect(context, area, space, region, rect)

    def _scope(self, context, space, area=None):
        """Return (scope, tree_type) for the current saved-view list scope."""
        return _scope_pair(get_addon_preferences(context), space, area)

    def _query(self, context, area) -> str:
        """Return the overlay's active search query for *area*, "" when the box hides."""
        preferences = get_addon_preferences(context)
        compact = preferences is not None and bool(preferences.settings.use_compact_mode)
        return _overlay_search_query(preferences, area.as_pointer() if area is not None else None, compact)

    def _search_options(self, context) -> tuple[bool, bool]:
        """Return the overlay search box's ``(case_sensitive, exact_match)`` options."""
        preferences = get_addon_preferences(context)
        compact = preferences is not None and bool(preferences.settings.use_compact_mode)
        return _overlay_search_options(preferences, compact)

    def _restore_at(self, context, area, space, region, tree, index: int) -> None:
        """Restore the saved view at *index* in the current list order."""
        case_sensitive, exact_match = self._search_options(context)
        views = _list_views(
            context.scene,
            tree,
            *self._scope(context, space, area),
            self._query(context, area),
            case_sensitive=case_sensitive,
            exact_match=exact_match,
        )
        if 0 <= index < len(views):
            view = views[index]
            # Resolved before the switch: once the editor shows the view's
            # tree, every restore looks same-tree.
            same_tree = _view_belongs(view, tree)
            if not _show_view_tree(area, space, view, context):
                return
            self._select_listed_view(context, area, space, tree, index)
            self._switch_to_view(context, area, space, region, _view_target_rect(view, region), same_tree)
