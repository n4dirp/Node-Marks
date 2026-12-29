"""Provide the modal operator for Node Marks button clicks.

One instance per window, auto-invoked from the draw handler: it routes
clicks on the overlay buttons and consumes everything over the panel,
passing the rest through to the editor untouched.
"""

from __future__ import annotations

import logging

import blf
import bpy
from bpy.types import Context, Event, Operator

from .. import __package__ as base_package
from ..core.constants import FONT_ID, FONT_SIZE, SEARCH_MAX_LENGTH
from ..core.helpers import (
    _area_and_region_under_mouse,
    _get_visible_rect,
    _get_widget_scale,
    get_addon_preferences,
    redraw_node_editors,
)
from ..core.overlay import HitKind, _hit_test, _published_frame, _rect_contains, _target_of, _view_index
from ..core.state import _area_states, _state, _window_operators
from .actions import OverlayActionDispatcher
from .animations import AnimationController
from .gestures import (
    DoubleClickController,
    MiddleClickController,
    MoveDragController,
    ReorderDragController,
    ResizeDragController,
    StripScrollController,
)
from .interaction import _interaction_at

logger = logging.getLogger(base_package)

# Mouse and frame-callback events the focused search box does not capture;
# they reach the handlers below, where a press outside the pill only blurs.
_SEARCH_PASSTHROUGH: frozenset[str] = frozenset(
    {
        "LEFTMOUSE",
        "RIGHTMOUSE",
        "MIDDLEMOUSE",
        "MOUSEMOVE",
        "MOUSEPAN",
        "MOUSEROTATE",
        "WHEELUPMOUSE",
        "WHEELDOWNMOUSE",
        "TIMER",
        "INBETWEEN_MOUSEMOVE",
    }
)


def _search_caret_at_x(query: str, click_x: float, text_start_x: float, font_size: int) -> int:
    """Return the search caret index nearest the click x within *query*.

    Uses the same font and text origin as the pill drawing so the caret lands
    where the user clicked; an empty query keeps the caret at 0.
    """
    if not query:
        return 0
    blf.size(FONT_ID, font_size)
    target = click_x - text_start_x
    return min(
        range(len(query) + 1),
        key=lambda index: abs(blf.dimensions(FONT_ID, query[:index])[0] - target),
    )


def _hit_at(state, mouse_x: float, mouse_y: float):
    """Return the topmost hit entry under the cursor, or None outside the panel."""
    return _hit_test(_published_frame(state).hits, mouse_x, mouse_y)


def _drag_switches_views(context: Context, alt: bool = False) -> bool:
    """Return True when this press's drag switches views instead of reordering.

    The Drag Action setting decides the default; *alt* inverts it, so
    Alt+drag runs the other option.
    """
    preferences = get_addon_preferences(context)
    setting = preferences is not None and preferences.settings.view_drag_action == "SWITCH"
    return setting != bool(alt)


def _clear_other_area_hover(area_ptr: int) -> None:
    """Drop hover and resize state from the Node Editors the cursor has left.

    Hover belongs to the area under the cursor only, and the modal updates
    just that area's state: without this sweep a sibling editor's panel
    outline and button hovers would stay lit until its next redraw.
    """
    window_manager = getattr(bpy.context, "window_manager", None)
    if window_manager is None:
        return
    for window in window_manager.windows:
        for other_area in window.screen.areas:
            if other_area.type != "NODE_EDITOR" or other_area.as_pointer() == area_ptr:
                continue
            other_state = _area_states.get(other_area.as_pointer())
            if other_state is None:
                continue
            if other_state.hovered is not None or other_state.over_panel or other_state.resize_side is not None:
                other_state.hovered = None
                other_state.over_panel = False
                other_state.resize_side = None
                other_area.tag_redraw()


class NODEMARKS_OT_navigate(Operator):
    """Handle overlay button clicks over the Node Editor."""

    bl_idname = "nodemarks.navigate"
    bl_label = "Node Marks"
    bl_options = {"INTERNAL"}

    _window_ptr: int
    _anim: AnimationController
    _actions: OverlayActionDispatcher
    _drag: MoveDragController
    _resize: ResizeDragController
    _scroll: StripScrollController
    _reorder: ReorderDragController
    _clicks: DoubleClickController
    _middle: MiddleClickController
    # Area pointer that holds the armed press, so a press the cursor moves
    # out of (into another editor) releases instead of staying lit there.
    _pressed_area_ptr: int | None
    # Area pointer whose search box holds keyboard focus, so keystrokes stay
    # with the focused pill instead of reaching the editor.
    _search_area_ptr: int | None
    _last_cursor: str
    # Last seen viewport rect, so a pan or zoom can tag the sidebar for
    # redraw and keep its current-view icon up to date.
    _last_visible: tuple | None

    def invoke(self, context: Context, _event: Event) -> set[str]:
        """Register the operator for this window and start the modal loop."""
        if context.area is None or context.area.type != "NODE_EDITOR":
            return {"CANCELLED"}
        self._window_ptr = context.window.as_pointer()
        # A second invoke for this window replaces the first operator:
        # stop its animation timer so it cannot keep stepping a stale
        # target alongside the new operator.
        existing = _window_operators.get(self._window_ptr)
        if existing is not None and existing is not self:
            existing_anim = getattr(existing, "_anim", None)
            if existing_anim is not None:
                existing_anim._stop_editor_animation(context)
        self._pressed_area_ptr = None
        self._search_area_ptr = None
        self._last_cursor = ""
        self._last_visible = None
        self._drag = MoveDragController()
        self._resize = ResizeDragController()
        self._scroll = StripScrollController()
        self._reorder = ReorderDragController()
        self._clicks = DoubleClickController()
        self._middle = MiddleClickController()
        self._anim = AnimationController()
        self._actions = OverlayActionDispatcher(self._anim, self._reorder, self._scroll)
        _window_operators[self._window_ptr] = self
        context.window_manager.modal_handler_add(self)
        logger.debug("invoke: RUNNING_MODAL for window %d", self._window_ptr)
        return {"RUNNING_MODAL"}

    def cancel(self, context: Context) -> None:
        """Unregister the operator from its window and stop its animation timer."""
        anim = getattr(self, "_anim", None)
        if anim is not None:
            anim._stop_editor_animation(context)
        scroll = getattr(self, "_scroll", None)
        if scroll is not None:
            scroll.clear()
        middle = getattr(self, "_middle", None)
        if middle is not None:
            middle.clear()
        reorder = getattr(self, "_reorder", None)
        if reorder is not None:
            reorder.clear()
        drag = getattr(self, "_drag", None)
        if drag is not None:
            drag.stop()
        # The focused search box releases its keyboard capture and I-beam.
        if getattr(self, "_search_area_ptr", None) is not None:
            search_state = _area_states.get(self._search_area_ptr)
            if search_state is not None:
                search_state.search_focused = False
                search_state.search_cursor = 0
            self._release_text_cursor(context)
            self._search_area_ptr = None
        resize = getattr(self, "_resize", None)
        if resize is not None:
            resize.stop()
        # Only drop the registry entry when it still points at this
        # operator, so a replaced operator cannot evict its successor.
        window_ptr = getattr(self, "_window_ptr", None)
        if window_ptr is not None and _window_operators.get(window_ptr) is self:
            del _window_operators[window_ptr]

    def _update_cursor(self, context: Context, over_panel: bool, resize_side: str | None = None) -> None:
        """Keep the regular arrow over the panel, the resize cursor on its edges.

        Hands the cursor back once it leaves, so the editor's own cursors
        resume everywhere else. *over_panel* says whether the cursor is over
        the widget; *resize_side* marks an edge resize grab or hover.
        """
        window = getattr(context, "window", None)
        if window is None:
            return
        desired = "SCROLL_X" if resize_side else "DEFAULT" if over_panel else ""
        if desired:
            if self._last_cursor != desired:
                window.cursor_modal_set(desired)
                self._last_cursor = desired
        elif self._last_cursor:
            window.cursor_modal_set("DEFAULT")
            self._last_cursor = ""

    def _release_press(self, state, hit) -> bool:
        """Drop armed presses whose target the cursor has left; True when any dropped.

        The left view-button press stays held while it is down, so the armed
        click and the running drag-reorder keep their paint across the gaps
        between buttons; its release event clears it.
        """
        hovered = _target_of(hit) if hit is not None else None
        released = False
        if state.pressed is not None and hovered != state.pressed:
            if _view_index(state.pressed) is None:
                state.pressed = None
                released = True
        if state.pressed_context is not None and hovered != state.pressed_context:
            state.pressed_context = None
            released = True
        return released

    def _release_text_cursor(self, context: Context) -> None:
        """Hand the cursor back from the search I-beam and drop the pinned cursor."""
        window = getattr(context, "window", None)
        if window is not None and self._last_cursor == "TEXT":
            window.cursor_modal_set("DEFAULT")
        self._last_cursor = ""

    def _blur_search(self, context: Context, state) -> None:
        """Blur the search box, keep its query, and hand the cursor back."""
        state.search_focused = False
        state.search_cursor = 0
        self._search_area_ptr = None
        self._release_text_cursor(context)

    def _focus_search(self, context: Context, state, area_ptr: int) -> None:
        """Enter text-input mode: the caret lands at the query end, I-beam cursor."""
        state.search_focused = True
        state.search_cursor = len(state.search_query)
        state.search_esc_armed = False
        self._search_area_ptr = area_ptr
        window = getattr(context, "window", None)
        if window is not None:
            window.cursor_modal_set("TEXT")
        self._last_cursor = "TEXT"

    def _search_font_size(self, context: Context) -> int:
        """Return the search text font size the pill paints at."""
        preferences = get_addon_preferences(context)
        widget_scale = _get_widget_scale(preferences.settings if preferences is not None else None)
        return max(1, int(FONT_SIZE * widget_scale))

    def _clear_armed_search(self, context: Context, event: Event) -> None:
        """Clear the query a second Esc over the panel armed; the first Esc only blurs."""
        cleared = False
        for state in _area_states.values():
            if state.search_focused or not state.search_esc_armed or not state.search_query:
                continue
            if not _rect_contains(state.panel_rect, event.mouse_x, event.mouse_y):
                continue
            state.search_query = ""
            state.search_cursor = 0
            state.search_esc_armed = False
            cleared = True
        if cleared:
            redraw_node_editors()

    def _handle_search_event(self, context: Context, event: Event, state) -> set[str]:
        """Handle key input while the search box is focused.

        Every event is swallowed so it never reaches the Node Editor. Enter
        blurs while keeping the query; the first Esc blurs and arms clearing,
        so a second Esc over the panel clears the query.
        """
        if event.value != "PRESS":
            return {"RUNNING_MODAL"}
        query = state.search_query
        cursor = min(max(state.search_cursor, 0), len(query))
        key = event.type
        if key == "ESC":
            self._blur_search(context, state)
            state.search_esc_armed = bool(query)
            redraw_node_editors()
            return {"RUNNING_MODAL"}
        if key in ("RET", "NUMPAD_ENTER"):
            self._blur_search(context, state)
            state.search_esc_armed = False
            redraw_node_editors()
            return {"RUNNING_MODAL"}
        if key == "LEFT_ARROW":
            if cursor > 0:
                state.search_cursor = cursor - 1
                redraw_node_editors()
        elif key == "RIGHT_ARROW":
            if cursor < len(query):
                state.search_cursor = cursor + 1
                redraw_node_editors()
        elif key == "HOME":
            if cursor != 0:
                state.search_cursor = 0
                redraw_node_editors()
        elif key == "END":
            if cursor != len(query):
                state.search_cursor = len(query)
                redraw_node_editors()
        elif key in ("BACK_SPACE", "BACKSPACE"):
            if cursor > 0:
                state.search_query = query[: cursor - 1] + query[cursor:]
                state.search_cursor = cursor - 1
                redraw_node_editors()
        elif key == "DEL":
            if cursor < len(query):
                state.search_query = query[:cursor] + query[cursor + 1 :]
                redraw_node_editors()
        else:
            # The character the OS resolved from the key, not the physical key
            # name: layouts without a letter enum still type their accents.
            char = event.unicode or None
            if char is not None:
                text = (query[:cursor] + char + query[cursor:])[:SEARCH_MAX_LENGTH]
                state.search_query = text
                state.search_cursor = min(len(text), cursor + 1)
                redraw_node_editors()
        return {"RUNNING_MODAL"}

    def _handle_search_press(self, context: Context, area, state, hit, mouse_x: float) -> set[str]:
        """Route a press while the search box is focused; outside presses blur and are swallowed."""
        if hit is not None and hit.kind is HitKind.SEARCH_CLEAR:
            state.clear_search()
            self._release_text_cursor(context)
            area.tag_redraw()
            return {"RUNNING_MODAL"}
        if hit is not None and hit.kind is HitKind.SEARCH:
            # Clicking the focused pill again moves the caret to the click
            # position, like a normal text field.
            state.search_cursor = _search_caret_at_x(
                state.search_query, mouse_x, state.search_text_start_x, self._search_font_size(context)
            )
            area.tag_redraw()
            return {"RUNNING_MODAL"}
        self._blur_search(context, state)
        area.tag_redraw()
        return {"RUNNING_MODAL"}

    def modal(self, context: Context, event: Event) -> set[str]:
        """Dispatch shortcut keys and button clicks; pass everything else through."""
        # While the search box is focused, keyboard events stay with it so
        # keystrokes never leak into the Node Editor; mouse and frame callbacks
        # reach the handlers below, where a press outside the pill only blurs.
        if self._search_area_ptr is not None:
            search_state = _area_states.get(self._search_area_ptr)
            if search_state is None or not search_state.search_focused:
                self._search_area_ptr = None
            elif event.type not in _SEARCH_PASSTHROUGH:
                return self._handle_search_event(context, event, search_state)
        if event.type == "ESC":
            if event.value == "PRESS" and not event.is_repeat:
                self._clear_armed_search(context, event)
            return {"RUNNING_MODAL"}
        if event.type == "TIMER":
            handled = False
            if self._anim.editor_anim_active:
                self._anim.apply_editor_animation(context)
                handled = True
            if self._anim.panel_anim_active():
                self._anim.apply_panel_animation(context)
                handled = True
            if handled:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        # A held move, resize, reorder, or switch-scrub session pins the
        # operator to its area: moves and the release keep arriving with that
        # context even when the cursor leaves the editor, so drops are never
        # lost and a scrub cannot follow into a sibling editor.
        if self._drag.active or self._resize.active or self._reorder.active or self._reorder.switch:
            if self._drag.active:
                pinned_controller = self._drag
            elif self._resize.active:
                pinned_controller = self._resize
            else:
                pinned_controller = self._reorder
            pinned = pinned_controller.pinned_context()
            if pinned is None:
                return {"PASS_THROUGH"}
            area, space, region, tree = pinned
        else:
            area, region = _area_and_region_under_mouse(context, event)
            if area is None or area.type != "NODE_EDITOR":
                # The focused search box pins the I-beam across the move; only
                # an idle cursor hands itself back.
                if self._last_cursor and self._search_area_ptr is None and getattr(context, "window", None) is not None:
                    context.window.cursor_modal_set("DEFAULT")
                    self._last_cursor = ""
                # The cursor left the Node Editor: drop any press arming so
                # a later release outside cannot fire a stale click/delete,
                # and cancel an armed-but-not-dragging reorder session.
                self._pressed_area_ptr = None
                self._scroll.clear()
                self._middle.clear()
                self._reorder.clear()
                # A press outside every editor blurs the focused search box;
                # plain moves leave its focus alone.
                if self._search_area_ptr is not None and event.value == "PRESS":
                    focused_state = _area_states.get(self._search_area_ptr)
                    if focused_state is not None:
                        self._blur_search(context, focused_state)
                        redraw_node_editors()
                # Hover, resize, press, and reorder paints go stale with the
                # cursor: repaint once so the dimmed panel outline and unlit
                # buttons land instead of lingering in the last frame.
                stale_paint = any(
                    other.hovered is not None
                    or other.over_panel
                    or other.resize_side is not None
                    or other.pressed is not None
                    or other.pressed_context is not None
                    or other.reorder_dragging
                    for other in _area_states.values()
                )
                if stale_paint:
                    redraw_node_editors()
                for other_state in _area_states.values():
                    other_state.clear_area_paint()
                return {"PASS_THROUGH"}
            space = area.spaces.active
            if space is None:
                return {"PASS_THROUGH"}
            tree = getattr(space, "edit_tree", None)
        interaction = _interaction_at(area, space, region, tree, event)
        mouse_x = interaction.mouse_x
        mouse_y = interaction.mouse_y
        area_ptr = interaction.area.as_pointer()
        state = _state(area_ptr)
        frame = _published_frame(state)
        panel_rect = frame.panel_rect
        _clear_other_area_hover(area_ptr)
        hit = _hit_at(state, mouse_x, mouse_y)
        over_panel = hit is not None
        over_strip = hit is not None and hit.kind in (HitKind.VIEW, HitKind.GROUP, HitKind.STRIP)

        # A press armed in another editor releases as the cursor leaves it,
        # so no button stays lit under a cursor that has moved on.
        if self._pressed_area_ptr is not None and not state.dragging and self._pressed_area_ptr != area_ptr:
            stale = _area_states.get(self._pressed_area_ptr)
            self._pressed_area_ptr = None
            if stale is not None:
                stale.clear_presses()
            redraw_node_editors()

        # The sidebar list marks the view the editor frames with an icon, so
        # a pan or zoom has to redraw the area's UI region too.
        if event.type in ("MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE") and not state.dragging:
            visible = _get_visible_rect(region)
            if visible != self._last_visible:
                self._last_visible = visible
                area.tag_redraw()

        # Hidden overlays disable the panel entirely: drop
        # any press arming and let the editor have the event. A pinned
        # drag keeps its area so its release still lands (handled above).
        overlay = getattr(space, "overlay", None)
        if not state.dragging and overlay is not None and not overlay.show_overlays:
            self._pressed_area_ptr = None
            self._scroll.clear()
            self._middle.clear()
            self._reorder.clear()
            if state.search_focused:
                self._blur_search(context, state)
            for other_state in _area_states.values():
                other_state.clear_area_paint()
            return {"PASS_THROUGH"}

        # A press while the box is focused stays with the box: inside its pill
        # it clears the query or moves the caret, anywhere else it blurs and is
        # swallowed so the editor never acts under it.
        if (
            self._search_area_ptr is not None
            and event.type in ("LEFTMOUSE", "RIGHTMOUSE", "MIDDLEMOUSE")
            and event.value == "PRESS"
        ):
            focused_state = _area_states.get(self._search_area_ptr)
            if focused_state is None:
                self._search_area_ptr = None
            elif self._search_area_ptr == area_ptr:
                return self._handle_search_press(context, area, state, hit, mouse_x)
            else:
                self._blur_search(context, focused_state)
                redraw_node_editors()
                return {"RUNNING_MODAL"}
        # The release of that press never reaches the editor either.
        if state.search_focused and self._search_area_ptr == area_ptr and event.value == "RELEASE":
            return {"RUNNING_MODAL"}

        if event.type in ("WHEELUPMOUSE", "WHEELDOWNMOUSE") and event.value == "PRESS" and not state.dragging:
            # The wheel over an overflowing strip scrolls it horizontally;
            # a modified wheel keeps its editor zoom meaning.
            if state.scroll_max > 0.0 and over_strip and not (event.ctrl or event.shift or event.alt):
                if self._scroll.wheel(context, state, event.type):
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type == "MIDDLEMOUSE" and not state.dragging:
            if event.value == "PRESS":
                # Arm the middle-click release that removes this view; the
                # strip pan below still starts when the strip overflows, and
                # a drag past the click threshold wins over the removal.
                if hit is not None and hit.kind is HitKind.VIEW and hit.index is not None:
                    self._middle.begin(area.as_pointer(), hit.index, mouse_x, mouse_y)
                # Middle-drag pans the strip horizontally while it overflows.
                if state.scroll_max > 0.0 and over_strip:
                    self._scroll.begin_drag(mouse_x)
                if self._middle.armed or (state.scroll_max > 0.0 and over_strip):
                    return {"RUNNING_MODAL"}
                return {"PASS_THROUGH"}
            if event.value == "RELEASE":
                dragged = self._scroll.end_drag()
                index = self._middle.take(area.as_pointer(), mouse_x, mouse_y, hit)
                if index is not None:
                    self._actions._run_delete_view(context, area, space, region, tree, index)
                    return {"RUNNING_MODAL"}
                if dragged:
                    return {"RUNNING_MODAL"}
                return {"PASS_THROUGH"}
            return {"PASS_THROUGH"}

        if event.type == "RIGHTMOUSE" and not state.dragging:
            if event.value == "PRESS":
                if hit is None:
                    return {"PASS_THROUGH"}
                # Every right-click over the widget stays with it: the
                # editor never opens its own menu or selection under it.
                if hit.kind is HitKind.VIEW:
                    state.pressed_context = _target_of(hit)
                    self._pressed_area_ptr = area.as_pointer()
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}
                preferences = get_addon_preferences(context)
                compact = preferences is not None and preferences.settings.use_compact_mode
                if compact and hit.kind is HitKind.MENU:
                    # The Compact Mode list button claims the press like a
                    # saved-view button does; the release opens the framed
                    # view's actions menu.
                    state.pressed_context = _target_of(hit)
                    self._pressed_area_ptr = area.as_pointer()
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if event.value == "RELEASE":
                pressed_context = state.pressed_context
                if pressed_context is None:
                    # No armed press: a release landing on the widget still
                    # stays with it; elsewhere it belongs to the editor.
                    if over_panel:
                        return {"RUNNING_MODAL"}
                    return {"PASS_THROUGH"}
                state.pressed_context = None
                self._pressed_area_ptr = None
                pressed_index = _view_index(pressed_context)
                if pressed_index is not None and hit is not None and _target_of(hit) == pressed_context:
                    self._actions._open_actions_menu(context, area, space, region, tree, pressed_index)
                elif pressed_context == (HitKind.MENU, None) and hit is not None and hit.kind is HitKind.MENU:
                    # Select the framed view first so the menu acts on it,
                    # not an unrelated sidebar selection.
                    self._actions._select_framed_view(context, area, space, region, tree, state)
                    self._actions._open_menu(context, area, space, region, "NODEMARKS_MT_actions_menu", "view actions")
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            # A synthesized click or press-drag over the widget stays with
            # it too; elsewhere the editor keeps its own handling.
            if over_panel:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            if hit is None:
                return {"PASS_THROUGH"}
            if hit.kind is HitKind.SEARCH:
                # Clicking the pill focuses the box and puts the caret at the
                # query end, like a text field.
                self._focus_search(context, state, area.as_pointer())
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if hit.kind is HitKind.SEARCH_CLEAR:
                state.clear_search()
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if hit.kind is HitKind.GRIP and panel_rect is not None:
                self._update_cursor(context, True)
                self._drag.begin(context, area, space, region, state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            # Edge resize grabs win over the remaining buttons only on the
            # panel's padding strips, which no button covers; the grip above
            # already claimed its corner of the right edge.
            resize_side = self._resize.handle_at(context, area, space, region, state, mouse_x, mouse_y)
            if resize_side is not None:
                self._update_cursor(context, True, resize_side)
                self._resize.begin(context, area, space, region, state, resize_side, mouse_x)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if hit.kind in (
                HitKind.MENU,
                HitKind.SCOPE,
                HitKind.TREES,
                HitKind.ADD,
                HitKind.CREATE_VIEWS,
                HitKind.COMPACT_TOGGLE,
                HitKind.TREE_CARD,
                HitKind.TREE_CARD_PIN,
            ):
                state.pressed = _target_of(hit)
                self._pressed_area_ptr = area.as_pointer()
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            # Alt+drag inverts the Drag Action setting for this press.
            switch = _drag_switches_views(context, event.alt)
            if hit.kind is HitKind.VIEW:
                index = hit.index
                if index is not None:
                    if self._clicks.is_double_click(context, area, index, mouse_x, mouse_y):
                        # Second press within the double-click time: rename the
                        # view instead of restoring it again.
                        self._actions._run_rename_view(context, area, space, region, tree, index)
                        return {"RUNNING_MODAL"}
                    if switch:
                        # Switch mode frames the pressed view at once; the held
                        # drag then scrubs to each button it crosses onto.
                        self._actions._restore_at(context, area, space, region, tree, index)
                    # Arm the press: a plain release restores the view, and a
                    # drag past the click threshold lifts it for reordering.
                    # Switch mode has already framed the view above.
                    self._reorder.begin(area, space, region, index, mouse_x, mouse_y, switch=switch)
                    state.pressed = (HitKind.VIEW, index)
                    self._pressed_area_ptr = area.as_pointer()
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}
            if hit.kind is HitKind.GROUP and hit.index is not None:
                if switch:
                    # Switch mode focuses the card's tree at once; the held
                    # drag then switches to each card it crosses onto.
                    self._actions._focus_group_tree(context, area, space, region, hit.index)
                # A tree card's press arms a session: a plain release on the
                # card focuses its tree and frames its nodes, and a drag past
                # the click threshold lifts the tree's whole run of views,
                # card and tabs together. A lone group spanning the whole list
                # has nowhere to land, so its session cancels on the drift.
                self._reorder.begin(
                    area, space, region, hit.index, mouse_x, mouse_y, length=hit.length, from_card=True, switch=switch
                )
                state.pressed = _target_of(hit)
                self._pressed_area_ptr = area.as_pointer()
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            # Strip/panel backdrop click: consumed so the editor never
            # selects nodes under the panel.
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if (
                state.pressed is not None
                and _view_index(state.pressed) is None
                and state.pressed[0] is not HitKind.GROUP
            ):
                pressed = state.pressed
                state.pressed = None
                self._pressed_area_ptr = None
                if hit is not None and hit.kind is pressed[0]:
                    if pressed[0] is HitKind.MENU:
                        # An empty scope still opens the menu, whose inert
                        # "No Saved Views" message explains the empty list.
                        self._actions._open_menu(context, area, space, region, "NODEMARKS_MT_view_list", "view list")
                    elif pressed[0] is HitKind.ADD:
                        self._actions._run_save_view(context, area, space, region)
                    elif pressed[0] is HitKind.CREATE_VIEWS:
                        self._actions._open_menu(
                            context, area, space, region, "NODEMARKS_MT_create_views", "create views menu"
                        )
                    elif pressed[0] is HitKind.COMPACT_TOGGLE:
                        # Capture the drawn panel rect before the flip so the
                        # resize back to the other mode's size can ease from it.
                        start_rect = state.panel_rect
                        self._actions._toggle_compact_mode(context)
                        self._anim.start_panel_animation(context, area, start_rect)
                    elif pressed[0] is HitKind.SCOPE:
                        self._actions._open_menu(context, area, space, region, "NODEMARKS_MT_scope_menu", "scope menu")
                    elif pressed[0] is HitKind.TREES:
                        self._actions._open_menu(context, area, space, region, "NODEMARKS_MT_tree_menu", "tree menu")
                    elif pressed[0] is HitKind.TREE_CARD:
                        self._actions._focus_tree(context, area, space, region, tree)
                    elif pressed[0] is HitKind.TREE_CARD_PIN:
                        self._actions._unpin_tree(context, area, space, region)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if (
                state.pressed is not None
                and state.pressed[0] is HitKind.GROUP
                and not self._reorder.armed
                and not self._reorder.active
            ):
                # A card press whose reorder session cancelled on the drift
                # (a lone group spanning the list) has no release left to run;
                # it just clears here.
                state.pressed = None
                self._pressed_area_ptr = None
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if state.dragging:
                self._drag.finish(state)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if state.resizing:
                self._resize.finish(state)
                self._update_cursor(context, over_panel)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if self._reorder.active:
                # The drop lands inside the panel; a release elsewhere cancels.
                commit = panel_rect is not None and _rect_contains(panel_rect, mouse_x, mouse_y)
                self._actions._finish_reorder(context, area, space, region, state, commit)
                self._pressed_area_ptr = None
                return {"RUNNING_MODAL"}
            pressed_view = _view_index(state.pressed)
            self._pressed_area_ptr = None
            if pressed_view is not None:
                state.pressed = None
                switch = self._reorder.switch
                clicked = self._reorder.is_click(mouse_x, mouse_y)
                self._reorder.clear()
                if clicked and not switch:
                    # A plain click restores the view on release; a release
                    # that drifted past the click threshold cancels it. In
                    # switch mode the press already framed the view, so the
                    # release only ends the scrub.
                    self._actions._restore_at(context, area, space, region, tree, pressed_view)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if self._reorder.armed:
                # An armed card press that never crossed the drag threshold is
                # a click: releasing on the same tree card focuses its tree and
                # frames its nodes; a release elsewhere or past the click drift
                # cancels, and the order stays untouched. A switch session
                # already focused the card's tree on the press, so its release
                # only clears.
                index = self._reorder.index
                switch = self._reorder.switch
                clicked = (
                    self._reorder.is_click(mouse_x, mouse_y)
                    and hit is not None
                    and hit.kind is HitKind.GROUP
                    and hit.index == index
                )
                self._reorder.clear()
                if state.pressed is not None and state.pressed[0] is HitKind.GROUP:
                    state.pressed = None
                if clicked and index is not None and not switch:
                    self._actions._focus_group_tree(context, area, space, region, index)
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type == "MOUSEMOVE":
            if self._reorder.switch:
                # The held switch-scrub frames each target it crosses onto:
                # a view button restores its view, a tree card focuses its tree.
                if self._reorder.from_card:
                    self._actions._update_card_drag(context, area, space, region, state, mouse_x, mouse_y)
                else:
                    self._actions._update_switch_drag(context, area, space, region, tree, state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if self._reorder.active:
                self._actions._update_reorder(context, state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if self._reorder.armed and self._reorder.crossed_threshold(mouse_x, mouse_y):
                self._actions._begin_reorder(state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if self._scroll.dragging:
                if self._scroll.drag_to(state, mouse_x):
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            if state.dragging and panel_rect is not None:
                self._drag.apply(context, area, space, region, state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if state.resizing:
                self._resize.apply(context, area, space, region, state, mouse_x, mouse_y)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            released = self._release_press(state, hit)
            hovered = _target_of(hit) if hit is not None else None
            # The panel outline follows the cursor over the widget even when
            # a scroll slid the view buttons out from under it, so commit the
            # panel hover alongside the button hover and repaint on either.
            if hovered != state.hovered or over_panel != state.over_panel or released:
                state.hovered = hovered
                state.over_panel = over_panel
                area.tag_redraw()
            # Edge resize hover only with no press held (a scrub in progress
            # must not flicker the resize bar or cursor).
            resize_side = None
            if state.pressed is None:
                resize_side = self._resize.handle_at(context, area, space, region, state, mouse_x, mouse_y)
            if resize_side != state.resize_side:
                state.resize_side = resize_side
                area.tag_redraw()
            if state.search_focused and self._search_area_ptr == area_ptr:
                # The I-beam stays pinned while the box is focused.
                if self._last_cursor != "TEXT" and context.window is not None:
                    context.window.cursor_modal_set("TEXT")
                    self._last_cursor = "TEXT"
            else:
                self._update_cursor(context, over_panel, resize_side)
            # Moves over the panel are consumed (the editor does not track
            # the cursor under the chrome); elsewhere pass.
            if over_panel:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        return {"PASS_THROUGH"}


classes = (NODEMARKS_OT_navigate,)
