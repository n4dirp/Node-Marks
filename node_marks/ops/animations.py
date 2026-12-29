"""Provide the eased editor-view switch animation.

A 100fps timer drives smoothstep-eased rect lerps, each tick nudging
the editor view2d one monotonic correction step toward the eased rect
(see ``core/views.py``). The modal operator owns the controller and
feeds it TIMER events.
"""

from __future__ import annotations

import logging

import bpy
from bpy.types import Context

from .. import __package__ as base_package
from ..core.constants import PAN_ANIM_DURATION, PAN_ANIM_INTERVAL, PAN_ANIM_MIN_RATIO
from ..core.helpers import _get_visible_rect, _rect_close, get_addon_preferences
from ..core.state import _state
from ..core.views import _apply_view_rect, _correct_editor_view_once

logger = logging.getLogger(base_package)


def _smooth_view_fac(rect_a, rect_b) -> float:
    """Return the view-animation magnitude factor between two rects in [0, 1].

    Port of ``smooth_view_rect_to_fac`` from ``view2d_ops.cc``: small view
    changes animate in a fraction of the duration while large ones take
    the full duration.
    """
    fac_max = 0.0
    for axis in range(2):
        size_a = max(rect_a[axis + 2] - rect_a[axis], 1e-6)
        size_b = max(rect_b[axis + 2] - rect_b[axis], 1e-6)
        center_a = (rect_a[axis] + rect_a[axis + 2]) / 2.0
        center_b = (rect_b[axis] + rect_b[axis + 2]) / 2.0
        fac_max = max(fac_max, abs(center_a - center_b) / min(size_a, size_b))
        if fac_max >= 1.0:
            break
        fac_max = max(fac_max, (1.0 - min(size_a, size_b) / max(size_a, size_b)) * 2.0)
        if fac_max >= 1.0:
            break
    return min(fac_max, 1.0)


def _rect_lerp(rect_a, rect_b, factor: float) -> list[float]:
    """Return the component-wise lerp from *rect_a* to *rect_b* at *factor*."""
    return [rect_a[index] + (rect_b[index] - rect_a[index]) * factor for index in range(4)]


def _reduce_motion_enabled() -> bool:
    """Return True when the Reduce Motion accessibility option is on."""
    view = getattr(bpy.context.preferences, "view", None)
    return bool(getattr(view, "use_reduce_motion", False))


class AnimationController:
    """Own the editor-view switch animation for one modal operator."""

    __slots__ = (
        "_area",
        "_panel_area",
        "_region",
        "_space",
        "_timer",
        "editor_anim_active",
        "editor_anim_progress",
        "editor_anim_start_rect",
        "editor_anim_target_rect",
        "editor_anim_total",
    )

    def __init__(self) -> None:
        """Initialize idle animation state."""
        self._timer = None
        self._panel_area = None
        self._area = None
        self._space = None
        self._region = None
        self.editor_anim_active = False
        self.editor_anim_progress = 0.0
        self.editor_anim_start_rect: list[float] = [0.0, 0.0, 0.0, 0.0]
        self.editor_anim_target_rect: list[float] = [0.0, 0.0, 0.0, 0.0]
        self.editor_anim_total: float = 1.0

    def create_timer(self, context: Context) -> None:
        """Start the repeating animation timer when it is not already running."""
        if self._timer:
            return
        self._timer = context.window_manager.event_timer_add(PAN_ANIM_INTERVAL, window=context.window)

    def destroy_timer(self, context: Context) -> None:
        """Remove the animation timer when one is running."""
        if self._timer:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except (RuntimeError, ValueError):
                pass
            self._timer = None

    def _animations_enabled(self, context: Context) -> bool:
        """Return True when animations are allowed by preferences and accessibility."""
        if _reduce_motion_enabled():
            return False
        preferences = get_addon_preferences(context)
        return bool(preferences is not None and preferences.settings.use_animations)

    def _total_ticks(self, fac: float) -> float:
        """Return the animation duration in timer ticks for magnitude factor *fac*.

        Matches Blender's ``view2d_smooth_view`` duration scaling: far view
        changes take the full duration while near changes take fewer ticks,
        never below ``PAN_ANIM_MIN_RATIO`` of the full duration.
        """
        total = PAN_ANIM_DURATION / PAN_ANIM_INTERVAL
        return max(min(total * fac, total), total * PAN_ANIM_MIN_RATIO)

    @staticmethod
    def _ease_smooth(progress: float) -> float:
        """Ease-in-out (smoothstep) interpolation for *progress* in [0, 1].

        Matches the timer step of Blender's ``view2d_smooth_view``.
        """
        return progress * progress * (3.0 - 2.0 * progress)

    def try_start(self, context: Context, area, space, region, target_rect, same_tree: bool = True) -> bool:
        """Animate toward *target_rect* when animations are enabled; False otherwise.

        *same_tree* says the restore stays within the editor's current node
        tree (resolved by the caller before any tree switch): cross-tree
        restores always land instantly, since rects from different trees
        share no meaningful sweep. Also return False when animations are
        disabled by preferences or Reduce Motion, or when the viewport
        already frames the target, so the caller can land instantly instead.
        """
        if not same_tree or not self._animations_enabled(context):
            return False
        return self.start_editor_animation(context, area, space, region, target_rect)

    def start_editor_animation(self, context: Context, area, space, region, target_rect) -> bool:
        """Begin animating the editor viewport toward *target_rect*; True when started.

        Return False when the viewport already frames the target, so the
        caller can land instantly instead.
        """
        if area is None or space is None or region is None or target_rect is None:
            return False
        target = [float(value) for value in target_rect]
        if target[2] <= target[0] or target[3] <= target[1]:
            return False
        visible = _get_visible_rect(region)
        if not visible or _rect_close(visible, target, region):
            return False
        # A restart retargets the running animation: release the previous
        # area's frozen save-button state, which _stop_editor_animation
        # would otherwise never clear once _area is overwritten below.
        if self.editor_anim_active and self._area is not None:
            try:
                previous_state = _state(self._area.as_pointer())
                previous_state.view_animating = False
                previous_state.anim_target_rect = None
            except (AttributeError, ReferenceError):
                pass
        self._area = area
        self._space = space
        self._region = region
        self.editor_anim_progress = 0.0
        self.editor_anim_start_rect = list(visible)
        self.editor_anim_target_rect = target
        self.editor_anim_total = self._total_ticks(_smooth_view_fac(visible, target))
        self.editor_anim_active = True
        # Freeze the save button's disabled state for this area's draw
        # layer until the animation stops (see _stop_editor_animation),
        # and publish the target rect so the compact menu can name the
        # view being switched to while the viewport sweeps toward it.
        area_state = _state(area.as_pointer())
        area_state.view_animating = True
        area_state.anim_target_rect = tuple(target)
        self.create_timer(context)
        logger.debug(
            "editor anim start: total=%.1f from=%s to=%s",
            self.editor_anim_total,
            self.editor_anim_start_rect,
            self.editor_anim_target_rect,
        )
        return True

    def apply_editor_animation(self, context: Context) -> None:
        """Step the editor viewport animation forward one timer tick."""
        if not self.editor_anim_active:
            return
        if self._area is None or self._space is None or self._region is None:
            self._stop_editor_animation(context)
            return
        progress = self.editor_anim_progress + 1.0 / self.editor_anim_total
        self.editor_anim_progress = progress
        if progress >= 1.0:
            # Land exactly: one capped correction step can stop short of
            # the target, so loop to the target like the instant path.
            _apply_view_rect(context, self._area, self._space, self._region, self.editor_anim_target_rect)
            self._stop_editor_animation(context)
            return
        desired = _rect_lerp(self.editor_anim_start_rect, self.editor_anim_target_rect, self._ease_smooth(progress))
        _correct_editor_view_once(context, self._area, self._space, self._region, desired)

    def start_panel_animation(self, context: Context, area, start_rect) -> bool:
        """Begin easing the panel from *start_rect* to its next drawn rect.

        Called right after the Compact Mode toggle flips the setting, with
        the panel rect published by the last draw; the next draw captures
        the target rect into the area state. Returns False (and the panel
        resizes instantly) when animations are off or no start rect exists.
        """
        if area is None or start_rect is None or not self._animations_enabled(context):
            return False
        area_state = _state(area.as_pointer())
        area_state.clear_panel_anim()
        area_state.panel_animating = True
        area_state.panel_anim_start_rect = tuple(float(value) for value in start_rect)  # type: ignore[assignment]
        area_state.panel_anim_total = PAN_ANIM_DURATION / PAN_ANIM_INTERVAL
        self._panel_area = area
        self.create_timer(context)
        return True

    def panel_anim_active(self) -> bool:
        """Return True when a panel resize animation is running."""
        return self._panel_area is not None

    def apply_panel_animation(self, context: Context) -> None:
        """Step the panel resize animation forward one timer tick."""
        if self._panel_area is None:
            return
        try:
            area = self._panel_area
            area_state = _state(area.as_pointer())
        except (AttributeError, ReferenceError):
            self._stop_panel_animation(context)
            return
        if not area_state.panel_animating:
            self._panel_area = None
            return
        area_state.panel_anim_progress += 1.0 / area_state.panel_anim_total
        if area_state.panel_anim_progress >= 1.0:
            self._stop_panel_animation(context)
            # The finishing tick still redraws: clearing the animation alone
            # leaves the last eased frame on screen, short of the target rect.
            area.tag_redraw()
            return
        area.tag_redraw()

    def _stop_panel_animation(self, context: Context) -> None:
        """Stop the panel resize animation and clear its fields."""
        if self._panel_area is not None:
            try:
                _state(self._panel_area.as_pointer()).clear_panel_anim()
            except (AttributeError, ReferenceError):
                pass
            self._panel_area = None
        if not self.editor_anim_active:
            self.destroy_timer(context)

    def _stop_editor_animation(self, context: Context) -> None:
        """Stop the editor animation and its timer without snapping anywhere."""
        self.editor_anim_active = False
        if self._area is not None:
            try:
                area_state = _state(self._area.as_pointer())
                area_state.view_animating = False
                area_state.anim_target_rect = None
            except (AttributeError, ReferenceError):
                pass
        if self._panel_area is None:
            self.destroy_timer(context)
