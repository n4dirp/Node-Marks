"""Tests for the viewport-aspect expansion of computed view rects."""

import importlib.util
import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1] / "node_marks"

# core/views.py reads bpy properties at class definition time; stub just
# enough of bpy for the module to load under a synthetic package.
_bpy = types.ModuleType("bpy")
_bpy.__path__ = []
_bpy_props = types.ModuleType("bpy.props")
_bpy_props.FloatProperty = lambda **_kwargs: None
_bpy_props.StringProperty = lambda **_kwargs: None
_bpy_types = types.ModuleType("bpy.types")
_bpy_types.PropertyGroup = type("PropertyGroup", (), {})
_bpy.props = _bpy_props
_bpy.types = _bpy_types
_bpy.app = types.SimpleNamespace(handlers=types.SimpleNamespace(persistent=lambda func: func))
sys.modules["bpy"] = _bpy
sys.modules["bpy.props"] = _bpy_props
sys.modules["bpy.types"] = _bpy_types


def _make_package(name: str) -> None:
    """Register an empty synthetic package so relative imports resolve."""
    module = types.ModuleType(name)
    module.__path__ = []
    module.__package__ = name
    sys.modules[name] = module


_PKG = "_node_marks_expand_rect_test"
_make_package(_PKG)
_make_package(f"{_PKG}.core")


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


# core/views.py imports the shared helpers first, so they load in order.
for _module in (
    "core.constants",
    "core.helpers",
    "core.labels",
    "core.overlay",
    "core.state",
    "core.search",
    "core.theme",
    "core.views",
):
    _load(_module)
_views = _load("core.views")

_expand = _views._expand_rect_to_viewport


def _region(width: float, height: float):
    """Return a minimal region stand-in carrying the viewport aspect."""
    return types.SimpleNamespace(width=width, height=height)


def test_wide_viewport_grows_rect_width() -> None:
    """A rect narrower than the viewport aspect grows along its width."""
    result = _expand((0.0, 0.0, 100.0, 100.0), _region(800.0, 400.0))
    assert result == (-50.0, 0.0, 150.0, 100.0)


def test_tall_viewport_grows_rect_height() -> None:
    """A rect wider than the viewport aspect grows along its height."""
    result = _expand((0.0, 0.0, 100.0, 100.0), _region(400.0, 800.0))
    assert result == (0.0, -50.0, 100.0, 150.0)


def test_center_is_kept() -> None:
    """The expansion keeps the rect's center fixed."""
    result = _expand((10.0, 20.0, 30.0, 40.0), _region(200.0, 100.0))
    assert result == (0.0, 20.0, 40.0, 40.0)


def test_matching_aspect_is_unchanged() -> None:
    """A rect already at the viewport aspect comes back untouched."""
    rect = (0.0, 0.0, 200.0, 100.0)
    assert _expand(rect, _region(200.0, 100.0)) == rect


def test_missing_region_returns_rect() -> None:
    """A missing region leaves the rect as it is."""
    rect = (1.0, 2.0, 3.0, 4.0)
    assert _expand(rect, None) is rect


def test_degenerate_region_returns_rect() -> None:
    """A region without a usable size leaves the rect as it is."""
    rect = (1.0, 2.0, 3.0, 4.0)
    assert _expand(rect, _region(0.0, 10.0)) is rect
    assert _expand(rect, _region(10.0, 0.0)) is rect
