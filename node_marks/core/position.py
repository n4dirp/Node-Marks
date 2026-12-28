"""Compute the overlay panel position from the dock settings.

Covers the dock modes (corner, edge, free), the safe bounds and
margins, and the snap-on-release behavior when the move handle is
dropped near a border.
"""

from __future__ import annotations

from .constants import (
    ASSET_SHELF_HEIGHT,
    CONTEXT_PATH_HEIGHT,
    DEFAULT_MAX_WIDGET_WIDTH,
    DOCK_CORNER_SNAP_RADIUS,
    DOCK_SNAP_CENTER_ZONE_PCT,
    DOCK_SNAP_TOLERANCE,
    PANEL_MARGIN,
    RESIZE_HANDLE_THICKNESS,
)

CORNER_POSITIONS: frozenset[str] = frozenset({"TOP_LEFT", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_RIGHT"})
BORDER_POSITIONS: frozenset[str] = frozenset({"TOP_BORDER", "BOTTOM_BORDER"})


def _snap_sides_for(position: str) -> frozenset[str]:
    """Return the panel border sides facing the given dock *position*.

    Dock names carry their sides as tokens, so an unknown or renamed
    position degrades to no highlight instead of a wrong one.
    """
    return frozenset(token.lower() for token in position.split("_") if token in ("TOP", "BOTTOM", "LEFT", "RIGHT"))


def _current_position(settings) -> str:
    """Resolve the effective dock position from dock_mode + sub-position."""
    mode = getattr(settings, "dock_mode", "EDGE")
    if mode == "FREE":
        return "FREE"
    if mode == "EDGE":
        return getattr(settings, "edge_position", "TOP_BORDER")
    return getattr(settings, "corner_position", "TOP_LEFT")


def _get_safe_bounds(area, region) -> tuple[int, int, int, int]:
    """Return drawable bounds (left, bottom, right, top) inside *region*.

    The tools shelf shrinks the left edge, the asset shelf the bottom,
    and the UI sidebar region the right — so a docked panel never
    slides under the sidebar.
    """
    left = 0
    bottom = 0
    right = region.width
    top = region.height
    if area is None:
        return left, bottom, right, top
    for sub_region in area.regions:
        if sub_region.type == "TOOLS":
            left = max(left, sub_region.width)
        elif "ASSET_SHELF" in sub_region.type:
            bottom = max(bottom, sub_region.height)
        elif sub_region.type == "UI":
            right = min(right, region.width - sub_region.width)
    return int(left), int(bottom), int(right), int(top)


def _get_margins(
    space, corner: str, ui_scale: float, reserve_context_path_space: bool = True
) -> tuple[float, float, float]:
    """Return ``(x_margin, y_margin, margin_bottom)`` for *corner*.

    Adjusts for the breadcrumb context path and the compositor asset
    shelf occupying space near the docked edge. *reserve_context_path_space*
    keeps the panel below the context path; when False the panel may draw
    over it and the reserved band is dropped.
    """
    is_compositor = space is not None and space.node_tree is not None and space.node_tree.type == "COMPOSITING"
    show_asset_shelf = bool(getattr(space, "show_region_asset_shelf", False)) if space is not None else False
    show_context_path = bool(getattr(space.overlay, "show_context_path", False)) if space is not None else False
    if not reserve_context_path_space:
        show_context_path = False

    x_margin = PANEL_MARGIN * ui_scale
    y_margin = x_margin
    margin_bottom = x_margin

    context_margin = (PANEL_MARGIN + CONTEXT_PATH_HEIGHT) * ui_scale
    shelf_margin = (PANEL_MARGIN + ASSET_SHELF_HEIGHT) * ui_scale

    docks_bottom = corner in ("BOTTOM_RIGHT", "BOTTOM_LEFT", "BOTTOM_BORDER")
    if docks_bottom:
        if is_compositor and show_asset_shelf:
            y_margin = shelf_margin
        if show_context_path:
            margin_bottom = context_margin
    else:
        if show_context_path:
            y_margin = context_margin
        if is_compositor and show_asset_shelf:
            margin_bottom = shelf_margin

    return x_margin, y_margin, margin_bottom


def clamp_free_rect(
    x: float,
    y: float,
    w: float,
    h: float,
    safe: tuple[float, float, float, float],
    x_margin: float,
    y_margin: float,
    margin: float,
) -> tuple[float, float]:
    """Return a ``(x, y)`` origin clamped so the ``(w, h)`` rect stays inside safe bounds."""
    sx, sy, ex, ey = safe
    min_x = sx + x_margin
    # A rect wider than the safe span has no valid range; floor the upper
    # bound at the lower one so the origin stays at the safe start instead
    # of inverting past it (a resize mid-drag can shrink the span).
    max_x = max(ex - x_margin - w, min_x)
    min_y = sy + margin
    max_y = max(ey - y_margin - h, min_y)
    return min(max(x, min_x), max_x), min(max(y, min_y), max_y)


def _edge_center(center: float, size: float, safe_min: float, safe_max: float) -> float:
    """Return the origin of a *size* rect centered on *center*, limited by the safe bounds.

    The toolbar and sidebar shrink the safe bounds, so an edge dock keeps
    the editor center and only shifts when the chrome would clip it.
    """
    return min(max(center - size / 2.0, safe_min), max(safe_max - size, safe_min))


def _dock_to_border(
    corner: str,
    safe_x_min: float,
    safe_y_min: float,
    safe_x_max: float,
    safe_y_max: float,
    full_x_min: float,
    full_x_max: float,
    panel_w: float,
    panel_h: float,
    y_margin: float,
) -> tuple[float, float]:
    """Compute the panel origin for a border dock, centered on the editor span.

    The top and bottom docks center on the full editor span limited by the
    safe bounds, so the dock only shifts when the chrome would clip it.
    """
    center_x = (full_x_min + full_x_max) / 2.0
    match corner:
        case "TOP_BORDER":
            return _edge_center(center_x, panel_w, safe_x_min, safe_x_max), safe_y_max - panel_h - y_margin
        case "BOTTOM_BORDER":
            return _edge_center(center_x, panel_w, safe_x_min, safe_x_max), safe_y_min + y_margin
        case _:
            return 0.0, 0.0


def _available_panel_width(
    settings,
    ui_scale: float,
    space,
    area,
    region,
    preview_origin: tuple[float, float] | None = None,
) -> float:
    """Return the widest panel this dock position allows inside the safe bounds.

    *preview_origin* matches the margins of a live move-drag placement, so
    the clamp during a drag follows the docked rules.
    """
    safe = _get_safe_bounds(area, region)
    corner = "FREE" if preview_origin is not None else _current_position(settings)
    x_margin, _y_margin, _margin = _get_margins(space, corner, ui_scale)
    available = max(0.0, (safe[2] - safe[0]) - 2.0 * x_margin)
    cap = float(getattr(settings, "max_width", DEFAULT_MAX_WIDGET_WIDTH)) * ui_scale
    return min(available, cap)


def _tree_card_side(
    position: str,
    widget_center_y: float | None = None,
    safe: tuple[int, int, int, int] | None = None,
) -> str:
    """Return "below" or "above": the panel side the tree-name card sits on.

    The card sits on the side the dock faces away from, so it stays in the
    editor's interior: a top dock carries it below the panel, a bottom dock
    above, and an unknown placement defaults to below. A free placement
    instead follows the widget's Y: the card sits below while the widget is
    in the editor's top half and above once it drops past the middle, so it
    keeps the roomier side. Without the widget position a free placement
    still defaults to below.
    """
    if position == "FREE" and widget_center_y is not None and safe is not None:
        middle_y = (safe[1] + safe[3]) / 2.0
        return "below" if widget_center_y >= middle_y else "above"
    return "above" if "bottom" in _snap_sides_for(position) else "below"


def _tree_card_room(safe: tuple[int, int, int, int], x_margin: float) -> float:
    """Return the horizontal room the tree-name card has across the editor.

    The card spans the safe width on its vertical dock side, so its room is
    the safe span less the margins, whatever the panel's width.
    """
    sx, _sy, ex, _ey = safe
    return max(0.0, (ex - sx) - 2.0 * x_margin)


def _tree_card_alignment(
    position: str, panel_rect: tuple[float, float, float, float], safe: tuple[int, int, int, int]
) -> str:
    """Return "left" or "right": the panel edge the tree-name card aligns to.

    Corner docks align to their docked side. Border and free placements have
    no docked side, so they switch on the panel's position: a panel centered
    in the safe bounds' left half aligns left, and one in the right half
    aligns right, so the card never centers under the panel.
    """
    sides = _snap_sides_for(position)
    if "left" in sides:
        return "left"
    if "right" in sides:
        return "right"
    x, _y, w, _h = panel_rect
    sx, _sy, ex, _ey = safe
    return "left" if x + w / 2.0 <= (sx + ex) / 2.0 else "right"


def _tree_card_origin(
    panel_rect: tuple[float, float, float, float],
    position: str,
    card_w: float,
    card_h: float,
    gap: float,
    safe: tuple[int, int, int, int],
    x_margin: float,
    y_margin: float,
    margin: float,
) -> tuple[float, float]:
    """Return the clamped origin of the tree-name card above or below the panel.

    The card hugs the panel on the side `_tree_card_side` picks and aligns
    horizontally per `_tree_card_alignment`: corner docks take their docked
    edge, while border and free placements switch left or right on the
    panel's position. The result clamps into the safe bounds like a free
    placement.
    """
    x, y, w, h = panel_rect
    side = _tree_card_side(position, y + h / 2.0, safe)
    card_y = y - gap - card_h if side == "below" else y + h + gap
    card_x = x if _tree_card_alignment(position, panel_rect, safe) == "left" else x + w - card_w
    return clamp_free_rect(card_x, card_y, card_w, card_h, safe, x_margin, y_margin, margin)


def _compute_panel_rect(
    settings,
    ui_scale: float,
    space,
    area,
    region,
    panel_w: int,
    panel_h: int,
    preview_origin: tuple[float, float] | None = None,
):
    """Return the panel rect ``(x, y, w, h)`` for the dock settings, or None when it doesn't fit.

    *preview_origin* (a live move-drag position) overrides the docked
    origin, clamped into the safe bounds like a free placement.
    """
    safe = _get_safe_bounds(area, region)
    safe_x_min, safe_y_min, safe_x_max, safe_y_max = safe
    safe_width = safe_x_max - safe_x_min
    safe_height = safe_y_max - safe_y_min
    corner = "FREE" if preview_origin is not None else _current_position(settings)
    reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
    x_margin, y_margin, margin = _get_margins(space, corner, ui_scale, reserve)

    if panel_w > safe_width - 2 * x_margin or panel_h > safe_height - y_margin - margin:
        return None

    if preview_origin is not None:
        origin_x, origin_y = clamp_free_rect(
            preview_origin[0], preview_origin[1], panel_w, panel_h, safe, x_margin, y_margin, margin
        )
        return (round(origin_x), round(origin_y), panel_w, panel_h)

    if corner in CORNER_POSITIONS:
        right = corner in ("TOP_RIGHT", "BOTTOM_RIGHT")
        top = corner in ("TOP_LEFT", "TOP_RIGHT")
        origin_x = safe_x_max - panel_w - x_margin if right else safe_x_min + x_margin
        origin_y = safe_y_max - panel_h - y_margin if top else safe_y_min + y_margin
    elif corner in BORDER_POSITIONS:
        origin_x, origin_y = _dock_to_border(
            corner,
            safe_x_min,
            safe_y_min,
            safe_x_max,
            safe_y_max,
            0.0,
            float(region.width),
            panel_w,
            panel_h,
            y_margin,
        )
    else:
        # FREE: bottom-left anchored at the persisted offsets relative to
        # the window region origin, clamped inside the safe bounds. The
        # safe bounds only clamp: anchoring to them would shift the panel
        # whenever a shelf, toolbar, or sidebar appears or hides.
        origin_x = x_margin + settings.offset_x * ui_scale
        origin_y = y_margin + settings.offset_y * ui_scale
        origin_x, origin_y = clamp_free_rect(origin_x, origin_y, panel_w, panel_h, safe, x_margin, y_margin, margin)
    return (round(origin_x), round(origin_y), panel_w, panel_h)


def _resize_open_sides(
    position: str,
    rect: tuple[float, float, float, float],
    safe: tuple[float, float, float, float] | None,
    margins: tuple[float, float, float] | None,
    ui_scale: float,
) -> tuple[bool, bool]:
    """Return ``(left, right)`` openness for a width resize grab.

    Docked positions withhold the side pinned to a border. A FREE side
    pressed against the safe bounds is withheld too, unless that would
    strip the axis of all handles.
    """
    left = position not in ("TOP_LEFT", "BOTTOM_LEFT")
    right = position not in ("TOP_RIGHT", "BOTTOM_RIGHT")
    if position == "FREE" and safe and margins:
        x, _y, w, _h = rect
        sx, _sy, ex, _ey = safe
        x_margin = margins[0]
        eps = 1.0 * ui_scale
        if left and x <= sx + x_margin + eps:
            left = False
        if right and x + w >= ex - x_margin - eps:
            right = False
        if not left and not right:
            left = right = True
    return left, right


def _get_resize_side(
    rect: tuple[float, float, float, float],
    position: str,
    mouse_x: float,
    mouse_y: float,
    ui_scale: float,
    safe: tuple[float, float, float, float] | None = None,
    margins: tuple[float, float, float] | None = None,
) -> str | None:
    """Return ``"left"`` or ``"right"`` when the cursor is over that resize band.

    The band runs along the panel's full height inside each open side's
    edge; a pinned side (or a FREE side against the safe bounds) never
    grabs.
    """
    x, y, w, h = rect
    if w <= 0 or h <= 0 or not y <= mouse_y <= y + h:
        return None
    band = RESIZE_HANDLE_THICKNESS * ui_scale
    left_open, right_open = _resize_open_sides(position, rect, safe, margins, ui_scale)
    if left_open and x <= mouse_x <= x + band:
        return "left"
    if right_open and x + w - band <= mouse_x <= x + w:
        return "right"
    return None


def _max_width_bound_xs(
    panel_rect: tuple[float, float, float, float],
    position: str,
    safe: tuple[float, float, float, float],
    margins: tuple[float, float, float],
    max_width_px: float,
    ui_scale: float,
) -> tuple[float | None, float | None]:
    """Return the (left, right) max-width boundary x positions to draw, or None per side.

    A boundary marks where the panel's moving edge would stop at the widest
    width the dock allows: the Max Width cap, or the safe bounds when they
    are narrower. A side draws nothing when it is pinned to a border,
    pressed against the safe bounds, or the panel already fills its width,
    so a boundary only ever sits in the empty space beyond the panel edge.
    """
    x, _y, w, _h = panel_rect
    sx, _sy, ex, _ey = safe
    x_margin = margins[0]
    left_open, right_open = _resize_open_sides(position, panel_rect, safe, margins, ui_scale)
    cap = min(max_width_px, max(0.0, (ex - sx) - 2.0 * x_margin))
    eps = 1.0
    left_x: float | None = None
    right_x: float | None = None
    if position in ("TOP_BORDER", "BOTTOM_BORDER"):
        # The centered docks grow both edges at once, half the width each.
        center = x + w / 2.0
        if right_open:
            candidate = min(center + cap / 2.0, ex - x_margin)
            if candidate > x + w + eps:
                right_x = candidate
        if left_open:
            candidate = max(center - cap / 2.0, sx + x_margin)
            if candidate < x - eps:
                left_x = candidate
    else:
        if right_open:
            candidate = min(x + cap, ex - x_margin)
            if candidate > x + w + eps:
                right_x = candidate
        if left_open:
            candidate = max(x + w - cap, sx + x_margin)
            if candidate < x - eps:
                left_x = candidate
    return left_x, right_x


def _nearest_dock(
    x: float,
    y: float,
    w: float,
    h: float,
    safe: tuple[int, int, int, int],
    full_x_min: float,
    full_x_max: float,
    x_margin: float,
    y_margin: float,
    margin: float,
    ui_scale: float,
) -> tuple[float, float, str] | None:
    """Return the snapped ``(x, y, position)`` when a dragged rect is near a dock.

    Corners snap within a wide radius and win over edges; edge docks also
    require the panel near the border's docked position and centered on its
    free axis, so free dragging never latches by accident.
    """
    sx, sy, ex, ey = safe
    tol = DOCK_SNAP_TOLERANCE * ui_scale
    corner_tol = DOCK_CORNER_SNAP_RADIUS * ui_scale
    left_target = sx + x_margin
    right_target = ex - x_margin
    bottom_target = sy + margin
    top_target = ey - y_margin

    near_bottom = abs(y - bottom_target) <= tol
    near_top = abs((y + h) - top_target) <= tol

    corner_left = abs(x - left_target) <= corner_tol
    corner_right = abs((x + w) - right_target) <= corner_tol
    corner_bottom = abs(y - bottom_target) <= corner_tol
    corner_top = abs((y + h) - top_target) <= corner_tol

    if corner_left and corner_top:
        return left_target, top_target - h, "TOP_LEFT"
    if corner_right and corner_top:
        return right_target - w, top_target - h, "TOP_RIGHT"
    if corner_left and corner_bottom:
        return left_target, bottom_target, "BOTTOM_LEFT"
    if corner_right and corner_bottom:
        return right_target - w, bottom_target, "BOTTOM_RIGHT"

    center_tol_x = (ex - sx) * DOCK_SNAP_CENTER_ZONE_PCT / 100.0
    border_x = _edge_center((full_x_min + full_x_max) / 2.0, w, sx, ex)
    centered_x = abs(x - border_x) <= center_tol_x

    if near_top and centered_x:
        return border_x, top_target - h, "TOP_BORDER"
    if near_bottom and centered_x:
        return border_x, bottom_target, "BOTTOM_BORDER"
    return None
