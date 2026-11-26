# Graph Value Digitizer V0.2：给 AI Agent / 协作助手的项目说明

> 本文档说明 V0.2 的核心架构、CLI/MCP 工具接口、操作流程与已知边界，方便任意多模态 Agent（Claude、Codex、Antigravity、ChatGPT 等）或开发者直接上手。

## 1. 项目定位

本项目让多模态 AI Agent **直接用自身原生视觉能力 + 本地确定性数学引擎**，从学术论文 PDF 或图表图片中自动提取定量数据，获得类似 GetData Graph Digitizer 和 WebPlotDigitizer 的效果，**无需安装、启动或操控外部 GetData / WebPlotDigitizer 桌面软件**。

核心分工：

- **AI Agent 原生视觉负责理解**：识别论文哪一页有哪些图和表、读懂子图（a/b/c）、看清坐标轴刻度文字、单位、对数轴与图例含义、肉眼复核叠加图是否贴合。
- **本地 Python 引擎负责精确计算**：
  1. **PDF 矢量直提（首选）**：直接从矢量 PDF 路径读取坐标轴、柱顶、误差棒与折线精确坐标，不受像素锯齿影响，同时用 `pdfplumber` 提取原生文字表格为 CSV。
  2. **高分辨率视觉标定提取（扫描件 / 栅格图 / 复杂图通用）**：给图画上绝对像素标尺网格、候选绘图区框和前景颜色色板（`*_calib.png`），支持 4 倍局部放大镜（`*_zoom.png`），由 Agent 读准任意两个刻度像素坐标，再由 OpenCV/NumPy 在 CIE Lab 色彩空间按连续性精确提取多曲线、分组柱状图+误差棒、散点+误差棒，或直接换算 Agent 读取的像素点。
  3. **强制视觉复核**：每次提取自动输出叠加校验图（`*_verify.png`），Agent 必须查看确认贴合后再交付最终 CSV/JSON。

## 2. 目录结构

- `graph_digitizer/core.py`：坐标映射（线性/对数、四角或任意两刻度标定）、形态学坐标框检测、前景去重调色板检测、RGB/CIE Lab 曲线提取与 CSV 写出。
- `graph_digitizer/extractors.py`：像素标尺标定图、4 倍放大镜、多曲线连续追踪、垂直/水平分组柱状图与误差棒提取、散点连通域质心与误差棒提取、手工/视觉点换算、校验叠加图渲染。
- `graph_digitizer/pdf_extract.py`：PDF 图表与图注定位、300 DPI 图区裁剪、原生文字表格转 CSV、按子图高分辨率裁切、PDF 矢量图表直接提取。
- `graph_digitizer/cli.py`：命令行入口（无需 MCP 即可供任何带终端的 Agent 调用）。
- `graph_digitizer/mcp_server.py`：stdio MCP Server（10 个工具，完全兼容 V0.1 的 3 个旧工具）。
- `graph_digitizer/gui.py`：保留的 PySide6 桌面交互工具。
- `SKILL.md`：面向多模态 Agent 的 5 步标准作业规范。

## 3. 10 个 MCP 工具与对应 CLI 命令

| 阶段 | MCP 工具 | CLI 子命令 | 作用 |
|---|---|---|---|
| PDF 发现与表格 | `pdf_inspect_figures` | `pdf-inspect` | 扫描 PDF 图注、导出整页预览与图表裁剪图、提取原生表格 CSV、标记含矢量路径页 |
| 子图高清裁切 | `pdf_crop_panel` | `pdf-crop` | 按页码与归一化坐标 350 DPI 裁出单个子图，可选同步生成标尺图 |
| PDF 矢量直提 | `pdf_extract_vector_plot` | `pdf-vector` | 直接读取 PDF 矢量坐标轴、刻度、柱形/误差棒/折线并生成叠加校验图 |
| 视觉标定辅助 | `chart_calibration_view` | `calib-view` | 生成带像素标尺、自动绘图区框和去重色板的 `*_calib.png` |
| 亚像素放大 | `chart_zoom_region` | `zoom` | 生成带原图绝对像素坐标的 4 倍局部放大图 |
| 多图型提取 | `extract_chart_series` | `extract --type curve\|bar\|scatter` | 提取多曲线、柱状图+误差棒、散点+误差棒，并输出 CSV + 叠加图 |
| 视觉读点换算 | `digitize_agent_points` | `extract --type points` | 把 Agent 直接读出的像素点（箱线图、黑白重叠图）按标定换算并叠加校验 |
| V0.1 兼容 | `image_info` / `extract_graph_data` / `export_graph_data` | — | 保持 V0.1 参数和返回结构向后兼容 |

## 4. 本地安装与运行

```powershell
cd <你的仓库目录>\graph-value-digitizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps --no-build-isolation
```

常用命令示例：

```powershell
# 1. 扫描论文 PDF 的图表与原生表格
python -m graph_digitizer.cli pdf-inspect paper.pdf --out-dir ./work

# 2. 尝试矢量直提（适合 matplotlib / R / Origin 导出的矢量 PDF）
python -m graph_digitizer.cli pdf-vector paper.pdf --page 1 --out-csv ./work/fig1.csv --verify ./work/fig1_verify.png

# 3. 矢量不适用或面对 PNG/JPG 时，先生成带像素标尺与色板的标定图
python -m graph_digitizer.cli calib-view ./work/fig1_panel_a.png --out ./work/fig1_calib.png

# 4. 读取标尺刻度后，用配置文件执行提取并输出叠加校验图
python -m graph_digitizer.cli extract ./work/fig1_panel_a.png --type bar --config ./work/job.json --out-csv ./work/fig1_bars.csv --verify ./work/fig1_verify.png
```

桌面 GUI 仍可通过 `python run_gui.py` 启动。

## 5. MCP 配置

参考仓库内的 `codex_config.example.toml` 或 `mcp_config.example.json`，将占位路径替换为你本机的 Python 解释器和仓库目录即可。Server 通过 stdio 通信，不监听网络端口。

## 6. 测试与验证

```powershell
python -m pytest -v
```

当前测试覆盖：
- V0.1 坐标换算、线性/对数映射、单曲线提取、CSV/JSON 导出、MCP 兼容调用与 stdio 协议；
- V0.2 任意双刻度标定、多曲线 CIE Lab 分离、垂直/水平柱状图与误差棒提取、散点连通域提取、Agent 读点换算；
- 合成 3 页学术论文 PDF 的图表发现、原生表格 CSV 抽取、矢量分组柱状图与误差棒直提。

## 7. 当前边界与安全说明

- 双 Y 轴图需对左轴和右轴分别标定提取后再合并。
- 扫描件表格或图片表格无法被 `pdfplumber` 直接读出，需由 Agent 视觉读取或借助 OCR。
- 黑白同色重叠折线、箱线图、热图色条优先用 `zoom` + `points` 模式由 Agent 视觉定位再换算。
- 配置本地 MCP 时，仅开放所需工作目录，写出 CSV/JSON 前应确认输出路径。
