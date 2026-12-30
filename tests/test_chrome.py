"""Tests for the chrome-button registry and join-row geometry.

pytest runs without bpy: ``core.overlay`` is pure stdlib and loads on its
own, and the registry imports against it under a synthetic package. The
placed joined-row checks live in test_layout.py, which loads the full draw
stack.
"""

import importlib.util
import sys
import types
from dataclasses import dataclass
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


_stub_module("bpy")
_stub_module("blf")

_PKG = "_node_marks_chrome_registry_test"


def _make_package(name: str) -> None:
    """Register an empty synthetic package so relative imports resolve."""
    module = types.ModuleType(name)
    module.__path__ = []
    module.__package__ = name
    sys.modules[name] = module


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


_overlay = _load("core.overlay")
_chrome = _load("core.chrome")

HitKind = _overlay.HitKind
CHROME_BUTTONS = _chrome.CHROME_BUTTONS
CHROME_ORDER = _chrome.CHROME_ORDER
ChromeRow = _chrome.ChromeRow


def test_registry_covers_the_order():
    """Every ordered kind has exactly one registry entry and vice versa."""
    assert set(CHROME_ORDER) == set(CHROME_BUTTONS)
    for kind in CHROME_ORDER:
        assert CHROME_BUTTONS[kind].kind is kind


def test_visibility_gates_buttons_by_setting():
    """The visibility setting drops a button; ungated buttons always stay."""

    @dataclass
    class _Settings:
        show_trees_button: bool = True
        show_scope_button: bool = True
        show_list_menu_button: bool = True
        show_compact_toggle: bool = True
        show_move_button: bool = True

    all_on = _chrome.visible_chrome_buttons(_Settings())
    assert [def_.kind for def_ in all_on] == list(CHROME_ORDER)

    trees_off = _chrome.visible_chrome_buttons(_Settings(show_trees_button=False, show_move_button=False))
    kinds = [def_.kind for def_ in trees_off]
    assert HitKind.TREES not in kinds
    assert HitKind.GRIP not in kinds
    # The save pair carries no visibility setting: it stays on regardless.
    assert HitKind.ADD in kinds
    assert HitKind.CREATE_VIEWS in kinds


def test_group_spans_find_consecutive_runs():
    """Runs of consecutive same-group buttons span; lone or broken groups do not."""
    add = CHROME_BUTTONS[HitKind.ADD]
    create = CHROME_BUTTONS[HitKind.CREATE_VIEWS]
    compact = CHROME_BUTTONS[HitKind.COMPACT_TOGGLE]

    assert _chrome.chrome_group_spans([add, create]) == [(0, 2)]
    assert _chrome.chrome_group_spans([add, create, compact]) == [(0, 2)]
    # A grouped button alone forms no run.
    assert _chrome.chrome_group_spans([compact, add, create]) == [(1, 2)]
    # A different group between two members breaks the run.
    other = CHROME_BUTTONS[HitKind.GRIP]
    assert _chrome.chrome_group_spans([add, other, create]) == []


def test_joined_chrome_kinds_collects_members():
    """The kinds of every row's members collect into one set."""
    row = ChromeRow(
        members=((HitKind.ADD, (0.0, 0.0, 20.0, 20.0)), (HitKind.CREATE_VIEWS, (20.0, 0.0, 20.0, 20.0))),
        rect=(0.0, 0.0, 40.0, 20.0),
    )
    assert _chrome.joined_chrome_kinds([row]) == frozenset({HitKind.ADD, HitKind.CREATE_VIEWS})
    assert _chrome.joined_chrome_kinds([]) == frozenset()


def test_row_fill_geometry_insets_and_rounds():
    """Outer edges inset by the border, seams by half; only row corners round."""
    bw = 0.75
    radius = 2.0
    inner = radius - bw
    seam = bw / 2.0

    # First of two: left edge insets by the full border, right by half.
    fill_x, fill_w, radii = _chrome.row_fill_geometry(10.0, 20.0, 0, 2, bw, radius)
    assert fill_x == 10.0 + bw
    assert fill_w == 20.0 - bw - seam
    assert radii == (inner, seam, seam, inner)

    # Last of two: mirrored insets and rounding.
    fill_x, fill_w, radii = _chrome.row_fill_geometry(30.0, 20.0, 1, 2, bw, radius)
    assert fill_x == 30.0 + seam
    assert fill_w == 20.0 - seam - bw
    assert radii == (seam, inner, inner, seam)

    # Middle of three: both edges inset by half, no corner rounds whole.
    fill_x, fill_w, radii = _chrome.row_fill_geometry(30.0, 20.0, 1, 3, bw, radius)
    assert fill_x == 30.0 + seam
    assert fill_w == 20.0 - 2 * seam
    assert radii == (seam, seam, seam, seam)
