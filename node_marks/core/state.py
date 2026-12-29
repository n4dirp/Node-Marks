"""Hold per-area runtime state for the Node Marks overlay."""

from __future__ import annotations

import time
from dataclasses import dataclass

import bpy

from .helpers import get_addon_preferences
from .overlay import HitEntry, HitTarget, OverlayFrame, Rect


@dataclass
class AreaState:
    """Store overlay visibility and hit-rect hover state for one Node Editor area."""

    # Overlay visibility for this area, initialized from Show by Default.
    enabled: bool = True
    # Saved-view list scope override for this area; None follows the global
    # view_scope default. Set per editor from the overlay's scope button.
    scope: str | None = None
    # Published draw geometry consumed by interaction.
    frame: OverlayFrame | None = None
    # Hit targets in priority order (first match wins), rebuilt by each draw;
    # see HitEntry. The panel rect survives alongside them for move-drag math.
    hits: tuple[HitEntry, ...] = ()
    panel_rect: Rect | None = None
    hovered: HitTarget | None = None
    # Cursor over the widget panel, committed on mouse moves: the outline
    # stays lit when a scroll or a shrinking list drops a stale view hover.
    over_panel: bool = False
    # Left-button press armed on one target; a view press also arms the
    # modal's drag-reorder session, which lifts the button past the click
    # threshold and keeps the press lit while it runs.
    pressed: HitTarget | None = None
    # Right-button press armed on one target: a view button's release opens
    # its actions menu, and Compact Mode's list button release opens the
    # framed view's actions menu, like a saved-view button's right-click.
    pressed_context: HitTarget | None = None
    scroll_x: float = 0.0
    scroll_max: float = 0.0
    # Set when a view was just saved or restored: the next draw scrolls the
    # strip to bring the button at this listed position into view.
    reveal_index: int | None = None
    dragging: bool = False
    drag_preview: tuple[float, float] | None = None
    # Saved-view drag-reorder session: the lifted source position, the
    # current drop-target position, and the dragged button's top-left for
    # the paint, so the overlay lifts the copy and outlines the drop slot.
    reorder_dragging: bool = False
    reorder_index: int | None = None
    reorder_target: int | None = None
    reorder_preview: tuple[float, float] | None = None
    # Number of views the running drag lifts: one for a saved-view button,
    # a tree's whole run for its card.
    reorder_length: int = 1
    # True when the running drag was armed on a tree card, so the paint lifts
    # the card band over the run even when the run is a single view.
    reorder_card: bool = False
    # Panel width-resize session (edge grab): the grabbed/hovered side and
    # whether the drag currently sits clamped at a width limit.
    resizing: bool = False
    resize_side: str | None = None
    resize_clamped: bool = False
    # Narrowest Max Width (interface units) that still fits the pinned
    # chrome after the last draw; the resize drag floors at it.
    min_max_width: int = 0
    # Dock position the current drag has latched to after dwell, or None.
    snapped_position: str | None = None
    # True while a view-switch animation runs in this area (set by the
    # animation controller): the save button's disabled state freezes
    # across it, so the sweeping viewport rect cannot flash the state.
    view_animating: bool = False
    # Target rect of the running animation, so the compact menu can name
    # the view being switched to while the viewport is still sweeping.
    anim_target_rect: Rect | None = None
    # Panel resize animation (Compact Mode toggle from the overlay button):
    # the rect the panel had when the toggle landed and the rect it resizes
    # to, captured by the first draw after the toggle. The animation
    # controller advances the progress on its timer; the draw eases the
    # panel rect between the two.
    panel_animating: bool = False
    panel_anim_start_rect: Rect | None = None
    panel_anim_target_rect: Rect | None = None
    panel_anim_progress: float = 0.0
    panel_anim_total: float = 1.0
    # Last computed save-button disabled state, held while animating.
    save_disabled: bool = False
    # Saved-view search box, per editor: the typed query, its caret index, the
    # focus and blur arming, and the text origin the draw publishes so a click
    # in the pill can map to a caret index. The pill and clear-button rects
    # ride the hit entries instead.
    search_query: str = ""
    search_cursor: int = 0
    search_focused: bool = False
    search_esc_armed: bool = False
    search_text_start_x: float = 0.0

    def clear_panel_anim(self) -> None:
        """Clear the panel resize animation fields."""
        self.panel_animating = False
        self.panel_anim_start_rect = None
        self.panel_anim_target_rect = None
        self.panel_anim_progress = 0.0
        self.panel_anim_total = 1.0

    def animated_panel_rect(self, target_rect: Rect) -> Rect:
        """Return the panel rect for this frame, easing toward *target_rect*.

        The first draw after the toggle captures *target_rect*; later draws
        lerp component-wise from the start rect with a smoothstep ease until
        the controller's timer ticks complete the run and clear the fields.
        """
        if not self.panel_animating or self.panel_anim_start_rect is None:
            return target_rect
        if self.panel_anim_target_rect is None:
            self.panel_anim_target_rect = tuple(target_rect)  # type: ignore[assignment]
        if self.panel_anim_progress >= 1.0:
            self.clear_panel_anim()
            return target_rect
        progress = min(max(self.panel_anim_progress, 0.0), 1.0)
        factor = progress * progress * (3.0 - 2.0 * progress)
        start = self.panel_anim_start_rect
        target = self.panel_anim_target_rect
        return tuple(start[index] + (target[index] - start[index]) * factor for index in range(4))  # type: ignore[return-value]

    def clear_presses(self) -> None:
        """Clear armed left and right presses."""
        self.pressed = None
        self.pressed_context = None

    def clear_reorder(self) -> None:
        """Clear drag-reorder paint fields."""
        self.reorder_dragging = False
        self.reorder_index = None
        self.reorder_target = None
        self.reorder_preview = None
        self.reorder_length = 1
        self.reorder_card = False

    def clear_area_paint(self) -> None:
        """Clear hover, press, reorder, and resize-side paint fields."""
        self.clear_presses()
        self.clear_reorder()
        self.hovered = None
        self.over_panel = False
        self.resize_side = None

    def clear_drag(self) -> None:
        """Clear move-drag paint fields."""
        self.dragging = False
        self.drag_preview = None
        self.snapped_position = None

    def clear_resize(self) -> None:
        """Clear width-resize paint fields."""
        self.resizing = False
        self.resize_side = None
        self.resize_clamped = False

    def clear_search(self) -> None:
        """Clear the search box query, caret, focus, and blur arming."""
        self.search_query = ""
        self.search_cursor = 0
        self.search_focused = False
        self.search_esc_armed = False
        self.search_text_start_x = 0.0


_area_states: dict[int, AreaState] = {}
_window_operators: dict[int, object] = {}
_registration_state: dict[str, bool] = {"done": False}


def _state(area_ptr: int | None = None) -> AreaState:
    """Return the state for *area_ptr*, creating it on first use.

    Defaults to the current context area. A state created for an area starts
    enabled when the Show by Default preference is on.
    """
    if area_ptr is None:
        area = bpy.context.area
        area_ptr = area.as_pointer() if area else 0
    state = _area_states.get(area_ptr)
    if state is None:
        state = AreaState()
        preferences = get_addon_preferences()
        if preferences is not None:
            state.enabled = preferences.settings.show_by_default
        _area_states[area_ptr] = state
    return state


def get_area_scope(area_ptr: int | None) -> str | None:
    """Return the scope override for *area_ptr*, or None when it follows the default.

    Read-only: an area without a state entry has no override and follows the
    global ``view_scope`` default.
    """
    if area_ptr is None:
        return None
    state = _area_states.get(area_ptr)
    return state.scope if state is not None else None


def get_area_search_query(area_ptr: int | None) -> str:
    """Return the raw search query of *area_ptr*, or "" when the area has no state.

    Read-only: the query lives in the per-area runtime state, so each editor
    filters its own saved-view list.
    """
    if area_ptr is None:
        return ""
    state = _area_states.get(area_ptr)
    return state.search_query if state is not None else ""


def clear_all_scope_overrides() -> int:
    """Clear the scope override of every area state, returning how many were cleared."""
    cleared = 0
    for state in _area_states.values():
        if state.scope is not None:
            state.scope = None
            cleared += 1
    return cleared


def _clear_states() -> None:
    """Drop all per-area state and window operator registrations."""
    _area_states.clear()
    _window_operators.clear()


# Seconds between sweeps that drop state for closed Node Editor areas.
_PRUNE_INTERVAL: float = 0.5

_last_prune: float = 0.0


def _prune_states() -> None:
    """Drop state for Node Editor areas that no longer exist.

    An area pointer can be reused by a new area, which would inherit the
    stale entry's hover, press, or animation state; the sweep keeps the
    dict to live areas only.
    """
    window_manager = getattr(bpy.context, "window_manager", None)
    if window_manager is None:
        return
    live: set[int] = set()
    for window in window_manager.windows:
        for area in window.screen.areas:
            if area.type == "NODE_EDITOR":
                live.add(area.as_pointer())
    for area_ptr in list(_area_states):
        if area_ptr not in live:
            del _area_states[area_ptr]


def _maybe_prune_states() -> None:
    """Run the area sweep at most once per prune interval.

    The draw handler calls this every frame; gating keeps the POST_PIXEL
    path allocation-light while stale entries still drop quickly.
    """
    global _last_prune
    now = time.perf_counter()
    if now - _last_prune < _PRUNE_INTERVAL:
        return
    _last_prune = now
    _prune_states()
