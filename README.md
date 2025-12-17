## CheckCheck 标签字符识别与联动自动化

本项目基于 PaddleOCR（内置 PP-OCRv4）实现标签字符识别，并支持与喷码应用联动：自动载入字符文件、滚动到尾部、插入文字、传输信息。

### 主要功能
- 摄像头实时预览、单次识别、快捷键输入（Enter/鼠标中键）。
- 字符文件匹配：基于索引/模板匹配，一键“打开字符文件”。
- 设置页面：字符文件根路径、匹配阈值（默认 0.80）、喷码软件 exe、窗口标题正则等。
- 历史记录：支持多选删除，可选择同时删除本地图片，显示成功/失败提示音。

### 识别与校验规则（简要）
- 识别字符集：A-Z、数字、常见点位分隔符。
- HEAD：`^[A-Z]{1,3}\d{2,4}$`
- MAIN（优先严格）：`^[A-Z][A-Z0-9]{2,4}\.[0-9]{4}\.[A-Z]\.\d{3}\.\d{3}$`，否则退化为宽松匹配。

### 使用说明（本地）
1) 双击 `start_app.bat` 启动。
2) 点击底部“设置”，在“字符文件路径”选择生产机字符文件根目录，必要时点击“重建字符文件索引”。
3) 识别出字符后，点击“打开字符文件”在喷码软件中加载对应文件（需先配置/运行喷码应用）。

### 演示/联动
- 双击 `start_demo.bat` 运行离线冒烟测试，或执行：
  `env\python.exe tools\demo_vendor_automation.py --help`

### 目录与数据
- 识别历史：`data/history.db`；标注截图：`captures/`
- 字符索引：`data/char_index.json`；运行时配置：`data/config.json`
- 模型：`ch_PP-OCRv4_*`、`_cls_dummy_infer/`（不要修改）；运行时环境：`env/`

### 本地开发
- Python 3.8+：`python -m venv .venv && .venv\Scripts\activate && pip install -r requirements.txt && python src\main.py`
- 重建索引：`env\python.exe tools\build_char_index.py --root D:\\Vendor\\App\\Chars`

### 其他
- 滚动条控制实践见 `docs/SCROLLBAR_CONTROL.md`；自动化策略细节见 `docs/VENDOR_AUTOMATION.md`。


