"""Tests for the saved-view sort criteria and ordering."""

import importlib.util
import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1] / "node_marks"

# core/views.py reads bpy properties at class definition time; stub just
# enough of bpy for the module to load, then patch the tree lookups the sort
# keys resolve through.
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


_PKG = "_node_marks_view_sort_test"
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


# core/views.py imports core.state (per-area scope override), which needs
# core.overlay and core.helpers, so they load first under the synthetic package.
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

_default_sort_by = _views._default_sort_by
_sort_positions = _views._sort_positions
_views._view_tree_label = lambda view: view.owner_name or view.tree_name
_views._view_subtype = lambda view: view.subtype


class _StubView:
    """Minimal saved-view stand-in exposing the fields the sort keys read."""

    def __init__(
        self,
        label: str,
        tree_name: str = "",
        owner_name: str = "",
        tree_type: str | None = None,
        zoom: float = 0.0,
        center_x: float = 0.0,
        center_y: float = 0.0,
        ref_hint: str = "",
        subtype: tuple[str, str] | None = None,
    ) -> None:
        self.label = label
        self.tree_name = tree_name
        self.owner_name = owner_name
        self.tree_type = tree_type
        self.zoom = zoom
        self.center_x = center_x
        self.center_y = center_y
        self.owner_type = ""
        self.ref_hint = ref_hint
        self.subtype = subtype


def _labels(views, order) -> list[str]:
    """Return the labels of *views* in *order*."""
    return [views[position].label for position in order]


def test_default_sort_by_matches_previous_scope_ordering():
    assert _default_sort_by("TREE") == "LABEL"
    assert _default_sort_by("SUB_TYPE") == "TREE"
    assert _default_sort_by("SAME_TYPE") == "TREE"
    assert _default_sort_by("ALL_TYPES") == "TREE_TYPE"
    assert _default_sort_by("UNKNOWN") == "LABEL"


def test_label_sort_is_case_insensitive():
    views = [_StubView("banana"), _StubView("Apple"), _StubView("cherry")]
    assert _labels(views, _sort_positions(views, "LABEL")) == ["Apple", "banana", "cherry"]


def test_tree_sort_groups_by_tree_then_label():
    views = [
        _StubView("A", tree_name="Beta"),
        _StubView("Z", tree_name="Alpha"),
        _StubView("B", tree_name="Alpha"),
    ]
    assert _labels(views, _sort_positions(views, "TREE")) == ["B", "Z", "A"]


def test_tree_sort_keeps_same_named_trees_grouped():
    # The stored identity orders the same-named trees before the label.
    views = [
        _StubView("A", tree_name="Shared", ref_hint="2"),
        _StubView("Z", tree_name="Shared", ref_hint="1"),
    ]
    assert _labels(views, _sort_positions(views, "TREE")) == ["Z", "A"]


def test_tree_type_sort_groups_by_subtype_then_tree_then_view():
    # Sub-type leads: shader trees group by owner kind before their names,
    # ahead of standalone geometry groups, whatever the labels say.
    views = [
        _StubView("Z", owner_name="Mat A", subtype=("OWNER", "MATERIAL")),
        _StubView("A", owner_name="Light A", subtype=("OWNER", "LIGHT")),
        _StubView("M", tree_name="Geo", subtype=("TREE", "GeometryNodeTree")),
    ]
    assert _labels(views, _sort_positions(views, "TREE_TYPE")) == ["A", "Z", "M"]


def test_tree_type_sort_orders_same_subtype_by_tree_then_view():
    views = [
        _StubView("Z", tree_name="Beta", subtype=("TREE", "GeometryNodeTree")),
        _StubView("B", tree_name="Alpha", subtype=("TREE", "GeometryNodeTree")),
        _StubView("A", tree_name="Alpha", subtype=("TREE", "GeometryNodeTree")),
    ]
    assert _labels(views, _sort_positions(views, "TREE_TYPE")) == ["A", "B", "Z"]


def test_reverse_order_flips_the_sorted_list():
    views = [_StubView("banana"), _StubView("Apple"), _StubView("cherry")]
    assert _labels(views, _sort_positions(views, "LABEL", reverse_order=True)) == ["cherry", "banana", "Apple"]


def test_unknown_sort_by_falls_back_to_label():
    views = [_StubView("banana"), _StubView("Apple")]
    assert _labels(views, _sort_positions(views, "UNKNOWN")) == ["Apple", "banana"]
