"""Tests for the modal operator's drag-action resolution.

pytest runs without bpy, so the Blender modules the navigate stack imports at
module level are stubbed, and the modules load under a synthetic package so
their relative imports resolve.
"""

import importlib.util
import sys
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


# Stub the Blender modules the navigate stack imports at module level. The
# operator base class only needs to exist for the class body to evaluate.
class _Operator:
    """Stand-in for bpy.types.Operator."""


class _PropertyGroup:
    """Stand-in for bpy.types.PropertyGroup."""


def _property(*_args, **_kwargs):
    """Return a placeholder for any property constructor."""
    return None


_stub_module("bpy")
_stub_module("blf", size=lambda *_args: None, dimensions=lambda *_args: (0.0, 0.0))
_stub_module(
    "bpy.types",
    Context=object,
    Event=object,
    Operator=_Operator,
    PropertyGroup=_PropertyGroup,
)
_stub_module("bpy.props", FloatProperty=_property, StringProperty=_property)
_handlers = _stub_module("bpy.app.handlers", persistent=lambda func: func)
_app = _stub_module("bpy.app", handlers=_handlers)
sys.modules["bpy"].app = _app

_PKG = "_node_marks_navigate_test"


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


for _module in (
    "core.constants",
    "core.search",
    "core.overlay",
    "core.buttons",
    "core.labels",
    "core.helpers",
    "core.position",
    "core.state",
    "core.theme",
    "core.views",
    "ops.actions",
    "ops.animations",
    "ops.gestures",
    "ops.interaction",
):
    _load(_module)
_navigate = _load("ops.navigate")

_AreaState = sys.modules[f"{_PKG}.core.state"].AreaState
_HitEntry = sys.modules[f"{_PKG}.core.overlay"].HitEntry
_HitKind = sys.modules[f"{_PKG}.core.overlay"].HitKind
_OverlayFrame = sys.modules[f"{_PKG}.core.overlay"].OverlayFrame
_Dispatcher = sys.modules[f"{_PKG}.ops.actions"].OverlayActionDispatcher
_ReorderDragController = sys.modules[f"{_PKG}.ops.gestures"].ReorderDragController


def _fake_context(action: str):
    """Return a context whose preferences report the Drag Action setting."""
    addon = types.SimpleNamespace(
        preferences=types.SimpleNamespace(settings=types.SimpleNamespace(view_drag_action=action))
    )
    return types.SimpleNamespace(preferences=types.SimpleNamespace(addons={_PKG: addon}))


def test_drag_switches_follow_the_setting() -> None:
    """The Drag Action setting decides the press's drag mode."""
    assert not _navigate._drag_switches_views(_fake_context("REORDER"), False)
    assert _navigate._drag_switches_views(_fake_context("SWITCH"), False)


def test_alt_inverts_the_setting() -> None:
    """Alt+drag runs the other option for the press."""
    assert _navigate._drag_switches_views(_fake_context("REORDER"), True)
    assert not _navigate._drag_switches_views(_fake_context("SWITCH"), True)


def test_missing_preferences_fall_back_to_the_setting_default() -> None:
    """A context without preferences reads the setting as Reorder."""
    assert not _navigate._drag_switches_views(None, False)
    assert _navigate._drag_switches_views(None, True)


def _scrub_state() -> _AreaState:
    """Return a state whose strip carries two view buttons side by side."""
    strip = (0.0, 0.0, 100.0, 20.0)
    # View buttons take priority over the strip backdrop, as the draw layer orders them.
    hits = (
        _HitEntry(_HitKind.VIEW, (0.0, 0.0, 20.0, 20.0), 0),
        _HitEntry(_HitKind.VIEW, (25.0, 0.0, 20.0, 20.0), 1),
        _HitEntry(_HitKind.STRIP, strip),
    )
    return _AreaState(frame=_OverlayFrame(hits=hits, panel_rect=strip, strip_rect=strip))


def test_switch_drag_moves_the_lit_button_to_the_crossed_view() -> None:
    """The press and hover lights follow the scrub so one button stays lit."""
    controller = _ReorderDragController()
    controller.begin(None, None, None, 0, 5.0, 10.0, switch=True)
    dispatcher = _Dispatcher(None, controller, None)
    restored: list[int] = []
    original = _Dispatcher._restore_at
    try:
        _Dispatcher._restore_at = lambda self, context, area, space, region, tree, index: restored.append(index)
        state = _scrub_state()
        state.pressed = (_HitKind.VIEW, 0)
        state.hovered = (_HitKind.VIEW, 0)
        dispatcher._update_switch_drag(None, None, None, None, None, state, 30.0, 10.0)
    finally:
        _Dispatcher._restore_at = original
    assert state.pressed == (_HitKind.VIEW, 1)
    assert state.hovered == (_HitKind.VIEW, 1)
    assert restored == [1]
    assert controller.scrubbed == 1


def test_switch_drag_does_not_restep_the_button_under_the_cursor() -> None:
    """Moving within one button, or off the buttons, leaves the held button lit."""
    controller = _ReorderDragController()
    controller.begin(None, None, None, 0, 5.0, 10.0, switch=True)
    dispatcher = _Dispatcher(None, controller, None)
    restored: list[int] = []
    original = _Dispatcher._restore_at
    try:
        _Dispatcher._restore_at = lambda self, context, area, space, region, tree, index: restored.append(index)
        state = _scrub_state()
        dispatcher._update_switch_drag(None, None, None, None, None, state, 30.0, 10.0)
        dispatcher._update_switch_drag(None, None, None, None, None, state, 32.0, 12.0)
        dispatcher._update_switch_drag(None, None, None, None, None, state, 60.0, 10.0)
    finally:
        _Dispatcher._restore_at = original
    assert restored == [1]
    assert state.pressed == (_HitKind.VIEW, 1)
