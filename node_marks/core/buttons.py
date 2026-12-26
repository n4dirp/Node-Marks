"""Provide pure layout helpers for the overlay button row.

These helpers fit the row into the space the dock leaves, clamp the
horizontal scroll of the saved-view strip while its buttons overflow, and
resolve the insertion position of a drag-reorder from the cursor X.
"""

from collections.abc import Sequence


def _chip_height(target_h: float, chip_inset: int) -> int:
    """Return the index chip's height: *target_h* less its inset on both sides."""
    return round(target_h) - 2 * chip_inset


def _insertion_index(mouse_x: float, rects: Sequence[tuple[float, float, float, float]], count: int) -> int:
    """Return the list position the dragged button lands at under the cursor X.

    The position counts the buttons whose centers sit left of the cursor and
    clamps into the list, so the gap opens beside the button the cursor sits
    between and never past either end, whatever the cursor's height.
    """
    if count <= 0:
        return 0
    left = sum(1 for rect in rects if rect[0] + rect[2] / 2 < mouse_x)
    return min(max(left, 0), count - 1)


def _reorder_indices(source: int, insertion: int, count: int) -> list[int]:
    """Return the original view indices in drag-reorder preview order.

    The source index drops out of its slot and re-enters at *insertion*, so
    the preview list and its group keys follow the row the drag reflows into.
    """
    order = [index for index in range(count) if index != source]
    order.insert(insertion, source)
    return order


def _group_insertion_index(mouse_x: float, rects: Sequence[tuple[float, float, float, float]]) -> int:
    """Return the list position the dragged group lands at under the cursor X.

    *rects* are the buttons outside the dragged group, so the group's own
    buttons never move the target. The position counts the buttons whose
    centers sit left of the cursor and clamps into the remaining list, so
    the block can also land past the last button.
    """
    left = sum(1 for rect in rects if rect[0] + rect[2] / 2 < mouse_x)
    return min(max(left, 0), len(rects))


def _reorder_group_indices(start: int, length: int, insertion: int, count: int) -> list[int]:
    """Return the original view indices in group-drag preview order.

    The group's run drops out of its slot and re-enters as a block at
    *insertion* among the remaining views, keeping its own order inside the
    block, so the preview list and its group keys follow the row the drag
    reflows into.
    """
    remaining = [index for index in range(count) if index < start or index >= start + length]
    insertion = min(max(insertion, 0), len(remaining))
    remaining[insertion:insertion] = list(range(start, start + length))
    return remaining


def _span_is_skipped(span: tuple[int, int], skip_indices: Sequence[int]) -> bool:
    """Return True when *span* lies entirely within the dragged *skip_indices*.

    A card or label whose run is fully covered by the dragged positions stays
    hidden while the block follows the cursor. A span the drag merges with a
    neighboring run is not skipped, so that run keeps its card and label.
    """
    start, length = span
    return bool(skip_indices) and all(index in skip_indices for index in range(start, start + length))


def _fit_row_width(
    available_w: int,
    chrome_w: int,
    icon_w: int,
    content_w: int,
    min_strip_w: int,
) -> tuple[int, int, bool] | None:
    """Return ``(panel_w, strip_w, show_icon)`` for the row squeezed into *available_w*.

    *chrome_w* is the row's fixed chrome and *icon_w* the scope button with
    its gap; the scope button is dropped when its room would leave no usable
    strip. None means not even the pinned chrome fits.
    """
    if available_w < chrome_w:
        return None
    # The scope button only earns its room while a usable strip remains
    # beside it; an empty row keeps it as the panel's mark.
    required_strip = min_strip_w if content_w > 0 else 0
    show_icon = icon_w > 0 and available_w - chrome_w - icon_w >= required_strip
    icon_total = icon_w if show_icon else 0
    strip_w = min(content_w, available_w - chrome_w - icon_total)
    return chrome_w + icon_total + strip_w, strip_w, show_icon


def _scroll_clamp(scroll_x: float, content_w: float, strip_w: float) -> tuple[float, float]:
    """Return ``(scroll_x, scroll_max)`` for a strip showing *content_w* inside *strip_w*."""
    scroll_max = max(0.0, content_w - strip_w)
    return min(max(scroll_x, 0.0), scroll_max), scroll_max


def _scroll_thumb_metrics(
    track_w: float,
    content_w: float,
    scroll_x: float,
    scroll_max: float,
    thumb_min: float,
) -> tuple[float, float]:
    """Return ``(thumb_w, thumb_offset)`` for a *track_w* wide scroll indicator.

    The thumb spans the visible share of *content_w*, never thinner than
    *thumb_min*, and its offset slides from the track's start to its end as
    the scroll offset runs from zero to *scroll_max*.
    """
    if track_w <= 0.0 or content_w <= 0.0:
        return 0.0, 0.0
    thumb_w = min(track_w, max(thumb_min, track_w * track_w / content_w))
    ratio = min(max(scroll_x / scroll_max, 0.0), 1.0) if scroll_max > 0.0 else 0.0
    return thumb_w, (track_w - thumb_w) * ratio


def _reveal_scroll(
    scroll_x: float,
    scroll_max: float,
    widths: list[float],
    gaps: list[int],
    strip_w: float,
    index: int,
) -> float:
    """Return the scroll offset that brings the button at *index* into view.

    The offset moves the strip as little as possible; a button wider than
    the band shows its start, and an out-of-range index changes nothing.
    """
    if not 0 <= index < len(widths):
        return scroll_x
    start = float(sum(widths[:index]) + sum(gaps[:index]))
    end = start + widths[index]
    if end - start >= strip_w:
        # Wider than the band: no offset shows it whole, so show its start.
        return min(max(start, 0.0), scroll_max)
    if end - strip_w > scroll_x:
        # Cut off at the right: slide until its end reaches the band's end.
        return min(max(end - strip_w, 0.0), scroll_max)
    if start < scroll_x:
        # Cut off at the left: slide until its start reaches the band's start.
        return min(max(start, 0.0), scroll_max)
    return scroll_x


def _group_gaps(keys: list, gap: int, group_gap: int) -> list[int]:
    """Return the gap between each neighboring pair of a button row.

    Neighbors sharing one group key take the tighter *group_gap*, so each
    group reads as one block; a change of key takes the wider *gap*.
    """
    return [group_gap if keys[index] == keys[index + 1] else gap for index in range(len(keys) - 1)]


def _group_spans(keys: list) -> list[tuple[int, int]]:
    """Return ``(start, length)`` for each contiguous run of one group key.

    Outside This Tree the overlay groups its buttons by owning tree, and
    each run takes one shared tree label.
    """
    spans: list[tuple[int, int]] = []
    start = 0
    for index in range(1, len(keys)):
        if keys[index] != keys[index - 1]:
            spans.append((start, index - start))
            start = index
    if keys:
        spans.append((start, len(keys) - start))
    return spans
