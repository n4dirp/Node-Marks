"""Tests for the saved-view search box: pure query matching and the pill's slot.

pytest runs without bpy, so the Blender modules the draw stack imports at
module level are stubbed, and the layout modules load under a synthetic
package so their relative imports resolve.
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


# Stub the Blender modules the search stack imports at module level.
_stub_module("bpy")
_stub_module("blf")
_stub_module("mathutils", Matrix=object)
_gpu = _stub_module("gpu")
_gpu.types = types.SimpleNamespace(
    GPUStageInterfaceInfo=object,
    GPUShader=object,
    GPUShaderCreateInfo=object,
)
_stub_module("gpu_extras").batch = _stub_module("gpu_extras.batch", batch_for_shader=object)

# The pure query matcher loads straight from its file.
_search_spec = importlib.util.spec_from_file_location("node_marks_core_search", _ROOT / "core" / "search.py")
assert _search_spec is not None and _search_spec.loader is not None
_search = importlib.util.module_from_spec(_search_spec)
sys.modules[_search_spec.name] = _search
_search_spec.loader.exec_module(_search)

normalize_query = _search.normalize_query
matches = _search.matches

_PKG = "_node_marks_search_test"


def _make_package(name: str) -> None:
    """Register an empty synthetic package so relative imports resolve."""
    module = types.ModuleType(name)
    module.__path__ = []
    module.__package__ = name
    sys.modules[name] = module


_make_package(_PKG)
_make_package(f"{_PKG}.core")
_make_package(f"{_PKG}.draw")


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
    "core.helpers",
    "core.overlay",
    "core.chrome",
    "core.state",
    "core.theme",
    "core.buttons",
    "draw.gpu_draw",
    "draw.icon_textures",
    "draw.button_chrome",
    "draw.search_bar",
):
    _load(_module)
_layout = _load("draw.layout")

_compute_layout = _layout._compute_layout
_build_rects = _layout._build_rects

constants = sys.modules[f"{_PKG}.core.constants"]
HitKind = sys.modules[f"{_PKG}.core.overlay"].HitKind


def _measure(text: str, font_size: int) -> float:
    """Stand-in for blf text measurement: a fixed share of the font size per char."""
    return len(text) * font_size * 0.55


class _StubView:
    """Minimal saved-view stand-in exposing the label `_button_label` reads."""

    def __init__(self, label: str) -> None:
        self.label = label


def _base_kwargs(**overrides):
    """Return a full `_compute_layout` keyword set with an empty row."""
    kwargs = dict(
        views=[],
        tree_keys=[],
        scope="TREE",
        compact=False,
        show_list_menu=False,
        show_scope_button=True,
        show_move_button=True,
        scope_icon_available=True,
        widget_scale=1.0,
        max_button_width=200.0,
        available_w=800,
        framed_position=None,
        framed_label="",
        scroll_x=0.0,
        reveal_index=None,
        measure=_measure,
        show_search_bar=False,
    )
    kwargs.update(overrides)
    return kwargs


def test_normalize_query_strips_and_lowercases():
    assert normalize_query("  OverView  ") == "overview"
    assert normalize_query("") == ""


def test_matches_is_a_case_insensitive_substring():
    # The pre-normalized query matches each lowercased term as a substring.
    assert matches("over", "Overview")
    assert matches("detail", ("Overview", "Detail"))
    assert matches("view", ("Overview", "Detail"))
    assert not matches("grid", ("Overview", "Detail"))
    assert not matches("", "Overview")


def test_search_slot_clamps_at_the_maximum_width():
    layout = _compute_layout(**_base_kwargs(show_search_bar=True))
    assert layout is not None
    assert layout.search_w == round(constants.SEARCH_BAR_MAX_WIDTH)
    assert layout.search_slot_w == layout.search_w + round(constants.BUTTON_GAP)


def test_search_slot_hides_below_the_minimum_width():
    # The scope slot eats 80px and the chrome 50, so 150 leaves no room
    # above the pill's minimum width.
    layout = _compute_layout(**_base_kwargs(show_search_bar=True, available_w=150))
    assert layout is not None
    assert layout.search_w == 0
    assert layout.search_slot_w == 0


def test_compact_mode_hides_the_search_slot():
    layout = _compute_layout(**_base_kwargs(show_search_bar=True, compact=True, available_w=400))
    assert layout is not None
    assert layout.search_w == 0


def test_search_rect_sits_after_the_scope_slot_and_leads_its_hits():
    layout = _compute_layout(**_base_kwargs(views=[_StubView("Overview")], tree_keys=[0], show_search_bar=True))
    assert layout is not None
    placed = _build_rects(layout, 0.0, 0.0, search_active=True)
    assert placed.search_rect is not None
    search_x, search_y, search_w, search_h = placed.search_rect
    # The pill sits flush at the strip's start and bottom-aligns with the tabs.
    tab_rect = placed.rects[0]
    assert search_y == tab_rect[1]
    assert search_h == tab_rect[3]
    assert placed.rects[0][0] > search_x + search_w
    # The clear button leads the pill in the priority order.
    kinds = [entry.kind for entry in placed.hits]
    assert kinds.index(HitKind.SEARCH_CLEAR) < kinds.index(HitKind.SEARCH)
    clear_rect = placed.search_clear_rect
    assert clear_rect is not None
    assert clear_rect[0] + clear_rect[2] <= search_x + search_w


def test_no_query_leaves_the_clear_button_out_of_the_hits():
    layout = _compute_layout(**_base_kwargs(views=[_StubView("Overview")], tree_keys=[0], show_search_bar=True))
    assert layout is not None
    placed = _build_rects(layout, 0.0, 0.0, search_active=False)
    assert placed.search_rect is not None
    assert placed.search_clear_rect is None
    assert all(entry.kind is not HitKind.SEARCH_CLEAR for entry in placed.hits)


def test_search_pill_shares_the_chrome_band_in_the_flat_row():
    # The strip is a flat row of tabs; the pill shares the chrome buttons'
    # band, which the tab row fills.
    layout = _compute_layout(
        **_base_kwargs(
            views=[_StubView("Overview")],
            tree_keys=[0],
            scope="SAME_TYPE",
            show_search_bar=True,
        )
    )
    assert layout is not None
    placed = _build_rects(layout, 0.0, 0.0)
    assert placed.search_rect is not None
    assert placed.icon_rect is not None
    assert placed.search_rect[1] == placed.icon_rect[1]
    assert placed.search_rect[3] == placed.icon_rect[3]
    assert placed.search_rect[1] == placed.rects[0][1]


def test_no_match_message_marks_a_query_the_scope_matches_none():
    # The scope lists views but the search keeps none: the strip carries the
    # no-matches message instead of the empty scope's placeholder.
    layout = _compute_layout(**_base_kwargs(show_search_bar=True, search_no_match=True))
    assert layout is not None
    assert layout.placeholder_label == "No Matches"
    placed = _build_rects(layout, 0.0, 0.0)
    assert placed.placeholder_rect is not None


def test_empty_scope_keeps_its_own_placeholder():
    # Without an active no-matches query the empty scope shows no placeholder.
    grouped = _compute_layout(**_base_kwargs(scope="SAME_TYPE"))
    assert grouped is not None
    assert grouped.placeholder_label == ""
    tree_scope = _compute_layout(**_base_kwargs(scope="TREE"))
    assert tree_scope is not None
    assert tree_scope.placeholder_label == ""
