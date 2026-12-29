"""Provide the modal operator's gesture controllers.

Each controller owns one gesture's session state — the pinned move drag,
the strip's wheel/middle-drag scrolling, the drag-reorder and switch-scrub,
and double-click memory — while ``ops/navigate.py`` routes events to them.
The pattern follows ``AnimationController`` in ``ops/animations.py``: the
operator feeds events in, the controller keeps the gesture state.
"""

from __future__ import annotations

import time

from ..core.constants import (
    BUTTON_SIZE,
    DOCK_DWELL_MS,
    MIN_MAX_WIDGET_WIDTH,
    SCROLL_FADE_WIDTH,
    SCROLL_WHEEL_STEP,
)
from ..core.helpers import _get_ui_scale, _get_widget_scale, get_addon_preferences
from ..core.overlay import HitKind, _published_frame, _view_index
from ..core.position import (
    BORDER_POSITIONS,
    _current_position,
    _get_margins,
    _get_resize_side,
    _get_safe_bounds,
    _nearest_dock,
    clamp_free_rect,
)
from ..core.state import _state

# Largest cursor drift, in pixels, still counted as a double click.
_DOUBLE_CLICK_DISTANCE: int = 5

# Largest cursor drift, in pixels, still counted as a middle click.
_MIDDLE_CLICK_DISTANCE: int = 5

# Largest cursor drift, in pixels, still counted as a click on a view button;
# past it the armed press becomes a drag-reorder.
_REORDER_DRAG_THRESHOLD: int = 6

# Share of one wheel notch the drag-reorder auto-scroll steps by per event.
_REORDER_AUTOSCROLL_RATIO: float = 0.1


def _pinned_context(controller):
    """Return *controller*'s pinned ``(area, space, region, tree)``, or None when invalid.

    An invalid pin (a missing part, or the pinned space's tree gone)
    clears the session so the caller can pass the event through.
    """
    if controller._area is None or controller._space is None or controller._region is None:
        controller.clear()
        return None
    try:
        tree = controller._space.edit_tree
    except ReferenceError:
        controller.clear()
        return None
    return controller._area, controller._space, controller._region, tree


class MoveDragController:
    """Own the pinned move-drag session for one modal operator."""

    __slots__ = (
        "_area",
        "_region",
        "_snap_candidate",
        "_snap_dwell",
        "_snap_last_time",
        "_space",
        "_start_mouse",
        "_start_offset",
    )

    def __init__(self) -> None:
        """Initialize no pinned drag."""
        self.clear()

    @property
    def active(self) -> bool:
        """Return True while a drag session is pinned."""
        return self._area is not None

    def clear(self) -> None:
        """Forget the pinned move-drag session, if any."""
        self._area = None
        self._space = None
        self._region = None
        self._start_mouse = (0.0, 0.0)
        self._start_offset = (0, 0)
        self._snap_candidate = None
        self._snap_dwell = 0.0
        self._snap_last_time = 0.0

    def pinned_context(self):
        """Return the pinned ``(area, space, region, tree)``, or None when invalid."""
        return _pinned_context(self)

    def finish(self, state) -> None:
        """End the drag on *state* and forget the session.

        Settings were written live during the drag (free offsets, or the
        latched dock once snapped); finishing only clears the drag paint.
        """
        state.clear_drag()
        self.clear()

    def stop(self) -> None:
        """Forget the session and clear the drag flags on its area state."""
        if self._area is None:
            return
        try:
            drag_state = _state(self._area.as_pointer())
            drag_state.clear_drag()
            if drag_state.pressed in ((HitKind.ADD, None), (HitKind.CREATE_VIEWS, None)):
                drag_state.pressed = None
        except (AttributeError, ReferenceError):
            pass
        self.clear()

    def begin(self, context, area, space, region, state, mouse_x: float, mouse_y: float) -> None:
        """Start a move drag pinned to this area.

        Grabbing the grip converts the current docked rect to its
        equivalent FREE offsets up front, so the drag works in one
        coordinate system.
        """
        preferences = get_addon_preferences(context)
        panel_rect = _published_frame(state).panel_rect
        if preferences is None or panel_rect is None:
            return
        settings = preferences.settings
        ui_scale = _get_ui_scale()
        reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
        x_margin, y_margin, _margin = _get_margins(space, "FREE", ui_scale, reserve)
        # Free offsets are window-relative (see _compute_panel_rect), so the
        # safe-bounds origin plays no part in measuring them.
        offset_x = int(round((panel_rect[0] - x_margin) / ui_scale))
        offset_y = int(round((panel_rect[1] - y_margin) / ui_scale))
        if settings.dock_mode != "FREE":
            settings.dock_mode = "FREE"
        if settings.offset_x != offset_x:
            settings.offset_x = offset_x
        if settings.offset_y != offset_y:
            settings.offset_y = offset_y
        self._area = area
        self._space = space
        self._region = region
        self._start_mouse = (mouse_x, mouse_y)
        self._start_offset = (offset_x, offset_y)
        self._snap_candidate = None
        self._snap_dwell = 0.0
        self._snap_last_time = time.perf_counter()
        state.dragging = True
        state.snapped_position = None
        state.drag_preview = (panel_rect[0], panel_rect[1])

    def apply(self, context, area, space, region, state, mouse_x: float, mouse_y: float) -> None:
        """Update the FREE offset from the cursor delta and latch dock snaps after a dwell."""
        preferences = get_addon_preferences(context)
        panel_rect = _published_frame(state).panel_rect
        if preferences is None or panel_rect is None:
            return
        settings = preferences.settings
        ui_scale = _get_ui_scale()
        safe = _get_safe_bounds(area, region)
        reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
        x_margin, y_margin, margin = _get_margins(space, "FREE", ui_scale, reserve)
        dx = (mouse_x - self._start_mouse[0]) / ui_scale
        dy = (mouse_y - self._start_mouse[1]) / ui_scale
        offset_x = int(round(self._start_offset[0] + dx))
        offset_y = int(round(self._start_offset[1] + dy))
        # Write only on change: every assignment fires the preference's
        # redraw update, and a drag moves on most mouse-move events.
        if settings.dock_mode != "FREE":
            settings.dock_mode = "FREE"
        if settings.offset_x != offset_x:
            settings.offset_x = offset_x
        if settings.offset_y != offset_y:
            settings.offset_y = offset_y

        panel_w, panel_h = panel_rect[2], panel_rect[3]
        origin_x = x_margin + offset_x * ui_scale
        origin_y = y_margin + offset_y * ui_scale
        origin_x, origin_y = clamp_free_rect(origin_x, origin_y, panel_w, panel_h, safe, x_margin, y_margin, margin)
        cand = (
            _nearest_dock(
                origin_x,
                origin_y,
                panel_w,
                panel_h,
                safe,
                0.0,
                float(region.width),
                x_margin,
                y_margin,
                margin,
                ui_scale,
            )
            if settings.use_snap_to_borders
            else None
        )

        now = time.perf_counter()
        if cand is not None and cand == self._snap_candidate:
            self._snap_dwell += (now - self._snap_last_time) * 1000.0
        else:
            self._snap_candidate = cand
            self._snap_dwell = 0.0
        self._snap_last_time = now

        snapped = cand is not None and self._snap_dwell >= DOCK_DWELL_MS
        if snapped:
            if _current_position(settings) != cand[2]:
                if cand[2] in BORDER_POSITIONS:
                    settings.dock_mode = "EDGE"
                    settings.edge_position = cand[2]
                else:
                    settings.dock_mode = "CORNER"
                    settings.corner_position = cand[2]
                # Re-anchor at the latched dock so releasing the snap
                # continues from the snapped position.
                self._start_offset = (
                    int(round((cand[0] - x_margin) / ui_scale)),
                    int(round((cand[1] - y_margin) / ui_scale)),
                )
                self._start_mouse = (mouse_x, mouse_y)
            state.snapped_position = cand[2]
            state.drag_preview = None
        else:
            state.snapped_position = None
            state.drag_preview = (origin_x, origin_y)


class ResizeDragController:
    """Own one panel width-resize drag session (left/right edge grabs).

    The grab writes the Max Width setting live, clamped to the safe bounds
    (and, in FREE mode, to the room beyond the fixed edge), following the
    edge-band model Nodemap uses for its minimap resize.
    """

    __slots__ = (
        "_area",
        "_min_width",
        "_region",
        "_side",
        "_space",
        "_start_max_width",
        "_start_mouse_x",
        "_start_offset",
        "_start_panel_rect",
    )

    def __init__(self) -> None:
        """Initialize no resize session."""
        self.clear()

    def clear(self) -> None:
        """Forget the resize session, if any."""
        self._area = None
        self._space = None
        self._region = None
        self._side = "right"
        self._start_mouse_x = 0.0
        self._start_max_width = 0
        self._start_offset = (0, 0)
        self._start_panel_rect = (0.0, 0.0, 0.0, 0.0)
        self._min_width = MIN_MAX_WIDGET_WIDTH

    @property
    def active(self) -> bool:
        """Return True while a resize session is pinned."""
        return self._area is not None

    def pinned_context(self):
        """Return the pinned ``(area, space, region, tree)``, or None when invalid."""
        return _pinned_context(self)

    @staticmethod
    def handle_at(context, area, space, region, state, mouse_x: float, mouse_y: float) -> str | None:
        """Return the resize side under the cursor, or None outside the edge bands."""
        panel_rect = _published_frame(state).panel_rect
        if panel_rect is None:
            return None
        preferences = get_addon_preferences(context)
        if preferences is None:
            return None
        settings = preferences.settings
        if settings.use_compact_mode:
            # Compact mode shows a single menu button with no view strip to
            # widen, so its edges carry no resize grab.
            return None
        ui_scale = _get_ui_scale()
        corner = _current_position(settings)
        reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
        safe = _get_safe_bounds(area, region)
        margins = _get_margins(space, corner, ui_scale, reserve)
        return _get_resize_side(panel_rect, corner, mouse_x, mouse_y, ui_scale, safe, margins)

    def begin(self, context, area, space, region, state, side: str, mouse_x: float) -> None:
        """Start a resize drag from *side* at the cursor's region X."""
        preferences = get_addon_preferences(context)
        panel_rect = _published_frame(state).panel_rect
        if preferences is None or panel_rect is None:
            return
        settings = preferences.settings
        self._area = area
        self._space = space
        self._region = region
        self._side = side
        self._start_mouse_x = float(mouse_x)
        self._start_max_width = int(settings.max_width)
        self._start_offset = (int(settings.offset_x), int(settings.offset_y))
        self._start_panel_rect = tuple(panel_rect)
        self._min_width = max(MIN_MAX_WIDGET_WIDTH, int(getattr(state, "min_max_width", 0) or 0))
        state.resizing = True
        state.resize_side = side
        state.resize_clamped = False

    def apply(self, context, area, space, region, state, mouse_x: float, mouse_y: float) -> None:
        """Update Max Width from the cursor delta, clamped to the room available."""
        preferences = get_addon_preferences(context)
        if preferences is None or not self.active:
            return
        settings = preferences.settings
        ui_scale = _get_ui_scale()
        corner = _current_position(settings)
        reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
        safe = _get_safe_bounds(area, region)
        sx, _sy, ex, _ey = safe
        x_margin, y_margin, margin = _get_margins(space, corner, ui_scale, reserve)

        dx = float(mouse_x) - self._start_mouse_x
        d_w = -dx if self._side == "left" else dx
        # Top/bottom border docks keep the panel centered, so a grab there
        # grows both opposite edges while each moves half the cursor delta;
        # double it so the grabbed edge still tracks the cursor.
        if corner in ("TOP_BORDER", "BOTTOM_BORDER"):
            d_w *= 2.0

        upper = max(self._min_width, int((ex - sx - 2.0 * x_margin) / ui_scale))
        new_width = max(self._min_width, min(upper, int(self._start_max_width + d_w / ui_scale)))
        room_capped = False
        free_origin_x = None
        if corner == "FREE":
            # The grabbed edge may not cross the safe bounds, and the size
            # caps at the room beyond the fixed edge so the opposite edge
            # never slides along a border once the grab reaches it.
            start_w, start_h = self._start_panel_rect[2], self._start_panel_rect[3]
            free_origin_x, _origin_y = clamp_free_rect(
                x_margin + self._start_offset[0] * ui_scale,
                y_margin + self._start_offset[1] * ui_scale,
                start_w,
                start_h,
                safe,
                x_margin,
                y_margin,
                margin,
            )
            if self._side == "right":
                room = int((ex - x_margin - free_origin_x) / ui_scale)
            else:
                room = int((free_origin_x + start_w - sx - x_margin) / ui_scale)
            room_capped = new_width > room
            new_width = max(self._min_width, min(new_width, room))

        state.resize_side = self._side
        state.resize_clamped = new_width <= self._min_width or new_width >= upper or room_capped
        # Write only on change: every assignment fires the preference's
        # redraw update, and a drag moves on most mouse-move events.
        if settings.max_width != new_width:
            settings.max_width = new_width
        if corner == "FREE" and free_origin_x is not None:
            if self._side == "right":
                # Pin the offset to the displayed left edge, so a border
                # press cannot shove that edge away.
                new_offset_x = int(round((free_origin_x - x_margin) / ui_scale))
            else:
                # Keep the fixed right edge put: the anchor shifts by the
                # effective (clamped) size change only.
                new_offset_x = self._start_offset[0] - (new_width - self._start_max_width)
            if settings.offset_x != new_offset_x:
                settings.offset_x = new_offset_x

    def finish(self, state) -> None:
        """End the resize on *state* and forget the session."""
        state.clear_resize()
        self.clear()

    def stop(self) -> None:
        """Forget the session and clear the resize flags on its area state."""
        if self._area is None:
            return
        try:
            resize_state = _state(self._area.as_pointer())
            resize_state.clear_resize()
        except (AttributeError, ReferenceError):
            pass
        self.clear()


class StripScrollController:
    """Own the saved-view strip's scroll gesture for one modal operator."""

    __slots__ = ("_drag_x",)

    def __init__(self) -> None:
        """Initialize no middle-drag in progress."""
        self._drag_x = None

    @property
    def dragging(self) -> bool:
        """Return True while a middle-drag pan is in progress."""
        return self._drag_x is not None

    def clear(self) -> None:
        """Forget any middle-drag in progress."""
        self._drag_x = None

    def scroll(self, state, delta: float) -> bool:
        """Shift the saved-view strip by *delta* pixels; True when it moved."""
        new_x = min(max(state.scroll_x + delta, 0.0), state.scroll_max)
        if new_x == state.scroll_x:
            return False
        state.scroll_x = new_x
        # The buttons slid under the cursor: no stale view hover or press stays lit.
        if _view_index(state.hovered) is not None:
            state.hovered = None
        if _view_index(state.pressed) is not None:
            state.pressed = None
        return True

    def wheel(self, context, state, event_type: str) -> bool:
        """Scroll the strip by one wheel notch; True when it moved."""
        preferences = get_addon_preferences(context)
        settings = preferences.settings if preferences is not None else None
        step = round(BUTTON_SIZE * _get_widget_scale(settings) * SCROLL_WHEEL_STEP)
        direction = -1 if event_type == "WHEELUPMOUSE" else 1
        return self.scroll(state, direction * step)

    def begin_drag(self, mouse_x: float) -> None:
        """Start a middle-drag pan at *mouse_x*."""
        self._drag_x = mouse_x

    def drag_to(self, state, mouse_x: float) -> bool:
        """Pan the strip to *mouse_x*; True when it moved."""
        if self._drag_x is None:
            return False
        dx = mouse_x - self._drag_x
        if not dx:
            return False
        self._drag_x = mouse_x
        return self.scroll(state, -dx)

    def end_drag(self) -> bool:
        """End a middle-drag pan; True when one was in progress."""
        if self._drag_x is None:
            return False
        self._drag_x = None
        return True

    def edge_scroll(self, state, mouse_x: float, band_x0: float, band_x1: float, widget_scale: float) -> bool:
        """Scroll the strip toward the cut edge the cursor sits in; True when it moved.

        Only an overflowing strip scrolls, and only inside the fade zone at
        either edge, so a drag near a cut edge slides the strip under the
        cursor and keeps buttons past the cut reachable.
        """
        if state.scroll_max <= 0.0:
            return False
        zone = min(round(SCROLL_FADE_WIDTH * widget_scale), (band_x1 - band_x0) * 0.25)
        if mouse_x >= band_x0 + zone and mouse_x <= band_x1 - zone:
            return False
        step = max(1.0, round(BUTTON_SIZE * widget_scale * SCROLL_WHEEL_STEP) * _REORDER_AUTOSCROLL_RATIO)
        return self.scroll(state, -step if mouse_x < band_x0 + zone else step)


class ReorderDragController:
    """Own the saved-view press session for one modal operator.

    A press on a view button arms the session. In reorder mode, a cursor
    drift past the click threshold turns it into a drag that lifts the
    button and drops it on another position; a release within the threshold
    stays a click, which restores the view instead of moving it. In switch
    mode, the press frames its view at once and the held drag switches to
    each button it crosses onto. A press on a tree card arms the session
    for the card's run of views, which the drag lifts as one block; *length*
    carries the run and *from_card* marks the press as the card's, so a
    single-view card lifts its card too. A card press in switch mode focuses
    its tree at once, and the held drag switches to each card it crosses
    onto instead of lifting the run.
    """

    __slots__ = (
        "_active",
        "_area",
        "_from_card",
        "_grab_dx",
        "_grab_dy",
        "_index",
        "_length",
        "_region",
        "_scrubbed",
        "_space",
        "_start_x",
        "_start_y",
        "_switch",
    )

    def __init__(self) -> None:
        """Initialize no armed press."""
        self.clear()

    def clear(self) -> None:
        """Forget the armed press, any running drag, and the scrub memory."""
        self._area = None
        self._space = None
        self._region = None
        self._index = None
        self._active = False
        self._length = 1
        self._from_card = False
        self._switch = False
        self._scrubbed = None
        self._start_x = 0.0
        self._start_y = 0.0
        self._grab_dx = 0.0
        self._grab_dy = 0.0

    @property
    def armed(self) -> bool:
        """Return True while a view-button press is armed."""
        return self._index is not None

    @property
    def active(self) -> bool:
        """Return True while a drag-reorder is running."""
        return self._active

    @property
    def switch(self) -> bool:
        """Return True while the session scrubs view switches instead of reordering."""
        return self._switch

    @property
    def index(self) -> int | None:
        """Return the armed view button's listed position, or None."""
        return self._index

    @property
    def length(self) -> int:
        """Return the number of views the armed press drags, one for a button."""
        return self._length

    @property
    def from_card(self) -> bool:
        """Return True when the armed press landed on a tree card."""
        return self._from_card

    @property
    def scrubbed(self) -> int | None:
        """Return the last view position the switch-scrub framed, or None."""
        return self._scrubbed

    def mark_scrubbed(self, index: int) -> None:
        """Remember *index* as the view the switch-scrub last framed."""
        self._scrubbed = index

    def begin(
        self,
        area,
        space,
        region,
        index: int,
        mouse_x: float,
        mouse_y: float,
        length: int = 1,
        from_card: bool = False,
        switch: bool = False,
    ) -> None:
        """Arm the press on the view at *index*, pinned to this area.

        *length* is the run a tree card's press lifts; one view stays a
        plain button drag. *from_card* marks the press as the card's, so the
        drag lifts the card over its run even for a single view. *switch*
        turns the session into a switch-scrub: the press frames *index* at
        once, or focuses the card's tree for a card press, and the held drag
        switches to each button or card it crosses onto instead of lifting
        for a reorder.
        """
        self._area = area
        self._space = space
        self._region = region
        self._index = index
        self._active = False
        self._length = max(1, length)
        self._from_card = from_card
        self._switch = switch
        # A switch press already framed its view or focused its card's tree,
        # so the scrub skips it until the cursor crosses onto another target.
        self._scrubbed = index if switch else None
        self._start_x = mouse_x
        self._start_y = mouse_y

    def pinned_context(self):
        """Return the pinned ``(area, space, region, tree)``, or None when invalid."""
        return _pinned_context(self)

    def crossed_threshold(self, mouse_x: float, mouse_y: float) -> bool:
        """Return True when the cursor has drifted far enough to start the drag.

        Only an armed press can cross; an active drag has already left the
        click behind.
        """
        if self._index is None or self._active:
            return False
        return max(abs(mouse_x - self._start_x), abs(mouse_y - self._start_y)) > _REORDER_DRAG_THRESHOLD

    def activate(self, rect) -> None:
        """Start the drag from the source button's *rect*, keeping the grab point.

        The grab offset is the press position inside the button, so the
        lifted copy follows the cursor without jumping.
        """
        self._active = True
        self._grab_dx = self._start_x - rect[0]
        self._grab_dy = self._start_y - rect[1]

    def preview(self, mouse_x: float, mouse_y: float) -> tuple[float, float]:
        """Return the dragged button's top-left for the cursor at that point."""
        return (mouse_x - self._grab_dx, mouse_y - self._grab_dy)

    def is_click(self, mouse_x: float, mouse_y: float) -> bool:
        """Return True when the release stays within the click drift of the press."""
        if self._index is None:
            return False
        return max(abs(mouse_x - self._start_x), abs(mouse_y - self._start_y)) <= _REORDER_DRAG_THRESHOLD


class MiddleClickController:
    """Own the middle-click memory for the view-button removal gesture."""

    __slots__ = ("_area_ptr", "_index", "_start_x", "_start_y")

    def __init__(self) -> None:
        """Initialize no armed middle click."""
        self._area_ptr = None
        self._index = None
        self._start_x = 0.0
        self._start_y = 0.0

    @property
    def armed(self) -> bool:
        """Return True while a middle-click removal is armed."""
        return self._index is not None

    def clear(self) -> None:
        """Forget the armed middle click."""
        self._area_ptr = None
        self._index = None
        self._start_x = 0.0
        self._start_y = 0.0

    def begin(self, area_ptr: int, index: int, mouse_x: float, mouse_y: float) -> None:
        """Arm the middle-click removal on the view at *index* in *area_ptr*."""
        self._area_ptr = area_ptr
        self._index = index
        self._start_x = mouse_x
        self._start_y = mouse_y

    def take(self, area_ptr: int, mouse_x: float, mouse_y: float, hit) -> int | None:
        """Return the armed index when this release completes the click, else None.

        The release must stay in the armed area, on the same view button,
        and within the click drift threshold; a strip pan or a drift past
        the threshold counts as neither.
        """
        if self._index is None:
            return None
        index = self._index
        armed_area = self._area_ptr
        same_button = hit is not None and hit.kind is HitKind.VIEW and hit.index == index
        near = (
            abs(mouse_x - self._start_x) <= _MIDDLE_CLICK_DISTANCE
            and abs(mouse_y - self._start_y) <= _MIDDLE_CLICK_DISTANCE
        )
        self.clear()
        if armed_area == area_ptr and same_button and near:
            return index
        return None


class DoubleClickController:
    """Own the double-click memory across view-button presses."""

    __slots__ = ("_area_ptr", "_index", "_time", "_x", "_y")

    def __init__(self) -> None:
        """Initialize no remembered press."""
        self._index = None
        self._area_ptr = None
        self._time = 0.0
        self._x = 0.0
        self._y = 0.0

    def clear(self) -> None:
        """Forget the remembered press."""
        self._index = None
        self._area_ptr = None
        self._time = 0.0
        self._x = 0.0
        self._y = 0.0

    def is_double_click(self, context, area, index: int, mouse_x: float, mouse_y: float) -> bool:
        """Return True when *index* was pressed again within the double-click time.

        The second press reaches the modal as a plain PRESS, so the gesture
        is detected from memory across presses; a match resets the memory
        so a triple click does not fire the action twice.
        """
        now = time.perf_counter()
        timeout = float(context.preferences.inputs.mouse_double_click_time) / 1000.0
        area_ptr = area.as_pointer() if area is not None else None
        is_double = (
            self._index == index
            and self._area_ptr == area_ptr
            and now - self._time <= timeout
            and abs(mouse_x - self._x) <= _DOUBLE_CLICK_DISTANCE
            and abs(mouse_y - self._y) <= _DOUBLE_CLICK_DISTANCE
        )
        if is_double:
            self._index = None
            self._area_ptr = None
            self._time = 0.0
        else:
            self._index = index
            self._area_ptr = area_ptr
            self._time = now
            self._x = mouse_x
            self._y = mouse_y
        return is_double
