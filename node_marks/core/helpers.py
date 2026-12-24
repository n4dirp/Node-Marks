"""Provide shared helpers: preferences lookup, UI scale, editor view rects."""

from __future__ import annotations

import bpy

from .. import __package__ as base_package
from .constants import DEFAULT_MAX_BUTTON_WIDTH, RECT_CLOSE_TOLERANCE, RECT_SIZE_RATIO_CAP


def get_addon_preferences(context=None):
    """Return the Node Marks addon preferences, or None when unavailable."""
    try:
        ctx = context or bpy.context
        if not ctx or not getattr(ctx, "preferences", None):
            return None
        addon = ctx.preferences.addons.get(base_package)
        if addon is None:
            return None
        return addon.preferences
    except (AttributeError, ReferenceError):
        return None


def _get_ui_scale() -> float:
    """Return the Blender UI scale factor, defaulting to 1.0 when unavailable.

    The preference reports 0 in background/headless contexts, where there is
    no window to supply a real scale.
    """
    return float(bpy.context.preferences.system.ui_scale) or 1.0


def _get_widget_scale(settings=None, ui_scale: float | None = None) -> float:
    """Return the overlay widget scale: the UI scale times the Widget Scale preference.

    Keeps the overlay buttons scalable on their own, independent of the
    interface scale; a missing settings group or invalid value falls back to
    the interface scale alone.
    """
    scale = 1.0
    if settings is not None:
        try:
            scale = float(settings.widget_scale)
        except (AttributeError, ReferenceError, TypeError, ValueError):
            scale = 1.0
    return (_get_ui_scale() if ui_scale is None else ui_scale) * max(scale, 0.05)


def _get_max_button_width(settings=None) -> float:
    """Return the saved-view button width cap in interface-scale units.

    The cap bounds the whole button, label included; a missing settings group
    or invalid value falls back to the default cap.
    """
    width = float(DEFAULT_MAX_BUTTON_WIDTH)
    if settings is not None:
        try:
            width = float(settings.max_button_width)
        except (AttributeError, ReferenceError, TypeError, ValueError):
            width = float(DEFAULT_MAX_BUTTON_WIDTH)
    return max(width, 0.0)


def auto_label_enabled(context=None) -> bool:
    """Return True when the Auto Labels setting is on, defaulting to off."""
    preferences = get_addon_preferences(context)
    if preferences is None:
        return False
    return bool(getattr(preferences.settings, "use_auto_labels", False))


def redraw_node_editors() -> None:
    """Tag every Node Editor area for redraw."""
    ctx = bpy.context
    if not ctx or not getattr(ctx, "window_manager", None):
        return
    for window in ctx.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "NODE_EDITOR":
                area.tag_redraw()


def _window_region(area):
    """Return the WINDOW region of *area*, or None when it has none."""
    if area is None:
        return None
    return next((region for region in area.regions if region.type == "WINDOW"), None)


def _area_and_region_under_mouse(context, event):
    """Return the area and WINDOW region under the mouse cursor, or (None, None)."""
    window = getattr(context, "window", None)
    if not window:
        return None, None
    mouse_x, mouse_y = event.mouse_x, event.mouse_y
    for area in window.screen.areas:
        if area.x <= mouse_x <= area.x + area.width and area.y <= mouse_y <= area.y + area.height:
            for region in area.regions:
                if (
                    region.type == "WINDOW"
                    and region.x <= mouse_x <= region.x + region.width
                    and region.y <= mouse_y <= region.y + region.height
                ):
                    return area, region
    return None, None


def _get_visible_rect(region, ui_scale: float | None = None):
    """Return the visible editor viewport rect in tree coordinates, or None.

    Accounts for Blender UI scaling to return unscaled tree coordinates,
    matching the rects saved views store.
    """
    if region is None:
        return None
    try:
        region_w, region_h = region.width, region.height
        view2d = region.view2d
        if not view2d:
            return None
        corner_points = [
            view2d.region_to_view(0, 0),
            view2d.region_to_view(region_w, 0),
            view2d.region_to_view(0, region_h),
            view2d.region_to_view(region_w, region_h),
        ]
        corner_points = [point for point in corner_points if point is not None]
        if not corner_points:
            return None
        if ui_scale is None:
            ui_scale = _get_ui_scale()
        xs = [point[0] / ui_scale for point in corner_points]
        ys = [point[1] / ui_scale for point in corner_points]
        return (min(xs), min(ys), max(xs), max(ys))
    except (AttributeError, ReferenceError, TypeError, ValueError):
        return None


def _rect_size(rect) -> tuple[float, float]:
    """Return the (width, height) of *rect*, floored away from zero."""
    return max(rect[2] - rect[0], 1e-6), max(rect[3] - rect[1], 1e-6)


def _rect_size_ratio(visible, target) -> float:
    """Return the size ratio of *target* to *visible*, capped at ``RECT_SIZE_RATIO_CAP``."""
    cur_w, cur_h = _rect_size(visible)
    des_w, des_h = _rect_size(target)
    return min(max(des_w / cur_w, des_h / cur_h), RECT_SIZE_RATIO_CAP)


def _rect_close(visible, target, region) -> bool:
    """Return True when the editor viewport already frames *target*."""
    if not visible or not target or region is None:
        return False
    ratio = _rect_size_ratio(visible, target)
    if ratio < 1.0 - RECT_CLOSE_TOLERANCE or ratio > 1.0 + RECT_CLOSE_TOLERANCE:
        return False
    cur_w, cur_h = _rect_size(visible)
    vzx = region.width / cur_w
    vzy = region.height / cur_h
    dcx = (target[0] + target[2] - visible[0] - visible[2]) / 2
    dcy = (target[1] + target[3] - visible[1] - visible[3]) / 2
    return abs(dcx * vzx) <= 0.5 and abs(dcy * vzy) <= 0.5
