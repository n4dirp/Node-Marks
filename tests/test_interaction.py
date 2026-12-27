"""Tests for the per-event overlay interaction context."""

import importlib.util
import sys
import types
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parents[1] / "node_marks" / "ops" / "interaction.py"
_spec = importlib.util.spec_from_file_location("node_marks_ops_interaction", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_interaction = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _interaction
_spec.loader.exec_module(_interaction)

InteractionContext = _interaction.InteractionContext
_interaction_at = _interaction._interaction_at


def test_interaction_at_preserves_the_resolved_editor() -> None:
    area = types.SimpleNamespace()
    space = types.SimpleNamespace()
    tree = types.SimpleNamespace()
    region = types.SimpleNamespace(x=100, y=200)
    event = types.SimpleNamespace(mouse_x=130, mouse_y=260)
    context = _interaction_at(area, space, region, tree, event)
    assert isinstance(context, InteractionContext)
    assert context.area is area
    assert context.space is space
    assert context.region is region
    assert context.tree is tree


def test_interaction_at_uses_region_local_pointer_coordinates() -> None:
    region = types.SimpleNamespace(x=100, y=200)
    event = types.SimpleNamespace(mouse_x=130, mouse_y=260)
    context = _interaction_at(None, None, region, None, event)
    assert (context.mouse_x, context.mouse_y) == (30, 60)

    event.mouse_x = 90
    event.mouse_y = 190
    context = _interaction_at(None, None, region, None, event)
    assert (context.mouse_x, context.mouse_y) == (-10, -10)
