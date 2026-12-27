"""Tests for the overlay gesture controllers.

pytest runs without bpy, so the Blender modules the gesture stack imports at
module level are stubbed, and the modules load under a synthetic package so
their relative imports resolve.
"""

import importlib.util
import sys
import time
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1] / "node_marks"


def _stub_module(name: str, **attrs) -> types.ModuleType:
    """Return a stub module for *name*, creating it when absent."""
    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        sys.modules[name] = module
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


# Stub the Blender module the gesture stack imports at module level.
_stub_module("bpy")

_PKG = "_node_marks_gestures_test"


def _make_package(name: str) -> None:
    """Register an empty synthetic package so relative imports resolve."""
    module = types.ModuleType(name)
    module.__path__ = []
    module.__package__ = name
    sys.modules[name] = module


_make_package(_PKG)
_make_package(f"{_PKG}.core")
_make_package(f"{_PKG}.ops")


def _load(relative: str) -> types.ModuleType:
    """Load a Node Marks module under the synthetic package."""
    name = f"{_PKG}.{relative}"
    path = _ROOT.joinpath(*relative.split(".")).with_suffix(".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_overlay = _load("core.overlay")
for _module in ("core.constants", "core.helpers", "core.position", "core.state"):
    _load(_module)
_state = _load("core.state")
_gestures = _load("ops.gestures")

MiddleClickController = _gestures.MiddleClickController
ReorderDragController = _gestures.ReorderDragController
StripScrollController = _gestures.StripScrollController
DoubleClickController = _gestures.DoubleClickController
AreaState = _state.AreaState
HitEntry = _overlay.HitEntry
HitKind = _overlay.HitKind


def _view_hit(index: int) -> HitEntry:
    """Return a VIEW hit entry at *index*."""
    return HitEntry(HitKind.VIEW, (0.0, 0.0, 10.0, 10.0), index)


def test_take_returns_index_on_same_button() -> None:
    """A release on the armed button within the drift completes the click."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    assert controller.armed
    assert controller.take(7, 102.0, 51.0, _view_hit(2)) == 2


def test_take_accepts_drift_at_the_threshold() -> None:
    """Drift exactly at the click threshold still counts."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    edge = _gestures._MIDDLE_CLICK_DISTANCE
    assert controller.take(7, 100.0 + edge, 50.0 - edge, _view_hit(2)) == 2


def test_take_rejects_drift_past_the_threshold() -> None:
    """A strip pan past the drift threshold does not remove the view."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    past = _gestures._MIDDLE_CLICK_DISTANCE + 1
    assert controller.take(7, 100.0 + past, 50.0, _view_hit(2)) is None


def test_take_rejects_another_button() -> None:
    """A release landing on a different view does not remove the armed one."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    assert controller.take(7, 100.0, 50.0, _view_hit(3)) is None


def test_take_rejects_a_release_off_the_panel() -> None:
    """A release with no hit target does not remove the armed view."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    assert controller.take(7, 100.0, 50.0, None) is None


def test_take_rejects_another_area() -> None:
    """A release in a different area does not complete the armed click."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    assert controller.take(8, 100.0, 50.0, _view_hit(2)) is None


def test_take_clears_the_memory() -> None:
    """One click consumes the armed press; a second release finds nothing."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    assert controller.take(7, 100.0, 50.0, _view_hit(2)) == 2
    assert not controller.armed
    assert controller.take(7, 100.0, 50.0, _view_hit(2)) is None


def test_clear_disarms() -> None:
    """Clearing the controller drops the armed press."""
    controller = MiddleClickController()
    controller.begin(7, 2, 100.0, 50.0)
    controller.clear()
    assert not controller.armed
    assert controller.take(7, 100.0, 50.0, _view_hit(2)) is None


def test_take_without_a_press_returns_none() -> None:
    """A release with no armed press never removes a view."""
    controller = MiddleClickController()
    assert not controller.armed
    assert controller.take(7, 100.0, 50.0, _view_hit(2)) is None


def test_reorder_begin_arms_the_press() -> None:
    """A press on a view button arms the session without starting the drag."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    assert controller.armed
    assert controller.index == 2
    assert not controller.active


def test_reorder_stays_a_click_at_the_threshold() -> None:
    """A drift exactly at the click threshold neither starts the drag nor breaks the click."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    edge = _gestures._REORDER_DRAG_THRESHOLD
    assert not controller.crossed_threshold(100.0 + edge, 50.0)
    assert controller.is_click(100.0 + edge, 50.0)


def test_reorder_activates_past_the_threshold() -> None:
    """A drift past the click threshold starts the drag-reorder."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    past = _gestures._REORDER_DRAG_THRESHOLD + 1
    assert controller.crossed_threshold(100.0 + past, 50.0)


def test_reorder_does_not_cross_twice() -> None:
    """An active drag leaves the click behind; further moves do not re-cross."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    controller.activate((95.0, 45.0, 20.0, 22.0))
    assert controller.active
    assert not controller.crossed_threshold(150.0, 50.0)


def test_reorder_preview_keeps_the_grab_point() -> None:
    """The lifted copy follows the cursor at the press position inside the button."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    # The press sat 5px into a button starting at x=95 and 5px below y=45.
    controller.activate((95.0, 45.0, 20.0, 22.0))
    assert controller.preview(140.0, 80.0) == (135.0, 75.0)


def test_reorder_click_rejects_a_far_release() -> None:
    """A release past the click drift does not complete the click."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    assert controller.is_click(101.0, 51.0)
    past = _gestures._REORDER_DRAG_THRESHOLD + 1
    assert not controller.is_click(100.0 + past, 50.0)


def test_reorder_click_without_a_press_is_false() -> None:
    """A release with no armed press is never a click."""
    controller = ReorderDragController()
    assert not controller.is_click(100.0, 50.0)


def test_reorder_clear_disarms() -> None:
    """Clearing the controller drops the armed press and any drag."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    controller.activate((95.0, 45.0, 20.0, 22.0))
    controller.clear()
    assert not controller.armed
    assert not controller.active
    assert controller.index is None


def test_reorder_pinned_context_drops_an_invalid_pin() -> None:
    """A pin without area, space, or region clears the session."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    assert controller.pinned_context() is None
    assert not controller.armed


def test_reorder_begin_arms_a_group_press() -> None:
    """A tree card press arms the session for the card's whole run of views."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 1, 100.0, 50.0, length=3, from_card=True)
    assert controller.armed
    assert controller.index == 1
    assert controller.length == 3
    assert controller.from_card
    assert not controller.active


def test_reorder_button_press_carries_one_view() -> None:
    """A saved-view button press drags a single view and is not a card press."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    assert controller.length == 1
    assert not controller.from_card


def test_reorder_single_view_card_press_lifts_one_view() -> None:
    """A single-view tree card press marks the card so its band lifts too."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 3, 100.0, 50.0, length=1, from_card=True)
    assert controller.armed
    assert controller.index == 3
    assert controller.length == 1
    assert controller.from_card


def test_reorder_clear_resets_the_group_length() -> None:
    """Clearing the session drops the lifted run back to one view."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 1, 100.0, 50.0, length=3, from_card=True)
    controller.clear()
    assert controller.length == 1
    assert not controller.from_card
    assert not controller.armed


def test_switch_begin_marks_the_scrub_session() -> None:
    """A switch-mode view press arms the session and seeds the framed view."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0, switch=True)
    assert controller.armed
    assert controller.switch
    assert controller.scrubbed == 2


def test_switch_card_press_seeds_the_card_index() -> None:
    """A card press focuses its tree at once, so the scrub seeds its index."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 1, 100.0, 50.0, length=3, from_card=True, switch=True)
    assert controller.switch
    assert controller.scrubbed == 1


def test_mark_scrubbed_tracks_the_last_framed_view() -> None:
    """The scrub remembers the last view it framed, so re-entry skips it."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0, switch=True)
    controller.mark_scrubbed(5)
    assert controller.scrubbed == 5


def test_switch_session_stays_out_of_reorder_mode() -> None:
    """A plain press neither scrubs nor lifts, leaving the reorder drag behind."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0)
    assert not controller.switch
    assert controller.scrubbed is None
    assert controller.crossed_threshold(107.0, 50.0)


def test_clear_resets_the_switch_session() -> None:
    """Clearing drops the switch mode and the scrub memory."""
    controller = ReorderDragController()
    controller.begin(None, None, None, 2, 100.0, 50.0, switch=True)
    controller.mark_scrubbed(5)
    controller.clear()
    assert not controller.switch
    assert controller.scrubbed is None
    assert not controller.armed


def test_edge_scroll_stays_put_inside_the_zone() -> None:
    """A cursor between the edge fade zones leaves the strip where it is."""
    controller = StripScrollController()
    state = AreaState(scroll_x=50.0, scroll_max=100.0)
    assert not controller.edge_scroll(state, 100.0, 0.0, 200.0, 1.0)
    assert state.scroll_x == 50.0


def test_edge_scroll_no_overflow_keeps_position() -> None:
    """A strip that does not overflow never auto-scrolls."""
    controller = StripScrollController()
    state = AreaState(scroll_max=0.0)
    assert not controller.edge_scroll(state, 5.0, 0.0, 200.0, 1.0)
    assert state.scroll_x == 0.0


def test_edge_scroll_steps_up_at_the_left_cut_edge() -> None:
    """A cursor inside the left fade zone slides the strip toward its start."""
    controller = StripScrollController()
    state = AreaState(scroll_x=50.0, scroll_max=100.0)
    assert controller.edge_scroll(state, 5.0, 0.0, 200.0, 1.0)
    assert state.scroll_x < 50.0


def test_edge_scroll_steps_down_at_the_right_cut_edge() -> None:
    """A cursor inside the right fade zone slides the strip toward its end."""
    controller = StripScrollController()
    state = AreaState(scroll_x=50.0, scroll_max=100.0)
    assert controller.edge_scroll(state, 195.0, 0.0, 200.0, 1.0)
    assert state.scroll_x > 50.0


def test_area_state_clear_area_paint_resets_interaction_fields() -> None:
    """The shared cleanup resets every field cleared by the modal sweep."""
    state = AreaState(
        hovered=(HitKind.VIEW, 1),
        over_panel=True,
        pressed=(HitKind.VIEW, 1),
        pressed_context=(HitKind.VIEW, 1),
        reorder_dragging=True,
        reorder_index=1,
        reorder_target=2,
        reorder_preview=(10.0, 20.0),
        reorder_length=3,
        reorder_card=True,
        resize_side="left",
    )
    state.clear_area_paint()
    assert state.hovered is None
    assert not state.over_panel
    assert state.pressed is None
    assert state.pressed_context is None
    assert not state.reorder_dragging
    assert state.reorder_index is None
    assert state.reorder_target is None
    assert state.reorder_preview is None
    assert state.reorder_length == 1
    assert not state.reorder_card
    assert state.resize_side is None


def test_tree_filter_toggle_adds_and_removes_trees() -> None:
    """Selecting a card adds its tree; selecting it again drops it."""
    state = AreaState()
    assert state.tree_filter == ()
    state.toggle_tree_filter(7)
    assert state.tree_filter == (7,)
    state.toggle_tree_filter(8)
    assert state.tree_filter == (7, 8)
    state.toggle_tree_filter(7)
    assert state.tree_filter == (8,)
    state.clear_tree_filter()
    assert state.tree_filter == ()


def test_area_state_clear_drag_and_resize_reset_paint_fields() -> None:
    """Drag and resize cleanup share one state transition API."""
    state = AreaState(
        dragging=True,
        drag_preview=(1.0, 2.0),
        snapped_position="FREE",
        resizing=True,
        resize_side="right",
        resize_clamped=True,
    )
    state.clear_drag()
    assert not state.dragging
    assert state.drag_preview is None
    assert state.snapped_position is None
    state.clear_resize()
    assert not state.resizing
    assert state.resize_side is None
    assert not state.resize_clamped


def test_double_click_uses_the_resolved_area() -> None:
    """Double-click memory follows the modal area, not the global context area."""
    controller = DoubleClickController()
    controller._index = 2
    controller._area_ptr = 7
    controller._time = time.perf_counter()
    controller._x = 100.0
    controller._y = 50.0
    context = types.SimpleNamespace(
        preferences=types.SimpleNamespace(
            inputs=types.SimpleNamespace(mouse_double_click_time=500),
        ),
        area=types.SimpleNamespace(as_pointer=lambda: 8),
    )
    resolved_area = types.SimpleNamespace(as_pointer=lambda: 7)
    assert controller.is_double_click(context, resolved_area, 2, 102.0, 51.0)
    assert controller._index is None
