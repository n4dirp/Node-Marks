"""Tests for the pure parts of the reusable button chrome.

pytest runs without bpy, so the Blender modules the draw stack imports at
module level are stubbed, and the chrome modules load under a synthetic
package so their relative imports resolve.
"""

import dataclasses
import importlib.util
import sys
import types
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1] / "node_marks"


def _stub_module(name: str, **attrs) -> types.ModuleType:
    """Return a stub module for *name*, creating it when absent."""
    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        sys.modules[name] = module
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


# Stub the Blender modules the draw stack imports at module level.
_stub_module("bpy")
_stub_module("blf")
_stub_module("mathutils", Matrix=object)
_gpu = _stub_module("gpu")
_gpu.types = types.SimpleNamespace(
    GPUStageInterfaceInfo=object,
    GPUShader=object,
    GPUShaderCreateInfo=object,
)
_stub_module("gpu_extras").batch = _stub_module("gpu_extras.batch", batch_for_shader=object)

_PKG = "_node_marks_chrome_test"


def _make_package(name: str) -> None:
    """Register an empty synthetic package so relative imports resolve."""
    module = types.ModuleType(name)
    module.__path__ = []
    module.__package__ = name
    sys.modules[name] = module


_make_package(_PKG)
_make_package(f"{_PKG}.core")
_make_package(f"{_PKG}.draw")


def _load(relative: str) -> types.ModuleType:
    """Load a Node Marks module under the synthetic package."""
    name = f"{_PKG}.{relative}"
    path = _ROOT.joinpath(*relative.split(".")).with_suffix(".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


for _module in (
    "core.constants",
    "core.helpers",
    "core.overlay",
    "core.chrome",
    "core.state",
    "core.theme",
    "draw.gpu_draw",
    "draw.icon_textures",
):
    _load(_module)
_chrome = _load("draw.button_chrome")

ButtonChrome = _chrome.ButtonChrome
ButtonContent = _chrome.ButtonContent
ButtonSpec = _chrome.ButtonSpec

# A theme-colors dict matching _get_node_editor_theme_colors' keys.
_COLORS = {
    "widget_roundness": 4.0,
    "tool_inner": (0.3, 0.3, 0.3, 1.0),
    "tool_outline": (0.2, 0.2, 0.2, 1.0),
    "tool_selected": (0.28, 0.45, 0.7, 1.0),
    "tool_text": (0.9, 0.9, 0.9, 1.0),
    "tool_text_selected": (1.0, 1.0, 1.0, 1.0),
    "menu_inner": (0.27, 0.27, 0.55, 1.0),
    "menu_outline": (0.15, 0.15, 0.15, 1.0),
    "menu_selected": (0.3, 0.5, 0.75, 1.0),
    "menu_text": (0.88, 0.88, 0.88, 1.0),
    "menu_text_selected": (1.0, 1.0, 1.0, 1.0),
    "regular_inner": (0.4, 0.4, 0.4, 1.0),
    "regular_outline": (0.25, 0.25, 0.25, 1.0),
    "regular_selected": (0.28, 0.45, 0.7, 1.0),
    "regular_text": (0.85, 0.85, 0.85, 1.0),
    "regular_text_selected": (1.0, 1.0, 1.0, 1.0),
    "scroll_item": (0.5, 0.5, 0.5, 1.0),
    "search_background": (0.11, 0.11, 0.11, 1.0),
    "search_background_selected": (0.09, 0.09, 0.09, 1.0),
    "search_outline": (0.24, 0.24, 0.24, 1.0),
    "search_text": (0.9, 0.9, 0.9, 1.0),
    "search_text_selected": (1.0, 1.0, 1.0, 1.0),
    "text_shadow_type": 3,
    "text_shadow_color": (0.0, 0.0, 0.0, 0.5),
    "text_shadow_offset": (0, -1),
    "chrome_background": (0.1, 0.1, 0.1, 1.0),
    "background_border": (1.0, 1.0, 1.0, 0.08),
    "panel_roundness": 4.0,
}


def _measure(text: str, font_size: int) -> float:
    """Stand-in measurement: one pixel per character per font-size point."""
    return float(len(text)) * font_size


class TestButtonSpec:
    def test_defaults(self):
        spec = ButtonSpec()
        assert spec.chrome == ButtonChrome.TOOL
        assert spec.content == ButtonContent.ICON
        assert spec.emboss is True
        assert spec.label == ""
        assert spec.icon is None
        assert spec.icon_beside is True
        assert spec.icon_gap == 0.0
        assert spec.text_font_scale == 1.0
        assert spec.border_alpha == 1.0
        assert spec.arrow is False

    def test_frozen(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            ButtonSpec().label = "View"


class TestContentWidth:
    def test_icon(self):
        spec = ButtonSpec(content=ButtonContent.ICON, icon="add")
        assert _chrome.content_width(spec, 1.0, _measure) == _chrome.BUTTON_ICON_SIZE

    def test_text_single_line(self):
        spec = ButtonSpec(content=ButtonContent.TEXT, label="View")
        # The label draws at int(11 * 1.0) = 11.
        assert _chrome.content_width(spec, 1.0, _measure) == 4 * 11

    def test_icon_text_gap_plus_text_at_font_scale(self):
        spec = ButtonSpec(
            content=ButtonContent.ICON_TEXT,
            label="Any",
            icon="scope",
            icon_gap=2.0,
            text_font_scale=0.8,
        )
        # Gap = max(1, round(2 * 1.0)) = 2; the text draws at round(11 * 0.8) = 9.
        assert _chrome.content_width(spec, 1.0, _measure) == 2 + 3 * 9


class TestLabelFontSizes:
    def test_full_scale(self):
        assert _chrome._label_font_sizes(1.0) == (11, 9)

    def test_shrunk_scale(self):
        # The label shrinks to round(11 * 0.8) = 9; the sublabel keeps
        # the plain sublabel size regardless of the label's font scale.
        assert _chrome._label_font_sizes(1.0, 0.8) == (9, 9)


class TestResolveButtonTheme:
    def test_maps_tool_and_regular_palettes(self):
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        assert theme.radius == 4.0
        assert theme.tool_bg == (0.3, 0.3, 0.3, 1.0)
        assert theme.tool_pressed == (0.28, 0.45, 0.7, 1.0)
        assert theme.menu_bg == (0.27, 0.27, 0.55, 1.0)
        assert theme.menu_pressed == (0.3, 0.5, 0.75, 1.0)
        assert theme.menu_border == (0.15, 0.15, 0.15, 1.0)
        assert theme.regular_bg == (0.4, 0.4, 0.4, 1.0)
        assert theme.regular_selected == (0.28, 0.45, 0.7, 1.0)
        assert theme.scroll_item == (0.5, 0.5, 0.5, 1.0)
        assert theme.text_shadow_offset == (0, -1)
        assert theme.panel_radius == _chrome.PANEL_RADIUS_SCALE * 4.0

    def test_shadow_offset_scales(self):
        theme = _chrome._resolve_button_theme(_COLORS, 2.0)
        assert theme.text_shadow_offset == (0, -2)


class TestInteractionColors:
    def test_pressed_takes_selected_fill(self):
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, text = _chrome.interaction_colors(True, False, theme, ButtonChrome.TOOL)
        assert fill == (0.28, 0.45, 0.7, 1.0)
        assert text == (1.0, 1.0, 1.0, 1.0)

    def test_tab_hover_lightens_the_tool_fill(self):
        # Tabs share the tool palette: hover lightens the tool fill.
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, text = _chrome.interaction_colors(False, True, theme, ButtonChrome.TAB)
        assert fill == _chrome._color_contrast(theme.tool_bg, 1.15)
        assert text == (0.9, 0.9, 0.9, 1.0)

    def test_tab_idle_takes_the_tool_pair(self):
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, text = _chrome.interaction_colors(False, False, theme, ButtonChrome.TAB)
        assert fill == (0.3, 0.3, 0.3, 1.0)
        assert text == (0.9, 0.9, 0.9, 1.0)

    def test_tab_pressed_keeps_the_selected_fill(self):
        # A pressed tab that is not current keeps the tool's selected color,
        # so press feedback never looks like the active view.
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, _text = _chrome.interaction_colors(True, False, theme, ButtonChrome.TAB)
        assert fill == (0.28, 0.45, 0.7, 1.0)

    def test_menu_chrome_uses_menu_palette(self):
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, text = _chrome.interaction_colors(False, False, theme, ButtonChrome.MENU)
        assert fill == (0.27, 0.27, 0.55, 1.0)
        assert text == (0.88, 0.88, 0.88, 1.0)
        selected_fill, selected_text = _chrome.interaction_colors(True, False, theme, ButtonChrome.MENU)
        assert selected_fill == (0.3, 0.5, 0.75, 1.0)
        assert selected_text == (1.0, 1.0, 1.0, 1.0)

    def test_regular_chrome_uses_regular_palette(self):
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        fill, text = _chrome.interaction_colors(False, False, theme, ButtonChrome.REGULAR)
        assert fill == (0.4, 0.4, 0.4, 1.0)
        assert text == (0.85, 0.85, 0.85, 1.0)
        selected_fill, _selected_text = _chrome.interaction_colors(True, False, theme, ButtonChrome.REGULAR)
        assert selected_fill == (0.28, 0.45, 0.7, 1.0)


class TestContrastingColor:
    def test_dark_color_contrasts_white(self):
        theme = sys.modules[f"{_PKG}.core.theme"]
        backdrop = (0.1, 0.1, 0.1, 1.0)
        assert theme._contrasting_color((0.0, 0.0, 0.0, 1.0), backdrop) == (1.0, 1.0, 1.0, 1.0)
        assert theme._contrasting_color((0.9, 0.9, 0.9, 1.0), backdrop) == (0.0, 0.0, 0.0, 1.0)

    def test_translucent_color_composites_over_backdrop(self):
        theme = sys.modules[f"{_PKG}.core.theme"]
        # Fully transparent black over a white backdrop reads as white.
        assert theme._contrasting_color((0.0, 0.0, 0.0, 0.0), (1.0, 1.0, 1.0, 1.0)) == (0.0, 0.0, 0.0, 1.0)

    def test_group_label_text_color_delegates(self):
        theme = sys.modules[f"{_PKG}.core.theme"]
        backdrop = (0.1, 0.1, 0.1, 1.0)
        assert theme._group_label_text_color((0.0, 0.0, 0.0, 1.0), backdrop) == (1.0, 1.0, 1.0, 1.0)


class TestIconSquare:
    def test_standard_square_button_keeps_full_square(self):
        # A BUTTON_SIZE-tall button is exactly the standard square.
        assert _chrome.icon_square((10.0, 100.0, 20.0, 20.0), 1.0) == (10, 100, 20, 20)

    def test_taller_button_centers_the_standard_square(self):
        # A 33-unit-tall rect keeps the 20-unit square centered.
        assert _chrome.icon_square((10.0, 100.0, 40.0, 33.0), 1.0) == (10, 106, 20, 20)

    def test_square_capped_by_tiny_height(self):
        assert _chrome.icon_square((0.0, 0.0, 40.0, 12.0), 1.0) == (0, 0, 12, 12)

    def test_square_offset_is_constant_as_the_panel_moves(self):
        # An odd height leftover centers with a floored offset, so the
        # square sits at the same relative position at every panel pixel
        # instead of flipping parity with round().
        offsets = [_chrome.icon_square((10.0, float(y), 40.0, 35.0), 1.0)[1] - y for y in (100.0, 101.0, 102.0)]
        assert offsets == [7.0, 7.0, 7.0]


class TestPaintGlyphSnapping:
    def test_glyph_keeps_constant_offset_as_the_panel_moves(self, monkeypatch):
        draws = []
        monkeypatch.setattr(_chrome, "_get_icon_texture", lambda key: object())
        monkeypatch.setattr(_chrome, "_draw_tinted_image", lambda *args: draws.append(args))
        for origin_y in (100.0, 101.0, 102.0):
            _chrome._paint_glyph((50.0, origin_y, 24.0, 37.0), "grip", (1.0, 1.0, 1.0, 1.0), 1.0)
        # Integer 16px glyph, centered by flooring: the relative offset
        # never flips as the panel moves one pixel at a time.
        assert [(draw[0], draw[1], draw[2]) for draw in draws] == [
            (54, 110, 16),
            (54, 111, 16),
            (54, 112, 16),
        ]


class TestHalfGlyphSize:
    def test_half_the_glyph_at_scale_one(self):
        assert _chrome._half_glyph_size(1.0, 1.0) == 8

    def test_icon_scale_wins_over_widget_scale(self):
        assert _chrome._half_glyph_size(2.0, 1.0) == 16
        assert _chrome._half_glyph_size(1.0, 2.0) == 8

    def test_widget_scale_fallback_when_no_icon_scale(self):
        assert _chrome._half_glyph_size(None, 1.0) == 8
        assert _chrome._half_glyph_size(None, 2.0) == 16


class TestLabelIconHalfSize:
    """The tree-type icon beside a card label draws at half the glyph size."""

    @staticmethod
    def _record_glyph(monkeypatch):
        glyphs: list = []
        monkeypatch.setattr(_chrome, "_paint_glyph", lambda rect, icon, *args: glyphs.append((rect, icon)))
        monkeypatch.setattr(_chrome, "_draw_centered_text", lambda *args, **kwargs: None)
        monkeypatch.setattr(_chrome, "_measure_text", _measure)
        return glyphs

    def test_icon_draws_at_eight_pixels_at_scale_one(self, monkeypatch):
        glyphs = self._record_glyph(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        _chrome._draw_button_label(
            (0.0, 0.0, 100.0, 20.0),
            "Tree",
            theme.tool_text,
            theme,
            1.0,
            icon_scale=1.0,
            label_icon="mode_geometry",
        )
        # Half of the 16 px glyph, centered on the 20-tall row with the
        # 6 px gap and 44 px text beside it.
        assert glyphs == [((21.0, 6.0, 8, 8), "mode_geometry")]

    def test_icon_follows_the_icon_scale_not_the_widget_scale(self, monkeypatch):
        glyphs = self._record_glyph(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        _chrome._draw_button_label(
            (0.0, 0.0, 100.0, 20.0),
            "Tree",
            theme.tool_text,
            theme,
            1.0,
            icon_scale=2.0,
            label_icon="mode_geometry",
        )
        assert glyphs == [((17.0, 2.0, 16, 16), "mode_geometry")]

    def test_icon_left_hugs_the_left_edge_and_centers_the_text(self, monkeypatch):
        glyphs: list = []
        centers: list = []
        monkeypatch.setattr(_chrome, "_paint_glyph", lambda rect, icon, *args: glyphs.append((rect, icon)))
        monkeypatch.setattr(
            _chrome, "_draw_centered_text", lambda _font, _text, center_x, *args, **kwargs: centers.append(center_x)
        )
        monkeypatch.setattr(_chrome, "_measure_text", _measure)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        _chrome._draw_button_label(
            (0.0, 0.0, 100.0, 20.0),
            "Tree",
            theme.tool_text,
            theme,
            1.0,
            icon_scale=1.0,
            label_icon="mode_geometry",
            icon_left=True,
        )
        # The icon sits at the left edge; the text centers in the room
        # after the 8 px icon and 6 px gap: 14 + (100 - 14) / 2 = 57.
        assert glyphs == [((0.0, 6.0, 8, 8), "mode_geometry")]
        assert centers == [57.0]


class TestPaintContentStacked:
    """A vertical icon+text button without an arrow centers the glyph and label as one block."""

    @staticmethod
    def _record_glyph_rect(monkeypatch):
        rects: list = []
        monkeypatch.setattr(_chrome, "_paint_glyph", lambda rect, *args: rects.append(rect))
        monkeypatch.setattr(_chrome, "_draw_button_label", lambda *args, **kwargs: None)
        return rects

    def test_glyph_centers_with_label_as_one_block_at_large_widget_scale(self, monkeypatch):
        rects = self._record_glyph_rect(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 2.0)
        spec = ButtonSpec(content=ButtonContent.ICON_TEXT, icon="add", icon_beside=False, emboss=False)
        _chrome.paint_button((0.0, 0.0, 60.0, 62.0), spec, theme, theme.tool_bg, theme.tool_text, 2.0, 1.0)
        # Block is glyph 16 + gap 1 + text line 22 = 39 tall, centered in
        # the 62-tall button: bottom at 11.5, glyph at 11.5 + 22 + 1.
        assert rects == [(22.0, 34.5, 16.0, 16.0)]

    def test_glyph_groups_with_label_at_small_scale(self, monkeypatch):
        rects = self._record_glyph_rect(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(content=ButtonContent.ICON_TEXT, icon="add", icon_beside=False, emboss=False)
        _chrome.paint_button((0.0, 0.0, 60.0, 31.0), spec, theme, theme.tool_bg, theme.tool_text, 1.0, 1.0)
        # Block is 16 + 1 + 11 = 28 tall, centered: bottom at 1.5, glyph at 13.5.
        assert rects == [(22.0, 13.5, 16.0, 16.0)]


class TestMenuArrow:
    """Menu buttons place the down-arrow indicator at the right edge, small."""

    @staticmethod
    def _record_paint(monkeypatch):
        """Stub the glyph and image paints, returning the recorded draw rects."""
        glyphs: list = []
        images: list = []
        monkeypatch.setattr(_chrome, "_paint_glyph", lambda rect, icon, *args: glyphs.append((rect, icon)))
        monkeypatch.setattr(_chrome, "_draw_button_label", lambda *args, **kwargs: None)
        monkeypatch.setattr(_chrome, "_get_icon_texture", lambda key: object())
        monkeypatch.setattr(_chrome, "_draw_tinted_image", lambda *args: images.append(args))
        return glyphs, images

    def test_slot_widens_the_gap_against_the_label(self):
        # A 4-unit text gap and the 2-unit edge padding around the 8-unit
        # chevron at scale 1, doubled at scale 2: 8 + 16.
        assert _chrome.menu_arrow_slot(1.0) == 14
        assert _chrome.menu_arrow_slot(2.0) == 28

    def test_tail_slot_keeps_only_the_right_padding(self):
        # An icon-only button pads the arrow at its right edge only: 2 + 8,
        # doubled at scale 2: 4 + 16.
        assert _chrome.menu_arrow_tail_slot(1.0) == 10
        assert _chrome.menu_arrow_tail_slot(2.0) == 20

    def test_beside_content_leaves_the_arrow_at_the_right_edge(self, monkeypatch):
        glyphs, images = self._record_paint(monkeypatch)
        monkeypatch.setattr(_chrome, "_measure_text", lambda text, font_size: float(len(text)) * font_size)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(
            content=ButtonContent.ICON_TEXT, label="Current", icon="scope", icon_gap=2.0, arrow=True, emboss=False
        )
        _chrome.paint_button((0.0, 0.0, 126.0, 20.0), spec, theme, theme.menu_bg, theme.menu_text, 1.0, 1.0)
        assert [icon for _rect, icon in glyphs] == ["scope"]
        # The 16-unit canvas keeps the PNG's 2:1 texel map; it centers on the
        # 8-unit chevron with 2-unit padding to the edge: 126 - 2 - 4 - 8.
        assert images[0][:3] == (112.0, 2.0, 16.0)

    def test_stacked_icon_and_chevron_group_centers_with_label_below(self, monkeypatch):
        glyphs, _images = self._record_paint(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(
            content=ButtonContent.ICON_TEXT,
            label="Current",
            icon="scope",
            icon_beside=False,
            icon_gap=2.0,
            arrow=True,
            emboss=False,
        )
        # The 29-unit group (16 glyph + 5 gap + 8 chevron) centers in the
        # 83-unit button at x 27; the chevron's 16-unit canvas keeps the
        # PNG's 2:1 texel map centered on its 8-unit box: canvas x is
        # 27 + 16 + 5 + 4 - 8.
        _chrome.paint_button((0.0, 0.0, 83.0, 31.0), spec, theme, theme.menu_bg, theme.menu_text, 1.0, 1.0)
        assert [icon for _rect, icon in glyphs] == ["scope", "downarrow"]
        assert glyphs[0][0] == (27, 14.0, 16, 16)
        assert glyphs[1][0] == (44, 14, 16, 16)

    def test_icon_only_content_keeps_its_glyph_beside_the_arrow(self, monkeypatch):
        glyphs, images = self._record_paint(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.MENU, content=ButtonContent.ICON, icon="trees", arrow=True, emboss=False)
        _chrome.paint_button((0.0, 0.0, 30.0, 20.0), spec, theme, theme.menu_bg, theme.menu_text, 1.0, 1.0)
        assert [icon for _rect, icon in glyphs] == ["trees"]
        # The glyph keeps the square left of the 10-unit tail slot, and the
        # arrow sits flush against it: its canvas centers on the chevron box
        # starting at the square's right edge, 2 units from the button edge.
        assert glyphs[0][0] == (0.0, 0.0, 20.0, 20.0)
        assert images[0][:3] == (16.0, 2.0, 16.0)


class TestPaintButtonAccentRing:
    """The box strokes a single border from its chrome variant."""

    @staticmethod
    def _record_borders(monkeypatch):
        """Stub the paint primitives and return the list border calls land in."""
        borders: list = []
        monkeypatch.setattr(_chrome, "_draw_filled_rounded_rect", lambda *args: None)
        monkeypatch.setattr(_chrome, "_draw_rounded_rect_border", lambda *args: borders.append(args))
        return borders

    def test_no_accent_leaves_a_single_border(self, monkeypatch):
        borders = self._record_borders(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.TOOL, content=ButtonContent.TEXT)
        _chrome.paint_button((0.0, 0.0, 60.0, 24.0), spec, theme, theme.tool_bg, theme.tool_text, 1.0, 1.0)
        assert len(borders) == 1
        assert borders[0][5] == theme.tool_border

    def test_tab_strokes_the_tool_border(self, monkeypatch):
        # Tabs share the tool chrome: the box strokes the tool border.
        borders = self._record_borders(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.TAB, content=ButtonContent.TEXT)
        _chrome.paint_button((0.0, 0.0, 60.0, 24.0), spec, theme, theme.tool_bg, theme.tool_text, 1.0, 1.0)
        assert len(borders) == 1
        assert borders[0][5] == theme.tool_border

    def test_border_alpha_fades_the_border(self, monkeypatch):
        # Disabled buttons fade the border's alpha with every other color.
        borders = self._record_borders(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.TOOL, content=ButtonContent.TEXT, border_alpha=0.5)
        _chrome.paint_button((0.0, 0.0, 60.0, 24.0), spec, theme, theme.tool_bg, theme.tool_text, 1.0, 1.0)
        assert len(borders) == 1
        assert borders[0][5] == (0.2, 0.2, 0.2, 0.5)


class TestPaintButtonTabFill:
    """A tab paints its emboss shadow strip plus its fill, like a tool button."""

    @staticmethod
    def _record_fills(monkeypatch):
        fills: list = []
        monkeypatch.setattr(_chrome, "_draw_filled_rounded_rect", lambda *args: fills.append(args))
        monkeypatch.setattr(_chrome, "_draw_rounded_rect_border", lambda *args: None)
        return fills

    def test_idle_tab_paints_shadow_and_fill(self, monkeypatch):
        fills = self._record_fills(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.TAB, content=ButtonContent.TEXT)
        _chrome.paint_button((0.0, 0.0, 60.0, 24.0), spec, theme, (0.0, 0.0, 0.0, 0.0), theme.tool_text, 1.0, 1.0)
        assert len(fills) == 2
        assert fills[1][5] == (0.0, 0.0, 0.0, 0.0)

    def test_selected_tab_paints_shadow_and_fill(self, monkeypatch):
        fills = self._record_fills(monkeypatch)
        theme = _chrome._resolve_button_theme(_COLORS, 1.0)
        spec = ButtonSpec(chrome=ButtonChrome.TAB, content=ButtonContent.TEXT)
        _chrome.paint_button((0.0, 0.0, 60.0, 24.0), spec, theme, theme.tool_pressed, theme.tool_text, 1.0, 1.0)
        assert len(fills) == 2
        assert fills[1][5] == theme.tool_pressed


def test_icon_fallbacks_have_no_logo_entry():
    # The scope button has no fallback: a missing texture drops its slot
    # instead of painting a stand-in. Search and clear ship PNG glyphs like
    # the rest of the row's icons, so they carry no stand-ins either.
    assert set(_chrome._ICON_FALLBACKS) == {"add", "grip", "downarrow"}
