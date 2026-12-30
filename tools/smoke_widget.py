"""Smoke-test widget registration headless: register, attach check, unregister.

Run with ``blender --background --python tools/smoke_widget.py`` from the
project root. The draw handler never runs headless; this only proves the
package imports, registers cleanly, attaches ``Scene.node_marks``, and
leaves no trace after unregister.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy

import node_marks

node_marks.register()
assert node_marks._registration_state["done"], "registration did not complete"

scene = bpy.data.scenes.new("Smoke")
assert hasattr(scene, "node_marks"), "Scene.node_marks was not attached"

node_marks.unregister()
assert not hasattr(scene, "node_marks"), "Scene.node_marks survived unregister"

bpy.data.scenes.remove(scene)
print("SMOKE OK: register/unregister clean")
