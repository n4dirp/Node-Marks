"""Tests for tree sub-type detection, including geometry node asset traits."""

import importlib.util
import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1] / "node_marks"

# core/views.py reads bpy properties at class definition time; stub just
# enough of bpy for the module to load, then patch the owner lookups the
# sub-type keys resolve through.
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


_PKG = "_node_marks_subtype_test"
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

_tree_subtype = _views._tree_subtype
_geometry_asset_subtype = _views._geometry_asset_subtype
_category_meta = _views._category_meta


class _StubTree:
    """Minimal node-tree stand-in exposing the fields sub-types resolve from."""

    def __init__(
        self,
        bl_idname: str,
        name: str = "",
        is_modifier: bool = False,
        is_tool: bool = False,
    ) -> None:
        self.bl_idname = bl_idname
        self.name = name
        self.is_modifier = is_modifier
        self.is_tool = is_tool


class _StubCollection:
    """Minimal iterable stand-in for a bpy.data ID collection."""

    def __init__(self, items=()) -> None:
        self._items = list(items)

    def __iter__(self):
        return iter(self._items)


def _no_owner(_tree):
    """Pretend no tree is embedded in an owner ID."""
    return None


_views._tree_owner = _no_owner


def test_geometry_modifier_tree_subtypes_by_modifier():
    tree = _StubTree("GeometryNodeTree", is_modifier=True)
    assert _tree_subtype(tree) == ("GEOMETRY", "MODIFIER")


def test_geometry_tool_tree_subtypes_by_tool():
    tree = _StubTree("GeometryNodeTree", is_tool=True)
    assert _tree_subtype(tree) == ("GEOMETRY", "TOOL")


def test_geometry_tree_with_both_traits_counts_as_modifier():
    tree = _StubTree("GeometryNodeTree", is_modifier=True, is_tool=True)
    assert _tree_subtype(tree) == ("GEOMETRY", "MODIFIER")


def test_unmarked_geometry_tree_subtypes_by_tree_type():
    tree = _StubTree("GeometryNodeTree")
    assert _tree_subtype(tree) == ("TREE", "GeometryNodeTree")


def test_tree_without_the_trait_properties_falls_back_to_tree_type():
    tree = types.SimpleNamespace(bl_idname="GeometryNodeTree")
    assert _tree_subtype(tree) == ("TREE", "GeometryNodeTree")


def test_other_tree_types_subtype_by_tree_type():
    assert _tree_subtype(_StubTree("ShaderNodeTree")) == ("TREE", "ShaderNodeTree")
    assert _tree_subtype(_StubTree("CompositorNodeTree")) == ("TREE", "CompositorNodeTree")


def test_missing_tree_has_no_subtype():
    assert _tree_subtype(None) is None


def test_embedded_tree_subtypes_by_owner_kind():
    original_owner = _views._tree_owner
    original_key = _views._owner_type_key
    _views._tree_owner = lambda tree: object()
    _views._owner_type_key = lambda owner: "MATERIAL"
    try:
        assert _tree_subtype(_StubTree("ShaderNodeTree")) == ("OWNER", "MATERIAL")
    finally:
        _views._tree_owner = original_owner
        _views._owner_type_key = original_key


def test_asset_subtype_returns_none_when_unmarked():
    assert _geometry_asset_subtype(_StubTree("GeometryNodeTree")) is None


def test_geometry_asset_texture_keys_split_by_trait():
    modifier_tree = _StubTree("GeometryNodeTree", is_modifier=True)
    tool_tree = _StubTree("GeometryNodeTree", is_tool=True)
    plain_tree = _StubTree("GeometryNodeTree")
    assert _views._tree_mode_texture(modifier_tree) == "mode_geometry_modifier"
    assert _views._tree_mode_texture(tool_tree) == "mode_geometry_tool"
    assert _views._tree_mode_texture(plain_tree) == "mode_geometry"


def test_category_meta_for_geometry_asset_sub_types():
    assert _category_meta(("GEOMETRY", "MODIFIER")) == ("Modifiers", "MODIFIER_DATA")
    assert _category_meta(("GEOMETRY", "TOOL")) == ("Tools", "TOOL_SETTINGS")


def test_category_meta_for_owner_and_tree_type_sub_types():
    assert _category_meta(("OWNER", "MATERIAL")) == ("Materials", "MATERIAL_DATA")
    assert _category_meta(("TREE", "GeometryNodeTree")) == ("Geometry", "GEOMETRY_NODES")


def test_sub_type_scope_lists_only_matching_geometry_asset_trees():
    modifier_tree = _StubTree("GeometryNodeTree", is_modifier=True)
    tool_tree = _StubTree("GeometryNodeTree", is_tool=True)
    plain_tree = _StubTree("GeometryNodeTree")

    class _StubView:
        """Minimal saved-view stand-in carrying the tree it belongs to."""

        def __init__(self, tree) -> None:
            self.tree = tree

    original_view_tree = _views._view_tree
    _views._view_tree = lambda view: view.tree
    try:
        views = [_StubView(modifier_tree), _StubView(tool_tree), _StubView(plain_tree)]
        listed = [
            view
            for view in views
            if _views._view_is_listed(view, "SUB_TYPE", modifier_tree, "GeometryNodeTree")
        ]
        assert listed == [views[0]]
    finally:
        _views._view_tree = original_view_tree


def test_geometry_categories_stay_contiguous_when_interleaved():
    # The flat list order can interleave asset traits, so the geometry group
    # sorts by sub-type first and each category stays a single run.
    modifier_a = _StubTree("GeometryNodeTree", name="Mod A", is_modifier=True)
    plain = _StubTree("GeometryNodeTree", name="Plain")
    modifier_b = _StubTree("GeometryNodeTree", name="Mod B", is_modifier=True)
    _bpy.data = types.SimpleNamespace(
        node_groups=_StubCollection([modifier_a, plain, modifier_b]),
        materials=_StubCollection(),
        worlds=_StubCollection(),
        lights=_StubCollection(),
        scenes=_StubCollection(),
        textures=_StubCollection(),
    )
    try:
        categories = [
            (key, [name for name, _ in entries])
            for key, _tree_type, _label, _icon, entries, _start in _views._tree_categories()
        ]
        assert categories == [
            (("GEOMETRY", "MODIFIER"), ["Mod A", "Mod B"]),
            (("TREE", "GeometryNodeTree"), ["Plain"]),
        ]
    finally:
        del _bpy.data


def test_categories_carry_their_tree_type():
    # The tree menu groups sub-types by tree type, so each category carries it.
    shader_tree = _StubTree("ShaderNodeTree", name="Shader Group")
    geometry_tree = _StubTree("GeometryNodeTree", name="Geometry Group", is_modifier=True)
    _bpy.data = types.SimpleNamespace(
        node_groups=_StubCollection([shader_tree, geometry_tree]),
        materials=_StubCollection(),
        worlds=_StubCollection(),
        lights=_StubCollection(),
        scenes=_StubCollection(),
        textures=_StubCollection(),
    )
    try:
        categories = [
            (key, tree_type)
            for key, tree_type, _label, _icon, _entries, _start in _views._tree_categories()
        ]
        assert categories == [
            (("TREE", "ShaderNodeTree"), "ShaderNodeTree"),
            (("GEOMETRY", "MODIFIER"), "GeometryNodeTree"),
        ]
    finally:
        del _bpy.data