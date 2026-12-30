"""Tests for the pure overlay row layout.

pytest runs without bpy, so the Blender modules the draw stack imports at
module level are stubbed, and the layout modules load under a synthetic
package so their relative imports resolve.
"""

import importlib.util
import sys
import types
from pathlib import Path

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

_PKG = "_node_marks_layout_test"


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
    "core.buttons",
    "draw.button_chrome",
    "draw.search_bar",
):
    _load(_module)
_layout = _load("draw.layout")

_compute_layout = _layout._compute_layout
_build_rects = _layout._build_rects
HitKind = _layout.HitKind


def _measure(text: str, font_size: int) -> float:
    """Stand-in for blf text measurement: a fixed share of the font size per char."""
    return len(text) * font_size * 0.55


class _StubView:
    """Minimal saved-view stand-in exposing the label `_button_label` reads."""

    def __init__(self, label: str) -> None:
        self.label = label


def _base_kwargs(**overrides):
    """Return a full `_compute_layout` keyword set with an empty row."""
    kwargs = dict(
        views=[],
        tree_keys=[],
        scope="TREE",
        compact=False,
        show_list_menu=False,
        show_scope_button=True,
        show_move_button=True,
        scope_icon_available=True,
        widget_scale=1.0,
        max_button_width=200.0,
        available_w=800,
        framed_position=None,
        framed_label="",
        scroll_x=0.0,
        reveal_index=None,
        measure=_measure,
    )
    kwargs.update(overrides)
    return kwargs


def _right(rect):
    """Return the rect's right edge."""
    return rect[0] + rect[2]


def test_empty_scope_shows_the_no_matches_placeholder_only():
    # This Tree shows no placeholder when the scope is empty.
    tree_layout = _compute_layout(**_base_kwargs(show_trees_button=True))
    assert tree_layout is not None
    assert tree_layout.placeholder_label == ""
    assert tree_layout.placeholder_w == 0

    # Outside This Tree the empty scope carries no placeholder either.
    split = _compute_layout(**_base_kwargs(scope="SUB_TYPE", tree_keys=[0], show_trees_button=True))
    assert split is not None
    assert split.placeholder_label == ""
    assert split.placeholder_w == 0
    assert _build_rects(split, 0.0, 0.0).placeholder_rect is None

    # Views in the scope drop the message.
    with_views = _compute_layout(**_base_kwargs(views=[_StubView("Overview")], tree_keys=[0]))
    assert with_views is not None
    assert with_views.placeholder_label == ""
    assert with_views.placeholder_w == 0

    # The scope lists views but a query matches none: say so.
    no_match = _compute_layout(**_base_kwargs(scope="SUB_TYPE", search_no_match=True))
    assert no_match is not None
    assert no_match.placeholder_label == "No Matches"
    assert no_match.placeholder_w > 0
    assert _build_rects(no_match, 0.0, 0.0).placeholder_rect is not None


def test_two_rows_empty_scope_shows_no_placeholder():
    empty = _compute_layout(**_base_kwargs(two_rows=True))
    assert empty is not None
    assert empty.two_rows
    assert empty.placeholder_label == ""
    assert empty.placeholder_w == 0
    assert _build_rects(empty, 0.0, 0.0).placeholder_rect is None

    # A query that matches none of the scope's views still says so.
    no_match = _compute_layout(**_base_kwargs(two_rows=True, search_no_match=True))
    assert no_match is not None
    assert no_match.placeholder_label == "No Matches"
    assert no_match.placeholder_w > 0
    assert _build_rects(no_match, 0.0, 0.0).placeholder_rect is not None


def test_pinned_chrome_orders_add_toggle_grip():
    views = [_StubView("Overview"), _StubView("Detail")]
    for show_trees in (False, True):
        layout = _compute_layout(
            **_base_kwargs(views=views, tree_keys=[0, 0], show_list_menu=True, show_trees_button=show_trees)
        )
        assert layout is not None
        rects = _build_rects(layout, 0.0, 0.0)
        assert rects.menu_rect is not None
        assert rects.strip_rect is not None
        # The list menu sits one button gap before the save button.
        assert _right(rects.menu_rect) == rects.add_rect[0] - layout.button_gap
        # The strip ends one button gap before the list menu.
        assert _right(rects.strip_rect) == rects.menu_rect[0] - layout.button_gap
        # The create-views button sits flush after the save button, and the
        # compact toggle follows the pair after its gap, then the grip.
        assert _right(rects.add_rect) == rects.create_rect[0]
        assert _right(rects.create_rect) == rects.compact_rect[0] - layout.compact_gap
        assert _right(rects.compact_rect) == rects.grip_rect[0] - layout.grip_gap
        assert rects.grip_rect is not None
        if show_trees:
            assert rects.trees_rect is not None
            # The tree explorer leads the row at the panel's left padding.
            assert rects.trees_rect[0] == layout.padding


def test_tree_explorer_button_leads_the_row():
    views = [_StubView("Overview")]
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0], show_trees_button=True))
    assert layout is not None
    rects = _build_rects(layout, 0.0, 0.0)
    assert rects.trees_rect is not None
    # The tree explorer docks first, at the panel's left padding.
    assert rects.trees_rect[0] == layout.padding
    # The scope button docks after the explorer's divider slot.
    if rects.icon_rect is not None:
        assert rects.icon_rect[0] == layout.padding + layout.trees_slot_w

    # Compact Mode keeps the same lead: the explorer ahead of the menu.
    compact_layout = _compute_layout(**_base_kwargs(compact=True, show_trees_button=True, available_w=400))
    assert compact_layout is not None
    compact_rects = _build_rects(compact_layout, 0.0, 0.0)
    assert compact_rects.trees_rect is not None
    assert compact_rects.trees_rect[0] == compact_layout.padding
    assert compact_rects.trees_rect[0] + compact_rects.trees_rect[2] <= compact_rects.menu_rect[0]


def test_icon_only_chrome_buttons_reserve_the_arrow_tail():
    # The scope and tree explorer buttons are icon-only: glyph square plus
    # the arrow tail slot at the right edge.
    tail = _layout.menu_arrow_tail_slot(1.0)
    layout = _compute_layout(**_base_kwargs(show_trees_button=True))
    assert layout is not None
    assert layout.icon_btn_w == round(layout.icon_zone) + tail
    assert layout.trees_w == round(layout.icon_zone) + tail
    rects = _build_rects(layout, 0.0, 0.0)
    assert rects.icon_rect is not None
    assert rects.icon_rect[2] == layout.icon_btn_w


def test_compact_toggle_slot_carries_a_separator():
    layout = _compute_layout(**_base_kwargs(views=[_StubView("Overview")], tree_keys=[0]))
    assert layout is not None
    assert layout.compact_w == round(layout.icon_zone)
    assert layout.compact_sep_w > 0
    assert layout.compact_gap == 2 * layout.button_gap + layout.compact_sep_w

    # Without the toggle the pair's create button keeps the grip adjacency.
    off = _compute_layout(**_base_kwargs(views=[_StubView("Overview")], tree_keys=[0], show_compact_button=False))
    assert off is not None
    assert off.compact_w == 0 and off.compact_gap == 0
    rects = _build_rects(off, 0.0, 0.0)
    assert rects.compact_rect is None
    assert HitKind.COMPACT_TOGGLE not in [entry.kind for entry in rects.hits]
    assert _right(rects.create_rect) == rects.grip_rect[0] - off.grip_gap


def test_compact_list_button_stays_before_add():
    layout = _compute_layout(**_base_kwargs(compact=True, views=[_StubView("Overview")], available_w=400))
    assert layout is not None
    rects = _build_rects(layout, 0.0, 0.0)
    # Compact Mode keeps its list button ahead of the save button.
    assert _right(rects.menu_rect) <= rects.add_rect[0]


def test_compact_index_chip_follows_index_cards():
    framed = dict(
        views=[_StubView("Overview")],
        tree_keys=[],
        compact=True,
        framed_position=0,
        framed_label="Overview",
        available_w=400,
    )
    with_cards = _compute_layout(**_base_kwargs(**framed, show_index_cards=True))
    without_cards = _compute_layout(**_base_kwargs(**framed, show_index_cards=False))
    assert with_cards is not None and without_cards is not None
    # The framed view's index chip appears only while Index Cards is on.
    assert with_cards.menu_chip_text == "1"
    assert without_cards.menu_chip_text == ""


def test_compact_empty_scope_list_button_is_icon_only():
    # An empty scope names no view: the button drops its label and keeps
    # the icon-only square, still carrying its menu hit target so the press
    # opens the menu's "No Saved Views" message.
    layout = _compute_layout(**_base_kwargs(compact=True, available_w=400))
    assert layout is not None
    assert layout.menu_label == ""
    assert layout.menu_raw_label == ""
    assert layout.menu_chip_text == ""
    assert layout.menu_w == layout.size
    rects = _build_rects(layout, 0.0, 0.0)
    assert rects.menu_rect is not None
    assert rects.menu_rect[2] == layout.size
    assert any(entry.kind is HitKind.MENU for entry in rects.hits)

    # Views without a framed view keep the generic label.
    unframed = _compute_layout(**_base_kwargs(compact=True, views=[_StubView("Overview")], available_w=400))
    assert unframed is not None
    assert unframed.menu_label == "Saved Views"
    assert unframed.menu_w > unframed.size


def test_sub_type_scope_keeps_a_flat_strip_and_an_icon_scope_button():
    views = [_StubView("Overview"), _StubView("Detail")]
    layout = _compute_layout(**_base_kwargs(scope="SUB_TYPE", views=views, tree_keys=[0, 1]))
    assert layout is not None
    # The strip stays flat; the tree cards live in the filter row, not the strip.
    assert layout.spans == []
    assert layout.group_label_h > 0
    # The scope button stays icon-only.
    assert layout.scope_spec is not None
    assert layout.scope_spec.content == _layout.ButtonContent.ICON
    assert layout.scope_spec.label == ""


def test_filter_cards_take_hit_targets_above_the_view_strip():
    views = [_StubView("Overview"), _StubView("Detail"), _StubView("Other")]
    filter_trees = [(7, "Light", views[0]), (8, "Cubes", views[2])]
    layout = _compute_layout(
        **_base_kwargs(
            scope="SUB_TYPE",
            views=views,
            tree_keys=[7, 8, 8],
            filter_trees=filter_trees,
            tree_filter=[8],
        )
    )
    assert layout is not None
    assert len(layout.filter_cards) == 2
    assert [card.selected for card in layout.filter_cards] == [False, True]
    rects = _build_rects(layout, 0.0, 0.0)
    filter_hits = [entry for entry in rects.hits if entry.kind is HitKind.TREE_FILTER]
    assert len(filter_hits) == 2
    # Each card carries its tree pointer and sits in the band above the strip.
    assert [entry.index for entry in filter_hits] == [7, 8]
    for entry in filter_hits:
        assert entry.rect[3] == float(layout.filter_row_h)
        assert entry.rect[1] > rects.rects[0][1] + rects.rects[0][3]
    # Cards answer ahead of the tabs, which come before the strip band.
    kinds = [entry.kind for entry in rects.hits]
    assert kinds.index(HitKind.TREE_FILTER) < kinds.index(HitKind.VIEW) < kinds.index(HitKind.STRIP)


def test_this_tree_scope_carries_no_card_hits():
    views = [_StubView("Overview"), _StubView("Detail")]
    layout = _compute_layout(**_base_kwargs(scope="TREE", views=views, tree_keys=[0, 0]))
    assert layout is not None
    rects = _build_rects(layout, 0.0, 0.0)
    assert all(entry.kind is not HitKind.GROUP for entry in rects.hits)


def test_a_short_list_keeps_one_row():
    views = [_StubView(f"View {index}") for index in range(3)]
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0, 0, 0]))
    assert layout is not None
    # The row fits the dock: nothing scrolls.
    assert layout.scroll_max == 0.0
    assert layout.panel_h == layout.size + 2 * layout.padding
    rects = _build_rects(layout, 0.0, 0.0)
    assert len(rects.rects) == 3
    assert all(rect[1] == rects.rects[0][1] for rect in rects.rects)


def test_an_overflowing_strip_scrolls_inside_the_panel():
    views = [_StubView(f"View {index}") for index in range(10)]
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0] * 10, available_w=200))
    assert layout is not None
    # The panel never grows past the room the dock leaves; the strip scrolls.
    assert layout.panel_w <= 200
    assert layout.scroll_max > 0.0
    assert layout.content_w > layout.strip_w


def test_reveal_bring_the_new_view_into_the_strip():
    views = [_StubView(f"View {index}") for index in range(10)]
    # The dock leaves a strip wider than one button, so the reveal can bring
    # it whole into view (the pinned chrome now carries the create-views pair).
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0] * 10, available_w=240, reveal_index=9))
    assert layout is not None
    # The revealed button sits whole inside the scrolled strip.
    start = sum(layout.widths[:9]) + sum(layout.gaps[:9])
    end = start + layout.widths[9]
    assert layout.scroll_x <= start + 1e-6
    assert layout.scroll_x + layout.strip_w >= end - 1e-6
    assert layout.scroll_x <= layout.scroll_max


def test_long_labels_truncate_to_the_tabs_width():
    views = [_StubView("A very long saved view label")]
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0], max_button_width=60.0))
    assert layout is not None
    # The Tabs Width cap bounds the label text: it truncates with an ellipsis
    # to the budget its paddings leave, and the natural name exceeds it.
    label_limit = 60.0 - 2 * layout.text_padding
    assert layout.labels[0].endswith("…")
    assert _measure(layout.labels[0], layout.font_size) <= label_limit
    assert _measure("A very long saved view label", layout.font_size) > label_limit


def test_filter_card_fits_a_long_tree_name():
    views = [_StubView("A")]
    layout = _compute_layout(
        **_base_kwargs(
            scope="SUB_TYPE",
            views=views,
            tree_keys=[7],
            filter_trees=[(7, "MyVeryLongMaterialName", views[0])],
        )
    )
    assert layout is not None
    # The card is measured wide enough to paint the whole tree name.
    card = layout.filter_cards[0]
    icon_size = _layout._half_glyph_size(1.0, 1.0)
    icon_gap = max(1, round(_layout.TREE_CARD_ICON_GAP * 1.0))
    budget = card.width - 2 * _layout.GROUP_CARD_LABEL_INSET - icon_size - icon_gap
    assert _layout._truncate_label("MyVeryLongMaterialName", float(budget), layout.sub_font_size, _measure) == (
        "MyVeryLongMaterialName"
    )


def test_two_rows_split_the_toolbar_from_the_views():
    views = [_StubView("Overview")]
    layout = _compute_layout(**_base_kwargs(views=views, tree_keys=[0], two_rows=True, show_trees_button=True))
    assert layout is not None
    assert layout.two_rows
    # The toolbar band sits above the view band; the panel grows to fit both.
    assert layout.panel_h == layout.size + layout.row_gap + round(layout.icon_zone) + 2 * layout.padding
    rects = _build_rects(layout, 0.0, 0.0)
    assert rects.trees_rect is not None
    # Toolbar buttons sit one row_gap above the view band.
    assert rects.trees_rect[1] == layout.padding + layout.size + layout.row_gap
    # The strip spans the panel's full width on the view band.
    assert rects.strip_rect is not None
    assert rects.strip_rect[0] == layout.padding
    assert rects.strip_rect[2] == layout.panel_w - 2 * layout.padding
    # The tabs stay inside the view band, below the toolbar.
    assert rects.rects[0][1] + rects.rects[0][3] <= rects.trees_rect[1]


def test_two_rows_filter_row_sits_between_toolbar_and_views():
    views = [_StubView("Overview"), _StubView("Detail")]
    filter_trees = [(7, "Light", views[0]), (8, "Cubes", views[1])]
    layout = _compute_layout(
        **_base_kwargs(
            views=views,
            tree_keys=[7, 8],
            scope="SUB_TYPE",
            two_rows=True,
            show_trees_button=True,
            filter_trees=filter_trees,
        )
    )
    assert layout is not None
    assert layout.two_rows
    rects = _build_rects(layout, 0.0, 0.0)
    assert rects.trees_rect is not None
    filter_hits = [entry for entry in rects.hits if entry.kind is HitKind.TREE_FILTER]
    assert len(filter_hits) == 2
    # The tabs bottom-align in the view band; the filter row sits one gap above
    # it, and the toolbar stacks above the filter row.
    assert rects.rects[0][1] == float(layout.padding)
    for entry in filter_hits:
        assert entry.rect[1] == float(layout.padding + layout.size + layout.filter_gap)
        assert entry.rect[3] == float(layout.filter_row_h)
        assert entry.rect[1] + entry.rect[3] < rects.trees_rect[1]


def test_two_rows_search_pill_centers_on_the_panel_width():
    views = [_StubView("Overview")]
    layout = _compute_layout(
        **_base_kwargs(views=views, tree_keys=[0], two_rows=True, show_trees_button=True, show_search_bar=True)
    )
    assert layout is not None
    assert layout.search_w > 0
    rects = _build_rects(layout, 0.0, 0.0, search_active=False)
    assert rects.search_rect is not None
    # The pill sits in the toolbar band, centered on the panel width regardless
    # of the button groups at the toolbar's ends.
    toolbar_y = layout.padding + layout.size + layout.row_gap
    assert rects.search_rect[1] == toolbar_y
    assert rects.search_rect[0] == round((layout.panel_w - layout.search_w) / 2)
    # It still clears both button groups by at least a button gap.
    left_end = layout.padding + layout.trees_slot_w + layout.icon_slot_w
    right_w = layout.add_w + layout.create_w + layout.compact_gap + layout.compact_w + layout.grip_gap + layout.grip_w
    right_start = layout.panel_w - layout.padding - right_w
    assert rects.search_rect[0] >= left_end + layout.button_gap
    assert rects.search_rect[0] + rects.search_rect[2] <= right_start - layout.button_gap


def test_two_rows_is_ignored_in_compact_mode():
    layout = _compute_layout(
        **_base_kwargs(compact=True, views=[_StubView("Overview")], two_rows=True, available_w=400)
    )
    assert layout is not None
    assert not layout.two_rows
    assert layout.panel_h == layout.size + 2 * layout.padding


def test_two_rows_add_button_carries_the_save_view_label():
    views = [_StubView("Overview")]
    two = _compute_layout(**_base_kwargs(views=views, tree_keys=[0], two_rows=True))
    one = _compute_layout(**_base_kwargs(views=views, tree_keys=[0]))
    assert two is not None and one is not None
    # One row keeps the Add button icon-only.
    assert one.add_w == round(one.icon_zone)
    # Two Rows widens it by the icon gap, the label, and the trailing padding.
    assert two.add_w == (
        round(two.icon_zone) + two.button_gap + round(_measure(_layout.ADD_LABEL, two.font_size)) + two.text_padding
    )
    assert two.add_w > one.add_w


def test_two_rows_collapses_the_empty_view_band():
    """Two Rows with nothing to list drops the dead band and keeps one row."""
    empty = _compute_layout(**_base_kwargs(two_rows=True, show_trees_button=True))
    assert empty is not None
    assert not empty.two_rows
    assert empty.panel_h == empty.size + 2 * empty.padding
    views = [_StubView("Overview")]
    filled = _compute_layout(**_base_kwargs(views=views, tree_keys=[0], two_rows=True, show_trees_button=True))
    assert filled is not None
    assert filled.two_rows
    assert filled.panel_h > empty.panel_h


def test_two_rows_collapses_the_empty_grouped_band():
    """A grouped scope with no views loses its dead card band as well."""
    grouped = _compute_layout(**_base_kwargs(scope="ALL_TYPES", two_rows=True, show_trees_button=True))
    assert grouped is not None
    assert not grouped.two_rows
    assert grouped.size == grouped.tab_h


def test_two_rows_keeps_the_band_for_a_no_matches_message():
    """A filtered-out scope still shows its message band instead of collapsing."""
    layout = _compute_layout(
        **_base_kwargs(
            two_rows=True,
            show_trees_button=True,
            show_search_bar=True,
            search_no_match=True,
        )
    )
    assert layout is not None
    assert layout.two_rows
    assert layout.placeholder_w > 0
    assert layout.panel_h > layout.size + 2 * layout.padding


def test_joined_chrome_row_places_the_save_pair_flush():
    """The save group places flush and publishes one joined row."""
    layout = _compute_layout(**_base_kwargs())
    assert layout is not None
    placed = _build_rects(layout, 10.0, 20.0)
    assert len(placed.joined_chrome) == 1
    row = placed.joined_chrome[0]
    kinds = [kind for kind, _rect in row.members]
    assert kinds == [HitKind.ADD, HitKind.CREATE_VIEWS]
    # The pair sits flush: the create button starts where the add button ends.
    add_rect = placed.add_rect
    create_rect = placed.create_rect
    assert create_rect[0] == add_rect[0] + add_rect[2]
    assert row.rect == (add_rect[0], add_rect[1], add_rect[2] + create_rect[2], add_rect[3])
    # Both members keep their own hit targets.
    hit_kinds = {entry.kind for entry in placed.hits}
    assert HitKind.ADD in hit_kinds
    assert HitKind.CREATE_VIEWS in hit_kinds
