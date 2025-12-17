# Repository Guidelines

## 项目结构与模块组织
- `src/`：应用主代码
  - `ui/`（PyQt 界面）、`core`（检测/OCR）、`processing`（PaddleOCR）、`utils`（数据库/相机/通用）、`workers`（线程）、`data`（数据/模型黏合）
- `assets/`：静态资源与提示音
- `tools/`：脚本（如 `tools/demo_vendor_automation.py`、`tools/build_char_index.py`）
- 模型：`ch_PP-OCRv4_*`、`_cls_dummy_infer/`（请勿修改）
- 本地数据库：`data/history.db`（勿提交）
- 运行时：`env/` Windows 打包环境（勿改动）
- 启动入口：`start_app.bat`（应用）、`start_demo.bat`（演示）

## 构建、测试与开发命令
- 打包环境运行：双击 `start_app.bat`。
- 本地开发（推荐）：
  ```bat
  python -m venv .venv && .venv\Scripts\activate
  pip install -r requirements.txt
  python src\main.py
  ```
- 演示脚本：`start_demo.bat`（调用 `tools/demo_vendor_automation.py`）。
- 重建字符索引：`python tools\build_char_index.py` → 生成 `data/char_index.json`。
- 模型路径：`CHECKCHECK_OCR_MODELS=%CD%`（已在 `start_app.bat` 设置）。

## 代码风格与命名
- Python 3.8+，UTF‑8，缩进 4 空格。
- 命名：模块/函数 `snake_case`；类 `PascalCase`；常量 `UPPER_SNAKE`。
- 分层：UI 放 `src/ui`；领域/算法放 `src/core`、`src/processing`；通用放 `src/utils`。
- 使用 docstring 与 `logging`，风格与 `src/main.py` 保持一致。

## 测试规范
- 使用 `pytest`；测试置于 `tests/`，命名 `test_*.py`。
- 优先覆盖 `core/`、`processing/`、`utils/` 纯逻辑，避免 UI 测试。
- 运行：`pytest -q`。

## 提交与 Pull Request
- 采用 Conventional Commits（如 `feat:`、`fix:`、`docs:`）。
- PR 包含变更说明与复现/验证步骤；涉及 UI 请附截图；说明对配置/模型的影响。
- 禁止提交/修改：`env/`、`data/history.db`、模型目录（`ch_PP-OCRv4_*`、`_cls_dummy_infer/`）。`data/config.json` 含本机路径时请勿提交（可提供示例）。

## 安全与配置提示
- 避免硬编码敏感信息，优先使用环境变量。
- 运行时配置：`data/config.json`（UI 写入），含 `char_root`、`char_match_threshold`（默认 0.8）、`vendor_exe`、`vendor_title_re`。
- 环境变量可覆盖：`CHECKCHECK_CHAR_ROOT`、`CHECKCHECK_VENDOR_EXE`、`CHECKCHECK_VENDOR_TITLE_RE`、`CHECKCHECK_CHAR_MATCH_THRESHOLD`。
- DPI 已在 `start_app.bat` 通过 `QT_FONT_DPI` 处理。

## 代理/自动化贡献者
- 本文件适用于整个仓库。保持改动小而清晰，匹配现有结构与日志风格；不要改动 `env/` 与模型资产。

## 喷码软件按钮标题（现场约定）
- 打开字符文件按钮：`载入信息`
- 执行插入动作按钮：`插入文字`
- 发送到喷码机按钮：`传输信息`

说明：自动化驱动（`src/utils/vendor_ui_driver.py`）在查找按钮时应优先匹配上述中文标题，并在必要时保留英文/近似关键词兜底（如 `Open/Load/Insert/Transfer/Send`）。

## 严格字符文件加载（演示/联动）
- 严格模式：仅加载精确文件名 `J11B.5324.B.655.971`。
- `tools/demo_vendor_automation.py` 行为：
  - 传入 `--charfile` 为“文件路径”时，必须是该精确文件名；否则跳过加载并给出告警（不再退化到任意 `.971`）。
  - 传入 `--charfile` 为“目录路径”时，仅在该目录内查找该精确文件名；找不到则跳过（不再用任意 `.971` 代替）。
  - 未传 `--charfile` 时，仅在仓库 `chars/` 或配置的 `char_root` 下查找该精确文件名；找不到则跳过加载。
- 配置途径：
  - 环境变量 `CHECKCHECK_CHAR_ROOT` 或 `data/config.json` 中的 `char_root`。
  - 或在 `start_demo.bat` 中显式添加：`--charfile "C:\\...\\chars\\J11B.5324.B.655.971"`（推荐）。
 - 说明：`vendor_ui_driver.open_char_file()` 期望接收完整文件路径；传入目录只用于演示脚本的解析阶段，并且仅做“精确文件名”解析。

## 当前成功版本要点（自动化链路）
- 对话框：仅向“文件名”Edit 写入并回车；对话框 exists/ready 最多 2s；避免向整个对话框发送快捷键（防系统提示音）。
- 网格定位：在“信息处置”分区子树内枚举一次 VSFlexGrid* 并缓存 hwnd；载入文件后清空缓存，重新定位。
- 滚动：只用 WM_HSCROLL 的翻页/逐行（`SB_LEFT` → `SB_PAGERIGHT × P` → `SB_LINERIGHT × R`），页/行之间加入短 sleep；THUMBPOSITION 默认关闭。
- 可调等待：`--grid-wait`（滚动前稳态）与 `--sleep-scale`（全局缩放）用于现场加速。
- 动态匹配：`--main` 严格按图号匹配字符文件（索引支持“忽略扩展名”）。
