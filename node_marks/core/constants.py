"""Shared numeric constants for the Node Marks extension."""

from __future__ import annotations

# Overlay button metrics, in interface-scale units unless noted otherwise.
BUTTON_SIZE: int = 20
# Drawn glyph extent for the 32px grip PNG, in ui_scale units.
BUTTON_ICON_SIZE: int = 16
BUTTON_PADDING: int = 5
BUTTON_TEXT_PADDING: int = 8
# Inset between the index chip and its button's left, top, and bottom edges,
# in interface-scale units.
CHIP_INSET: int = 3
BUTTON_GAP: int = 5
# Gap between consecutive saved-view buttons, kept separate from the chrome
# gap so the strip's rhythm tunes on its own.
VIEW_BUTTON_GAP: int = 3
# Tighter than VIEW_BUTTON_GAP: neighbors of one tree read as a group, and the
# wider gap marks a change of tree.
BUTTON_GROUP_GAP: int = 1
# Extra vertical space between the two text lines of a saved-view button in the global scopes.
BUTTON_LINE_GAP: int = 1
# Width cap for a saved-view button, in interface-scale units; the Max
# Button Width preference overrides it, never below MIN_MAX_BUTTON_WIDTH.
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
# Visual-only scroll indicator beneath the clipped strip: bar height and the
# narrowest thumb width, in widget-scale units.
SCROLL_BAR_HEIGHT: int = 2
SCROLL_BAR_THUMB_MIN: int = 6
# Resting opacity of the scroll indicator thumb, matching the opacity Nodemap
# paints its scrollbars at.
SCROLL_BAR_ALPHA: float = 0.2
# The panel backdrop surrounds the row with this share of the widget roundness.
PANEL_RADIUS_SCALE: float = 1.1
# The panel outline draws at full strength while the cursor hovers the widget
# or works it, and recedes to this share elsewhere, so the frame stops
# competing with the node content.
PANEL_OUTLINE_DIM: float = 0.5
# Mix toward white that brightens the group card the editor shows.
CARD_HIGHLIGHT_MIX: float = 0.3
# Mix toward white for a hovered group card; it compounds on the active mix.
CARD_HOVER_MIX: float = 0.15
# Mix toward white for a pressed group card, the strongest of the card states.
CARD_PRESSED_MIX: float = 0.55

# Dock margins and snap tolerances.
PANEL_MARGIN: int = 12
# Grab width of the panel edge resize bands, in interface-scale units.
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

# Saved-view search box metrics, ported from Nodemap's type-list search pill.
# Width limits of the search pill (widget-scale units): the pill hides below
# the minimum width instead of collapsing, and clamps at the maximum width.
SEARCH_BAR_MIN_WIDTH: float = 64.0
SEARCH_BAR_MAX_WIDTH: float = 116.0
# Inset of the magnifier glyph from the pill's left edge, and gap between the
# glyph and the query text, in interface-scale units. Mirrors Blender's own
# search field: its icon is inset by 4px, then the text sits 2px past the icon
# slot plus the 0.4 widget-unit text margin, which lands the glyph-to-text gap
# at 6px.
SEARCH_ICON_INSET: float = 4.0
SEARCH_ICON_GAP: float = 6.0
# Caret width in the search pill, in widget-scale units.
SEARCH_CARET_WIDTH: float = 2.0
# Longest search query, in characters.
SEARCH_MAX_LENGTH: int = 64
# Placeholder text of the empty search pill.
SEARCH_PLACEHOLDER: str = "Search"
# Opacity of the placeholder text; a typed query keeps the normal text color.
SEARCH_PLACEHOLDER_ALPHA: float = 0.1

# UI text font used for the button labels.
FONT_ID: int = 0
# Label and sublabel font sizes for the overlay buttons, in ui_scale units.
FONT_SIZE: int = 11
SUB_LABEL_FONT_SIZE: int = 9
# Gap between the pin icon and the tree name, in widget-scale units.
TREE_CHIP_ICON_GAP: int = 4
# Opacity of the tree-name marker's text and pin icon, dimmed so the marker
# reads as quiet text on the panel rather than a container.
TREE_CHIP_TEXT_ALPHA: float = 0.7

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
