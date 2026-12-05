# Changelog

All notable changes to this project are documented in this file.

## [1.20] - 2026-12-05

### Added
- **Phase 1 — Script Doctor, Visual Diff & Nuke 2-Way Clipboard**:
  - `ScriptDoctorPanel` + `nuke_parser.doctor.scanScript()`: detects OFX/3rd-party plugins, heavy GPU/AI/Deep nodes, oversized raw blocks, extreme coordinates, and duplicate sibling names; 1-click Disable High-Risk, Disable Viewers/Writes, Fix Coords, and Save `_SAFE.nk`.
  - Visual `.nk` Diff (`Compare With .nk...`): highlights added (green) and modified (yellow) nodes directly on the graph and lists removed nodes.
  - Nuke 2-Way Clipboard (`serializeSelection`): `Ctrl/Cmd+C` & `Ctrl/Cmd+V` interoperate directly with Foundry Nuke (`set cut_paste_input [stack 0]`).
- **Phase 2 — Pro Nuke DAG UX**:
  - Dragging a `BackdropNode` moves enclosed nodes together (hold `Alt` to move frame only); `Alt+B` wraps selected nodes in a BackdropNode.
  - Auto-splice unconnected single-input nodes dropped onto a wire, `Shift+X` Swap Inputs A/B, `L` Auto-Layout, `G` Snap-to-Grid + background grid, `M` interactive Minimap, `Ctrl/Cmd+F` Quick Find bar, `ExpressionLine` dashed links, and short `Read`/`Write` filenames + LOD rendering.
- **Phase 3 — Asset & Cross-OS Path Remapper**:
  - `AssetManagerPanel`: inspects media paths (`Found` / `Found (Seq)` / `Missing`), batch Find & Replace paths (`Win <-> macOS <-> Linux`), and Version Up/Down (`+1` / `-1`) with Undo/Redo.
- **Phase 4 — Multi-Tab Workspace & Headless CLI**:
  - Multi-tab `NkViewMainWindow` with per-tab `QUndoStack` and dirty `*` indicators.
  - Headless CLI flags (`--doctor`, `--check`, `--disable-class`, `--disable-viewers`, `--remap`, `--diff`, `--out`, `--json`).

### Fixed
- Eliminated PySide6 6.10+ `QSortFilterProxyModel.invalidateFilter()` deprecation warning in `OutlinerFilterModel`.

## [1.11] - 2026-12-04

### Added
- Root `NkView.bat` 1-click launcher in the repository root for instant testing on Windows.

## [1.10] - 2026-12-04

### Added
- **Portable Mode & All-OS Portable Distribution**:
  - `--portable` CLI flag, `NKVIEW_PORTABLE=1`, and `.portable` / `portable_data/` auto-detection to keep `settings.json` inside the portable folder instead of OS user profiles.
  - `scripts/build_portable.py` generating `NkView-Portable-AllOS.zip` with 1-click native launchers (`NkView.bat` for Windows, `NkView.command` for macOS, `NkView.sh` for Linux) that auto-provision a local venv if dependencies are missing.
  - `scripts/build_binary.py` generating standalone PyInstaller portable binaries (`NkView.exe`, `NkView.app`, `NkView` Linux binary) with zero Python dependency, including automatic `.ico` generation on Windows.
  - `.github/workflows/release.yml` to automatically build and publish portable archives for Windows, macOS, and Linux on tag releases.
  - `tests/test_portable.py` verifying portable config storage and all-OS bundle generation.

## [1.01] - 2026-12-03

### Added
- **Full `.nk` Node Graph Editing**:
  - Drag-and-drop node movement (`DagNode`, `GroupNode`, `BackdropNode` with corner resize, `StickyNoteNode`) with live wire updates.
  - Interactive input/output ports (`PortItem`) and `+` dynamic input slot for multi-input nodes (`Merge2`, `Switch`, `Scene`, `Viewer`, `Group`, etc.).
  - Arbitrary wiring: drag Output -> Input, Input -> Output, drag wire head to rewire or drop on canvas to disconnect, `Y` to connect selected nodes, `Shift+Y` to disconnect inputs, and right-click `Insert Dot on Wire`.
  - Nuke-style `Tab` searchable node creator popup (`NodeCreatorPopup`) + `.` to create `Dot`.
  - `Delete` / `Backspace` with Nuke-style pipe bridging (`Shift+Delete` to delete without bridging).
  - `D` to toggle `disable` (bypass problematic nodes), `Ctrl/Cmd+C` / `Ctrl/Cmd+V` / `Ctrl/Cmd+D` for copy/paste/duplicate preserving internal wiring.
  - Dockable **Properties Inspector** (`Properties`, `Input Connections`, `Knobs` table, `Tile Color` picker, and `Raw NK` editor).
  - Full `QUndoStack` Undo/Redo (`Ctrl/Cmd+Z`, `Ctrl/Cmd+Shift+Z`) and dirty-state save prompts.
  - Atomic `.nk` saving (`saveNk`) with optional automatic `.bak` backup.
- **Lossless `nk_parser` Round-Trip & Mutation API**:
  - Preserves file preambles (`define_window_layout_xml`, `add_layer`), multi-line `Roto` curves, long binary blobs, and repeated `addUserKnob` statements.
  - Slot-preserving `inputSlots()`, `setInput()`, `createNode()`, `removeChild()` with clone source promotion, and `wouldCreateCycle()`.
  - Topological Tcl stack serializer (`nk_parser.serializer`).
- **Cross-Platform (Windows / macOS / Linux) & Automated CI**:
  - Unified `pyproject.toml`, zero-install `run.py`, filesystem icon loader (no `pyside_setup_macro` / `QtWebEngineWidgets` required), and OS-native config paths.
  - GitHub Actions 3-OS test matrix (`.github/workflows/ci.yml`) and `pytest` suite (`tests/`).

### Fixed
- PySide6 `float`-to-`int` `TypeError`s, `QPainter.drawText` overload order, `StickyNoteNode`/`BackdropNode` `label=None` crash, 64-bit `INT_MAX` overflow, `Merge2` `B`/`A`/`mask` input order, Outliner regex crash on special characters, and macOS trackpad zoom (`pixelDelta`) + `Space`/`Alt+Left-Drag` panning.

## [0.3.1] - Upstream Baseline
- Initial read-only `.nk` parser and viewer forked from `maxWiklund/nuke_parser`.
