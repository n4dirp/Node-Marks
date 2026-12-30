"""Headless per-build check for the installed Node Marks extension.

Run with ``blender --background --python tools/cross_build_headless.py``
against a build that has the extension linked and enabled. Checks that the
extension loads, attaches its scene collection, registers every operator
and keymap binding, and survives a disable/enable cycle. The POST_PIXEL
handler never runs headless; the GUI script covers the draw path.
"""

from __future__ import annotations

import sys

import bpy

MODULE = "bl_ext.zed_development.node_marks"

EXPECTED_OPS = (
    "save_view",
    "restore_view",
    "restore_view_at",
    "restore_next_view",
    "restore_previous_view",
    "update_view",
    "rename_view",
    "delete_view",
    "move_view_up",
    "move_view_down",
    "sort_views",
    "remove_all_views",
    "remove_orphan_views",
    "purge_all_views",
    "set_scope",
    "toggle_overlay",
    "view_shortcut",
    "restore_keymap",
)

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")
    if not ok:
        failures.append(name)


def main() -> int:
    addon = bpy.context.preferences.addons.get(MODULE)
    check("extension loaded", addon is not None)
    if addon is None:
        print(f"HEADLESS FAIL ({bpy.app.version_string}): {MODULE} not in preferences.addons")
        return 1

    scene = bpy.data.scenes[0] if bpy.data.scenes else None
    check("scene available", scene is not None)
    if scene is None:
        print("HEADLESS FAIL: no scene")
        return 1
    check("Scene.node_marks attached", hasattr(scene, "node_marks"))

    missing = [op for op in EXPECTED_OPS if not hasattr(bpy.ops.nodemarks, op)]
    check("all operators registered", not missing, f"missing: {missing}" if missing else "")

    window_manager = bpy.context.window_manager
    addon_keyconfig = window_manager.keyconfigs.addon if window_manager else None
    keymap = addon_keyconfig.keymaps.get("Node Editor") if addon_keyconfig else None
    check("addon keymap present", keymap is not None)
    if keymap is not None:
        shortcuts = [item for item in keymap.keymap_items if item.idname == "nodemarks.view_shortcut"]
        check("nine numbered shortcuts", len(shortcuts) == 9, f"found {len(shortcuts)}")
        extras = {
            (item.idname, item.type)
            for item in keymap.keymap_items
            if item.idname
            in ("nodemarks.toggle_overlay", "nodemarks.restore_previous_view", "nodemarks.restore_next_view")
        }
        check("three extra bindings", len(extras) == 3, f"found {len(extras)}")

    try:
        bpy.ops.preferences.addon_disable(module=MODULE)
        check("disable detaches collection", not hasattr(scene, "node_marks"))
        bpy.ops.preferences.addon_enable(module=MODULE)
        check("re-enable attaches collection", hasattr(scene, "node_marks"))
    except Exception as error:
        check("disable/enable cycle", False, repr(error))

    if failures:
        print(f"HEADLESS FAIL ({bpy.app.version_string}): {len(failures)} failure(s): {failures}")
        return 1
    print(f"HEADLESS OK ({bpy.app.version_string})")
    return 0


sys.exit(main())
