"""Prepare the saved-view overlay frame and launch the paint pass.

The panel docks per the Position settings; the saved-view buttons take the
remaining width in a clipped, scrollable strip so the pinned chrome stays
visible. GPU painting lives in ``overlay_paint.py``.
"""

from __future__ import annotations

import logging

import bpy

from .. import __package__ as base_package
from ..core.buttons import _reorder_group_indices, _reorder_indices
from ..core.constants import BUTTON_ICON_SIZE, TREE_CARD_HEIGHT, TREE_CARD_ICON_GAP
from ..core.helpers import (
    _get_max_button_width,
    _get_ui_scale,
    _get_visible_rect,
    _get_widget_scale,
    get_addon_preferences,
)
from ..core.overlay import HitEntry, HitKind, OverlayFrame, Rect, _view_index
from ..core.position import (
    _available_panel_width,
    _compute_panel_rect,
    _current_position,
    _get_margins,
    _get_safe_bounds,
    _tree_card_origin,
    _tree_card_room,
)
from ..core.state import _maybe_prune_states, _registration_state, _state, _window_operators
from ..core.theme import _alpha_mul, _get_node_editor_theme_colors
from ..core.views import (
    _find_framed_position,
    _is_current_view,
    _list_views,
    _overlay_search_options,
    _overlay_search_query,
    _scope_pair,
    _tree_is_storable,
    _tree_label,
    _tree_mode_texture,
    _view_matches_query,
    _view_tree,
    _view_tree_label,
)
from .button_chrome import (
    ButtonChrome,
    ButtonTheme,
    _measure_text,
    _resolve_button_theme,
    interaction_colors,
)
from .icon_textures import _get_icon_texture
from .layout import _build_rects, _compute_layout, _truncate_label
from .overlay_paint import OverlayPaintColors, OverlayPaintFrame, paint_overlay

logger = logging.getLogger(base_package)


def _compact_menu_view(views, region, tree, visible=None, ui_scale: float | None = None):
    """Return ``(position, view)`` of the framed view, or ``(None, None)``."""
    position = _find_framed_position(views, region, tree, visible, ui_scale)
    if position < 0:
        return None, None
    return position, views[position]


def _button_colors(index: int, theme: ButtonTheme, state, is_current: bool, chrome: ButtonChrome = ButtonChrome.TAB):
    """Return (fill, text) colors for one button from its interaction state."""
    is_pressed = _view_index(state.pressed) == index or _view_index(state.pressed_context) == index
    is_hovered = _view_index(state.hovered) == index and not is_pressed
    return interaction_colors(is_current or is_pressed, is_hovered, theme, chrome)


def _clear_overlay_state(state) -> None:
    """Clear every overlay hit/hover field (panel hidden for any reason)."""
    state.clear_area_paint()
    state.frame = None
    state.hits = ()
    state.panel_rect = None
    state.scroll_x = 0.0
    state.scroll_max = 0.0
    state.reveal_index = None
    state.snapped_position = None
    state.resizing = False
    state.resize_clamped = False
    state.min_max_width = 0


def draw_node_marks() -> None:
    """Prepare and paint the overlay panel in the Node Editor WINDOW region."""
    context = bpy.context
    space = context.space_data
    region = context.region
    if space is None or getattr(space, "type", None) != "NODE_EDITOR" or region is None or region.type != "WINDOW":
        return
    area = context.area
    # Drop state for areas that closed; a reused pointer would inherit it.
    _maybe_prune_states()
    state = _state(area.as_pointer() if area else None)

    preferences = get_addon_preferences(context)
    settings = preferences.settings if preferences else None

    # Auto-start the modal once per window; defer until registration is
    # fully complete so the operator never launches with a stale context.
    if _registration_state["done"] and context.window is not None:
        window_ptr = context.window.as_pointer()
        if window_ptr not in _window_operators and settings is not None:
            try:
                bpy.ops.nodemarks.navigate("INVOKE_DEFAULT")
            except RuntimeError as error:
                logger.debug("draw: navigate invoke failed: %s", error)

    tree = space.edit_tree
    window = context.window
    scene = window.scene if window is not None else getattr(context, "scene", None)
    scope, tree_type = _scope_pair(preferences, space, area)
    # Hidden overlays never show the panel; the guard runs before the view
    # list is built so the hidden case skips the scan. An empty or missing
    # tree still shows the panel, listing no views of its own.
    overlay = getattr(space, "overlay", None)
    if settings is None or not state.enabled or (overlay is not None and not overlay.show_overlays):
        _clear_overlay_state(state)
        return

    # The tree name draws in its own card beside the panel: it names the tree
    # the editor shows and marks it with the pin icon while the editor's tree
    # pin is on.
    tree_label = _tree_label(tree)
    tree_pinned = bool(getattr(space, "pin", False))
    compact = settings.use_compact_mode
    scope_views = _list_views(scene, tree, scope, tree_type)
    search_query = _overlay_search_query(preferences, area.as_pointer() if area else None, compact)
    # The box hides in Compact Mode, when the Search Bar setting is off, or
    # when the scope lists no views to filter; a dormant query filters nothing
    # and its focus drops so the I-beam never outlives the pill.
    search_shown = bool(getattr(settings, "show_search_bar", False)) and not compact and bool(scope_views)
    if not search_shown and state.search_focused:
        state.search_focused = False
        state.search_esc_armed = False
    if search_query:
        case_sensitive, exact_match = _overlay_search_options(preferences, compact)
        views = tuple(
            view
            for view in scope_views
            if _view_matches_query(
                view, search_query, case_sensitive=case_sensitive, exact_match=exact_match
            )
        )
    else:
        views = scope_views
    ui_scale = _get_ui_scale()
    widget_scale = _get_widget_scale(settings, ui_scale)
    # One visible-rect read per frame: the current-view checks below
    # (compact menu and tab highlights) all compare against it.
    visible = _get_visible_rect(region, ui_scale) if views else None
    # Icons stay at the interface scale: the 16 px glyph keeps its 2:1 texel
    # map and stays sharp instead of resampling at fractional sizes.
    icon_scale = ui_scale
    # Compact Mode names the framed view in its list button; mid-animation the
    # sweeping viewport frames nothing, so resolve against the animation's
    # target rect instead.
    framed_position = None
    framed_view = None
    if compact and views:
        menu_visible = visible
        if state.view_animating and state.anim_target_rect is not None:
            menu_visible = state.anim_target_rect
        framed_position, framed_view = _compact_menu_view(views, region, tree, menu_visible, ui_scale)
    tree_keys = []
    tree_labels = []
    if scope != "TREE" and not compact:
        for view in views:
            owner_tree = _view_tree(view)
            tree_keys.append(owner_tree.as_pointer() if owner_tree is not None else 0)
            tree_labels.append(_view_tree_label(view))
    layout_kwargs = dict(
        scope=scope,
        compact=compact,
        two_rows=settings.overlay_layout == "TWO_ROWS",
        show_list_menu=bool(settings.show_list_menu_button) and not compact,
        show_scope_button=bool(settings.show_scope_button),
        show_move_button=bool(settings.show_move_button),
        scope_icon_available=_get_icon_texture("scope" if scope == "ALL_TYPES" else "scope_filled") is not None,
        show_compact_button=(
            bool(settings.show_compact_toggle)
            and _get_icon_texture("fullscreen_enter") is not None
            and _get_icon_texture("fullscreen_exit") is not None
        ),
        icon_scale=icon_scale,
        show_trees_button=bool(settings.show_trees_button),
        show_index_cards=bool(settings.show_index_cards),
        widget_scale=widget_scale,
        max_button_width=_get_max_button_width(settings),
        available_w=int(_available_panel_width(settings, ui_scale, space, area, region, state.drag_preview)),
        framed_position=framed_position,
        framed_label=framed_view.label if framed_view is not None else "",
        measure=_measure_text,
        show_search_bar=search_shown,
        search_no_match=bool(search_query) and bool(scope_views) and not views,
    )
    layout = _compute_layout(
        views=views,
        tree_keys=tree_keys,
        tree_labels=tree_labels,
        scroll_x=state.scroll_x,
        reveal_index=None if compact else state.reveal_index,
        **layout_kwargs,
    )
    if layout is None:
        _clear_overlay_state(state)
        return
    target_panel_rect = _compute_panel_rect(
        settings, ui_scale, space, area, region, layout.panel_w, layout.panel_h, preview_origin=state.drag_preview
    )
    if target_panel_rect is None:
        panel_rect = None
    else:
        # A Compact Mode toggle eases the panel between the two modes' rects;
        # the layout (and its contents) already describe the target mode.
        panel_rect = state.animated_panel_rect(target_panel_rect)
    if panel_rect is None:
        # The region is too short for the row: draw nothing (and hit
        # nothing), so the panel can never overflow under the sidebar.
        _clear_overlay_state(state)
        return
    # Contents build at the target rect's origin, not the easing rect's: the
    # dock-anchored edges (right/bottom chrome) then stay pinned to their
    # screen edge for the whole resize, and the panel reveals or clips the
    # contents from its free edge instead of the contents sliding with it.
    placed = _build_rects(layout, target_panel_rect[0], target_panel_rect[1], search_active=bool(search_query))

    # The tree name draws in its own card beside the panel, placed by the dock
    # position, so a name of a different length never shifts the row; a free
    # placement follows the widget's Y in the editor instead. The card
    # truncates to the room its side leaves between the panel and the safe
    # bounds, and carries no hit target.
    tree_card_text = ""
    tree_card_icon = ""
    tree_card_rect: Rect | None = None
    tree_card_pin_rect: Rect | None = None
    if settings.show_tree_name and tree_label:
        dock_position = _current_position(settings)
        safe = _get_safe_bounds(area, region)
        reserve = bool(getattr(settings, "use_reserve_context_path_space", True))
        card_x_margin, card_y_margin, card_margin_bottom = _get_margins(space, dock_position, ui_scale, reserve)
        card_pad = layout.padding
        tree_card_icon = _tree_mode_texture(tree)
        if not tree_card_icon or _get_icon_texture(tree_card_icon) is None:
            tree_card_icon = ""
        icon_size = max(1, round(BUTTON_ICON_SIZE * ui_scale)) if tree_card_icon else 0
        icon_gap = max(1, round(TREE_CARD_ICON_GAP * widget_scale)) if tree_card_icon else 0
        room = _tree_card_room(safe, card_x_margin)
        tree_card_text = _truncate_label(
            tree_label, max(0.0, room - 2 * card_pad - icon_size - icon_gap), layout.font_size, _measure_text
        )
        if tree_card_text:
            card_w = round(_measure_text(tree_card_text, layout.font_size)) + 2 * card_pad + icon_size + icon_gap
            if tree_pinned:
                card_w += max(1, round(BUTTON_ICON_SIZE * ui_scale)) + max(1, round(TREE_CARD_ICON_GAP * widget_scale))
            card_h = max(1, round(TREE_CARD_HEIGHT * widget_scale))
            origin_x, origin_y = _tree_card_origin(
                panel_rect,
                dock_position,
                float(card_w),
                float(card_h),
                float(layout.button_gap),
                safe,
                card_x_margin,
                card_y_margin,
                card_margin_bottom,
            )
            tree_card_rect = (origin_x, origin_y, card_w, card_h)
            if tree_pinned:
                # The pin glyph answers its own clicks ahead of the card, so
                # a release on it unpins instead of framing the tree.
                pin_size = max(1, round(BUTTON_ICON_SIZE * ui_scale))
                tree_card_pin_rect = (
                    origin_x + card_w - card_pad - pin_size,
                    origin_y + card_h / 2 - pin_size / 2,
                    pin_size,
                    pin_size,
                )

    # While a drag-reorder runs the strip reflows live around the lifted
    # button or group: the preview order drops the source from its slot and
    # re-enters it at the insertion position the cursor X picked, so the row
    # opens a gap exactly where the drop lands while the drag runs.
    preview_layout = None
    preview_views: list = []
    if (
        not compact
        and state.reorder_dragging
        and state.reorder_index is not None
        and state.reorder_target is not None
        and state.reorder_index + state.reorder_length <= len(views)
    ):
        if state.reorder_length > 1:
            preview_order = _reorder_group_indices(
                state.reorder_index, state.reorder_length, state.reorder_target, len(views)
            )
        else:
            preview_order = _reorder_indices(state.reorder_index, state.reorder_target, len(views))
        preview_views = [views[index] for index in preview_order]
        # The grouped scopes carry their keys through the reflow; This Tree has
        # none, and the layout then spaces the tabs uniformly.
        preview_keys = [tree_keys[index] for index in preview_order] if tree_keys else []
        preview_layout = _compute_layout(
            views=preview_views,
            tree_keys=preview_keys,
            tree_labels=[tree_labels[index] for index in preview_order] if tree_labels else [],
            scroll_x=state.scroll_x,
            reveal_index=None,
            **layout_kwargs,
        )
    preview_placed = (
        _build_rects(preview_layout, target_panel_rect[0], target_panel_rect[1], search_active=bool(search_query))
        if preview_layout
        else None
    )

    scroll_x = layout.scroll_x
    scroll_max = layout.scroll_max
    if compact:
        state.scroll_x = 0.0
        state.scroll_max = 0.0
        # No strip to reveal in: drop any pending reveal so a stale listed
        # position cannot scroll the strip after a switch back to buttons.
        state.reveal_index = None
    else:
        state.reveal_index = None
        if scroll_x != state.scroll_x:
            state.scroll_x = scroll_x
            # The strip moved: drop the view hover so no stale button stays lit.
            if _view_index(state.hovered) is not None:
                state.hovered = None
        state.scroll_max = scroll_max
    hits = placed.hits
    # The tree-name card answers its own click beside the panel; it carries
    # no index, so the release branch resolves the tree from the editor. The
    # pin glyph leads the card so a click on it unpins instead of framing.
    if tree_card_pin_rect is not None:
        hits = hits + (HitEntry(HitKind.TREE_CARD_PIN, tree_card_pin_rect),)
    if tree_card_rect is not None:
        hits = hits + (HitEntry(HitKind.TREE_CARD, tree_card_rect),)
    state.hits = hits
    state.panel_rect = panel_rect
    state.frame = OverlayFrame(hits=hits, panel_rect=panel_rect, strip_rect=placed.strip_rect)
    # Narrowest Max Width that still fits the pinned chrome (plus one tab
    # when views exist); the edge resize drag floors at it.
    state.min_max_width = int(round((layout.chrome_min_w + (layout.tab_h if layout.widths else 0)) / ui_scale))
    # Drop view targets the shrunken list no longer names.
    if (hovered_index := _view_index(state.hovered)) is not None and hovered_index >= len(views):
        state.hovered = None
    if (pressed_index := _view_index(state.pressed)) is not None and pressed_index >= len(views):
        state.pressed = None
    if (context_index := _view_index(state.pressed_context)) is not None and context_index >= len(views):
        state.pressed_context = None

    theme = _resolve_button_theme(_get_node_editor_theme_colors(settings), widget_scale)
    fills: list = []
    texts: list = []
    currents: list[bool] = []
    if not compact:
        # Mid-animation the sweeping viewport frames neither the source nor the
        # destination, so chasing it would flash the current-view highlight;
        # resolve against the animation's target rect instead, keeping the
        # destination button lit through the switch like the compact menu.
        current_visible = visible
        if state.view_animating and state.anim_target_rect is not None:
            current_visible = state.anim_target_rect
        for index, view in enumerate(views):
            is_current = _is_current_view(view, region, tree, current_visible, ui_scale)
            fill, text = _button_colors(index, theme, state, is_current)
            if (
                state.reorder_dragging
                and state.reorder_index is not None
                and state.reorder_index <= index < state.reorder_index + state.reorder_length
            ):
                # The lifted button or group's slots dim while their copies
                # follow the cursor.
                fill = _alpha_mul(fill, 0.4)
                text = _alpha_mul(text, 0.5)
            fills.append(fill)
            texts.append(text)
            currents.append(is_current)
    preview_fills: list = []
    preview_texts: list = []
    preview_currents: list[bool] = []
    if preview_layout is not None:
        for view in preview_views:
            is_current = _is_current_view(view, region, tree, visible, ui_scale)
            # The reflowed row paints plain interaction colors: the drag owns
            # the highlight while the lifted button follows the cursor.
            fill, text = interaction_colors(is_current, False, theme, ButtonChrome.TAB)
            preview_fills.append(fill)
            preview_texts.append(text)
            preview_currents.append(is_current)
    # The menu-opening buttons paint with the menu palette Blender's own menus
    # use, not the tool palette the rest of the row mirrors.
    menu_pressed = state.pressed == (HitKind.MENU, None)
    menu_hovered = state.hovered == (HitKind.MENU, None)
    scope_pressed = state.pressed == (HitKind.SCOPE, None)
    scope_hovered = state.hovered == (HitKind.SCOPE, None)
    menu_fill, menu_text = interaction_colors(menu_pressed, menu_hovered, theme, ButtonChrome.MENU)
    trees_pressed = state.pressed == (HitKind.TREES, None)
    trees_hovered = state.hovered == (HitKind.TREES, None)
    trees_fill, trees_text = interaction_colors(trees_pressed, trees_hovered, theme, ButtonChrome.MENU)
    scope_fill, scope_text = interaction_colors(scope_pressed, scope_hovered, theme, ButtonChrome.MENU)
    create_pressed = state.pressed == (HitKind.CREATE_VIEWS, None)
    create_hovered = state.hovered == (HitKind.CREATE_VIEWS, None)
    create_fill, create_text = interaction_colors(create_pressed, create_hovered, theme, ButtonChrome.MENU)
    add_fill, add_text = interaction_colors(
        state.pressed == (HitKind.ADD, None), state.hovered == (HitKind.ADD, None), theme, ButtonChrome.TOOL
    )
    compact_fill, compact_text = interaction_colors(
        state.pressed == (HitKind.COMPACT_TOGGLE, None),
        state.hovered == (HitKind.COMPACT_TOGGLE, None),
        theme,
        ButtonChrome.TOOL,
    )
    # Dim while the editor frames a saved view: saving again would only
    # duplicate it, and the press still runs the operator. Frozen across a
    # view-switch animation so the sweeping viewport does not flash it.
    if not state.view_animating:
        state.save_disabled = layout.menu_is_current if compact else any(currents)
    # The add button also dims when there is no tree to save to, matching the
    # save operator's poll, so an empty editor shows it disabled.
    add_disabled = state.save_disabled or not _tree_is_storable(tree)
    if add_disabled:
        # Half alpha washes the button out over the backdrop instead of
        # darkening it.
        add_fill = _alpha_mul(add_fill, 0.5)
        add_text = _alpha_mul(add_text, 0.5)

    colors = OverlayPaintColors(
        fills=fills,
        texts=texts,
        currents=currents,
        preview_fills=preview_fills,
        preview_texts=preview_texts,
        preview_currents=preview_currents,
        menu_fill=menu_fill,
        menu_text=menu_text,
        trees_fill=trees_fill,
        trees_text=trees_text,
        scope_fill=scope_fill,
        scope_text=scope_text,
        add_fill=add_fill,
        add_text=add_text,
        add_disabled=add_disabled,
        create_fill=create_fill,
        create_text=create_text,
        compact_fill=compact_fill,
        compact_text=compact_text,
    )
    frame = OverlayPaintFrame(
        settings=settings,
        space=space,
        area=area,
        region=region,
        tree=tree,
        views=views,
        scope_view_present=bool(scope_views),
        state=state,
        layout=layout,
        placed=placed,
        panel_rect=panel_rect,
        tree_card_rect=tree_card_rect,
        tree_card_text=tree_card_text,
        tree_card_icon=tree_card_icon,
        tree_pinned=tree_pinned,
        preview_layout=preview_layout,
        preview_views=preview_views,
        preview_placed=preview_placed,
        theme=theme,
        ui_scale=ui_scale,
        widget_scale=widget_scale,
        icon_scale=icon_scale,
        compact=compact,
        colors=colors,
    )
    paint_overlay(frame)
