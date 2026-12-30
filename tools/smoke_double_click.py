"""Headless smoke test: double-click detection on the overlay view buttons."""

import sys

sys.path.insert(0, r"D:\Blender\Addons\Quick Views")

import node_marks

node_marks.register()

from node_marks.ops.navigate import NODEMARKS_OT_navigate


class FakeInputs:
    mouse_double_click_time = 500  # milliseconds, as Blender stores it


class FakePrefs:
    inputs = FakeInputs()


class FakeCtx:
    preferences = FakePrefs()


ctx = FakeCtx()


class FakeOp:
    """Stand-in carrying the click-memory attributes ``_is_double_click`` reads."""

    _last_click_index = None
    _last_click_time = 0.0
    _last_click_x = 0.0
    _last_click_y = 0.0


# Call the real method unbound; it only touches those attributes.
is_double = NODEMARKS_OT_navigate._is_double_click
op = FakeOp()

# First press records the click but is not a double.
assert is_double(op, ctx, 2, 100.0, 100.0) is False
assert op._last_click_index == 2

# A near press on the same button within the time is a double.
assert is_double(op, ctx, 2, 102.0, 99.0) is True
# A match resets the memory, so a triple click does not fire twice.
assert op._last_click_index is None
assert is_double(op, ctx, 2, 102.0, 99.0) is False

# A different button is never a double of the previous press.
is_double(op, ctx, 0, 50.0, 50.0)
assert is_double(op, ctx, 1, 51.0, 50.0) is False

# Drift beyond the tolerance is not a double.
is_double(op, ctx, 3, 200.0, 200.0)
assert is_double(op, ctx, 3, 210.0, 200.0) is False

node_marks.unregister()
print("DOUBLE-CLICK SMOKE OK")
