# nk_parser

Python module to parse, mutate, and serialize Nuke (`.nk` / `.gizmo`) scripts losslessly.

## Usage

```python
from nuke_parser import parseNk, saveNk, createNode, wouldCreateCycle

root = parseNk("test_scenes/nested_group.nk")

# Create a new node and wire it
blur = createNode("Blur", parent=root, xpos=100, ypos=200)
blur.setKnob("size", 8.0)

grade = [n for n in root.children() if n.name() == "Grade1"][0]
if not wouldCreateCycle(grade, blur):
    blur.setInput(0, grade)

# Save back to .nk atomically (with optional .bak backup)
saveNk(root, "edited_scene.nk", create_backup=True)
```
