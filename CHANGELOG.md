# Changelog

## [Unreleased]

### Added

- Search Box option: a search box in the overlay widget that filters the saved views by view name and tree name, off by default; the box hides when the scope lists no views, and a query nothing matches shows a No Matches message
- Menu Counts option: tree categories in the tree menu carry a count of the trees they hold, and the scope menu carries a count of the saved views each scope lists
- Drag Action option for the overlay's saved-view buttons and tree cards: drag a button to move its view in the list, or switch the editor to each view the drag passes over, with the press framing the view at once; tree cards focus their tree on the press and switch the editor to each card the drag crosses onto; Alt+drag runs the other action

### Changed

- Material shader tree cards carry the material's viewport color instead of the Shader Material Color tint, which now tints standalone shader node groups only
- Clicking a tree card eases the frame-all switch like a saved-view restore, instead of jumping the viewport; a card that switches to another tree still lands at once
- The tree name card shows the tree's type icon in front of its name, matching the icon on the group cards
- Tree labels and icons on group cards keep the contrast of the card's base color, and no longer flip between dark and light text when the card brightens for hover, press, or the shown tree

### Fixed

- Crash when switching between shader and compositor saved views in Blender 4.5
- Compositor trees missing from the tree menu in Blender 4.5
- Saved views restoring at the wrong zoom in Blender 4.5 to 5.0
- Compositor saved views from Blender 4.5 files missing in Blender 5.0 and later
