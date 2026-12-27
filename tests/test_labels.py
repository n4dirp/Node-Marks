"""Tests for the pure automatic-label helpers: title resolution, selection, composition."""

import importlib.util
import sys
import types
from pathlib import Path

# The package __init__ registers bpy classes, so load the bpy-free labels
# module straight from its file instead of importing the package.
_MODULE_PATH = Path(__file__).resolve().parents[1] / "node_marks" / "core" / "labels.py"
_spec = importlib.util.spec_from_file_location("node_marks_core_labels", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_labels = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _labels
_spec.loader.exec_module(_labels)

compose_label = _labels.compose_label
select_content_names = _labels.select_content_names
_effective_node_label = _labels._effective_node_label
next_view_label = _labels.next_view_label
unique_label = _labels.unique_label

# A rect covering the whole test area, with nodes as (title, is_frame, cx, cy, link_count).
RECT = (0, 0, 100, 100)


def test_empty_names_fall_back():
    assert compose_label([], "View 3") == "View 3"


def test_blank_names_fall_back():
    assert compose_label(["", "  "], "View 1") == "View 1"


def test_single_name_is_the_label():
    assert compose_label(["Principled BSDF"], "View 1") == "Principled BSDF"


def test_two_names_join_with_a_comma():
    assert compose_label(["Mix", "Group"], "View 1") == "Mix, Group"


def test_overflow_counts_the_rest():
    assert compose_label(["A", "B", "C", "D"], "View 1") == "A, B +2"


def test_names_are_stripped():
    assert compose_label([" Mix ", "Group"], "View 1") == "Mix, Group"


def test_max_names_controls_the_joined_count():
    assert compose_label(["A", "B", "C"], "View 1", max_names=1) == "A +2"


def test_selection_keeps_reading_order():
    entries = [("Bottom", False, 10, 10, 0), ("Top Left", False, 10, 90, 0), ("Top Right", False, 90, 90, 0)]
    assert select_content_names(entries, RECT) == (["Top Left", "Top Right", "Bottom"], False)


def test_selection_skips_centers_outside_the_rect():
    entries = [("Inside", False, 50, 50, 0), ("Outside", False, 500, 500, 0)]
    assert select_content_names(entries, RECT) == (["Inside"], False)


def test_selection_requires_the_whole_box_inside_the_rect():
    # Entries with a box (elements 6-9) count only when fully contained:
    # a node straddling any viewport edge is skipped, center notwithstanding.
    entries = [
        ("Inside", False, 25, 25, 0, 0.0, 10, 10, 40, 40),
        ("Exact Fit", False, 50, 50, 0, 0.0, 0, 0, 100, 100),
        ("Left", False, 15, 25, 0, 0.0, -10, 10, 40, 40),
        ("Right", False, 85, 25, 0, 0.0, 60, 10, 110, 40),
        ("Bottom", False, 25, 15, 0, 0.0, 10, -5, 40, 40),
        ("Top", False, 25, 85, 0, 0.0, 10, 60, 40, 110),
    ]
    # Reading order (center_y descending): the exact-fit node centers at 50.
    assert select_content_names(entries, RECT) == (["Exact Fit", "Inside"], False)


def test_partially_visible_frame_does_not_take_over():
    # A frame cut off by the viewport edge is itself excluded, so its
    # fully visible children name the view instead.
    entries = [
        ("Inner Node", False, 50, 50, 0, 0.0, 40, 40, 60, 60),
        ("My Frame", True, 60, 60, 0, 1.0, 0, 0, 120, 120),
    ]
    assert select_content_names(entries, RECT) == (["Inner Node"], False)


def test_visible_frames_take_precedence_over_nodes():
    entries = [
        ("Inner Node", False, 50, 50, 0),
        ("My Frame", True, 60, 60, 0),
        ("Other Node", False, 90, 90, 0),
    ]
    assert select_content_names(entries, RECT) == (["My Frame"], False)


def test_multiple_visible_frames_are_all_listed():
    entries = [("Frame B", True, 90, 90, 0), ("Frame A", True, 10, 10, 0)]
    assert select_content_names(entries, RECT) == (["Frame B", "Frame A"], False)


def test_frames_splitting_the_view_take_over_as_a_group():
    # Each frame holds under half of the visible nodes, but together their
    # contents hold most of the view: the frames stand for it as a group.
    entries = [
        ("Frame A", True, 20, 90, 0, 0.4),
        ("Frame B", True, 70, 40, 0, 0.4),
        ("Loose", False, 50, 20, 0),
    ]
    assert select_content_names(entries, RECT) == (["Frame A", "Frame B"], False)


def test_frames_holding_too_little_together_do_not_take_over():
    # Two frames that together hold under the share leave the label to the
    # nodes around them.
    entries = [
        ("Frame A", True, 20, 90, 0, 0.2),
        ("Frame B", True, 70, 40, 0, 0.2),
        ("Loose", False, 50, 20, 0),
    ]
    assert select_content_names(entries, RECT) == (["Loose"], False)


def test_an_empty_frame_does_not_join_the_group_label():
    # A frame whose contents hold nothing of the view stays out of the group
    # label even when the other frames take over.
    entries = [
        ("Frame A", True, 20, 90, 0, 0.4),
        ("Frame C", True, 70, 40, 0, 0.2),
        ("Empty Frame", True, 50, 20, 0, 0.0),
        ("Loose", False, 50, 10, 0),
    ]
    assert select_content_names(entries, RECT) == (["Frame A", "Frame C"], False)


def test_a_small_frame_alongside_a_dominant_one_stays_out():
    # One frame already stands for the view on its own: a small frame in
    # the corner does not join the label.
    entries = [
        ("Dominant", True, 50, 80, 0, 0.6),
        ("Corner", True, 20, 20, 0, 0.1),
        ("Loose", False, 80, 20, 0),
    ]
    assert select_content_names(entries, RECT) == (["Dominant"], False)


def test_nodes_are_used_when_no_frame_is_visible():
    entries = [("Frame", True, 500, 500, 0), ("Node", False, 50, 50, 0)]
    assert select_content_names(entries, RECT) == (["Node"], False)


def test_selection_without_a_rect_is_empty():
    assert select_content_names([("Node", False, 50, 50, 0)], None) == ([], False)


def test_selection_without_visible_nodes_is_empty():
    entries = [("Node", False, 500, 500, 0)]
    assert select_content_names(entries, RECT) == ([], False)


def _dense_entries():
    """Seven visible nodes (above DENSE_NODE_COUNT), hubs first by link count."""
    return [
        ("Quiet", False, 10, 90, 0),
        ("Quiet", False, 20, 80, 0),
        ("Hub", False, 30, 70, 5),
        ("Second", False, 40, 60, 3),
        ("Plain", False, 50, 50, 1),
        ("Plain", False, 60, 40, 1),
        ("Last", False, 70, 30, 0),
    ]


def test_dense_views_are_ordered_hub_first():
    titles, overview = select_content_names(_dense_entries(), RECT, total_nodes=11)
    assert overview is False
    # Hub titles come first, duplicates skipped, then the rest by link count.
    assert titles[:3] == ["Hub", "Second", "Plain"]
    assert len(titles) == 5


def test_dense_view_most_of_the_tree_is_an_overview():
    entries = _dense_entries()
    titles, overview = select_content_names(entries, RECT, total_nodes=8)
    assert overview is True
    assert titles == []


def test_dense_view_small_share_of_the_tree_is_not_an_overview():
    titles, overview = select_content_names(_dense_entries(), RECT, total_nodes=20)
    assert overview is False
    assert titles[0] == "Hub"


def test_overview_needs_a_total_node_count():
    titles, overview = select_content_names(_dense_entries(), RECT, total_nodes=0)
    assert overview is False
    assert titles[0] == "Hub"


def _enum_prop(*items: tuple[str, str]):
    """Build a fake enum property resolving items by identifier, or iterating."""
    resolved = [types.SimpleNamespace(identifier=identifier, name=name) for identifier, name in items]

    class _FakeEnumItems:
        def __getitem__(self, key):
            for item in resolved:
                if item.identifier == key:
                    return item
            raise KeyError(key)

        def __iter__(self):
            return iter(resolved)

    return types.SimpleNamespace(enum_items=_FakeEnumItems())


def _node(**attrs) -> types.SimpleNamespace:
    """Build a fake node; bl_rna stays None unless the test provides one."""
    attrs.setdefault("bl_rna", None)
    return types.SimpleNamespace(**attrs)


def test_custom_label_wins_over_operation_and_type_name():
    node = _node(
        label="My Title",
        bl_idname="ShaderNodeMath",
        bl_label="Math",
        operation="ADD",
        bl_rna=types.SimpleNamespace(properties={"operation": _enum_prop(("ADD", "Add"))}),
    )
    assert _effective_node_label(node) == "My Title"


def test_empty_label_falls_through_to_the_operation_name():
    node = _node(
        label="",
        bl_idname="ShaderNodeMath",
        bl_label="Math",
        operation="ADD",
        bl_rna=types.SimpleNamespace(properties={"operation": _enum_prop(("ADD", "Add"))}),
    )
    assert _effective_node_label(node) == "Add"


def test_operation_enum_without_rna_falls_back_to_the_type_name():
    node = _node(label="", bl_idname="ShaderNodeMath", bl_label="Math", operation="ADD")
    assert _effective_node_label(node) == "Math"


def test_enum_resolves_by_iteration_when_lookup_fails():
    item = types.SimpleNamespace(identifier="ADD", name="Add")

    class _FakeEnumItems:
        def __getitem__(self, key):
            raise KeyError(key)

        def __iter__(self):
            return iter([item])

    node = _node(
        label="",
        bl_idname="ShaderNodeMath",
        bl_label="Math",
        operation="ADD",
        bl_rna=types.SimpleNamespace(
            properties={"operation": types.SimpleNamespace(enum_items=_FakeEnumItems())},
        ),
    )
    assert _effective_node_label(node) == "Add"


def test_image_node_uses_the_image_name():
    node = _node(
        label="",
        bl_idname="ShaderNodeTexImage",
        bl_label="Image Texture",
        image=types.SimpleNamespace(name="MyTexture"),
    )
    assert _effective_node_label(node) == "MyTexture"


def test_image_node_without_an_image_uses_the_type_name():
    node = _node(label="", bl_idname="ShaderNodeTexImage", bl_label="Image Texture", image=None)
    assert _effective_node_label(node) == "Image Texture"


def test_group_node_uses_the_linked_tree_name():
    node = _node(
        label="",
        type="GROUP",
        bl_idname="GeometryNodeGroup",
        bl_label="Group",
        node_tree=types.SimpleNamespace(name="My Group"),
    )
    assert _effective_node_label(node) == "My Group"


def test_group_node_without_a_tree_reports_missing_data():
    node = _node(label="", type="GROUP", bl_idname="GeometryNodeGroup", bl_label="Group", node_tree=None)
    assert _effective_node_label(node) == "Missing Data-Block"


def test_mask_node_uses_the_mask_name():
    node = _node(
        label="",
        bl_idname="CompositorNodeMask",
        bl_label="Mask",
        mask=types.SimpleNamespace(name="MyMask"),
    )
    assert _effective_node_label(node) == "MyMask"


def test_mix_node_rgba_uses_the_blend_type():
    node = _node(
        label="",
        bl_idname="ShaderNodeMix",
        bl_label="Mix",
        data_type="RGBA",
        blend_type="MULTIPLY",
        bl_rna=types.SimpleNamespace(
            properties={"blend_type": _enum_prop(("MIX", "Mix"), ("MULTIPLY", "Multiply"))},
        ),
    )
    assert _effective_node_label(node) == "Multiply"


def test_mix_node_non_rgba_falls_back_to_the_type_name():
    node = _node(
        label="",
        bl_idname="ShaderNodeMix",
        bl_label="Mix",
        data_type="FLOAT",
        blend_type="MIX",
        bl_rna=types.SimpleNamespace(properties={"blend_type": _enum_prop(("MIX", "Mix"))}),
    )
    assert _effective_node_label(node) == "Mix"


def test_next_view_label_uses_the_position_number():
    assert next_view_label(1, set()) == "View 1"
    assert next_view_label(3, {"View 1", "View 2"}) == "View 3"


def test_next_view_label_suffixes_a_taken_label_like_blender_data_blocks():
    assert next_view_label(3, {"View 1", "View 2", "View 3"}) == "View 3.001"


def test_next_view_label_finds_the_first_free_suffix():
    taken = {"View 3", "View 3.001", "View 3.002"}
    assert next_view_label(3, taken) == "View 3.003"


def test_next_view_label_reuses_a_freed_position_number():
    assert next_view_label(2, {"View 1", "View 3"}) == "View 2"


def test_next_view_label_ignores_custom_labels():
    assert next_view_label(1, {"Glass", "Overview"}) == "View 1"


def test_unique_label_keeps_an_unclaimed_label():
    assert unique_label("MAT_rock", set()) == "MAT_rock"


def test_unique_label_suffixes_a_taken_label():
    assert unique_label("MAT_rock", {"MAT_rock"}) == "MAT_rock 2"


def test_unique_label_finds_the_first_free_suffix():
    taken = {"MAT_rock", "MAT_rock 2", "MAT_rock 3"}
    assert unique_label("MAT_rock", taken) == "MAT_rock 4"


def test_unique_label_leaves_distinct_labels_alone():
    assert unique_label("Mix, Noise", {"Mix", "Noise"}) == "Mix, Noise"
