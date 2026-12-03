# NkView

NkView is a cross-platform (Windows, macOS, Linux) standalone Python Qt application for viewing and editing Nuke (`.nk` / `.gizmo`) scripts.

## Launching NkView

```shell
python run.py
# or with a file:
python run.py test_scenes/nested_group.nk
```

If installed via `pip install .`:

```shell
nkview -o test_scenes/nested_group.nk
```

## Editing Nodes & Wires

- **Move Nodes**: Drag any node (`DagNode`, `GroupNode`, `BackdropNode`, `StickyNote`). Drag the bottom-right corner of a `BackdropNode` to resize it.
- **Add Nodes**: Press `Tab` to open the searchable Node Creator popup, press `.` to insert a `Dot`, or right-click the canvas.
- **Wire Nodes**:
  - Drag from an Output port (bottom) to an Input port (top) or node body.
  - Drag from an Input port to an Output port.
  - Drag the arrow end of an existing wire to rewire it, or drop onto empty canvas to disconnect.
  - Select two or more nodes and press `Y` to connect them sequentially, or `Shift+Y` to disconnect inputs.
  - Right-click a wire and choose **Insert Dot on Wire** or **Disconnect Wire**.
- **Delete & Bypass**:
  - `Delete` / `Backspace`: Deletes selected nodes with Nuke-style pipe bridging (or disconnects selected wires).
  - `Shift+Delete`: Deletes selected nodes without bridging.
  - `D`: Toggles `disable` on selected nodes.
- **Properties & Raw NK**: Use the right-hand Properties panel to rename nodes, pick `tile_color`, edit positions/knobs/inputs, or edit raw `.nk` text directly.
- **Save**: `Ctrl+S` / `Cmd+S` writes atomically and creates a `.bak` backup on first overwrite (toggleable under **File -> Auto-backup (.bak) on Save**).
