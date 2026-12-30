"""GUI per-build integration check for Node Marks.

Run with ``blender --python tools/cross_build_gui.py`` against a build that
has the extension linked and enabled. Opens a Node Editor on a test
material, exercises the save/restore/shortcut operators against a real
view2d, verifies the viewport actually lands on saved rects, lets the
overlay and sidebar draw, then writes results to ``QV_TEST_RESULT`` and
exits without saving. Exceptions raised inside draw handlers land on
stderr instead of in this script; scan the process log for tracebacks too.
"""

from __future__ import annotations

import importlib
import os
import sys
import traceback

import bpy

MODULE = "bl_ext.zed_development.node_marks"
RESULT_PATH = os.environ.get("QV_TEST_RESULT", os.path.join(os.environ.get("TEMP", "."), "qv_gui_result.txt"))

failures: list[str] = []
_state: dict = {}


def check(name: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")
    if not ok:
        failures.append(name)


def run_op(idname: str, expect: str | tuple[str, ...] = "FINISHED", **props):
    """Call a Node Marks operator and check its return value."""
    expected = (expect,) if isinstance(expect, str) else expect
    try:
        with bpy.context.temp_override(**_state["override"]):
            result = getattr(bpy.ops.nodemarks, idname)(**props)
    except RuntimeError as error:
        check(f"op {idname}", False, f"RuntimeError: {error}")
        return None
    ok = any(name in result for name in expected)
    check(f"op {idname} -> {'/'.join(expected)}", ok, f"got {sorted(result)}" if not ok else "")
    return result


def finish() -> None:
    sys.stdout.flush()
    with open(RESULT_PATH, "w", encoding="utf-8") as handle:
        handle.write(f"VERSION {bpy.app.version_string}\n")
        for name in failures:
            handle.write(f"FAIL {name}\n")
        handle.write("GUI FAIL\n" if failures else "GUI OK\n")
    sys.stdout.flush()
    os._exit(1 if failures else 0)


def setup() -> bool:
    """Turn the first big area into a Node Editor pinned to a test material."""
    window_manager = bpy.context.window_manager
    if not window_manager.windows:
        check("window available", False)
        return False
    window = window_manager.windows[0]
    area = max(window.screen.areas, key=lambda item: item.width * item.height)
    try:
        area.type = "NODE_EDITOR"
    except Exception as error:
        check("switch area to Node Editor", False, repr(error))
        return False
    space = area.spaces[0]
    space.tree_type = "GeometryNodeTree"
    group = bpy.data.node_groups.new("QV Test Geometry", "GeometryNodeTree")
    group.nodes.new("GeometryNodeMeshCube").location = (-500.0, 100.0)
    group.nodes.new("GeometryNodeSetMaterial").location = (0.0, 0.0)
    group.nodes.new("NodeGroupOutput").location = (300.0, 0.0)
    # Pin before assigning: the setter re-resolves the tree from context otherwise.
    space.pin = True
    space.node_tree = group
    try:
        space.show_region_ui = True  # Exercise the sidebar panel draw path.
    except AttributeError:
        pass
    region = next((item for item in area.regions if item.type == "WINDOW"), None)
    if region is None:
        check("WINDOW region present", False)
        return False
    _state.update(
        {
            "window": window,
            "area": area,
            "space": space,
            "region": region,
            "tree": group,
            "scene": bpy.context.scene,
            "override": {"window": window, "area": area, "region": region, "space_data": space},
        }
    )
    return True


def run_tests() -> None:
    try:
        helpers = importlib.import_module(MODULE + ".core.helpers")
        views_core = importlib.import_module(MODULE + ".core.views")
    except Exception:
        check("import installed module", False, traceback.format_exc())
        finish()
        return

    preferences = bpy.context.preferences.addons.get(MODULE)
    if preferences is None:
        check("extension in preferences.addons", False)
        finish()
        return
    settings = preferences.preferences.settings
    settings.use_rename_after_save = False
    settings.use_animations = False
    settings.view_scope = "TREE"

    scene = _state["scene"]
    region = _state["region"]
    space = _state["space"]

    # The view2d must exist before anything can be captured.
    visible = helpers._get_visible_rect(region)
    if visible is None:
        check("view2d available", False, "region.view2d returned no rect")
        finish()
        return
    check("view2d available", True)
    check("editor shows test tree", space.edit_tree is not None and space.edit_tree == _state["tree"])

    # Save, then save again on identical framing (dedup path).
    run_op("save_view")
    check("one view saved", len(scene.node_marks) == 1, f"count {len(scene.node_marks)}")
    if not scene.node_marks:
        finish()
        return
    first = scene.node_marks[0]
    check("view belongs to tree", views_core._view_belongs(first, _state["tree"]))
    check("view zoom captured", first.zoom > 0.0, f"zoom {first.zoom}")
    run_op("save_view", expect="CANCELLED")
    check("dedup did not add a view", len(scene.node_marks) == 1, f"count {len(scene.node_marks)}")

    # Pan away, then restore position 0 and verify the viewport lands.
    with bpy.context.temp_override(**_state["override"]):
        bpy.ops.view2d.pan(deltax=400, deltay=200)
    run_op("restore_view_at", position=0)
    target = views_core._view_target_rect(first, region)
    visible = helpers._get_visible_rect(region)
    check(
        "restore lands on saved rect",
        visible is not None and target is not None and helpers._rect_close(visible, target, region),
        f"visible {visible} target {target}",
    )

    # Shortcut 2 is the first unused position, so it saves — after panning
    # away, otherwise the dedup path would cancel it.
    with bpy.context.temp_override(**_state["override"]):
        bpy.ops.view2d.pan(deltax=300, deltay=150)
    run_op("view_shortcut", number=2)
    check("shortcut 2 saved a view", len(scene.node_marks) == 2, f"count {len(scene.node_marks)}")

    # Shortcut 1 restores the first listed view.
    run_op("view_shortcut", number=1)

    # Update the selected view with the current framing.
    active_index = settings.active_view_index
    center_before = (scene.node_marks[active_index].center_x, scene.node_marks[active_index].center_y)
    with bpy.context.temp_override(**_state["override"]):
        bpy.ops.view2d.pan(deltax=150, deltay=75)
    run_op("update_view")
    center_after = (scene.node_marks[active_index].center_x, scene.node_marks[active_index].center_y)
    check("update_view moved the stored center", center_before != center_after, f"{center_before} -> {center_after}")

    # Rename via EXEC (no dialog).
    run_op("rename_view", new_label="Renamed View")
    check(
        "rename stored",
        scene.node_marks[settings.active_view_index].label == "Renamed View",
        scene.node_marks[settings.active_view_index].label,
    )

    # Reorder: select the last view and move it up so it swaps with its neighbour.
    settings.active_view_index = len(scene.node_marks) - 1
    labels_before = [view.label for view in scene.node_marks]
    run_op("move_view_up")
    labels_after = [view.label for view in _state["scene"].node_marks]
    check("move_view_up reordered", labels_before != labels_after, f"{labels_before} -> {labels_after}")

    # Sort must not raise (FINISHED or CANCELLED both acceptable).
    run_op("sort_views", expect=("FINISHED", "CANCELLED"))

    # Scope switching.
    run_op("set_scope", scope="SAME_TYPE")
    check("scope is SAME_TYPE", settings.view_scope == "SAME_TYPE", settings.view_scope)
    run_op("set_scope", scope="TREE")

    # Overlay toggle flips per-area state.
    run_op("toggle_overlay")
    state_module = importlib.import_module(MODULE + ".core.state")
    area_state = state_module._state(_state["area"].as_pointer())
    check("toggle_overlay hid overlay", not area_state.enabled)
    run_op("toggle_overlay")
    check("toggle_overlay restored overlay", area_state.enabled)

    # Delete the selected view.
    count_before = len(_state["scene"].node_marks)
    run_op("delete_view")
    check("delete_view removed one", len(_state["scene"].node_marks) == count_before - 1)

    # Orphan cleanup: add a view with no tree, then purge orphans.
    orphan = _state["scene"].node_marks.add()
    orphan.label = "Orphan"
    run_op("remove_orphan_views")
    check("orphan removed", all(views_core._view_tree(view) is not None for view in _state["scene"].node_marks))

    # Purge everything, then restoring from an empty list must cancel.
    run_op("purge_all_views")
    check("purge cleared the scene", len(_state["scene"].node_marks) == 0)
    run_op("restore_view_at", expect="CANCELLED", position=0)

    # Animated restore: the modal operator steps the view2d over frames.
    settings.use_animations = True
    with bpy.context.temp_override(**_state["override"]):
        bpy.ops.view2d.pan(deltax=500, deltay=250)
    run_op("save_view")
    if _state["scene"].node_marks:
        animated = _state["scene"].node_marks[0]
        with bpy.context.temp_override(**_state["override"]):
            bpy.ops.view2d.pan(deltax=400, deltay=200)
        run_op("restore_view_at", position=0)
        bpy.app.timers.register(lambda: check_animated_restore(animated, views_core, helpers), first_interval=1.5)


def check_animated_restore(view, views_core, helpers) -> None:
    """Verify the animated restore landed once the modal steps finished."""
    region = _state["region"]
    target = views_core._view_target_rect(view, region)
    visible = helpers._get_visible_rect(region)
    check(
        "animated restore lands",
        visible is not None and target is not None and helpers._rect_close(visible, target, region),
        f"visible {visible} target {target}",
    )
    finish()


def start() -> None:
    try:
        if not setup():
            finish()
            return
    except Exception:
        check("setup", False, traceback.format_exc())
        finish()
        return
    bpy.app.timers.register(run_tests, first_interval=0.6)


bpy.app.timers.register(start, first_interval=0.3)
