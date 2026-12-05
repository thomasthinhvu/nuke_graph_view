# Nuke Graph View (`nkview` & `nk_parser`)

**English** | [Tiếng Việt](README.vi.md)

![nuke_parser](docs/resources/logo.png?raw=true "nuke_parser")

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#installation)

A **cross-platform (Windows, macOS, Linux)** standalone Nuke (`.nk` / `.gizmo`) node graph **viewer and editor** built with Python and Qt (`PySide6` / `PySide2` / `PyQt6` / `PyQt5`).

Designed especially for VFX artists and TDs when a `.nk` script crashes Nuke on open: inspect the node tree, disable or delete problematic nodes, rewire pipes, edit knobs/raw `.nk` blocks, and save a clean, valid `.nk` script without losing untouched data.

---

## Key Features

- **Lossless Round-Trip `.nk` Parser & Serializer**: Preserves script preambles (`define_window_layout_xml`, `add_layer`), multi-line `Roto` curves, long binary blobs, and repeated `addUserKnob` entries while regenerating clean Tcl stack wiring (`push 0`, `set N... [stack 0]`, `push $N...`, `clone`, `end_group`).
- **Arbitrary Node & Wire Editing**:
  - **Add nodes**: Press `Tab` for Nuke-style searchable node creator, `.` for `Dot`, or right-click to add `BackdropNode`, `StickyNote`, or any custom/gizmo class.
  - **Move & Resize**: Drag any node (wires update live); drag the bottom-right corner of `BackdropNode` to resize.
  - **Wire freely**: Drag from Output port to Input port (or vice versa), drag wire heads to rewire or drop on empty canvas to disconnect, press `Y` to connect selected nodes, `Shift+Y` to disconnect, or right-click a wire to `Insert Dot on Wire`.
  - **Delete & Bypass**: `Delete` / `Backspace` deletes with Nuke-style pipe bridging; `Shift+Delete` deletes without bridging; `D` toggles `disable`.
  - **Copy / Paste / Duplicate**: `Ctrl/Cmd+C`, `Ctrl/Cmd+V`, `Ctrl/Cmd+D` preserving internal wiring.
- **Properties & Raw NK Inspector**: Edit node names, `disable`, `tile_color`, positions, `label`, input slot assignments, arbitrary knobs, or raw `.nk` text.
- **Full Undo / Redo & Safe Saving**: `QUndoStack` (`Ctrl/Cmd+Z`, `Ctrl/Cmd+Shift+Z`), dirty-state warnings, atomic file writes, and optional `.nk.bak` backup.
- **Script Doctor & Visual `.nk` Diff**: Automatically detects crash suspects (OFX/plugins, heavy GPU/AI/Deep nodes, huge blocks, extreme coordinates), disables them in 1 click, saves `_SAFE.nk`, and visually diffs two `.nk` versions directly on the graph.
- **Nuke 2-Way Clipboard**: `Ctrl/Cmd+C` and `Ctrl/Cmd+V` interoperate directly with Foundry Nuke (`set cut_paste_input [stack 0]`).
- **Pro Nuke DAG UX**: Multi-tab workspace, `BackdropNode` dragging enclosed nodes (`Alt` for frame-only, `Alt+B` wrap selection), auto-splice drop on wire, `Shift+X` swap inputs, `L` auto-layout, `G` snap-to-grid, `M` interactive minimap, `Ctrl/Cmd+F` quick find, and dashed expression links.
- **Asset & Cross-OS Path Remapper**: Inspects `Found` / `Missing` media sequences and batch-remaps paths across Windows, macOS, and Linux plus Version Up/Down.
- **Headless CLI**: Run `--doctor`, `--check`, `--disable-class`, `--disable-viewers`, `--remap`, and `--diff` from terminal/render-farm without UI.
- **3-OS Cross-Platform & Portable**: Runs natively on **Windows**, **macOS**, and **Linux** (plus `--portable` / `NkView-Portable-AllOS.zip`).

---

## Installation

### Requirements

- Python **3.9+**
- `PySide6` (recommended) or `PySide2` / `PyQt6` / `PyQt5`
- `networkx`

### Quick Start (Windows / macOS / Linux)

```shell
git clone https://github.com/thomasthinhvu/nuke_graph_view.git
cd nuke_graph_view
pip install PySide6 networkx
```

Run directly without installing:

```shell
python run.py
# Or open a specific .nk file:
python run.py test_scenes/nested_group.nk
```

Or install via `pip`:

```shell
pip install .
nkview -o test_scenes/nested_group.nk
```

---

### Portable Version (Windows / macOS / Linux)

Run **NkView** from a USB drive or shared studio folder without touching OS user settings:

1. **Universal All-OS Portable Bundle** (`NkView-Portable-AllOS.zip`):
   ```shell
   python scripts/build_portable.py --out dist
   ```
   Extract `NkView-Portable-AllOS.zip` and double-click the launcher for your OS:
   - **Windows**: `NkView.bat`
   - **macOS**: `NkView.command`
   - **Linux**: `NkView.sh`
   Settings are stored locally in `./portable_data/settings.json` (enabled automatically by `.portable` or `--portable`).

2. **Standalone Native Binary (No Python Required)**:
   ```shell
   pip install pyinstaller
   python scripts/build_binary.py --out dist --archive
   ```
   GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) also builds standalone portable archives for **Windows**, **macOS**, and **Linux** on version tags (`v*`).

---

## Keyboard Shortcuts

| Action | Shortcut (Win / Linux) | Shortcut (macOS) |
|---|---|---|
| Add Node | `Tab` | `Tab` |
| Add Dot | `.` | `.` |
| Toggle Disable | `D` | `D` |
| Connect Selected | `Y` | `Y` |
| Disconnect Inputs | `Shift+Y` | `Shift+Y` |
| Delete (Bridge Pipe) | `Del` / `Backspace` | `Delete` / `Backspace` |
| Delete (Disconnect) | `Shift+Del` | `Shift+Delete` |
| Frame Selected / All | `F` | `F` |
| Pan Canvas | `Middle-Drag` / `Space+Drag` / `Alt+Drag` | `Middle-Drag` / `Space+Drag` / `Option+Drag` |
| Zoom | Mouse Wheel / `Ctrl+=` / `Ctrl+-` | Trackpad Pinch/Scroll / `Cmd+=` / `Cmd+-` |
| Undo / Redo | `Ctrl+Z` / `Ctrl+Shift+Z` | `Cmd+Z` / `Cmd+Shift+Z` |
| Copy / Paste / Duplicate | `Ctrl+C` / `Ctrl+V` / `Ctrl+D` | `Cmd+C` / `Cmd+V` / `Cmd+D` |
| Save / Save As | `Ctrl+S` / `Ctrl+Shift+S` | `Cmd+S` / `Cmd+Shift+S` |

---

## Documentation

- [NkView User Guide](docs/nkview.md)
- [nk_parser API Guide](docs/parser.md)

## Running Tests

```shell
python -m pytest -v tests/
```

---

## Changelog

## My Modification update

- [26-12-05]
  - **Version 1.20:** Implemented all 4 upgrade phases: Script Doctor & Visual Diff, Nuke 2-Way Clipboard, Pro DAG UX (Backdrop enclosure drag, `Alt+B`, Auto-splice, `Shift+X`, `L` layout, Grid/Snap, Minimap, `Ctrl+F` Quick Find, Expression links, LOD), Asset & Cross-OS Path Remapper, Multi-Tab Workspace, and Headless CLI.
- [26-12-04]
  - **Version 1.11:** Added `NkView.bat` 1-click launcher in the repository root for instant testing on Windows.
  - **Version 1.10:** Added Portable Mode (`--portable` / `.portable` / `portable_data/`), universal all-OS portable bundle builder (`NkView.bat`, `NkView.command`, `NkView.sh`), standalone PyInstaller binary builder, 3-OS GitHub Release workflow, and portable tests.
- [26-12-03]
  - **Version 1.01:** Upgraded `nuke_graph_view` into a full cross-platform (Windows, macOS, Linux) `.nk` node graph editor with lossless round-trip parser & topological stack serializer, arbitrary node/wire editing, `Tab` node creator, Properties & Raw NK inspector, Undo/Redo, atomic `.nk` saving with `.bak` backup, 3-OS CI, and automated test suite.

---

## License

This project is released under the [Apache License 2.0](LICENSE).
Original project by Max Wiklund (`maxWiklund/nuke_parser`); extended and maintained by `thomasthinhvu`.
