<div align="center">

<img src="images/header.png" width="512" alt="Node Marks">

**Switch between node trees of any type, right in the Node Editor.**

[![Blender 4.4+](https://img.shields.io/badge/Blender-4.4%2B-10B981?style=flat-square)](#installation)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPLv3-blue?style=flat-square)](LICENSE)

[Features](#features) · [Installation](#installation) · [Usage](#usage)

</div>

Node Marks lets you switch between node trees of any type — shader, geometry
nodes, compositor, or texture — right inside the same Node Editor window,
without leaving the editor to find another tree. To make that fast, it adds a
custom overlay to the Node Editor: pick a tree, or jump to a saved framing of
a tree, with a click or a keyboard shortcut. Saved views are stored on the
scene, keyed by node tree, so they travel with the .blend file and work even
for read-only (linked or asset) trees.

## Features

- **Custom overlay** — switch trees and jump to saved views from one dockable panel.
- **Tree Explorer** — every node tree in the file in one place. Pick any of them to pin it in the Node Editor and view, navigate, or edit it freely — without changing which material or object it is applied to.
- **Saved-view filter** — show saved views for the current tree, the same sub-type, the same tree type, or every tree.
- **Keyboard shortcuts** — navigate saved views from the keyboard: number keys jump to a view, `,` and `.` go to the previous and next view, and `Ctrl+Alt+Q` toggles the overlay. Fully rebindable.
- **Auto labels** — new saved views are named dynamically from the nodes lying fully in the framed area.
- **Bulk view creation** — save a framing view of every node tree, or of one sub-type group, in one click from the sidebar.
- **Compact mode** — menu buttons replace the overlay's view list.
- **Sidebar management** *(optional)* — manage saved views from the Node Marks sidebar tab instead of the overlay: rename, reorder, sort, update, and clean up.

## Installation

Requires Blender 4.4 or newer. Developed and tested primarily on Blender 5.2 LTS.

Install the extension zip from disk via **Edit > Preferences > Get Extensions** (the panel's dropdown menu).

## Usage

### Keyboard shortcuts

| Shortcut                    | Action |
| --------------------------- | ------ |
| `Ctrl+Alt+1` … `Ctrl+Alt+9` | Restore the view at that position in the shown list; the first unused number saves the current view there |
| `Ctrl+Alt+,` / `Ctrl+Alt+.` | Previous / next view in the shown list, wrapping at the ends |
| `Ctrl+Alt+Q`                | Toggle the overlay |

Shortcuts follow the shown list order, so reordering the list renumbers them. Rebind them under **Shortcuts** in the add-on preferences or in **Preferences > Keymap**.
