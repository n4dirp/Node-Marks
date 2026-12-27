"""Tests for the pure widget layout helpers."""

import importlib.util
import sys
from pathlib import Path

# The package __init__ registers bpy classes, so load the bpy-free helpers
# module straight from its file instead of importing the package.
_MODULE_PATH = Path(__file__).resolve().parents[1] / "node_marks" / "core" / "buttons.py"
_spec = importlib.util.spec_from_file_location("node_marks_core_buttons", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_buttons = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _buttons
_spec.loader.exec_module(_buttons)

_fit_row_width = _buttons._fit_row_width
_group_insertion_index = _buttons._group_insertion_index
_insertion_index = _buttons._insertion_index
_reorder_group_indices = _buttons._reorder_group_indices
_reorder_indices = _buttons._reorder_indices
_span_is_skipped = _buttons._span_is_skipped
_group_gaps = _buttons._group_gaps
_group_spans = _buttons._group_spans
_reveal_scroll = _buttons._reveal_scroll
_scroll_clamp = _buttons._scroll_clamp
_scroll_thumb_metrics = _buttons._scroll_thumb_metrics


def test_fit_row_width_too_narrow_for_chrome() -> None:
    assert _fit_row_width(100, 120, 60, 100, 40) is None


def test_fit_row_width_drops_logo_for_strip_room() -> None:
    # 200 available leaves 80 beside the chrome; the 60px logo would cut
    # the strip below its 40px minimum, so the slot is dropped.
    panel_w, strip_w, show_icon = _fit_row_width(200, 120, 60, 100, 40)
    assert (show_icon, strip_w) == (False, 80)
    assert panel_w == 200


def test_fit_row_width_keeps_logo_when_strip_fits() -> None:
    panel_w, strip_w, show_icon = _fit_row_width(240, 120, 60, 100, 40)
    assert (show_icon, strip_w) == (True, 60)
    assert panel_w == 240


def test_scroll_clamp_bounds_into_overflow() -> None:
    assert _scroll_clamp(999.0, 500.0, 200.0) == (300.0, 300.0)


def test_scroll_clamp_no_overflow() -> None:
    assert _scroll_clamp(-5.0, 100.0, 200.0) == (0.0, 0.0)
    assert _scroll_clamp(10.0, 100.0, 400.0) == (0.0, 0.0)


def test_scroll_thumb_spans_the_visible_share() -> None:
    # 400 of content visible in a 200-wide track: the thumb covers half.
    thumb_w, offset = _scroll_thumb_metrics(200.0, 400.0, 0.0, 200.0, 6.0)
    assert thumb_w == 100.0
    assert offset == 0.0


def test_scroll_thumb_slides_with_the_scroll() -> None:
    thumb_w, offset = _scroll_thumb_metrics(200.0, 400.0, 200.0, 200.0, 6.0)
    assert thumb_w == 100.0
    assert offset == 100.0


def test_scroll_thumb_holds_a_minimum_width() -> None:
    # A tiny visible share: the thumb never narrows below the minimum.
    thumb_w, offset = _scroll_thumb_metrics(200.0, 40000.0, 0.0, 39800.0, 6.0)
    assert thumb_w == 6.0


def test_scroll_thumb_no_overflow_spans_the_track() -> None:
    thumb_w, offset = _scroll_thumb_metrics(200.0, 100.0, 0.0, 0.0, 6.0)
    assert thumb_w == 200.0
    assert offset == 0.0


def test_scroll_thumb_degenerate_inputs() -> None:
    assert _scroll_thumb_metrics(0.0, 400.0, 0.0, 200.0, 6.0) == (0.0, 0.0)
    assert _scroll_thumb_metrics(200.0, 0.0, 0.0, 200.0, 6.0) == (0.0, 0.0)


def test_reveal_scroll_no_overflow_keeps_position() -> None:
    # The row fits the strip: every button is visible, nothing moves.
    assert _reveal_scroll(0.0, 0.0, [50.0, 50.0], [10], 200.0, 1) == 0.0


def test_reveal_scroll_already_visible_keeps_position() -> None:
    # Widths 50+10+50+10+50 = 170 in a 100-wide strip; at offset 20 the
    # band shows [20, 120] and the middle button [60, 110] sits whole.
    widths, gaps = [50.0, 50.0, 50.0], [10, 10]
    assert _reveal_scroll(20.0, 70.0, widths, gaps, 100.0, 1) == 20.0


def test_reveal_scroll_cut_right_aligns_end_to_band_end() -> None:
    # Same row at offset 0: the last button [120, 170] is cut past the
    # right edge; revealing slides until its end meets the band's end.
    widths, gaps = [50.0, 50.0, 50.0], [10, 10]
    assert _reveal_scroll(0.0, 70.0, widths, gaps, 100.0, 2) == 70.0


def test_reveal_scroll_partly_cut_right_moves_minimally() -> None:
    # At offset 50 the last button [120, 170] is cut at 150; the minimal
    # move lands its end on the band's end.
    widths, gaps = [50.0, 50.0, 50.0], [10, 10]
    assert _reveal_scroll(50.0, 70.0, widths, gaps, 100.0, 2) == 70.0


def test_reveal_scroll_cut_left_aligns_start_to_band_start() -> None:
    # At the end offset 70 the first button [0, 50] sits left of the
    # band; revealing slides until its start meets the band's start.
    widths, gaps = [50.0, 50.0, 50.0], [10, 10]
    assert _reveal_scroll(70.0, 70.0, widths, gaps, 100.0, 0) == 0.0


def test_reveal_scroll_partly_cut_left_moves_minimally() -> None:
    # At offset 70 the middle button [60, 110] is cut at its start; the
    # minimal move lands that start on the band's start.
    widths, gaps = [50.0, 50.0, 50.0], [10, 10]
    assert _reveal_scroll(70.0, 70.0, widths, gaps, 100.0, 1) == 60.0


def test_reveal_scroll_last_button_lands_at_scroll_max() -> None:
    # The save case: the new button ends the row, so revealing it fully
    # scrolls to the strip's end.
    widths, gaps = [50.0, 50.0], [10]
    assert _reveal_scroll(0.0, 10.0, widths, gaps, 100.0, 1) == 10.0


def test_reveal_scroll_wider_than_strip_shows_start() -> None:
    # A 150-wide button cannot fit the 100-wide band; the reveal shows
    # its start instead.
    widths, gaps = [50.0, 150.0], [10]
    assert _reveal_scroll(0.0, 110.0, widths, gaps, 100.0, 1) == 60.0


def test_reveal_scroll_out_of_range_index_keeps_position() -> None:
    widths, gaps = [50.0, 50.0], [10]
    assert _reveal_scroll(5.0, 10.0, widths, gaps, 100.0, -1) == 5.0
    assert _reveal_scroll(5.0, 10.0, widths, gaps, 100.0, 2) == 5.0


def test_group_gaps_tightens_same_group_neighbors() -> None:
    # Keys 7, 7, 9: the first pair shares a group and takes the tighter
    # gap, the pair across the group change takes the wider one.
    assert _group_gaps([7, 7, 9], 3, 1) == [1, 3]


def test_group_gaps_all_one_group() -> None:
    assert _group_gaps([4, 4, 4], 3, 1) == [1, 1]


def test_group_gaps_all_distinct_groups() -> None:
    assert _group_gaps([1, 2, 3], 3, 1) == [3, 3]


def test_group_gaps_no_pairs() -> None:
    assert _group_gaps([], 3, 1) == []
    assert _group_gaps([4], 3, 1) == []


def test_group_spans_splits_on_key_change() -> None:
    # Keys 7, 7, 9, 7: the two 7-runs stay separate runs, the 9 alone.
    assert _group_spans([7, 7, 9, 7]) == [(0, 2), (2, 1), (3, 1)]


def test_group_spans_single_group() -> None:
    assert _group_spans([4, 4, 4]) == [(0, 3)]


def test_group_spans_empty_and_single() -> None:
    assert _group_spans([]) == []
    assert _group_spans([1]) == [(0, 1)]


def test_insertion_counts_centers_left_of_the_cursor() -> None:
    # Buttons centered at 25, 85, and 145: a cursor at 100 sits between the
    # second and third, so the gap opens at position 2.
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0), (120.0, 0.0, 50.0, 22.0)]
    assert _insertion_index(100.0, rects, 3) == 2


def test_insertion_at_the_first_center_opens_the_first_gap() -> None:
    # A cursor exactly on the first button's center leaves no center behind.
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _insertion_index(25.0, rects, 2) == 0


def test_insertion_past_the_last_center_clamps_to_the_end() -> None:
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _insertion_index(900.0, rects, 2) == 1


def test_insertion_before_the_first_center_clamps_to_the_start() -> None:
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _insertion_index(-50.0, rects, 2) == 0


def test_insertion_empty_row_returns_zero() -> None:
    assert _insertion_index(10.0, [], 0) == 0


def test_reorder_indices_moves_source_forward() -> None:
    # Source 0 re-entering at position 3 lands between the third and fourth.
    assert _reorder_indices(0, 3, 5) == [1, 2, 3, 0, 4]


def test_reorder_indices_moves_source_back() -> None:
    # Source 2 re-entering at position 0 takes the first slot.
    assert _reorder_indices(2, 0, 5) == [2, 0, 1, 3, 4]


def test_reorder_indices_same_slot_keeps_order() -> None:
    assert _reorder_indices(1, 1, 4) == [0, 1, 2, 3]


def test_group_insertion_counts_centers_left_of_the_cursor() -> None:
    # Buttons centered at 25, 85, and 145: a cursor at 100 sits between the
    # second and third, so the block lands at position 2.
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0), (120.0, 0.0, 50.0, 22.0)]
    assert _group_insertion_index(100.0, rects) == 2


def test_group_insertion_past_the_last_center_takes_the_end() -> None:
    # The group can land past the last remaining button, unlike a single
    # button whose position clamps to its own list.
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _group_insertion_index(900.0, rects) == 2


def test_group_insertion_before_the_first_center_clamps_to_the_start() -> None:
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _group_insertion_index(-50.0, rects) == 0


def test_group_insertion_empty_row_returns_zero() -> None:
    assert _group_insertion_index(10.0, []) == 0


def test_group_insertion_takes_the_next_button_to_the_right() -> None:
    # The cursor past a button's center lands the block after that button.
    rects = [(0.0, 0.0, 50.0, 22.0), (60.0, 0.0, 50.0, 22.0)]
    assert _group_insertion_index(100.0, rects) == 2


def test_reorder_group_indices_moves_block_forward() -> None:
    # The 2..3 run re-entering at position 1 lands between the first and the rest.
    assert _reorder_group_indices(2, 2, 1, 5) == [0, 2, 3, 1, 4]


def test_reorder_group_indices_moves_block_back() -> None:
    assert _reorder_group_indices(1, 2, 0, 4) == [1, 2, 0, 3]


def test_reorder_group_indices_same_slot_keeps_order() -> None:
    assert _reorder_group_indices(1, 2, 1, 4) == [0, 1, 2, 3]


def test_reorder_group_indices_block_at_the_end() -> None:
    # Insertion past the last remaining view lands the block at the end.
    assert _reorder_group_indices(0, 2, 3, 5) == [2, 3, 4, 0, 1]


def test_reorder_group_indices_clamps_insertion() -> None:
    assert _reorder_group_indices(0, 2, 99, 4) == [2, 3, 0, 1]
    assert _reorder_group_indices(2, 2, -5, 4) == [2, 3, 0, 1]


def test_span_is_skipped_only_when_fully_within_the_drag() -> None:
    # A span that is exactly the dragged run is skipped, opening its gap.
    assert _span_is_skipped((2, 2), [2, 3])
    # A span the drag merges with a neighboring run is kept, so that run's
    # card and label stay marked instead of hiding with the block.
    assert not _span_is_skipped((1, 3), [2, 3])
    assert not _span_is_skipped((4, 1), [2, 3])
    # With no drag (empty skip) nothing is skipped.
    assert not _span_is_skipped((0, 1), [])
