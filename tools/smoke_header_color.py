"""Headless smoke test: register Node Marks and verify the custom header color preference."""

import sys

sys.path.insert(0, r"D:\Blender\Addons\Quick Views")

import bpy

import node_marks
from node_marks.core.theme import _get_node_editor_theme_colors

node_marks.register()

# The PropertyGroups do not surface on bpy.types; check the registered RNA directly.
from node_marks.ui.preferences import NODEMARKS_PG_settings

props = NODEMARKS_PG_settings.bl_rna.properties
assert "use_custom_header_color" in props, "use_custom_header_color missing"
assert "header_color" in props, "header_color missing"
print("header_color RNA present, subtype:", props["header_color"].subtype)


class FakeSettings:
    def __init__(self, enabled: bool, color: tuple = (0.5, 0.2, 0.1, 0.8)):
        self.use_custom_header_color = enabled
        self.header_color = color


custom = _get_node_editor_theme_colors(FakeSettings(True))
assert custom["chrome_background"] == (0.5, 0.2, 0.1, 0.8), custom["chrome_background"]
print("custom chrome_background:", custom["chrome_background"])

themed = _get_node_editor_theme_colors(FakeSettings(False))
print("themed chrome_background:", themed["chrome_background"])

# Without settings the backdrop follows the theme, as before.
no_settings = _get_node_editor_theme_colors()
assert no_settings["chrome_background"] == themed["chrome_background"]

node_marks.unregister()
assert "node_marks" not in bpy.types.Scene.bl_rna.properties
print("SMOKE TEST OK")
