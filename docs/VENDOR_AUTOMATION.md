## 喷码软件联动自动化经验总结（最终版）

适用对象：VB6/ActiveX 喷码应用（信息处置区 VSFlexGrid），目标是在“载入字符文件 → 滚动到尾部 → 插入文字 → 传输信息”全链路实现稳定自动化。

### 方案总览（当前成功版本）
- 网格定位（快而准）：
  - 在“信息处置”分区（ThunderRT6Frame）子树内进行一次轻量枚举，优先类名 `VSFlexGridL/VSFlexGrid/VSFlexGridWndClass/MSFlexGrid`，再退到包含 `flex/grid` 的类。
  - 首次命中后缓存该 hwnd，后续滚动复用缓存，避免重复枚举；载入新文件后清空缓存再定位。
- 滚动策略（纯 WM，翻页 + 逐行）：
  - 使用 `src/utils/charfile_parser.py#get_scroll_plan` 计算目标列与步数：`S = max(0, desired - W + r)`（其中 `W≈123`、`r=2`）。
  - 发到网格 hwnd：`SB_LEFT` 复位 → `SB_PAGERIGHT × P`（每页间隔 ~10ms）→ `SB_ENDSCROLL` → `SB_LINERIGHT × R`（每 10 次间隔 ~3ms）→ `SB_ENDSCROLL`。
  - 绝对定位（THUMBPOSITION）默认关闭（`use_thumb_position=False`），仅在控件支持时可开启。
  - 视窗宽度 W 可通过 demo 参数 `--viewport-cols N` 临时调整（默认 123），用于对齐现场“单页可见列数”，从而让滚动计划与定位点更准确。
- 载入后的等待（条件化、可调）：
  - `wait_grid_stable(timeout=grid_wait_timeout_s)` 仅用快速探测确认句柄稳定（默认 0.8s，可在 demo 通过 `--grid-wait` 调小）。
- 文件对话框（稳定无提示音）：
  - 仅对“文件名” Edit 控件写入路径并回车；不对整个对话框发快捷键（避免系统提示音）。
  - `exists/ready` 最长 2s；路径写入后短睡眠 0.5s；随后清空网格 hwnd 缓存以便重定位。
- 其它细节：
  - 获焦：滚动前先 `SetForegroundWindow` + 点击网格左上安全点再发送消息。
  - 32/64 位：目标程序为 32 位时，建议使用 32 位 Python/pywin32，UI 对话框与消息响应更稳。
 
### 定位点策略（插入前的画布点击）
- 垂直方向：
  - 使用 971 文件末尾附近列的“首个 1 的行号”的均值作为 `top_row`，映射到画布 16 等分行，再叠加 `y_offset` 进行微调。
- 水平方向（当前版本优化）：
  - 使用滚动计划计算：`S = max(0, desired - W + r)`，将“最后内容列 `last_idx`”映射到可视列索引：`screen_col = clamp(0..W-1, last_idx - S)`。
  - 点击落在该 `screen_col` 对应的单元格内，列内采用 `tail_click_inner_ratio`（默认 0.45）偏左中位置，尽量贴近内容；可用 `tail_click_extra_left_cols` 再向左偏移若干列（默认 0）。
  - 仍保留 `x_margin_px` 作为边界夹紧；整体可通过 `y_offset`、`tail_click_inner_ratio`、`tail_click_extra_left_cols` 做现场微调。

### 已弃用的实现
- 鼠标拖拽画布滚动条（依赖窗口相对几何）已彻底移除，相关参数与代码不再保留。

### 诊断与日志
- 关键日志：
  - `[drv] open_char_file: wait dialog / path filled, confirming ENTER`：对话框拉起与回车确认。
  - `[drv] wait_grid_stable: start/done elapsed=...`：滚动前句柄稳态等待与耗时。
  - `[drv] grid hwnd=0x... class=...`：发送 WM 的目标 hwnd 与类名（便于 Spy++ 校验）。
  - `[drv] grid-scroll plan: desired=... W=... r=... steps=...`：滚动计划参数。
  - `[drv] fast-page: P=... pages, R=... rights, S=...`：翻页/逐行执行摘要。
  - `[drv] canvas click at tail: (x,y)`：尾部点击定位坐标。
  - `[drv] insert: clicked '插入文字'`、`[drv] transmit: begin/clicked '传输信息'`：关键信号按钮。

### 相关文件
- 驱动：`src/utils/vendor_ui_driver.py`（子树枚举+缓存 hwnd、WM_HSCROLL 翻页/逐行、可调等待、详细日志）。
- 步数：`src/utils/charfile_parser.py#get_scroll_plan`。
- 探针：`tools/probe_hscroll.py`（用于句柄确认与 WM 消息验证）。
- 演示：`tools/demo_vendor_automation.py`（支持 `--main` 严格按图号匹配；`--grid-wait`/`--sleep-scale` 调速）。

### 现场建议
- 若“载入提示”先于 UI 反应：属预期（打印在动作开始时），但已通过“条件化等待 + 缩短 sleep + 减少深枚举”降低滞后；如仍明显，可将日志延后到动作完成再打印。
- 如仍无法滚动：用 Spy++ 确认真实发生滚动的子窗口类名/句柄；将类名加入优先匹配列表即可。
