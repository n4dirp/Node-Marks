"""Tests for the pure dock-position helpers."""

import importlib.util
import sys
import types
from pathlib import Path

# The package __init__ registers bpy classes, so load the bpy-free position
# module straight from its file behind stub parent packages: it imports
# .constants relatively.
_CORE_PATH = Path(__file__).resolve().parents[1] / "node_marks" / "core"
_PKG = "node_marks_tests"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _CORE_PATH / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


for _stub_name in (_PKG, f"{_PKG}.core"):
    _stub = types.ModuleType(_stub_name)
    _stub.__path__ = []
    sys.modules[_stub_name] = _stub

_load(f"{_PKG}.core.constants", "constants.py")
_position = _load(f"{_PKG}.core.position", "position.py")

_max_width_bound_xs = _position._max_width_bound_xs
_get_safe_bounds = _position._get_safe_bounds
_tree_card_side = _position._tree_card_side
_tree_card_room = _position._tree_card_room
_tree_card_origin = _position._tree_card_origin
_tree_card_alignment = _position._tree_card_alignment


class _StubRegion:
    """Minimal stand-in for a Blender region exposing the attributes `_get_safe_bounds` reads."""

    def __init__(self, type: str, x: int, y: int, width: int, height: int) -> None:
        self.type = type
        self.x = x
        self.y = y
        self.width = width
        self.height = height


class _StubArea:
    """Minimal stand-in for a Blender area holding a list of regions."""

    def __init__(self, regions) -> None:
        self.regions = regions


# A 1000x800 safe area with a 12px margin on every side.
_SAFE = (0.0, 0.0, 1000.0, 800.0)
_MARGINS = (12.0, 12.0, 12.0)


def test_top_left_dock_draws_only_the_right_boundary():
    # Anchored top-left with the cap beyond the panel: the right line sits
    # at panel_x + cap, and the pinned left side draws nothing.
    panel = (12.0, 748.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "TOP_LEFT", _SAFE, _MARGINS, 500.0, 1.0) == (None, 512.0)


def test_boundary_clamps_to_the_safe_margin():
    # A cap past the safe span stops at the far margin instead.
    panel = (12.0, 748.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "TOP_LEFT", _SAFE, _MARGINS, 5000.0, 1.0) == (None, 988.0)


def test_panel_filling_the_cap_draws_nothing():
    # The cap and the panel width match: no empty space beyond the edge.
    panel = (12.0, 748.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "TOP_LEFT", _SAFE, _MARGINS, 300.0, 1.0) == (None, None)


def test_top_right_dock_draws_only_the_left_boundary():
    panel = (688.0, 748.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "TOP_RIGHT", _SAFE, _MARGINS, 500.0, 1.0) == (488.0, None)


def test_centered_border_docks_draw_both_boundaries():
    # The centered docks grow both edges: half the cap on each side.
    panel = (350.0, 748.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "TOP_BORDER", _SAFE, _MARGINS, 500.0, 1.0) == (250.0, 750.0)


def test_free_dock_mid_editor_draws_both_boundaries():
    # Each line marks its own side's stop: the cap from the current left
    # edge on the right, and from the current right edge on the left.
    panel = (350.0, 100.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "FREE", _SAFE, _MARGINS, 500.0, 1.0) == (150.0, 850.0)


def test_free_dock_against_the_right_bound_draws_only_left():
    # The panel touches the right safe margin: the right side is withheld.
    panel = (688.0, 100.0, 300.0, 40.0)
    assert _max_width_bound_xs(panel, "FREE", _SAFE, _MARGINS, 500.0, 1.0) == (488.0, None)


def test_safe_bounds_without_an_area_are_the_full_region():
    window = _StubRegion("WINDOW", 2, 23, 1584, 960)
    assert _get_safe_bounds(None, window) == (0, 0, 1584, 960)


def test_safe_bounds_do_not_double_subtract_a_header_outside_the_window():
    # When the WINDOW region already stops below the header (the Node Editor),
    # the header sits outside the window and is not subtracted a second time.
    window = _StubRegion("WINDOW", 2, 23, 1584, 906)
    area = _StubArea([window, _StubRegion("HEADER", 2, 929, 1584, 26)])
    assert _get_safe_bounds(area, window) == (0, 0, 1584, 906)


def test_tree_card_side_follows_the_dock():
    # The card sits on the side the dock faces away from.
    assert _tree_card_side("TOP_LEFT") == "below"
    assert _tree_card_side("TOP_BORDER") == "below"
    assert _tree_card_side("BOTTOM_LEFT") == "above"
    assert _tree_card_side("BOTTOM_BORDER") == "above"
    # A free placement defaults to below without a widget position.
    assert _tree_card_side("FREE") == "below"


def test_tree_card_side_of_free_follows_the_widget_y():
    # A free widget in the editor's top half keeps the card below; past the
    # safe middle it flips above so the card keeps the roomier side.
    assert _tree_card_side("FREE", 520.0, _SAFE) == "below"
    assert _tree_card_side("FREE", 320.0, _SAFE) == "above"
    # Exactly on the middle stays below.
    assert _tree_card_side("FREE", 400.0, _SAFE) == "below"


def test_tree_card_room_spans_the_safe_width():
    # The card runs across the safe span less the margins on every side.
    assert _tree_card_room(_SAFE, 12.0) == 1000.0 - 24.0


def test_tree_card_origin_tracks_the_dock():
    panel = (100.0, 300.0, 300.0, 40.0)
    gap, card_w, card_h = 4.0, 100.0, 12.0
    # Below a top dock, aligned to the panel's docked edge.
    x, y = _tree_card_origin(panel, "TOP_LEFT", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert (x, y) == (100.0, 284.0)
    x, _y = _tree_card_origin(panel, "TOP_RIGHT", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert x == 300.0
    # A border dock aligns to the panel's nearer safe half: this panel sits
    # in the left half, so the card takes the panel's left edge.
    x, _y = _tree_card_origin(panel, "TOP_BORDER", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert x == 100.0
    # A border panel in the right half takes the panel's right edge instead.
    x, _y = _tree_card_origin((600.0, 300.0, 300.0, 40.0), "TOP_BORDER", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert x == 800.0
    # Above a bottom dock.
    _x, y = _tree_card_origin(panel, "BOTTOM_BORDER", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert y == 344.0


def test_tree_card_alignment_switches_on_the_panel_position():
    # Corners keep their docked side regardless of where the panel sits.
    assert _tree_card_alignment("TOP_LEFT", (600.0, 300.0, 300.0, 40.0), _SAFE) == "left"
    assert _tree_card_alignment("BOTTOM_RIGHT", (100.0, 300.0, 300.0, 40.0), _SAFE) == "right"
    # Border and free placements switch on the safe middle.
    assert _tree_card_alignment("TOP_BORDER", (100.0, 300.0, 300.0, 40.0), _SAFE) == "left"
    assert _tree_card_alignment("BOTTOM_BORDER", (600.0, 300.0, 300.0, 40.0), _SAFE) == "right"
    assert _tree_card_alignment("FREE", (350.0, 300.0, 300.0, 40.0), _SAFE) == "left"
    assert _tree_card_alignment("FREE", (351.0, 300.0, 300.0, 40.0), _SAFE) == "right"


def test_tree_card_origin_of_free_follows_the_widget_y():
    panel = (100.0, 300.0, 300.0, 40.0)
    gap, card_w, card_h = 4.0, 100.0, 12.0
    # The widget's center (320) sits below the safe middle (400): card above.
    _x, y = _tree_card_origin(panel, "FREE", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert y == 344.0
    # The widget's center (520) sits in the top half: card below.
    _x, y = _tree_card_origin((100.0, 500.0, 300.0, 40.0), "FREE", card_w, card_h, gap, _SAFE, 12.0, 12.0, 12.0)
    assert y == 484.0


def test_tree_card_origin_clamps_into_the_safe_bounds():
    # A card past the safe bounds clamps back inside them.
    panel = (100.0, 0.0, 300.0, 40.0)
    _x, y = _tree_card_origin(panel, "TOP_LEFT", 100.0, 12.0, 4.0, _SAFE, 12.0, 12.0, 12.0)
    assert y == 12.0
