"""Store saved editor views on the scene and apply them.

Views live in a CollectionProperty attached to Scene, keyed by their node
tree, so they travel with the .blend file and stay saveable for read-only
(linked or asset) trees.
"""

from __future__ import annotations

import logging
import uuid

import bpy
from bpy.props import (
    FloatProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

from .. import __package__ as base_package
from .constants import RECT_CLOSE_TOLERANCE
from .helpers import (
    _get_ui_scale,
    _get_visible_rect,
    _rect_close,
    _rect_size,
    _rect_size_ratio,
    _window_region,
    get_addon_preferences,
)
from .labels import (
    OVERVIEW_LABEL,
    _effective_node_label,
    compose_label,
    next_view_label,
    select_content_names,
    unique_label,
)
from .search import matches, normalize_query
from .state import get_area_scope, get_area_search_query

logger = logging.getLogger(base_package)


class NODEMARKS_PG_saved_view(PropertyGroup):
    """Hold one saved editor view: its tree, a label, and its center.

    A view's position in the shown saved-view list is its keyboard shortcut,
    so reordering the list renumbers the shortcuts.
    """

    # The tree this view belongs to, stored as plain names rather than ID
    # pointers: an ID pointer on a property group counts as a real user of
    # that ID and inflates its user count. Standalone node groups are keyed
    # by their own name; embedded trees by their owner's type and name.
    tree_name: StringProperty(name="Tree", default="")
    owner_type: StringProperty(name="Owner Type", default="")
    owner_name: StringProperty(name="Owner", default="")
    # Session-scoped "<token>:<session_uid>" identity of the referenced ID,
    # so views stay attached across renames within one Blender session. A
    # stale token after a file load falls back to the plain names above.
    ref_hint: StringProperty(name="Reference Hint", default="")
    label: StringProperty(name="Label", default="")
    # Tree-space center at capture time; with the zoom it fixes the framing
    # for whatever editor size restores it.
    center_x: FloatProperty(name="Center X", default=0.0)
    center_y: FloatProperty(name="Center Y", default=0.0)
    # Editor zoom in percent at capture time (0 on views saved before it existed).
    zoom: FloatProperty(name="Zoom", default=0.0)


classes = (NODEMARKS_PG_saved_view,)


def _all_views(scene):
    """Return every saved view stored on *scene* (empty tuple when absent)."""
    if scene is None:
        return ()
    return getattr(scene, "node_marks", ())


def _owner_tree(owner):
    """Return the node tree *owner* carries, or None.

    Scenes carry their compositor tree as ``node_tree`` before Blender 5.0
    and as ``compositing_node_group`` from 5.0, when the tree became a
    standalone group; other owners always use ``node_tree``.
    """
    if owner is None:
        return None
    tree = getattr(owner, "node_tree", None)
    if tree is not None:
        return tree
    return getattr(owner, "compositing_node_group", None)


def _view_belongs(view, tree) -> bool:
    """Return True when *view* was saved for *tree*."""
    if view is None or tree is None:
        return False
    ref = _view_tree(view)
    if ref is None:
        return False
    try:
        return ref.as_pointer() == tree.as_pointer()
    except (AttributeError, ReferenceError):
        return False


def _tree_views(scene, tree):
    """Return the saved views of *tree* stored on *scene*, in collection order."""
    if scene is None or tree is None:
        return ()
    return tuple(view for view in _all_views(scene) if _view_belongs(view, tree))


def _view_tree(view):
    """Return the node tree a view belongs to, or None when it no longer exists."""
    if view is None:
        return None
    if view.owner_type:
        owner = _resolve_owner(view)
        if owner is None:
            return None
        return _owner_tree(owner)
    return _resolve_tree(view)


def _view_tree_type(view):
    """Return the node tree type identifier for *view*, or None when unresolvable."""
    tree = _view_tree(view)
    return tree.bl_idname if tree is not None else None


def _tree_subtype(tree):
    """Return the subtype key for *tree*, or None when *tree* is missing.

    Embedded trees subtype by the kind of ID embedding them (a material, a
    world, ...), so the Shader editor's subtype lists every material's tree
    but no world or light tree. Geometry node trees subtype by their asset
    trait instead, as a modifier or a tool; a tree carrying both traits
    counts as a modifier. Other standalone trees subtype by tree type alone,
    like the Same Type scope. Compositor trees also subtype by tree type
    alone, even when embedded in a scene as in Blender 4.5 and earlier, so
    they group with standalone compositor groups.
    """
    if tree is None:
        return None
    if tree.bl_idname == "CompositorNodeTree":
        return ("TREE", tree.bl_idname)
    owner_type = _owner_type_key(_tree_owner(tree))
    if owner_type:
        return ("OWNER", owner_type)
    if tree.bl_idname == "GeometryNodeTree":
        asset_subtype = _geometry_asset_subtype(tree)
        if asset_subtype is not None:
            return asset_subtype
    return ("TREE", tree.bl_idname)


def _geometry_asset_subtype(tree):
    """Return the geometry node asset trait key for *tree*, or None when unmarked."""
    if getattr(tree, "is_modifier", False):
        return ("GEOMETRY", "MODIFIER")
    if getattr(tree, "is_tool", False):
        return ("GEOMETRY", "TOOL")
    return None


def _view_subtype(view):
    """Return the subtype key for *view*'s tree, or None when it no longer exists."""
    return _tree_subtype(_view_tree(view))


def _is_orphan_view(view) -> bool:
    """Return True when a view's node tree no longer exists.

    An orphan can never be listed again but keeps occupying the scene
    collection until it is removed.
    """
    return _view_tree(view) is None


def _view_tree_label(view) -> str:
    """Return the display name for the tree a view belongs to.

    Embedded trees are named after their owner ID, since their own names are
    generic.
    """
    if view is None:
        return "Missing"
    if view.owner_type:
        owner = _resolve_owner(view)
        if owner is not None:
            return owner.name
    else:
        tree = _resolve_tree(view)
        if tree is not None:
            return tree.name
    return "Missing"


def _tree_label(tree) -> str:
    """Return the display name for *tree* itself, or an empty string when missing.

    Embedded trees are named after their owner ID, since their own names are
    generic, matching ``_view_tree_label`` for a view of the same tree.
    """
    if tree is None:
        return ""
    owner = _tree_owner(tree)
    if owner is not None:
        return owner.name
    return tree.name


def _padded_position(position: int, count: int) -> str:
    """Return the 1-based *position* zero-padded to the digit width of *count*."""
    width = len(str(count)) if count > 0 else 1
    return f"{position + 1:0{width}d}"


def _display_label(view, position: int, count: int) -> str:
    """Return *view*'s label, or its zero-padded list position as the default name."""
    label = view.label.strip()
    return label if label else f"View {_padded_position(position, count)}"


# Short mode tokens that prefix the tree name in the All Tree Types scope's sublabels.
_MODE_TOKENS = {
    "ShaderNodeTree": "Shader",
    "GeometryNodeTree": "Geometry",
    "CompositorNodeTree": "Compositor",
    "TextureNodeTree": "Texture",
}


def _mode_token(tree_type: str) -> str:
    """Return the short mode token for *tree_type*, derived from its name when unknown."""
    return _MODE_TOKENS.get(tree_type, tree_type.removesuffix("NodeTree").upper())


_MODE_ICONS = {
    "ShaderNodeTree": "NODE_MATERIAL",
    "GeometryNodeTree": "GEOMETRY_NODES",
    "CompositorNodeTree": "NODE_COMPOSITING",
    "TextureNodeTree": "NODE_TEXTURE",
}

_MODE_TEXTURES = {
    "ShaderNodeTree": "mode_shading",
    "GeometryNodeTree": "mode_geometry",
    "CompositorNodeTree": "mode_compositing",
    "TextureNodeTree": "mode_texture",
}
_SHADER_OWNER_TEXTURES = {
    "MATERIAL": "mode_material",
    "WORLD": "mode_world",
    "LIGHT": "mode_light",
}
_GEOMETRY_ASSET_TEXTURES = {
    "MODIFIER": "mode_geometry_modifier",
    "TOOL": "mode_geometry_tool",
}

# Display labels and data-block icons for the owner kinds that embed shader
# trees, used by the tree menu's per-sub-type categories.
_OWNER_CATEGORY_LABELS = {
    "MATERIAL": "Materials",
    "WORLD": "Worlds",
    "LIGHT": "Lights",
    "TEXTURE": "Textures",
}
_OWNER_CATEGORY_ICONS = {
    "MATERIAL": "MATERIAL_DATA",
    "WORLD": "WORLD_DATA",
    "LIGHT": "LIGHT_DATA",
    "TEXTURE": "TEXTURE_DATA",
}

# Display labels and data-block icons for the geometry node asset traits,
# used by the tree menu's per-sub-type categories.
_GEOMETRY_CATEGORY_LABELS = {
    "MODIFIER": "Modifiers",
    "TOOL": "Tools",
}
_GEOMETRY_CATEGORY_ICONS = {
    "MODIFIER": "MODIFIER_DATA",
    "TOOL": "TOOL_SETTINGS",
}

# Settings attributes carrying each tree type's card tint for the grouped
# scopes' overlay. Shader trees tint by the owner kind embedding them instead,
# so their tints live in _SHADER_OWNER_COLOR_PROPS below.
_MODE_COLOR_PROPS = {
    "GeometryNodeTree": "geometry_card_color",
    "CompositorNodeTree": "compositor_card_color",
    "TextureNodeTree": "texture_card_color",
}

# Shader trees tint by the owner kind embedding them (material, world, light).
# A shader tree whose owner is none of these — a standalone shader node group
# — falls back to the material tint.
_SHADER_OWNER_COLOR_PROPS = {
    "MATERIAL": "shader_material_card_color",
    "WORLD": "shader_world_card_color",
    "LIGHT": "shader_light_card_color",
}
_SHADER_FALLBACK_PROP = "shader_material_card_color"
_MODE_FALLBACK_COLOR = (0.0, 0.0, 0.0, 0.35)


def _tree_icon(tree) -> str:
    """Return the built-in icon identifier for *tree*'s editor mode.

    Returns ``BLANK1`` when unknown, since a label's icon rejects an empty
    string.
    """
    if tree is None:
        return "BLANK1"
    return _MODE_ICONS.get(tree.bl_idname, "BLANK1")


def _view_tree_icon(view) -> str:
    """Return the built-in icon identifier for *view*'s editor mode."""
    return _tree_icon(_view_tree(view))


def _view_category_icon(view) -> str:
    """Return the built-in icon for *view*'s tree sub-type, as the tree menu uses.

    Embedded trees carry their owner ID's data-block icon (material, world,
    light); standalone node groups carry their editor mode icon. Returns
    ``BLANK1`` when the tree or its sub-type cannot be resolved.
    """
    sub_type = _view_subtype(view)
    if sub_type is None:
        return "BLANK1"
    return _category_meta(sub_type)[1]


def _tree_mode_color(tree, settings):
    """Return the overlay card tint for *tree*.

    Shader trees tint by the owner kind embedding them (material, world,
    light) and every other tree tints by its editor mode. Unknown tree types
    and missing settings fall back to a dark inset, so a card is always
    painted.
    """
    if settings is None or tree is None:
        return _MODE_FALLBACK_COLOR
    if tree.bl_idname == "ShaderNodeTree":
        owner_type = _owner_type_key(_tree_owner(tree))
        prop_name = _SHADER_OWNER_COLOR_PROPS.get(owner_type, _SHADER_FALLBACK_PROP)
    else:
        prop_name = _MODE_COLOR_PROPS.get(tree.bl_idname)
        if prop_name is None:
            return _MODE_FALLBACK_COLOR
    return getattr(settings, prop_name, _MODE_FALLBACK_COLOR)


def _tree_mode_texture(tree) -> str:
    """Return the overlay icon key for *tree*, or "" when unknown."""
    if tree is None:
        return ""
    if tree.bl_idname == "ShaderNodeTree":
        owner_type = _owner_type_key(_tree_owner(tree))
        return _SHADER_OWNER_TEXTURES.get(owner_type, _MODE_TEXTURES["ShaderNodeTree"])
    if tree.bl_idname == "GeometryNodeTree":
        asset_subtype = _geometry_asset_subtype(tree)
        if asset_subtype is not None:
            return _GEOMETRY_ASSET_TEXTURES.get(asset_subtype[1], _MODE_TEXTURES["GeometryNodeTree"])
    return _MODE_TEXTURES.get(tree.bl_idname, "")


def _view_mode_texture(view) -> str:
    """Return the overlay icon key for *view*'s tree, or "" when unknown."""
    return _tree_mode_texture(_view_tree(view))


def _view_mode_color(view, settings):
    """Return the overlay card tint for *view*'s tree."""
    return _tree_mode_color(_view_tree(view), settings)


def _default_sort_by(scope: str) -> str:
    """Return the sort option matching *scope*'s previous fixed ordering."""
    if scope in ("SUB_TYPE", "SAME_TYPE"):
        return "TREE"
    if scope == "ALL_TYPES":
        return "TREE_TYPE"
    return "LABEL"


def _view_sort_key(view, sort_by: str) -> tuple:
    """Return the sort key for *view* under *sort_by*, in ascending order.

    Labels and tree names are lowercased for case-insensitive ordering. The
    stored tree or owner identity keeps views of same-named but distinct
    trees grouped. An unknown *sort_by* falls back to label order.
    """
    label = view.label.strip().casefold()
    tree_identity = (view.owner_type, view.owner_name, view.tree_name, view.ref_hint)
    if sort_by == "TREE":
        return (_view_tree_label(view).casefold(), tree_identity, label)
    if sort_by == "TREE_TYPE":
        subtype = _view_subtype(view) or ("", "")
        return (subtype, _view_tree_label(view).casefold(), tree_identity, label)
    return (label, tree_identity)


def _sort_positions(views, sort_by: str, reverse_order: bool = False) -> list[int]:
    """Return the positions of *views* in *sort_by* order, reversed when requested.

    Reversing the finished order also reverses ties.
    """
    order = sorted(range(len(views)), key=lambda position: _view_sort_key(views[position], sort_by))
    if reverse_order:
        order.reverse()
    return order


def _view_is_listed(view, scope: str, tree, tree_type) -> bool:
    """Return True when *view* belongs in the saved-view list for this scope."""
    if scope == "SUB_TYPE":
        subtype = _tree_subtype(tree)
        return subtype is not None and _view_subtype(view) == subtype
    if scope == "SAME_TYPE":
        return tree_type is not None and _view_tree_type(view) == tree_type
    if scope == "ALL_TYPES":
        return _view_tree(view) is not None
    return tree is not None and _view_belongs(view, tree)


def _view_matches_query(
    view, query: str, *, case_sensitive: bool = False, exact_match: bool = False
) -> bool:
    """Return True when *view* passes the search filter.

    An empty *query* filters nothing and keeps every view; otherwise the view
    passes when its label or tree name matches the normalized *query*,
    exactly or as a substring per *exact_match*, honoring *case_sensitive*.
    """
    if view is None:
        return False
    if not query:
        return True
    return matches(
        query,
        (view.label.strip(), _view_tree_label(view)),
        exact_match=exact_match,
        case_sensitive=case_sensitive,
    )


def _list_views(
    scene,
    tree,
    scope: str,
    tree_type,
    query: str = "",
    *,
    case_sensitive: bool = False,
    exact_match: bool = False,
):
    """Return the saved views the list and overlay show, in collection order.

    It is the single source of truth for which views appear, so the sidebar
    list and the overlay stay in sync. A non-empty *query* narrows the listed
    views by view name and tree name, the overlay search's filter under the
    scope, honoring *case_sensitive* and *exact_match*.
    """
    if scene is None:
        return ()
    listed = tuple(view for view in _all_views(scene) if _view_is_listed(view, scope, tree, tree_type))
    if not query:
        return listed
    return tuple(
        view
        for view in listed
        if _view_matches_query(view, query, case_sensitive=case_sensitive, exact_match=exact_match)
    )


def _overlay_search_options(preferences, compact: bool) -> tuple[bool, bool]:
    """Return the search box's ``(case_sensitive, exact_match)`` options.

    Both are off when the box hides, matching ``_overlay_search_query``.
    """
    if preferences is None or compact:
        return (False, False)
    settings = preferences.settings
    if not getattr(settings, "show_search_bar", False):
        return (False, False)
    return (
        bool(getattr(settings, "search_case_sensitive", False)),
        bool(getattr(settings, "search_exact_match", False)),
    )


def _overlay_search_query(preferences, area_ptr: int | None, compact: bool) -> str:
    """Return the overlay's active search query, or "" when the search box is hidden.

    The box hides in Compact Mode and when the Search Bar setting is off; a
    dormant query filters nothing so the list stays whole again.
    """
    if preferences is None or compact:
        return ""
    if not getattr(preferences.settings, "show_search_bar", False):
        return ""
    case_sensitive, _exact_match = _overlay_search_options(preferences, compact)
    return normalize_query(get_area_search_query(area_ptr), case_sensitive=case_sensitive)


def _scope_pair(preferences, space, area=None):
    """Return the ``(scope, tree_type)`` pair the saved-view list resolves for *area*.

    The area's own scope override wins; an area without one follows the
    global ``view_scope`` default. Falls back to ``"TREE"`` when the
    preferences are unavailable.
    """
    scope = get_area_scope(area.as_pointer() if area is not None else None)
    if scope is None:
        scope = preferences.settings.view_scope if preferences is not None else "TREE"
    tree_type = getattr(space, "tree_type", None) if space is not None else None
    return scope, tree_type


def _full_index(scene, tree, position: int) -> int:
    """Return the collection index of the *position*-th view of *tree*, or -1."""
    return _listed_full_index(scene, tree, "TREE", None, position)


def _listed_full_index(
    scene,
    tree,
    scope: str,
    tree_type,
    position: int,
    query: str = "",
    *,
    case_sensitive: bool = False,
    exact_match: bool = False,
) -> int:
    """Return the collection index of the *position*-th listed view, or -1.

    Overlay buttons and shortcuts index the listed views while the sidebar
    selection refers to the whole scene collection, so selections map
    through here first. A non-empty *query* narrows the listed views first,
    matching the overlay search's filtered strip.
    """
    if scene is None:
        return -1
    index = 0
    for item, view in enumerate(_all_views(scene)):
        if _view_is_listed(view, scope, tree, tree_type) and _view_matches_query(
            view, query, case_sensitive=case_sensitive, exact_match=exact_match
        ):
            if index == position:
                return item
            index += 1
    return -1


def _find_matching_position(views, rect, region) -> int:
    """Return the position of the view framing the same rect as *rect*, or -1.

    The tolerance matches the overlay's current-view highlight, so saving
    right after restoring a view is caught instead of duplicating it.
    """
    if not rect:
        return -1
    ui_scale = _get_ui_scale()
    for position, view in enumerate(views):
        target = _view_target_rect(view, region, ui_scale)
        if target is not None and _rect_close(rect, target, region):
            return position
    return -1


def _matching_view_message(views, position: int) -> str:
    """Return the info message for saving onto the already-saved view at *position*."""
    name = _display_label(views[position], position, len(views))
    return f"The current view is already saved as '{name}'"


def _is_embedded_tree(tree) -> bool:
    """Return True when *tree* is embedded in another ID, such as a material's shader tree."""
    return bool(getattr(tree, "is_embedded_data", False))


# Owner ID collections that can embed a node tree, in lookup order.
_OWNER_TYPES = ("MATERIAL", "WORLD", "LIGHT", "SCENE", "TEXTURE")

# Session token for reference hints. A file load or add-on reload changes the
# matching session UIDs, so a hint whose UID no longer resolves is ignored in
# favour of the stored names.
_session_token = uuid.uuid4().hex

# Embedded tree pointer -> (owner pointer, owner ID type, owner name), validated
# on each lookup so a stale entry from a previous blend cannot match.
_embedded_owner_cache: dict[int, tuple[int, str, str]] = {}

# Session UID -> last known name, validated against the live ID before use so
# entries from a previous file cannot match.
_tree_uid_names: dict[int, str] = {}
_owner_uid_names: dict[tuple[str, int], str] = {}


def _make_ref_hint(id_block) -> str:
    """Return the session-scoped reference hint for *id_block*."""
    if id_block is None:
        return ""
    return f"{_session_token}:{id_block.session_uid}"


def _hint_uid(hint: str) -> int:
    """Return the session UID from *hint*, or 0 when it is malformed or from another session."""
    token, separator, uid_text = hint.partition(":")
    if not separator or token != _session_token:
        return 0
    try:
        uid = int(uid_text)
    except ValueError:
        return 0
    return uid if uid > 0 else 0


def _find_by_uid(collection, cache, key, uid: int):
    """Return the ID of *collection* with session UID *uid*, or None.

    A cached name is validated against the live ID's session UID before use,
    so entries from a previous file cannot match; a stale entry drops.
    """
    name = cache.get(key)
    if name is not None:
        item = collection.get(name)
        if item is not None and getattr(item, "session_uid", 0) == uid:
            return item
        del cache[key]
    for item in collection:
        if getattr(item, "session_uid", 0) == uid:
            cache[key] = item.name
            return item
    return None


def _find_tree_by_uid(uid: int):
    """Return the live standalone node group with session UID *uid*, or None."""
    if uid <= 0:
        return None
    return _find_by_uid(bpy.data.node_groups, _tree_uid_names, uid, uid)


def _find_owner_by_uid(owner_type: str, uid: int):
    """Return the live owner ID of *owner_type* with session UID *uid*, or None."""
    if uid <= 0:
        return None
    collection = _owner_collection(owner_type)
    if collection is None:
        return None
    return _find_by_uid(collection, _owner_uid_names, (owner_type, uid), uid)


def _resolve_tree(view):
    """Return the standalone node tree *view* belongs to, or None."""
    if view is None:
        return None
    tree = _find_tree_by_uid(_hint_uid(view.ref_hint))
    if tree is not None:
        return tree
    if not view.tree_name:
        return None
    return bpy.data.node_groups.get(view.tree_name)


def _resolve_owner(view):
    """Return the ID embedding *view*'s tree, or None."""
    if view is None or not view.owner_type or not view.owner_name:
        return None
    owner = _find_owner_by_uid(view.owner_type, _hint_uid(view.ref_hint))
    if owner is not None:
        return owner
    collection = _owner_collection(view.owner_type)
    if collection is None:
        return None
    return collection.get(view.owner_name)


def _owner_collection(id_type: str):
    """Return the bpy.data collection owning IDs of *id_type*, or None.

    The collections are rebuilt from ``bpy.data`` on every call: they
    belong to the current Main, so a cached wrapper dangles after a
    file load and iterating it crashes Blender.
    """
    collections = {
        "MATERIAL": bpy.data.materials,
        "WORLD": bpy.data.worlds,
        "LIGHT": bpy.data.lights,
        "SCENE": bpy.data.scenes,
        "TEXTURE": bpy.data.textures,
    }
    return collections.get(id_type)


def _owner_type_key(owner) -> str:
    """Return the collection key owning *owner* (e.g. ``MATERIAL``), or an empty string."""
    if owner is None:
        return ""
    try:
        owner_ptr = owner.as_pointer()
    except (AttributeError, ReferenceError):
        return ""
    for id_type in _OWNER_TYPES:
        collection = _owner_collection(id_type)
        if collection is None:
            continue
        item = collection.get(owner.name)
        if item is None:
            continue
        try:
            if item.as_pointer() == owner_ptr:
                return id_type
        except (AttributeError, ReferenceError):
            continue
    return ""


def _clear_view_caches() -> None:
    """Drop the view lookup caches."""
    _embedded_owner_cache.clear()
    _tree_uid_names.clear()
    _owner_uid_names.clear()


def _tree_owner(tree):
    """Return the ID embedding *tree* (e.g. its material), or None when not embedded or not found."""
    if tree is None or not _is_embedded_tree(tree):
        return None
    tree_ptr = tree.as_pointer()
    cached = _embedded_owner_cache.get(tree_ptr)
    if cached is not None:
        owner_ptr, id_type, name = cached
        collection = _owner_collection(id_type)
        owner = collection.get(name) if collection is not None else None
        if owner is not None and owner.as_pointer() == owner_ptr:
            return owner
        del _embedded_owner_cache[tree_ptr]
    for id_type in _OWNER_TYPES:
        collection = _owner_collection(id_type)
        if collection is None:
            continue
        for item in collection:
            node_tree = _owner_tree(item)
            if node_tree is not None and node_tree.as_pointer() == tree_ptr:
                _embedded_owner_cache[tree_ptr] = (item.as_pointer(), id_type, item.name)
                return item
    return None


def _tree_is_storable(tree) -> bool:
    """Return True when a saved view can be stored for *tree*.

    Mirrors the save operator's poll: the tree must exist, and an embedded
    tree must still have its owner ID.
    """
    if tree is None:
        return False
    return not _is_embedded_tree(tree) or _tree_owner(tree) is not None


def _migrate_legacy_view(view) -> None:
    """Convert old ID-pointer fields on *view* to plain names and drop the pointers.

    Older files stored the tree or owner as an ID pointer, which added a real
    user to the ID; deleting the old properties releases those counts.
    """
    if view is None:
        return
    try:
        keys = view.keys()
    except (AttributeError, TypeError):
        return
    if "tree" not in keys and "owner" not in keys:
        return
    legacy_tree = view.get("tree")
    legacy_owner = view.get("owner")
    if legacy_owner is not None and not view.owner_type and not view.owner_name:
        owner_type = _owner_type_key(legacy_owner)
        if owner_type:
            view.owner_type = owner_type
            view.owner_name = legacy_owner.name
            view.ref_hint = _make_ref_hint(legacy_owner)
    if legacy_tree is not None and not view.tree_name and not view.owner_type:
        if _is_embedded_tree(legacy_tree):
            owner = _tree_owner(legacy_tree)
            if owner is not None:
                owner_type = _owner_type_key(owner)
                if owner_type:
                    view.owner_type = owner_type
                    view.owner_name = owner.name
                    view.ref_hint = _make_ref_hint(owner)
        else:
            view.tree_name = legacy_tree.name
            view.ref_hint = _make_ref_hint(legacy_tree)
    for key in ("tree", "owner"):
        if key in keys:
            del view[key]


def _sync_view(view) -> None:
    """Migrate *view* and refresh its stored names and session hint from the live ID."""
    if view is None:
        return
    _migrate_legacy_view(view)
    if view.owner_type or view.owner_name:
        owner = _resolve_owner(view)
        owner_type = _owner_type_key(owner)
        if owner is None or not owner_type:
            view.ref_hint = ""
            return
        view.owner_type = owner_type
        view.owner_name = owner.name
        view.ref_hint = _make_ref_hint(owner)
        return
    tree = _resolve_tree(view)
    if tree is None:
        view.ref_hint = ""
        return
    view.tree_name = tree.name
    view.ref_hint = _make_ref_hint(tree)


def sync_saved_views() -> None:
    """Migrate and refresh every saved view in the file.

    Run on registration, after a file load, and before saving so stored names
    follow renames and legacy ID pointers stop counting as users. Skipped when
    ``bpy.data`` is restricted, as it is while the add-on system registers
    extensions.
    """
    scenes = getattr(bpy.data, "scenes", None)
    if scenes is None:
        return
    _clear_view_caches()
    for scene in scenes:
        for view in _all_views(scene):
            _sync_view(view)


@bpy.app.handlers.persistent
def _sync_views_on_file_event(_filepath, _extra) -> None:
    """Refresh saved views before a save and after a file load."""
    sync_saved_views()


def _scene_tree_pointers(scene):
    """Return the pointers of the node trees the current scene reaches.

    Reachability covers the scene's world and its compositor tree, the
    materials and lights of its objects, the node groups on its object
    modifiers, and the groups nested inside any of those trees.
    """
    pointers: set[int] = set()
    pending: list = []

    def add(tree) -> None:
        if tree is None:
            return
        pointer = tree.as_pointer()
        if pointer in pointers:
            return
        pointers.add(pointer)
        pending.append(tree)

    add(getattr(scene.world, "node_tree", None))
    add(_owner_tree(scene))
    for obj in scene.objects:
        materials = getattr(obj.data, "materials", None)
        if materials:
            for material in materials:
                add(getattr(material, "node_tree", None))
        if obj.type == "LIGHT":
            add(getattr(obj.data, "node_tree", None))
        for modifier in obj.modifiers:
            add(getattr(modifier, "node_group", None))
    while pending:
        for node in pending.pop().nodes:
            add(getattr(node, "node_tree", None))
    return pointers


def _tree_scene_filter(scene):
    """Return *scene* while the All Tree Scenes setting is off, else None."""
    preferences = get_addon_preferences()
    if preferences is None or preferences.settings.all_tree_scenes:
        return None
    return scene


def _tree_groups(scene=None):
    """Return the file's node trees grouped by tree type, as (group label, entries).

    Entries are (display name, tree) pairs: embedded trees are named after
    their owner ID, standalone node groups after themselves. Groups follow the
    known tree types in order, then any others by first appearance; empty
    groups are dropped. Geometry entries are ordered by their asset trait, so
    each sub-type stays contiguous. When *scene* is given, only the trees the
    scene reaches are kept.
    """
    collected = []
    # Scenes contribute their embedded compositor tree on Blender 4.5 and
    # earlier; on 5.0+ scenes have no ``node_tree`` and their compositor
    # group arrives through ``node_groups`` below instead.
    for id_type in ("MATERIAL", "WORLD", "LIGHT", "SCENE", "TEXTURE"):
        collection = _owner_collection(id_type)
        if collection is None:
            continue
        for item in collection:
            tree = getattr(item, "node_tree", None)
            if tree is not None:
                collected.append((tree.bl_idname, item.name, tree))
    node_groups = getattr(bpy.data, "node_groups", None)
    if node_groups:
        for tree in node_groups:
            collected.append((tree.bl_idname, tree.name, tree))

    if scene is not None:
        pointers = _scene_tree_pointers(scene)
        collected = [entry for entry in collected if entry[2].as_pointer() in pointers]

    order = list(_MODE_TOKENS)
    for tree_type, _name, _tree in collected:
        if tree_type not in order:
            order.append(tree_type)

    groups = []
    for tree_type in order:
        entries = [(name, tree) for tid, name, tree in collected if tid == tree_type]
        if tree_type == "GeometryNodeTree":
            # Keep each asset-trait sub-type contiguous: tree categories are
            # runs of the flat list, and its order can interleave them.
            entries.sort(key=lambda entry: _tree_subtype(entry[1]))
        if entries:
            label = _mode_token(tree_type)
            groups.append((label, entries))
    return tuple(groups)


def _tree_entries(scene=None):
    """Return the listed node trees in menu order, as (display name, tree) pairs."""
    entries = []
    for _label, group_entries in _tree_groups(scene):
        entries.extend(group_entries)
    return tuple(entries)


def _category_meta(sub_type):
    """Return the (label, icon) for a tree sub-type key.

    Owner-keyed sub-types — shader trees embedded in a material, world, light, or
    texture — use the owner kind's plural label and data-block icon; geometry
    asset sub-types use the trait's plural label and icon; tree-type sub-types
    use the mode token and the editor icon.
    """
    kind, value = sub_type
    if kind == "OWNER":
        return _OWNER_CATEGORY_LABELS.get(value, value.title()), _OWNER_CATEGORY_ICONS.get(value, "BLANK1")
    if kind == "GEOMETRY":
        return _GEOMETRY_CATEGORY_LABELS.get(value, value.title()), _GEOMETRY_CATEGORY_ICONS.get(value, "BLANK1")
    return _mode_token(value), _MODE_ICONS.get(value, "BLANK1")


def _tree_categories(scene=None):
    """Return the node trees grouped into top-level categories, in flat-list order.

    Each category is a (sub_type, tree_type, label, icon, entries, start) tuple.
    Shader trees split by the owner kind embedding them, geometry node trees by
    their asset trait, and every other tree groups by its tree type. Categories
    contiguous runs of the flat tree list, so *start* marks where a category's
    entries begin and a per-category submenu can pass positions the show_tree
    operator accepts. When *scene* is given, only the trees the scene reaches
    are listed.
    """
    entries = _tree_entries(scene)
    categories = []
    start = 0
    index = 0
    while index < len(entries):
        tree = entries[index][1]
        sub_type = _tree_subtype(tree)
        run_end = index
        while run_end < len(entries) and _tree_subtype(entries[run_end][1]) == sub_type:
            run_end += 1
        label, icon = _category_meta(sub_type)
        categories.append((sub_type, tree.bl_idname, label, icon, entries[index:run_end], start))
        start = run_end
        index = run_end
    return tuple(categories)


def _tree_category_for_key(sub_type, scene=None):
    """Return the (entries, start_offset) for a category sub-type key, or ((), 0).

    *sub_type* is a key from _tree_subtype, e.g. ("OWNER", "MATERIAL"). The
    start_offset is where the category's entries begin in the flat tree list.
    """
    for key, _tree_type, _label, _icon, entries, start in _tree_categories(scene):
        if key == sub_type:
            return entries, start
    return (), 0


def _view_target_rect(view, region, ui_scale: float | None = None):
    """Reconstruct the viewport rect *view* frames, sized for the current *region*.

    Views saved before the zoom existed (``zoom == 0``) keep their center
    at the editor's current zoom, so they stay restorable. Returns None
    when *region* is unavailable.
    """
    if region is None:
        return None
    center_x, center_y = view.center_x, view.center_y
    zoom = float(view.zoom)
    if zoom <= 0:
        visible = _get_visible_rect(region, ui_scale)
        if visible is None:
            return None
        rect_w, rect_h = _rect_size(visible)
    else:
        if ui_scale is None:
            ui_scale = _get_ui_scale()
        pixels_per_unit = zoom / 100.0 * ui_scale
        if pixels_per_unit <= 0:
            return None
        rect_w = region.width / pixels_per_unit
        rect_h = region.height / pixels_per_unit
    return (center_x - rect_w / 2.0, center_y - rect_h / 2.0, center_x + rect_w / 2.0, center_y + rect_h / 2.0)


def _frame_all_rect(tree, region, ui_scale: float | None = None):
    """Return the tree-space rect that frames every node of *tree*, or None.

    Port of Blender's Frame All rect (``space_node_view_flag``): union the
    node bounds, expand the axis whose aspect mismatches the viewport, and pad
    ten percent around the center. Node bounds come from the absolute location
    and the displayed dimensions, so a tree the editor has not drawn yet still
    frames with its configured sizes. Returns None when the tree or region is
    missing, the viewport is unavailable, or the tree holds no nodes.
    """
    if tree is None or region is None:
        return None
    visible = _get_visible_rect(region, ui_scale)
    if not visible:
        return None
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    count = 0
    for node in tree.nodes:
        width, height = node.dimensions
        if width <= 0.0:
            width = node.width
        if height <= 0.0:
            height = node.height
        location = node.location_absolute
        min_x = min(min_x, location[0])
        max_x = max(max_x, location[0] + width)
        min_y = min(min_y, location[1] - height)
        max_y = max(max_y, location[1])
        count += 1
    if count == 0 or max_x <= min_x or max_y <= min_y:
        return None
    old_width = visible[2] - visible[0]
    old_height = visible[3] - visible[1]
    old_aspect = old_width / old_height
    width = max_x - min_x
    height = max_y - min_y
    if old_aspect < width / height:
        min_y -= width / old_aspect / 4.0
        max_y += width / old_aspect / 4.0
    else:
        min_x -= height * old_aspect / 4.0
        max_x += height * old_aspect / 4.0
    center_x = (min_x + max_x) / 2.0
    center_y = (min_y + max_y) / 2.0
    half_w = (max_x - min_x) / 2.0 * 1.1
    half_h = (max_y - min_y) / 2.0 * 1.1
    return (center_x - half_w, center_y - half_h, center_x + half_w, center_y + half_h)


def _expand_rect_to_viewport(rect, region):
    """Expand *rect* to the aspect ratio *region*'s viewport shows, keeping its center.

    A stored view reconstructs its rect at the viewport's aspect from its
    center and width-based zoom, so growing a computed rect to that aspect
    first keeps the restored framing identical to the stored rect. Returns
    *rect* unchanged when the region is missing or degenerate.
    """
    if rect is None or region is None or not region.width or not region.height:
        return rect
    aspect = region.width / region.height
    width, height = _rect_size(rect)
    center_x = (rect[0] + rect[2]) / 2.0
    center_y = (rect[1] + rect[3]) / 2.0
    if width / height > aspect:
        height = width / aspect
    else:
        width = height * aspect
    return (center_x - width / 2.0, center_y - height / 2.0, center_x + width / 2.0, center_y + height / 2.0)


def _is_current_view(view, region, tree=None, visible=None, ui_scale: float | None = None) -> bool:
    """Return True when the editor viewport shown in *region* frames *view*.

    A view saved for another tree never counts as framed, however exact
    the rect coincidence.
    """
    if tree is not None and not _view_belongs(view, tree):
        return False
    if visible is None:
        visible = _get_visible_rect(region, ui_scale)
    return visible is not None and _rect_close(visible, _view_target_rect(view, region, ui_scale), region)


def _find_framed_position(views, region, tree, visible=None, ui_scale: float | None = None) -> int:
    """Return the position of the view *region* currently frames, or -1 when none.

    *visible* is the viewport rect to compare against; callers holding one
    pass it so the search reads the rect once instead of once per view.
    """
    for position, view in enumerate(views):
        if _is_current_view(view, region, tree, visible, ui_scale):
            return position
    return -1


def _visible_node_names(tree, rect) -> tuple[list[str], bool]:
    """Return the display titles for a view of *rect*, and whether it is an overview.

    Only nodes lying fully inside *rect* count: a node cut off by the
    viewport edge never names the view. A node's location is its top-left
    corner and the tree's y axis points up, so its body spans
    (x, y - height) to (x + width, y).
    """
    if tree is None or rect is None:
        return [], False
    link_counts: dict[str, int] = {}
    for link in tree.links:
        for node in (link.from_node, link.to_node):
            link_counts[node.name] = link_counts.get(node.name, 0) + 1
    # Reroutes are wires and muted nodes are bypassed: neither names the view.
    nodes = [node for node in tree.nodes if node.bl_idname != "NodeReroute" and not node.mute]
    # A frame child's location is relative to its frame, so centers must
    # accumulate the frame chain to land in tree space.
    topleft: dict[str, tuple[float, float]] = {}

    def _world_topleft(node) -> tuple[float, float]:
        cached = topleft.get(node.name)
        if cached is not None:
            return cached
        parent = node.parent
        if parent is not None and parent.bl_idname == "NodeFrame":
            parent_x, parent_y = _world_topleft(parent)
            result = (parent_x + node.location.x, parent_y + node.location.y)
        else:
            result = (node.location.x, node.location.y)
        topleft[node.name] = result
        return result

    centers = {}
    boxes = {}
    for node in tree.nodes:
        top_x, top_y = _world_topleft(node)
        centers[node.name] = (top_x + node.width / 2.0, top_y - node.height / 2.0)
        boxes[node.name] = (top_x, top_y - node.height, top_x + node.width, top_y)
    x0, y0, x1, y1 = rect

    def _fully_visible(node) -> bool:
        box_x0, box_y0, box_x1, box_y1 = boxes[node.name]
        return box_x0 >= x0 and box_x1 <= x1 and box_y0 >= y0 and box_y1 <= y1

    # Each frame's share of the fully visible nodes: only a frame holding
    # at least half of them may take over the label (see select_content_names).
    visible_count = sum(1 for node in nodes if node.bl_idname != "NodeFrame" and _fully_visible(node))
    frame_children: dict[str, int] = {}
    for node in nodes:
        parent = node.parent
        if (
            node.bl_idname == "NodeFrame"
            or parent is None
            or parent.bl_idname != "NodeFrame"
            or not _fully_visible(node)
        ):
            continue
        frame_children[parent.name] = frame_children.get(parent.name, 0) + 1
    entries = [
        (
            _effective_node_label(node),
            node.bl_idname == "NodeFrame",
            centers[node.name][0],
            centers[node.name][1],
            link_counts.get(node.name, 0),
            (frame_children.get(node.name, 0) / visible_count if visible_count else 0.0)
            if node.bl_idname == "NodeFrame"
            else 0.0,
            *boxes[node.name],
        )
        for node in nodes
    ]
    return select_content_names(entries, rect, total_nodes=len(nodes))


def _capture_current_view(scene, tree, region, auto_label: bool = False):
    """Append a view of the editor viewport shown in *region* for *tree*.

    Return the new view, or None when the viewport rect is unavailable or
    *tree*'s owner cannot be found. With *auto_label*, the label names the
    nodes visible in the captured viewport instead of the generic default.
    """
    if scene is None or tree is None or region is None:
        return None
    owner = _tree_owner(tree)
    owner_type = _owner_type_key(owner)
    if _is_embedded_tree(tree) and (owner is None or not owner_type):
        return None
    rect = _get_visible_rect(region)
    if rect is None:
        return None
    tree_views = _tree_views(scene, tree)
    view = scene.node_marks.add()
    if owner is not None and owner_type:
        view.owner_type = owner_type
        view.owner_name = owner.name
        view.ref_hint = _make_ref_hint(owner)
    else:
        view.tree_name = tree.name
        view.ref_hint = _make_ref_hint(tree)
    taken = {item.label.strip() for item in tree_views}
    fallback = next_view_label(len(tree_views) + 1, taken)
    if auto_label:
        titles, overview = _visible_node_names(tree, rect)
        label = OVERVIEW_LABEL if overview else compose_label(titles, fallback)
        view.label = unique_label(label, taken)
    else:
        view.label = fallback
    _update_view_from_region(view, region)
    logger.debug("capture: zoom=%.1f center=%s label=%r", view.zoom, (view.center_x, view.center_y), view.label)
    return view


def _create_framed_view(scene, tree, region, rect):
    """Append a view of *rect* for *tree*, or None when the tree cannot be stored.

    The view's center frames *rect* and its zoom fills *region*'s width with
    it, so restoring the view lands on the same framing.
    """
    if scene is None or tree is None or region is None or rect is None:
        return None
    if not _tree_is_storable(tree):
        return None
    owner = _tree_owner(tree)
    owner_type = _owner_type_key(owner)
    tree_views = _tree_views(scene, tree)
    view = scene.node_marks.add()
    if owner is not None and owner_type:
        view.owner_type = owner_type
        view.owner_name = owner.name
        view.ref_hint = _make_ref_hint(owner)
    else:
        view.tree_name = tree.name
        view.ref_hint = _make_ref_hint(tree)
    taken = {item.label.strip() for item in tree_views}
    view.label = next_view_label(len(tree_views) + 1, taken)
    rect_w, _rect_h = _rect_size(rect)
    view.center_x = (rect[0] + rect[2]) / 2.0
    view.center_y = (rect[1] + rect[3]) / 2.0
    view.zoom = region.width / (rect_w * _get_ui_scale()) * 100.0
    logger.debug("framed view: zoom=%.1f center=%s label=%r", view.zoom, (view.center_x, view.center_y), view.label)
    return view


def _update_view_from_region(view, region) -> bool:
    """Overwrite *view*'s center and zoom with the viewport currently shown in *region*."""
    rect = _get_visible_rect(region)
    if rect is None:
        return False
    view.center_x = (rect[0] + rect[2]) / 2.0
    view.center_y = (rect[1] + rect[3]) / 2.0
    rect_w, _rect_h = _rect_size(rect)
    view.zoom = region.width / (rect_w * _get_ui_scale()) * 100.0
    return True


def _view_zoom_factors(region, visible) -> tuple[float, float]:
    """Return pixels-per-tree-unit for each axis given the visible rect."""
    if not visible:
        return 1.0, 1.0
    visible_w, visible_h = _rect_size(visible)
    return region.width / visible_w, region.height / visible_h


def _zoom_editor_toward_ratio(region, current, ratio: float) -> None:
    """Scale the editor view by *ratio* about its current center, in one step.

    Blender 5.0 and earlier ignore the ``zoomfacx``/``zoomfacy`` passed to
    ``view2d.zoom_in``/``zoom_out`` (fixed upstream in 5.1), always stepping
    by a fixed factor instead, so a proportional step cannot land on the
    target size there. ``zoom_border`` sets the viewed rect directly in
    every version; scaling the current rect keeps its aspect, which the
    view validation then leaves alone.
    """
    view_to_region = getattr(getattr(region, "view2d", None), "view_to_region", None)
    if view_to_region is None:
        return
    step = min(max(ratio, 0.2), 5.0)
    center_x = (current[0] + current[2]) / 2.0
    center_y = (current[1] + current[3]) / 2.0
    half_w, half_h = _rect_size(current)
    half_w *= step / 2.0
    half_h *= step / 2.0
    # Visible rects count tree units divided by the UI scale; the border
    # operator takes region pixels, which map to unscaled tree units.
    ui_scale = _get_ui_scale()
    lower = view_to_region((center_x - half_w) * ui_scale, (center_y - half_h) * ui_scale, clip=False)
    upper = view_to_region((center_x + half_w) * ui_scale, (center_y + half_h) * ui_scale, clip=False)
    if lower is None or upper is None or upper[0] <= lower[0] or upper[1] <= lower[1]:
        return
    bpy.ops.view2d.zoom_border(
        xmin=lower[0],
        ymin=lower[1],
        xmax=upper[0],
        ymax=upper[1],
        zoom_out=False,
        wait_for_input=False,
    )


def _correct_editor_view_once(context, area, space, region, desired) -> None:
    """Nudge the editor view2d one monotonic step toward *desired*."""
    current = _get_visible_rect(region)
    if not current:
        return
    ratio = _rect_size_ratio(current, desired)
    try:
        with context.temp_override(area=area, region=region, space_data=space):
            if ratio < 1.0 - RECT_CLOSE_TOLERANCE or ratio > 1.0 + RECT_CLOSE_TOLERANCE:
                _zoom_editor_toward_ratio(region, current, ratio)
            current = _get_visible_rect(region)
            if not current:
                return
            view_zoom_x, view_zoom_y = _view_zoom_factors(region, current)
            dcx = (desired[0] + desired[2] - current[0] - current[2]) / 2
            dcy = (desired[1] + desired[3] - current[1] - current[3]) / 2
            pan_x = int(round(dcx * view_zoom_x))
            pan_y = int(round(dcy * view_zoom_y))
            if pan_x != 0 or pan_y != 0:
                bpy.ops.view2d.pan(deltax=pan_x, deltay=pan_y)
    except (RuntimeError, ReferenceError):
        pass


def _repair_embedded_compositor_id(context, area, space, tree) -> None:
    """Restore the editor's owner ID after showing an embedded compositor tree.

    Assigning ``space.node_tree`` clears the editor's ID, and a pinned editor
    never re-resolves it from context. Before Blender 5.0 the node editor's
    refresh casts that ID to a Scene for compositor trees without a null
    check, so the cleared ID crashes the next refresh. Reassigning the same
    tree unpinned under a context override for the owning scene lets the
    editor's own context resolution restore the ID, then pinning again keeps
    the tree shown. Standalone compositor groups (Blender 5.0+) embed no ID
    and need no repair.
    """
    if tree.bl_idname != "CompositorNodeTree" or not _is_embedded_tree(tree):
        return
    owner = _tree_owner(tree)
    if owner is None or _owner_type_key(owner) != "SCENE":
        return
    ctx = context if context is not None else bpy.context
    override = {"area": area, "space_data": space, "scene": owner}
    region = _window_region(area)
    if region is not None:
        override["region"] = region
    try:
        with ctx.temp_override(**override):
            space.pin = False
            space.node_tree = tree
            space.pin = True
    except (RuntimeError, TypeError) as error:
        logger.debug("embedded compositor ID repair failed: %s", error)


def _show_tree(area, space, tree, context=None) -> bool:
    """Point the Node Editor at *tree* without touching any ID data.

    Return False when *tree* is missing or the editor does not offer its
    tree type. *context* enables the embedded-compositor ID repair.
    """
    if tree is None or space is None:
        return False
    current = getattr(space, "edit_tree", None)
    already_shown = False
    if current is not None:
        try:
            already_shown = current.as_pointer() == tree.as_pointer()
        except (AttributeError, ReferenceError):
            already_shown = False
    if not already_shown:
        target_type = tree.bl_idname
        if target_type != space.tree_type:
            offered = {item.identifier for item in space.bl_rna.properties["tree_type"].enum_items}
            if target_type not in offered:
                return False
            space.tree_type = target_type
        # The Node Editor follows the active object's material tree unless it is
        # pinned, so a tree switched in from an operator would snap back to it.
        # Pin before assigning: the node_tree setter's update callback
        # re-resolves the tree from context unless the editor is pinned.
        space.pin = True
        space.node_tree = tree
    _repair_embedded_compositor_id(context, area, space, tree)
    if area is not None:
        area.tag_redraw()
    return True


def _show_view_tree(area, space, view, context=None) -> bool:
    """Point the Node Editor at *view*'s tree without touching any ID data.

    Return False when the view's tree no longer exists or the editor does
    not offer its tree type.
    """
    tree = _view_tree(view)
    if tree is None:
        return False
    return _show_tree(area, space, tree, context)


def _apply_view_rect(context, area, space, region, rect) -> bool:
    """Move the editor viewport in *region* onto *rect*; True when it landed."""
    if area is None or space is None or region is None or rect is None:
        return False
    target = tuple(float(value) for value in rect)
    width, height = _rect_size(target)
    if width <= 0 or height <= 0 or target[2] <= target[0] or target[3] <= target[1]:
        return False
    previous = None
    for _ in range(100):
        visible = _get_visible_rect(region)
        if not visible or _rect_close(visible, target, region):
            return visible is not None
        if visible == previous:
            # A correction step left the viewport unchanged (pixel-quantized
            # border, or a target size past Blender's zoom limits), so
            # further steps cannot land closer.
            break
        previous = visible
        _correct_editor_view_once(context, area, space, region, target)
    visible = _get_visible_rect(region)
    return visible is not None and _rect_close(visible, target, region)
