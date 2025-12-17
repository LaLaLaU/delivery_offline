## 联动自动化：水平滚动条控制实践（VSFlexGrid）

本节记录与喷码软件联动时，控制“信息处置”区网格（VSFlexGrid）水平滚动条的经验与落地方案，可用于故障定位与现场调参。

### 现象与挑战
- 目标控件多为 VB6/ActiveX（VSFlexGrid，自绘样式），常见特性：
  - 不暴露 UIA ScrollPattern，且 ScrollInfo/GetScrollPos 可能不可用（返回 None）。
  - 轨道点击不滚动，必须“拖滑块/发 WM_HSCROLL/发键盘消息”才会滚动。
  - 载入字符文件后控件可能重建，句柄会变化（需重新定位）。

### 前提与定位
- 建议以管理员权限运行（与目标程序权限一致），并确保窗口置前。
- 使用探针脚本验证并定位真实句柄：
  - 运行 `start_probe.bat`（无需手动执行 .py）。
  - 控制台会打印：`Grid hwnd=0x... class=VSFlexGridL`；并依次发送滚动消息。
  - Spy++ 监听该 hwnd，应能看到：`SB_LEFT → SB_THUMBPOSITION/THUMBTRACK → SB_ENDSCROLL`，随后 `SB_PAGERIGHT/ SB_LINERIGHT`。
  - ScrollInfo 不可用时，Before/After 可能为 None，属正常；以肉眼/Spy++ 为准。

### 控制策略（驱动内置，当前成功版本）
1) WM_HSCROLL（发送到实际 viewport 的 hwnd）：
   - 复位：`SB_LEFT`（必要时 HOME 键消息）→ 小憩 ~12ms。
   - 翻页：`SB_PAGERIGHT × P`，每次间隔 ~10ms → `SB_ENDSCROLL` → 小憩 ~10ms。
   - 逐行：`SB_LINERIGHT × R`，每 10 次间隔 ~3ms → `SB_ENDSCROLL`。
   - 绝对定位（THUMBPOSITION）默认关闭，仅在确认控件支持时可开启（`use_thumb_position=True`）。
2) 步数来源（971 文件）：
   - `desired = min(total, last_idx + 1)`；`W≈123`；`r=2`；`steps = max(0, desired - W + r)`。
   - 计算与日志：`grid-scroll plan: desired=... W=... r=... steps=...`。

### 细节与陷阱
- 句柄变化：载入字符文件后控件可能重建，应在 `open_char_file()` 之后再次定位网格（驱动使用前会定位）。
- 焦点与误点：点击网格左上安全偏移获取焦点后，立刻右键一次“抹掉”刚打的点（驱动已实现）。
- DPI/多屏：尽量在 100% 缩放环境验证；必要时 `SetForegroundWindow` 确保消息送达。

### 现场验证与排查
- 首选：`start_probe.bat` 观察控制台 + Spy++ 消息流（确认消息送达）。
- 若只看到 `SB_LEFT` 而后续无右移：
  - 检查是否进入 PAGE/LINE/KEY 兜底；
  - 如仍无效，可能目标不是 VSFlexGrid* 本体，而是更内层 viewport 子句柄；用 Spy++ 找到真正发生滚动的子窗口类名/句柄并反馈。

### 可调参数
- 视窗宽度 `W`：`VendorUIDriver._viewport_cols_default`（默认 123），可通过 demo 参数 `--viewport-cols N` 临时调整，用于对齐现场“单页可见列数”。
- 留边 `r`：`get_scroll_plan(..., right_margin=2)`。
- PAGE/LINE/KEY 的步进强度在驱动中可增减（按实际视觉效果微调）。

### 相关文件
- 驱动：`src/utils/vendor_ui_driver.py`（子树枚举+缓存 hwnd，WM_HSCROLL 翻页/逐行）。
- 步数推算：`src/utils/charfile_parser.py#get_scroll_plan`。
- 探针：`tools/probe_hscroll.py`（由 `start_probe.bat` 调用）。
- 自动化演示：`tools/demo_vendor_automation.py`（载入后会先预滚动）。
