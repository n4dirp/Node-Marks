"""Provide the per-event context for overlay interaction.

The modal resolves the editor once per event; this context carries that
resolution and the pointer coordinates local to the editor's WINDOW region.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InteractionContext:
    """Store the resolved editor and pointer for one modal event."""

    area: object
    space: object
    region: object
    tree: object
    mouse_x: float
    mouse_y: float


def _interaction_at(area, space, region, tree, event) -> InteractionContext:
    """Return a context with pointer coordinates local to *region*."""
    return InteractionContext(
        area=area,
        space=space,
        region=region,
        tree=tree,
        mouse_x=event.mouse_x - region.x,
        mouse_y=event.mouse_y - region.y,
    )
