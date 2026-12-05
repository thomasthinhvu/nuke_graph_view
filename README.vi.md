# Nuke Graph View (`nkview` & `nk_parser`)

[English](README.md) | **Tiếng Việt**

![nuke_parser](docs/resources/logo.png?raw=true "nuke_parser")

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#cài-đặt)

Trình **xem và chỉnh sửa Node Graph Nuke (`.nk` / `.gizmo`) độc lập, đa nền tảng (Windows, macOS, Linux)** viết bằng Python và Qt (`PySide6` / `PySide2` / `PyQt6` / `PyQt5`).

Được thiết kế đặc biệt cho nghệ sĩ VFX và TD khi file `.nk` bị crash mỗi lần mở trong Nuke: bạn có thể kiểm tra cây node, bật/tắt (`disable`) hoặc xoá các node gây lỗi, nối lại dây tuỳ ý, chỉnh sửa thông số/raw `.nk` và lưu ra file `.nk` sạch mà không làm hỏng dữ liệu gốc.

---

## Tính năng chính

- **Parser & Serializer `.nk` không mất dữ liệu**: Giữ nguyên header (`define_window_layout_xml`, `add_layer`), curve `Roto` nhiều dòng, dữ liệu binary dài và các dòng `addUserKnob` trùng tên; đồng thời tái tạo chuẩn xác cấu trúc stack Tcl (`push 0`, `set N... [stack 0]`, `push $N...`, `clone`, `end_group`).
- **Chỉnh sửa Node & Nối dây tuỳ ý**:
  - **Thêm node**: Nhấn `Tab` để mở hộp thoại tìm kiếm node kiểu Nuke, `.` để tạo `Dot`, hoặc chuột phải để thêm `BackdropNode`, `StickyNote`, hay bất kỳ class/gizmo nào.
  - **Di chuyển & Thay đổi kích thước**: Kéo thả node tự do (dây nối cập nhật theo thời gian thực); kéo góc dưới phải của `BackdropNode` để resize.
  - **Nối dây linh hoạt**: Kéo từ cổng Output tới cổng Input (hoặc ngược lại), kéo đầu dây để đổi sang node khác hoặc thả ra vùng trống để cắt dây, nhấn `Y` để nối các node đang chọn, `Shift+Y` để ngắt dây, hoặc chuột phải lên dây chọn `Insert Dot on Wire`.
  - **Xoá & Bypass**: `Delete` / `Backspace` xoá node và tự động nối bắc cầu kiểu Nuke; `Shift+Delete` xoá và ngắt dây hoàn toàn; `D` để bật/tắt `disable`.
  - **Copy / Paste / Duplicate**: `Ctrl/Cmd+C`, `Ctrl/Cmd+V`, `Ctrl/Cmd+D` giữ nguyên dây nối nội bộ.
- **Bảng Properties & Raw NK**: Chỉnh sửa tên node, `disable`, `tile_color`, toạ độ, `label`, danh sách Input, toàn bộ Knobs hoặc chỉnh trực tiếp mã `.nk` thô.
- **Undo / Redo đầy đủ & Lưu file an toàn**: Hỗ trợ `QUndoStack` (`Ctrl/Cmd+Z`, `Ctrl/Cmd+Shift+Z`), cảnh báo chưa lưu, ghi file nguyên tử (atomic write) và tự động sao lưu `.nk.bak`.
- **Script Doctor & Visual `.nk` Diff**: Tự động quét các node nghi gây crash (OFX/plugin, node GPU/AI/Deep nặng, block quá lớn, toạ độ lỗi), tắt hàng loạt bằng 1 click, lưu bản `_SAFE.nk`, và so sánh trực quan 2 phiên bản `.nk` ngay trên đồ thị.
- **Clipboard 2 chiều với Foundry Nuke**: `Ctrl/Cmd+C` và `Ctrl/Cmd+V` copy-paste qua lại trực tiếp với Nuke (`set cut_paste_input [stack 0]`).
- **Trải nghiệm DAG chuẩn Nuke Pro**: Mở nhiều tab song song, kéo `BackdropNode` kéo theo node bên trong (`Alt` để chỉ kéo khung, `Alt+B` bọc vùng chọn), thả node lên dây tự nối chen, `Shift+X` đảo đầu A/B, `L` auto-layout, `G` snap-to-grid, `M` minimap, `Ctrl/Cmd+F` tìm nhanh, hiển thị dây expression và tối ưu LOD cho script lớn.
- **Asset & Path Remapper đa OS**: Kiểm tra file media `Found` / `Missing` (hỗ trợ sequence) và đổi đường dẫn hàng loạt Win ↔ macOS ↔ Linux kèm Version Up/Down.
- **Headless CLI**: Hỗ trợ `--doctor`, `--check`, `--disable-class`, `--disable-viewers`, `--remap`, `--diff` chạy trên terminal/farm không cần giao diện.
- **Hoạt động mượt trên 3 hệ điều hành**: Tương thích **Windows**, **macOS** (hỗ trợ trackpad zoom, `Space`/`Option+Drag` pan, phím tắt `Cmd`) và **Linux** (kèm chế độ `--portable`).

---

## Cài đặt

### Yêu cầu

- Python **3.9+**
- `PySide6` (khuyên dùng) hoặc `PySide2` / `PyQt6` / `PyQt5`
- `networkx`

### Chạy nhanh (Windows / macOS / Linux)

```shell
git clone https://github.com/thomasthinhvu/nuke_graph_view.git
cd nuke_graph_view
pip install PySide6 networkx
```

Chạy trực tiếp không cần cài đặt:

```shell
python run.py
# Hoặc mở sẵn một file .nk:
python run.py test_scenes/nested_group.nk
```

Hoặc cài đặt bằng `pip`:

```shell
pip install .
nkview -o test_scenes/nested_group.nk
```

---

### Phiên bản Portable (Windows / macOS / Linux)

Chạy **NkView** trực tiếp từ USB hoặc thư mục mạng studio mà không ghi cấu hình vào hệ thống:

1. **Gói Portable đa nền tảng** (`NkView-Portable-AllOS.zip`):
   ```shell
   python scripts/build_portable.py --out dist
   ```
   Giải nén `NkView-Portable-AllOS.zip` và nhấp đúp file khởi chạy tương ứng với hệ điều hành:
   - **Windows**: `NkView.bat`
   - **macOS**: `NkView.command`
   - **Linux**: `NkView.sh`
   Cấu hình được lưu cục bộ trong `./portable_data/settings.json` (tự kích hoạt qua file `.portable` hoặc cờ `--portable`).

2. **Bản Binary độc lập (Không cần cài Python)**:
   ```shell
   pip install pyinstaller
   python scripts/build_binary.py --out dist --archive
   ```
   GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) tự động build các gói portable độc lập cho **Windows**, **macOS** và **Linux** khi tạo tag phiên bản (`v*`).

---

## Phím tắt

| Thao tác | Win / Linux | macOS |
|---|---|---|
| Thêm Node | `Tab` | `Tab` |
| Thêm Dot | `.` | `.` |
| Bật / Tắt Disable | `D` | `D` |
| Nối các node đang chọn | `Y` | `Y` |
| Ngắt toàn bộ dây vào | `Shift+Y` | `Shift+Y` |
| Xoá node (Nối bắc cầu) | `Del` / `Backspace` | `Delete` / `Backspace` |
| Xoá node (Ngắt dây) | `Shift+Del` | `Shift+Delete` |
| Frame vùng chọn / toàn bộ | `F` | `F` |
| Di chuyển vùng nhìn (Pan) | `Chuột giữa` / `Space+Kéo` / `Alt+Kéo` | `Chuột giữa` / `Space+Kéo` / `Option+Kéo` |
| Phóng to / Thu nhỏ | Con lăn / `Ctrl+=` / `Ctrl+-` | Trackpad / `Cmd+=` / `Cmd+-` |
| Undo / Redo | `Ctrl+Z` / `Ctrl+Shift+Z` | `Cmd+Z` / `Cmd+Shift+Z` |
| Copy / Paste / Duplicate | `Ctrl+C` / `Ctrl+V` / `Ctrl+D` | `Cmd+C` / `Cmd+V` / `Cmd+D` |
| Lưu / Lưu mới | `Ctrl+S` / `Ctrl+Shift+S` | `Cmd+S` / `Cmd+Shift+S` |

---

## Tài liệu

- [Hướng dẫn NkView](docs/nkview.md)
- [Tài liệu API nk_parser](docs/parser.md)

## Chạy kiểm thử tự động

```shell
python -m pytest -v tests/
```

---

## Changelog

## My Modification update

- [26-12-05]
  - **Version 1.20:** Hoàn thiện toàn bộ 4 Phase nâng cấp: Script Doctor & Visual Diff, Clipboard 2 chiều với Nuke, trải nghiệm DAG Pro (kéo Backdrop kèm node, `Alt+B`, Auto-splice lên dây, `Shift+X`, `L` layout, Grid/Snap, Minimap, `Ctrl+F` Quick Find, Expression links, LOD), Asset & Cross-OS Path Remapper, Multi-Tab Workspace và Headless CLI.
- [26-12-04]
  - **Version 1.11:** Thêm file `NkView.bat` ngay tại thư mục gốc để nhấp đúp mở test nhanh trên Windows.
  - **Version 1.10:** Bổ sung chế độ Portable (`--portable` / `.portable` / `portable_data/`), script đóng gói bản Portable chạy 3 OS (`NkView.bat`, `NkView.command`, `NkView.sh`), script build binary độc lập bằng PyInstaller, workflow GitHub Release cho 3 OS và bộ test portable.
- [26-12-03]
  - **Version 1.01:** Nâng cấp `nuke_graph_view` thành trình xem & chỉnh sửa Node Graph `.nk` hoàn chỉnh chạy trên 3 OS (Windows, macOS, Linux) với parser không mất dữ liệu & serializer stack topo, chỉnh sửa/xoá node & nối dây tuỳ ý, hộp thoại `Tab` tạo node, bảng Properties & Raw NK, Undo/Redo, lưu file an toàn kèm backup `.bak`, CI 3 OS và bộ test tự động.

---

## Giấy phép

Dự án được phát hành theo giấy phép [Apache License 2.0](LICENSE).
Dự án gốc của Max Wiklund (`maxWiklund/nuke_parser`); được mở rộng và phát triển bởi `thomasthinhvu`.
