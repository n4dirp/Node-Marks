"""Resolve node titles and compose automatic labels for saved views.

Node titles resolve like the headers Blender draws them; automatic labels
name the nodes fully visible in the captured viewport.
"""

from __future__ import annotations

# Node titles shown in an automatic label before an overflow count takes over.
MAX_LABEL_NODES: int = 2

# A view showing more than this many nodes lists the most linked titles
# first (with duplicates skipped) instead of plain reading order.
DENSE_NODE_COUNT: int = 5

# A view showing at least this share of the tree's nodes is an overview: it
# gets a generic label instead of node titles.
OVERVIEW_MIN_RATIO: float = 0.75

# A frame's label stands for its contents only when at least this share of
# the visible (non-frame) nodes are its children; a frame holding a small
# corner of the view must not hijack the whole label. Frames that split the
# view between them stand for it as a group at the same share.
FRAME_MIN_SHARE: float = 0.5

# Label given to views that frame most of the tree.
OVERVIEW_LABEL: str = "Overview"

_MISSING_DATA_BLOCK = "Missing Data-Block"

_IMAGE_LABEL_TYPES = frozenset(
    {
        "ShaderNodeTexImage",
        "ShaderNodeTexEnvironment",
        "CompositorNodeImage",
        "TextureNodeImage",
    }
)

_MASK_LABEL_TYPES = frozenset({"CompositorNodeMask"})

_OPERATION_LABEL_PROPS: dict[str, str] = {
    "ShaderNodeMath": "operation",
    "ShaderNodeVectorMath": "operation",
    "TextureNodeMath": "operation",
    "FunctionNodeIntegerMath": "operation",
    "FunctionNodeBooleanMath": "operation",
    "FunctionNodeCompare": "operation",
    "FunctionNodeFloatToInt": "rounding_mode",
    "ShaderNodeMixRGB": "blend_type",
    "TextureNodeMixRGB": "blend_type",
}


def _enum_ui_name(node: object, prop_name: str) -> str:
    """Return the UI name of an enum property value, or "" when it cannot be resolved."""
    value = getattr(node, prop_name, None)
    if not isinstance(value, str) or not value:
        return ""
    props = getattr(getattr(node, "bl_rna", None), "properties", None)
    if props is None:
        return ""
    try:
        items = props[prop_name].enum_items
    except (KeyError, AttributeError, TypeError):
        return ""
    try:
        item_name = items[value].name
        return str(item_name) if item_name else ""
    except (KeyError, AttributeError, TypeError):
        pass
    for item in items:
        if getattr(item, "identifier", None) == value:
            return str(getattr(item, "name", "") or "")
    return ""


def _effective_node_label(node: object) -> str:
    """Return the header title Blender shows for a node.

    Mirror ``bke::node_label`` for the common cases: custom label first,
    then the linked data-block or operation name, then the static type name.
    ``node.name`` is only the unique identifier and never the title.
    """
    custom = getattr(node, "label", "") or ""
    if isinstance(custom, str) and custom:
        return custom
    bl_idname = getattr(node, "bl_idname", "") or ""
    if getattr(node, "type", "") == "GROUP" or str(bl_idname).endswith("NodeGroup"):
        tree = getattr(node, "node_tree", None)
        tree_name = getattr(tree, "name", "") if tree is not None else ""
        if isinstance(tree_name, str) and tree_name:
            return tree_name
        return _MISSING_DATA_BLOCK
    if bl_idname in _IMAGE_LABEL_TYPES:
        image = getattr(node, "image", None)
        image_name = getattr(image, "name", "") if image is not None else ""
        if isinstance(image_name, str) and image_name:
            return image_name
    elif bl_idname in _MASK_LABEL_TYPES:
        mask = getattr(node, "mask", None)
        mask_name = getattr(mask, "name", "") if mask is not None else ""
        if isinstance(mask_name, str) and mask_name:
            return mask_name
    elif bl_idname == "ShaderNodeMix":
        if getattr(node, "data_type", "") == "RGBA":
            blend_name = _enum_ui_name(node, "blend_type")
            if blend_name:
                return blend_name
    elif bl_idname in _OPERATION_LABEL_PROPS:
        operation_name = _enum_ui_name(node, _OPERATION_LABEL_PROPS[bl_idname])
        if operation_name:
            return operation_name
    bl_label = getattr(node, "bl_label", "") or ""
    return bl_label if isinstance(bl_label, str) else ""


def _frame_share(entry) -> float:
    """Return a frame entry's share of the visible nodes.

    Entries without the optional share element count as holding everything.
    """
    return entry[5] if len(entry) > 5 else 1.0


def _entry_visible(entry, rect) -> bool:
    """Return True when *entry* lies fully inside *rect* as (x0, y0, x1, y1).

    Entries carrying a bounding box (elements 6-9) must be contained by
    the rect whole: a node cut off by the viewport edge never names the
    view. Older entries without a box fall back to the center test, the
    only placement they carry.
    """
    x0, y0, x1, y1 = rect
    if len(entry) > 6:
        return entry[6] >= x0 and entry[8] <= x1 and entry[7] >= y0 and entry[9] <= y1
    return x0 <= entry[2] <= x1 and y0 <= entry[3] <= y1


def select_content_names(entries, rect, total_nodes: int = 0) -> tuple[list[str], bool]:
    """Pick the node titles to label a view with, and whether it is an overview.

    *entries* are (title, is_frame, center_x, center_y, link_count) tuples
    with optional frame-share and bounding-box elements (see
    ``_frame_share`` and ``_entry_visible``).
    """
    if rect is None:
        return [], False
    visible = [entry for entry in entries if _entry_visible(entry, rect)]
    if total_nodes > 0 and len(visible) / total_nodes >= OVERVIEW_MIN_RATIO:
        return [], True
    frames = [entry for entry in visible if entry[1]]
    dominant = [entry for entry in frames if _frame_share(entry) >= FRAME_MIN_SHARE]
    if not dominant and frames:
        # Frames splitting the view between them stand for it as a group
        # when their contents together hold most of the visible nodes.
        holding = [entry for entry in frames if _frame_share(entry) > 0.0]
        if sum(_frame_share(entry) for entry in holding) >= FRAME_MIN_SHARE:
            dominant = holding
    if dominant:
        visible = dominant
    else:
        # Frames that did not qualify are containers, not content: their
        # titles never stand in for the nodes around them.
        visible = [entry for entry in visible if not entry[1]]
    if len(visible) > DENSE_NODE_COUNT:
        visible.sort(key=lambda entry: (-entry[4], -entry[3], entry[2]))
        titles: list[str] = []
        seen: set[str] = set()
        for entry in visible:
            if entry[0] not in seen:
                seen.add(entry[0])
                titles.append(entry[0])
        return titles, False
    visible.sort(key=lambda entry: (-entry[3], entry[2]))
    return [entry[0] for entry in visible], False


def compose_label(names, fallback: str, max_names: int = MAX_LABEL_NODES) -> str:
    """Join up to *max_names* node titles into a label, with a "+N" overflow.

    Blank titles are skipped. When no title is left, *fallback* is returned.
    """
    cleaned = [name.strip() for name in names if name.strip()]
    if not cleaned:
        return fallback
    shown = cleaned[:max_names]
    label = ", ".join(shown)
    remaining = len(cleaned) - len(shown)
    if remaining > 0:
        label += f" +{remaining}"
    return label


def next_view_label(position: int, taken) -> str:
    """Return the default ``View N`` label for list position *position*.

    A collision gets a numeric suffix (``View 3.001``), following Blender's
    data-block naming.
    """
    label = f"View {position}"
    if label not in taken:
        return label
    number = 1
    while f"{label}.{number:03d}" in taken:
        number += 1
    return f"{label}.{number:03d}"


def unique_label(label: str, taken) -> str:
    """Return *label* made unique against the labels in *taken* with a numeric suffix."""
    if label not in taken:
        return label
    number = 2
    while f"{label} {number}" in taken:
        number += 1
    return f"{label} {number}"
