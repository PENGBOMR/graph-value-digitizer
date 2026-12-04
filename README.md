# Graph Value Digitizer (V0.2)

> 让具备原生视觉能力的 AI Agent 直接从学术论文 PDF 和二维图表中提取可靠数据：融合 **PDF 矢量零误差直提**、**原生视觉像素标尺/放大镜标定**、**多曲线/柱状图+误差棒/散点提取**与**强制视觉复核叠加图**，无需调用外部 GetData Graph Digitizer 或 WebPlotDigitizer 软件。
>
> *PDF & 2-D chart data digitization engine for native-vision agents (MCP Server + CLI + Agent Skill + PySide6 GUI).*

---

## 为什么不用盲猜，也不用外挂外部软件

直接让大模型看原图报数字，很容易偏差 5%–20% 甚至编造中间点；而手点 GetData / WebPlotDigitizer 在批量读论文时太耗时。V0.2 把**Agent 原生视觉擅长理解语义**与**程序擅长做亚像素与矢量计算**分成两层：

1. **PDF 论文自动扫描**：从整篇论文 PDF 中提取所有图注（`Figure 1`、`Table 1`）、高清裁切每张图与子图面板，并顺手用 `pdfplumber` 抽取原生文字表格为 CSV。
2. **现代矢量 PDF 零误差直提（优先快路径）**：针对 matplotlib、R ggplot2、Origin、Illustrator 导出的现代期刊 PDF，直接读取 PDF 矢量坐标轴、刻度文字（校验线性拟合 $R^2 \ge 0.995$）、矢量折线顶点、柱状图高度与误差棒端点，免去像素噪声。
3. **Agent 原生视觉像素标尺与 4× 放大镜（光栅/扫描图路径）**：自动检测绘图区轴框并提取前景主色板（RGB），生成带精确像素坐标网格的 `*_calib.png` 和局部 `4×` 放大图；Agent 用原生视觉看图就能读出 ±1 px 级精度的刻度坐标和图例颜色对应关系。
4. **多图型确定性提取 + 强制视觉叠加复核**：支持单/多条曲线（CIE Lab 色距 + 连续性追踪）、纵/横分组柱状图与自动误差棒（SD/SE/CI）、散点图质心以及复杂图的 Agent 视觉点读换算（适用于箱线图、黑白重叠符号）。每次提取均输出 `*_verify.png` 叠加复核图，让 Agent 回看确认严丝合缝再交付 CSV/JSON。

---

## 支持的提取能力

| 场景 | 工具（MCP / CLI） | 输出 |
|---|---|---|
| 整篇论文 PDF 扫描有用图表与原生表格 | `pdf_inspect_figures` / `pdf-inspect` | 高清图裁切 PNG、整页预览、图注清单、表格 CSV |
| 多面板子图（Panel a/b/c）超清裁切 | `pdf_crop_panel` / `pdf-crop` | 350 DPI 子图 PNG + 自动附带标定网格图 `*_calib.png` |
| 现代矢量 PDF 曲线 / 柱状图+误差棒直提 | `pdf_extract_vector_plot` / `pdf-vector` | 精确 CSV + 刻度拟合 $R^2$ + `*_verify.png` |
| 光栅图生成标定标尺与色板图 | `chart_calibration_view` / `calib-view` | 带像素坐标网格、自动轴框与 RGB 色板的参考图 |
| 局部 4× 像素放大镜 | `chart_zoom_region` / `zoom` | 带原图绝对像素坐标的 4× 细网格放大图 |
| 单/多曲线、柱状图+误差棒、散点图提取 | `extract_chart_series` / `extract --type curve\|bar\|scatter` | 结构化 CSV/JSON + `*_verify.png` 复核图 |
| 任意像素点精密换算（箱线图/复杂重叠图） | `digitize_agent_points` / `extract --type points` | 精确换算 CSV/JSON + 十字准星复核图 |
| V0.1 兼容基础工具与桌面手点界面 | `image_info`、`extract_graph_data`、`export_graph_data`、`run_gui.py` | 与旧版 100% 兼容 |

---

## 快速安装

要求：**Python 3.11+**

```powershell
git clone https://github.com/PENGBOMR/graph-value-digitizer.git
cd graph-value-digitizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps
```

---

## 三种使用方式

### 方式一：配合 Agent Skill + CLI（零 MCP 配置，推荐）

直接把仓库根目录的 [SKILL.md](./SKILL.md) 放进 Codex、Antigravity 或 Claude Code 的技能目录，让 Agent 按 5 步规范直接调 CLI 并用原生视觉看图：

```bash
# 1. 扫描论文 PDF，自动找出所有 Figure、图注、高清裁图和原生表格 CSV
python -m graph_digitizer.cli pdf-inspect paper.pdf --out-dir ./work --dpi 300

# 2. 若是矢量 PDF 图，先试零误差矢量直提
python -m graph_digitizer.cli pdf-vector paper.pdf --page 2 --out-csv ./work/fig2.csv --verify ./work/fig2_verify.png

# 3. 若是扫描图或复杂子图，先生成带像素网格和 RGB 色板的标定图供 Agent 视觉读取
python -m graph_digitizer.cli calib-view ./work/page_02_fig_01.png --out ./work/fig2_calib.png

# 4. 对局部坐标刻度或密集点做 4x 放大读数
python -m graph_digitizer.cli zoom ./work/page_02_fig_01.png --box 40,420,140,520 --out ./work/origin_zoom.png

# 5. 按 Agent 读出的标定（支持 4 角点或任意双刻度点 x_ticks/y_ticks）与颜色提取并生成复核图
python -m graph_digitizer.cli extract ./work/page_02_fig_01.png --type bar --config job.json --out-csv ./work/fig2_bars.csv --verify ./work/fig2_verify.png
```

`job.json` 示例（支持任意双刻度点标定，不要求刻度落在绘图框四角）：

```json
{
  "calibration": {
    "x_ticks": [[120, 0], [820, 100]],
    "y_ticks": [[540, 0], [90, 80]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "series_list": [
    {"name": "Control", "color": [31, 119, 180], "tolerance": 25},
    {"name": "Warming", "color": [214, 39, 40], "tolerance": 25}
  ],
  "detect_error_bars": true,
  "category_labels": ["Forest", "Grassland", "Wetland"]
}
```

### 方式二：作为本地 MCP Server 接入 Codex / Antigravity / Cursor

MCP Server 使用 stdio 通信，无需监听端口：

```powershell
python -m graph_digitizer.mcp_server
```

参考 [codex_config.example.toml](./codex_config.example.toml) 或 [mcp_config.example.json](./mcp_config.example.json) 填入本机虚拟环境 Python 与项目路径后，客户端将自动挂载全部 10 个工具。

### 方式三：PySide6 桌面界面

```powershell
python run_gui.py
```

---

## 诚实边界

- **矢量直提依赖 PDF 自身结构**：仅在 PDF 含真实矢量路径且刻度线性回归 $R^2 \ge 0.995$ 时返回成功；遇到扫描件、对数坐标轴或无文本刻度图时，会明确返回 `success: false` 并交由 Agent 视觉标定流程处理，绝不瞎猜。
- **视觉复核不可省略**：无论矢量提取还是光栅提取，都必须由 Agent（或人工）检查 `*_verify.png` 叠加图确认标定框、曲线、柱顶与误差棒完全贴合原图后再纳入科研统计。
- **复杂黑白重叠图建议用点读模式**：当多组数据同为纯黑色、仅靠实心/空心形状区分或为箱线图时，应使用 `zoom` + `digitize_agent_points`（`--type points`）由 Agent 视觉逐点读出像素坐标再由脚本精确换算。

---

## 测试

```powershell
python -m pytest -v
```

---

## 开源协议与第三方依赖声明

- 本仓库自身源代码采用 [MIT License](./LICENSE) 发布。
- 运行时依赖中的第三方库遵循各自原有协议：其中 `PyMuPDF`（`pymupdf`）采用 AGPL-3.0（亦提供商业授权），`PySide6` 采用 LGPL-3.0。若将本项目与 `PyMuPDF` 一并打包分发或对外提供网络服务，整体分发受 AGPL-3.0 条款约束，请按需遵守或替换该 PDF 依赖。
