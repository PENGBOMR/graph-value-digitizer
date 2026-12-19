# Graph Value Digitizer 架构与接口说明

本文档面向开发者与具备原生视觉能力的 AI Agent，说明 `graph-value-digitizer` 的模块划分、CLI/MCP 接口、依赖结构与已知边界。

## 1. 核心定位与分工

本工具让多模态 AI Agent 结合**原生视觉理解**与**本地确定性矢量/像素计算**，直接从学术论文 PDF 或二维图表图片提取定量数据，无需安装或操控外部 GetData Graph Digitizer / WebPlotDigitizer 桌面软件。

- **AI Agent 原生视觉负责语义理解**：判断论文哪些页面包含目标图表和表格、拆分多面板子图（a/b/c/d）、读出中英文图注、坐标轴物理量、单位、对数/线性刻度、图例颜色对应关系、图内遮罩区域，并检查叠加复核图是否与原图吻合。
- **本地 Python 引擎负责精确计算**：
  1. **PDF 矢量优先直提**：直接解析矢量 PDF 绘图路径与刻度文本，支持中英文图注识别（含全角数字与 Wiley 宽字距标题，自动拒绝正文引用句）、三线表文本列回退抽取、Origin/Illustrator 填充细矩形轴线与断轴拼接、黑白/灰度/白色描边柱状图、水平柱状图与顶置 X 轴深度剖面图、短柱（`>= 0.8 pt`）及复合 T 形帽/彩色/填充胶囊误差棒、三次贝塞尔曲线与单色曲线（过滤淡色透明水印）、科学计数法/矢量负号与自动 `log10` 对数轴回归（$R^2 \ge 0.995$），以及柱+折线混合面板导出（`element_type` 列）。
  2. **像素标尺标定与光栅提取**：针对扫描件、光栅图或刻度转曲 PDF，自动检测绘图区（兼容开放 L 形轴）与前景调色板并渲染绝对像素标尺图（`*_calib.png`）及 4 倍局部放大图（`*_zoom.png`）。支持图例/标注遮罩（`exclude_boxes`）、多曲线连续追踪、彩色及白色/灰色描边柱状图（`bar_mode` + `require_baseline_anchor`）与纵/横误差棒、置信区间阴影带（`ribbon`）、散点图以及带 `group`/`stat` 标签的箱线图点读换算（`points`）。
  3. **强制视觉复核**：所有提取路径均可输出 `*_verify.png` 叠加复核图（含虚线橙色 `EXCL` 遮罩区），确认坐标框、曲线、阴影包络、柱顶与误差棒贴合原图后再输出最终数据。

## 2. 目录与模块结构

- `graph_digitizer/core.py`：线性/对数坐标映射（边界值或多刻度拟合与独立检查）、开放 L 形/全框绘图区检测、前景调色板提取、RGB/CIE Lab 颜色距离计算、CSV/JSON 导出。
- `graph_digitizer/vector_geometry.py` 处理页面坐标与裁切图像素的换算。`vector_features.py` 按图形类型分派任务，`vector_markers.py` 单独提取散点和误差端点。`vector_boxes.py` 读取矩形箱线图，`vector_traces.py` 处理单值曲线与阴影带，`sampling.py` 按指定横坐标读数并记录缺失位置。
- `graph_digitizer/pdf_extract.py`：中英文图注发现、300–350 DPI 图区与子图裁切、原生与三线表 CSV 导出、矢量 PDF 坐标轴拟合（含 `x_scale`/`y_scale`/`bar_orientation` 输出）及柱状图/误差棒/贝塞尔与单色曲线/混合面板直提。
- `graph_digitizer/extractors.py`：像素标尺图、4 倍放大镜、遮罩排除（`exclude_boxes`）、多曲线追踪、垂直/水平及描边柱状图与误差棒、置信带（`extract_curve_band`）、散点图、保留 `group`/`stat` 元数据的点读换算及复核图渲染。
- `graph_digitizer/grid.py` 记录格子位置、行列名与缺失项。`matrix.py` 从 PDF 格子中读取可选文字。`heatmap.py` 根据用户标出的连续色标估读底色，保留无法确定单个数值的格子。
- `graph_digitizer/picker.py` 将原图像素嵌入离线点选页。网页用 `review/picker-math.js` 预览坐标。提取时核对原图，并用 Python 重新计算刻度和读数。
- `graph_digitizer/jobs.py` 让命令行和 MCP 共用同一套读图、校准、数量核对与输出步骤。
- `graph_digitizer/intervals.py` 处理区间中心与端帽，区分缺失端点、正反轴和对数轴。
- `graph_digitizer/review_page.py` 按 CSV 的行序计算图上坐标，将数据与本地 `review/` 下的页面、样式和交互代码一起写入离线复核页。
- `graph_digitizer/receipts.py` 记录每张图的输入和结果，检查是否可以沿用上次读数。`bar_edges.py` 测量柱状图的边线和误差端帽。
- `graph_digitizer/compare.py` 按编号和组名核对两个 CSV 表格。`comparison_page.py` 生成离线核对报告。
- `graph_digitizer/batch.py` 按清单逐图提取，生成本地复核页并保留失败记录。
- `graph_digitizer/cli.py`：命令行入口（`graph-digitizer` / `python -m graph_digitizer.cli`），内置 Windows UTF-8 控制台安全配置、BOM 兼容 JSON 读取与全子命令 `--json-out` 输出。
- `graph_digitizer/mcp_server.py`：stdio 本地 MCP Server，提供 15 个工具并保留 V0.1/V0.2 接口。
- `graph_digitizer/gui.py`：可选的 PySide6 单曲线界面。画布、复核图和数据表保留相同的分段。换图或改变参数时清除旧读数。按需加载 PySide6；未安装 `.[gui]` 时仅在启动 GUI 或访问 Qt 类时抛出清晰 `ImportError`，不影响核心包、CLI 和 MCP Server 导入运行。
- `SKILL.md`：面向多模态 Agent 的 任务入口，`references/` 存放配置和批量提取说明。
- `tests/`：纯合成数据回归测试套件与标准库仓库体检脚本 `tests/check_repo_hygiene.py`。

## 3. 15 个 MCP 工具与 9 个 CLI 子命令对照

| 阶段 | MCP 工具 | CLI 子命令 | 主要参数 / 能力 |
|---|---|---|---|
| PDF 发现与表格 | `pdf_inspect_figures` | `pdf-inspect` | `--out-dir`、`--pages`、`--dpi`、`--no-tables`、`--json-out`；中英文图注与三线表 |
| 子图高清裁切 | `pdf_crop_panel` | `pdf-crop` | `--page`、`--rect`、`--out`、`--pts`、`--dpi`、`--no-calib`、`--json-out` |
| PDF 矢量直提 | `pdf_extract_vector_plot` | `pdf-vector` | `--page`、`--rect`、`--out-csv`、`--verify`、`--dpi`、`--json-out`；输出 `x_scale`/`y_scale`/`bar_orientation` |
| PDF 格内文字 | `pdf_extract_vector_plot` | `pdf-vector --type matrix` | 按矩形识别格子，也可提供格子位置 |
| 连续色标估读 | `extract_heatmap` | `extract --type heatmap` | [色标、格子和缺失值设置](../references/grid-jobs.md) |
| 标定与点选 | `chart_calibration_view` | `calib-view` | `--out`、`--grid-step`、`--roi`、`--json-out` 和 [`--picker`](../references/offline-picker.md) |
| 亚像素放大 | `chart_zoom_region` | `zoom` | `--box`、`--out`、`--scale`、`--grid-step`、`--json-out` |
| 多图型光栅提取 | `extract_chart_series` | `extract --type curve\|bar\|scatter\|ribbon` | `--config`、`--out-csv`、`--verify`、`--json-out`；支持 `exclude_boxes`、`bar_mode`、`require_baseline_anchor` |
| 视觉点读换算 | `digitize_agent_points` | `extract --type points` | `--config`、`--out-csv`、`--verify`、`--json-out`；保留 `group`/`stat` 标签并支持 `exclude_boxes` |
| 森林图与区间 | `digitize_agent_intervals` | `extract --type interval` | [参数与示例](../references/chart-jobs.md) |
| 核对已提取的读数 | `compare_digitized_readings` | `compare` | [参考表、单位和容差](../references/reference-checks.md) |
| 批次检查 | `verify_digitization_run` | `verify-run` | 文件完整性与输入比对 |
| 多图提取 | `digitize_batch` | `batch` | [批量清单](../references/batch.md) |
| V0.1 兼容 | `image_info` / `extract_graph_data` / `export_graph_data` | — | 保留原有参数，单曲线默认保留缺口，多段时增加段号 |

## 4. 安装与可选依赖

要求 Python 3.11 及以上。V0.3 起将 `PySide6` 移入可选依赖组 `gui`，无头服务器、CI 环境和仅使用 CLI/MCP 的用户无需安装 Qt 运行库。

```bash
# 核心安装（CLI + MCP + PDF/图像提取，无 PySide6）
pip install -e .

# 开发与测试环境（含 pytest 与合成图表测试所需的 matplotlib）
pip install -e ".[dev]"

# 需要桌面交互界面时再安装可选 GUI 依赖
pip install -e ".[gui]"
```

也可通过 `pip install -r requirements.txt` 安装核心运行依赖。MCP 客户端配置可参考 [../codex_config.example.toml](../codex_config.example.toml) 与 [../mcp_config.example.json](../mcp_config.example.json)。

## 5. 测试

```bash
# 仓库卫生检查（Python 语法、零 .pyc、零提交 PDF、零本机个人路径）
python -B tests/check_repo_hygiene.py

# 全量回归测试
python -B -m pytest -v

# CLI 入口检查
graph-digitizer --help
```

GitHub Actions 工作流（[../.github/workflows/validate.yml](../.github/workflows/validate.yml)）在 `ubuntu-latest` 与 `windows-latest`、Python 3.11、3.13 和最新稳定版 Python 3上自动执行上述检查，无需安装 `PySide6`。

## 6. 已知边界与许可声明

- **双 Y 轴图表**：需分别对左轴和右轴标定提取后再按 X 合并。
- **转曲刻度与图片表格**：若 PDF 中的刻度文字被转为矢量轮廓路径（无文本层）或表格为扫描图片，`pdf-vector` 与 `pdfplumber` 会如实回退，需改用 Agent 视觉标定或视觉/OCR 读表。
- **视觉复核不可跳过**：不论矢量直提还是光栅提取，均须核对 `*_verify.png` 确认图形贴合后再进入统计分析。
- **许可证说明**：本仓库代码采用 [MIT License](../LICENSE)；第三方运行时依赖遵循各自原有协议，其中 `PyMuPDF`（`pymupdf`）为 AGPL-3.0（另提供商业授权），可选依赖 `PySide6` 为 LGPL-3.0。
