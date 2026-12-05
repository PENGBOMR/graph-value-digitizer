# Graph Value Digitizer (V0.3)

> 让具备原生视觉能力的 AI Agent 直接从学术论文 PDF 和二维图表中提取可靠数据：融合 **PDF 矢量零误差直提（含中英文图注、三线表、对数轴、水平/黑白描边柱状图与贝塞尔曲线）**、**原生视觉像素标尺/放大镜标定**、**多曲线/置信阴影带/描边柱状图+误差棒/散点/箱线图提取**、**图例遮罩排除**与**强制视觉复核叠加图**，无需调用外部 GetData Graph Digitizer 或 WebPlotDigitizer 软件。
>
> *PDF & 2-D scientific chart value digitizer for native-vision AI agents (vector PDF extraction, pixel-ruler calibration, CLI, MCP, and Agent Skill).*

---

## 为什么不用盲猜，也不用外挂外部软件

直接让大模型看原图报数字，容易出现 5%–20% 偏差甚至编造中间点；手点 GetData / WebPlotDigitizer 在批量读论文时又过于耗时。`graph-value-digitizer` 把**Agent 原生视觉负责语义理解**与**本地确定性矢量/像素计算**分成两层：

1. **中英文论文 PDF 自动发现与三线表抽取**：自动识别英文（`Figure 1`、`Fig. 2a`、`Extended Data Fig. 1`、Wiley 宽字距 `FI G U R E 3`、`Table 1`）与中文期刊图注（`图1`、`图 2`、`图２`、`附图1`、`表1`、`表１`、`附表1`、`续表1`），过滤正文引用句（如 `Figure 5 demonstrates...`、`图1中看出...`），高分辨率裁切图表并自动兼容三线表导出 CSV。
2. **现代矢量 PDF 零误差直提（优先快路径）**：针对 matplotlib、R ggplot2、Origin、Illustrator、CorelDraw 导出的矢量 PDF，直接读取矢量坐标轴（含填充细矩形轴线与断轴拼接）、刻度文字（支持科学计数法 `10^n`/`10⁻²`/`10³`、千分位、`%` 及矢量负号；线性回归失败时自动验证 `log10` 对数轴拟合 $R^2 \ge 0.995$）、垂直与水平柱状图（含彩色/黑色/灰色/白色描边柱）、短柱与复合 T 形帽/彩色/填充胶囊误差棒、直线与三次贝塞尔曲线、单色曲线（自动过滤淡色知网水印），并支持混合柱+折线面板联合导出。
3. **Agent 原生视觉像素标尺与 4× 放大镜（扫描件 / 光栅图 / 复杂图路径）**：自动检测绘图区（含开放 L 形坐标轴）与前景主色板，输出带绝对像素网格的 `*_calib.png` 和局部 `4×` 放大图；Agent 看图即可读出 ±0.5–1 px 级刻度与图例对应关系。
4. **多图型确定性提取 + 图例遮罩 + 强制视觉复核**：支持 `exclude_boxes` 屏蔽图内图例与 `R²/p` 标注，支持描边白/灰柱状图（`bar_mode`）、置信区间/标准差阴影带（`ribbon`）、多曲线、散点图与带 `group`/`stat` 标签的箱线图点读换算（`points`）。每次提取均可生成 `*_verify.png` 叠加复核图，确认严丝合缝后再交付 CSV/JSON。

---

## 支持的提取能力（10 个 MCP 工具 / 6 个 CLI 子命令）

所有 CLI 子命令均内置 Windows UTF-8 控制台安全输出，并支持 `--json-out <path>` 将完整 UTF-8 JSON 结果写入文件。

| 场景 | MCP 工具 | CLI 子命令 | 输出 |
|---|---|---|---|
| 整篇论文 PDF 扫描中英文图表与三线表 | `pdf_inspect_figures` | `pdf-inspect` | 高清图裁切 PNG、整页预览、中英文图注清单、表格 CSV |
| 多面板子图（Panel a/b/c）超清裁切 | `pdf_crop_panel` | `pdf-crop` | 350 DPI 子图 PNG + 自动附带标定网格图 `*_calib.png` |
| 现代矢量 PDF 曲线 / 柱状图+误差棒直提 | `pdf_extract_vector_plot` | `pdf-vector` | 精确 CSV（混合面板含 `element_type`）+ 线性/对数拟合 $R^2$ + `*_verify.png` |
| 光栅图生成标定标尺与色板图 | `chart_calibration_view` | `calib-view` | 带像素坐标网格、自动轴框与 RGB 色板的参考图 |
| 局部 4× 像素放大镜 | `chart_zoom_region` | `zoom` | 带原图绝对像素坐标的 4× 细网格放大图 |
| 多曲线、柱状图+误差棒、散点图、置信阴影带 | `extract_chart_series` | `extract --type curve\|bar\|scatter\|ribbon` | 结构化 CSV/JSON + 含 `EXCL` 遮罩标记的 `*_verify.png` |
| 任意像素点精密换算（箱线图/黑白重叠图） | `digitize_agent_points` | `extract --type points` | 保留 `group`/`stat` 标签的 CSV/JSON + 十字准星复核图 |
| V0.1 兼容基础工具与可选桌面界面 | `image_info`、`extract_graph_data`、`export_graph_data` | `run_gui.py`（需 `.[gui]`） | 与旧版 100% 兼容 |

---

## 快速安装

要求：**Python 3.11+**。V0.3 已将 `PySide6` 移入可选依赖 `.[gui]`，核心 CLI、MCP Server 与无头 CI 环境无需安装 Qt。

```bash
git clone https://github.com/PENGBOMR/graph-value-digitizer.git
cd graph-value-digitizer
python -m venv .venv
```

激活虚拟环境后按需选择安装模式：

```bash
# 1. 核心安装（推荐：CLI + MCP + PDF/图像提取，不含 PySide6）
python -m pip install -e .

# 2. 开发与测试环境（含 pytest 与合成图表测试所需的 matplotlib）
python -m pip install -e ".[dev]"

# 3. 可选桌面交互界面（安装 PySide6>=6.7）
python -m pip install -e ".[gui]"
```

也可以仅用 `python -m pip install -r requirements.txt` 安装核心运行依赖（随后用 `python -m pip install -e . --no-deps` 注册 `graph-digitizer` 命令）。

---

## 三种使用方式

### 方式一：配合 Agent Skill + CLI（零 MCP 配置，推荐）

直接把仓库根目录的 [SKILL.md](./SKILL.md) 放入 Codex、Antigravity 或 Claude Code 的技能目录，让 Agent 按 5 步规范调用 `graph-digitizer`（或 `python -m graph_digitizer.cli`）并用原生视觉看图复核：

```bash
# 1. 扫描论文 PDF（支持中英文图注与三线表），保存结构化 JSON 清单
graph-digitizer pdf-inspect paper.pdf --out-dir ./work --dpi 300 --json-out ./work/inspect.json

# 2. 矢量 PDF 图优先尝试零误差矢量直提（自动支持对数轴、水平柱、白色描边柱与贝塞尔曲线）
graph-digitizer pdf-vector paper.pdf --page 2 --rect 0.08,0.10,0.92,0.52 \
  --out-csv ./work/fig2.csv --verify ./work/fig2_verify.png --json-out ./work/fig2_vec.json

# 3. 扫描件、光栅图或复杂子图：生成像素标尺与 RGB 色板图供 Agent 视觉读取
graph-digitizer calib-view ./work/page_02_fig_01.png --out ./work/fig2_calib.png

# 4. 对刻度或箱线图关键点做 4x 放大读数
graph-digitizer zoom ./work/page_02_fig_01.png --box 40,420,140,520 --out ./work/origin_zoom.png

# 5. 执行提取并生成复核图（--type 支持 curve | bar | scatter | ribbon | points）
graph-digitizer extract ./work/page_02_fig_01.png --type bar --config job.json \
  --out-csv ./work/fig2_bars.csv --verify ./work/fig2_verify.png
```

#### V0.3 `job.json` 配置示例

**示例 A：带图例遮罩（`exclude_boxes`）与白色描边柱状图（`--type bar`）**

```json
{
  "calibration": {
    "x_ticks": [[120, 0], [820, 100]],
    "y_ticks": [[540, 0], [90, 80]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "orientation": "vertical",
  "baseline_data": 0.0,
  "detect_error_bars": true,
  "require_baseline_anchor": true,
  "exclude_boxes": [[560, 95, 810, 185]],
  "series_list": [
    {"name": "Control", "color": [255, 255, 255], "bar_mode": "outlined", "tolerance": 25},
    {"name": "Warming", "color": [214, 39, 40], "bar_mode": "filled", "tolerance": 25}
  ],
  "category_labels": ["Forest", "Grassland", "Wetland"]
}
```

**示例 B：95% 置信区间 / SD 阴影带提取（`--type ribbon`）**

```json
{
  "calibration": {
    "x_ticks": [[110, 2000], [860, 2020]],
    "y_ticks": [[520, -2.0], [80, 4.0]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "samples": 80,
  "min_band_height": 2,
  "exclude_boxes": [[130, 90, 340, 155]],
  "series_list": [
    {
      "name": "95% CI",
      "color": [185, 195, 205],
      "tolerance": 22,
      "line_color": [35, 35, 35],
      "line_tolerance": 25
    }
  ]
}
```

**示例 C：箱线图五数点读换算（`--type points`，CSV 保留 `group` 与 `stat` 列）**

```json
{
  "calibration": {
    "x_ticks": [[120, 1], [680, 3]],
    "y_ticks": [[520, 0], [80, 100]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "pixel_points": [
    {"label": "CK_min", "group": "Control", "stat": "min", "x_pixel": 210, "y_pixel": 432},
    {"label": "CK_q1", "group": "Control", "stat": "q1", "x_pixel": 210, "y_pixel": 365},
    {"label": "CK_med", "group": "Control", "stat": "median", "x_pixel": 210, "y_pixel": 310},
    {"label": "CK_q3", "group": "Control", "stat": "q3", "x_pixel": 210, "y_pixel": 248},
    {"label": "CK_max", "group": "Control", "stat": "max", "x_pixel": 210, "y_pixel": 175}
  ]
}
```

### 方式二：作为本地 MCP Server 接入 Codex / Antigravity / Cursor

MCP Server 使用 stdio 通信，无需监听网络端口：

```bash
python -m graph_digitizer.mcp_server
```

参考 [codex_config.example.toml](./codex_config.example.toml) 或 [mcp_config.example.json](./mcp_config.example.json) 填入本机虚拟环境 Python 与项目路径后，客户端将自动挂载全部 10 个工具。更多架构细节见 [docs/ARCHITECTURE_ZH.md](./docs/ARCHITECTURE_ZH.md)。

### 方式三：可选 PySide6 桌面界面

先安装可选依赖 `pip install -e ".[gui]"`，再运行：

```bash
python run_gui.py
```

若未安装 `PySide6`，运行桌面入口会给出明确的 `ImportError` 安装提示，但不影响核心包、CLI 与 MCP Server 正常使用。

---

## 诚实边界

- **矢量直提依赖 PDF 自身矢量与文本结构**：仅当 PDF 含真实矢量路径且线性或 `log10` 刻度回归满足 $R^2 \ge 0.995$ 时返回成功；遇到扫描件、刻度被转曲为轮廓字形（无可选文本）或复杂布局时，会明确返回 `success: false` 并交由 Agent 视觉标定流程处理，绝不猜测。
- **视觉复核不可省略**：无论矢量提取还是光栅提取，都必须由 Agent（或人工）检查 `*_verify.png` 叠加图确认标定框、`EXCL` 遮罩区、曲线、阴影带、柱顶与误差棒完全贴合原图后再纳入科研统计。
- **双 Y 轴与复杂黑白重叠图**：双 Y 轴图表需分左轴、右轴各提取一次后合并；多组同色仅靠空心/实心形状区分或箱线图优先使用 `zoom` + `--type points`（`digitize_agent_points`）由视觉逐点读出像素坐标再由脚本精确换算。

---

## 测试与仓库门禁

```bash
# 仓库卫生检查（Python 语法、零 .pyc、零提交 PDF、零本机个人路径）
python -B tests/check_repo_hygiene.py

# 回归测试套件
python -B -m pytest -v

# CLI 入口检查
graph-digitizer --help
```

GitHub Actions（[`.github/workflows/validate.yml`](./.github/workflows/validate.yml)）在 `ubuntu-latest` 和 `windows-latest` 的 Python 3.11 / 3.13 矩阵上自动执行无头依赖安装、卫生检查、pytest 与 CLI 校验。

---

## 开源协议与第三方依赖声明

- 本仓库自身源代码采用 [MIT License](./LICENSE) 发布。
- 运行时依赖中的第三方库遵循各自原有协议：其中 `PyMuPDF`（`pymupdf`）采用 AGPL-3.0（亦提供商业授权），可选桌面界面依赖 `PySide6`（`[gui]` extra）采用 LGPL-3.0。若将本项目与 `PyMuPDF` 一并打包分发或对外提供网络服务，整体分发受 AGPL-3.0 条款约束，请按需遵守或替换该 PDF 依赖。
