"""Shared numeric constants for the Node Marks extension."""

from __future__ import annotations

# Overlay button metrics, in interface-scale units unless noted otherwise.
BUTTON_SIZE: int = 20
BUTTON_ICON_SIZE: int = 16
BUTTON_PADDING: int = 5
BUTTON_TEXT_PADDING: int = 8

# View Index
VIEW_IDX_CHIP_INSET: int = 3

BUTTON_GAP: int = 5
VIEW_BUTTON_GAP: int = 3
BUTTON_GROUP_GAP: int = 1
BUTTON_LINE_GAP: int = 1
DEFAULT_MAX_BUTTON_WIDTH: int = 150
MIN_MAX_BUTTON_WIDTH: int = BUTTON_SIZE + 2 * BUTTON_TEXT_PADDING
# Width cap for the whole overlay widget, in interface-scale units; a wide
# row of saved views scrolls in its strip instead of spanning the editor.
DEFAULT_MAX_WIDGET_WIDTH: int = 1024
OUTLINE_WIDTH: float = 0.75

# Saved-view strip scrolling: wheel travel per notch as a share of the button
# size, plus the width of the edge fade that dissolves a cut button.
SCROLL_WHEEL_STEP: float = 1.5
SCROLL_FADE_WIDTH: int = 20
SCROLL_BAR_HEIGHT: int = 2
SCROLL_BAR_THUMB_MIN: int = 6
SCROLL_BAR_ALPHA: float = 0.2

# The panel backdrop surrounds the row with this share of the widget roundness.
PANEL_RADIUS_SCALE: float = 1.1
# Inactive overlay panel outline
PANEL_OUTLINE_DIM: float = 0.5

# Node Tree Cards
CARD_HOVER_MIX: float = 0.1
CARD_PRESSED_MIX: float = 0.15

GROUP_CARD_HEIGHT: int = 12
GROUP_CARD_LABEL_INSET: int = 4
TREE_CARD_HEIGHT: int = BUTTON_SIZE
TREE_CARD_ICON_GAP: int = 6
TREE_CHIP_TEXT_ALPHA: float = 0.7

# Dock margins and snap tolerances.
PANEL_MARGIN: int = 12
RESIZE_HANDLE_THICKNESS: int = 5
# Narrowest Max Width the resize drag (and the preference) allows, in
# interface-scale units.
MIN_MAX_WIDGET_WIDTH: int = 100
CONTEXT_PATH_HEIGHT: int = 29
ASSET_SHELF_HEIGHT: int = 24
DOCK_SNAP_TOLERANCE: float = 8.0
DOCK_CORNER_SNAP_RADIUS: float = 20.0
DOCK_SNAP_CENTER_ZONE_PCT: float = 10.0
# A snap candidate must hold this long before the panel latches to it.
DOCK_DWELL_MS: float = 180.0
CHROME_SHADOW_COLOR: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.2)

# Two viewport rects count as framing the same view when their size ratio sits
# within this share of 1.0; the ratio is capped so a degenerate rect cannot blow
# up the comparison (shared by core/helpers.py and core/views.py).
RECT_CLOSE_TOLERANCE: float = 0.005
RECT_SIZE_RATIO_CAP: float = 1e6

SEARCH_BAR_MIN_WIDTH: float = 64.0
SEARCH_BAR_MAX_WIDTH: float = 116.0
SEARCH_ICON_INSET: float = 4.0
SEARCH_ICON_GAP: float = 6.0
SEARCH_CARET_WIDTH: float = 2.0
SEARCH_MAX_LENGTH: int = 64
SEARCH_PLACEHOLDER: str = "Search"
SEARCH_PLACEHOLDER_ALPHA: float = 0.1

# UI text font used for the button labels.
FONT_ID: int = 0
FONT_SIZE: int = 11
SUB_LABEL_FONT_SIZE: int = 9

# Editor-view switch animation: the 100 fps timer interval, the full switch
# duration, and the shortest share of it a near view change may take, scaled
# like Blender's view2d_smooth_view.
PAN_ANIM_INTERVAL: float = 0.01
PAN_ANIM_DURATION: float = 0.12
PAN_ANIM_MIN_RATIO: float = 0.75

# Text shadow: theme UI shadow values with outline fallback (see theme.py).
BLF_SHADOW_OUTLINE: int = 6
TEXT_OUTLINE_ALPHA: float = 0.8
TEXT_OUTLINE_LUMINANCE_THRESHOLD: float = 0.4
# Luminance at which the group card's shared tree label switches to dark
# text, keeping it readable on light card tints.
GROUP_TEXT_LUMINANCE_THRESHOLD: float = 0.4
TEXT_LUMINANCE_R: float = 0.2126
TEXT_LUMINANCE_G: float = 0.7152
TEXT_LUMINANCE_B: float = 0.0722
TEXT_SHADOW_NONE: int = 0
TEXT_SHADOW_TYPE_FALLBACK: int = 3
TEXT_SHADOW_OFFSET_FALLBACK: tuple[int, int] = (0, -1)
TEXT_SHADOW_COLOR_FALLBACK: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.5)

# Custom TRACE level, below DEBUG, for the draw and modal layers. The
# preferences module registers the level name and the Logger.trace method,
# so the lower layers can gate trace output without importing ui/.
TRACE_LEVEL: int = 5
