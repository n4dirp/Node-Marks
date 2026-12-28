"""Tests for the pure overlay hit-target contracts."""

import importlib.util
import sys
import types
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parents[1] / "node_marks" / "core" / "overlay.py"
_spec = importlib.util.spec_from_file_location("node_marks_core_overlay", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_overlay = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _overlay
_spec.loader.exec_module(_overlay)

HitEntry = _overlay.HitEntry
HitKind = _overlay.HitKind
OverlayFrame = _overlay.OverlayFrame
_hit_test = _overlay._hit_test
_published_frame = _overlay._published_frame
_rect_contains = _overlay._rect_contains
_target_of = _overlay._target_of
_view_index = _overlay._view_index


def test_rect_contains_includes_edges_and_rejects_missing_rect() -> None:
    rect = (10.0, 20.0, 30.0, 40.0)
    assert _rect_contains(rect, 10.0, 20.0)
    assert _rect_contains(rect, 40.0, 60.0)
    assert not _rect_contains(rect, 41.0, 60.0)
    assert not _rect_contains(None, 10.0, 20.0)


def test_hit_test_uses_priority_order() -> None:
    group = HitEntry(HitKind.GROUP, (0.0, 0.0, 20.0, 10.0), 0, 2)
    view = HitEntry(HitKind.VIEW, (0.0, 0.0, 20.0, 10.0), 0)
    assert _hit_test([group, view], 5.0, 5.0) is group
    assert _hit_test([view, group], 5.0, 5.0) is view


def test_tree_card_pin_leads_the_card_in_priority_order() -> None:
    pin = HitEntry(HitKind.TREE_CARD_PIN, (80.0, 0.0, 16.0, 20.0))
    card = HitEntry(HitKind.TREE_CARD, (0.0, 0.0, 100.0, 20.0))
    assert _hit_test([pin, card], 88.0, 10.0) is pin
    assert _hit_test([pin, card], 40.0, 10.0) is card


def test_scrolled_view_requires_the_visible_strip_band() -> None:
    view = HitEntry(HitKind.VIEW, (0.0, 0.0, 20.0, 10.0), 1)
    strip = HitEntry(HitKind.STRIP, (0.0, 0.0, 5.0, 10.0))
    assert _hit_test([view, strip], 3.0, 5.0) is view
    assert _hit_test([view, strip], 8.0, 5.0) is None


def test_target_helpers_preserve_view_indices() -> None:
    entry = HitEntry(HitKind.VIEW, (0.0, 0.0, 20.0, 10.0), 3)
    target = _target_of(entry)
    assert _view_index(target) == 3
    assert _view_index((HitKind.MENU, None)) is None
    assert _view_index(None) is None


def test_published_frame_returns_the_current_frame() -> None:
    frame = OverlayFrame(hits=(), panel_rect=(0.0, 0.0, 20.0, 20.0), strip_rect=None)
    state = types.SimpleNamespace(frame=frame, hits=(), panel_rect=None)
    assert _published_frame(state) is frame


def test_published_frame_falls_back_to_legacy_state_fields() -> None:
    strip = HitEntry(HitKind.STRIP, (0.0, 0.0, 10.0, 10.0))
    state = types.SimpleNamespace(frame=None, hits=(strip,), panel_rect=(0.0, 0.0, 20.0, 20.0))
    frame = _published_frame(state)
    assert frame.hits == (strip,)
    assert frame.panel_rect == (0.0, 0.0, 20.0, 20.0)
    assert frame.strip_rect == strip.rect
