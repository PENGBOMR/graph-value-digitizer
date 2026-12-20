# Graph Value Digitizer 0.12.0

从论文 PDF、图表截图和原生 PDF 表格提取数值，导出 CSV、JSON 和叠加在原图上的复核标记。支持曲线、阴影带、散点、柱状图、误差棒、箱线图、森林图和热图。

*Digitize scientific plots and PDF tables locally. Check each reading against the original figure or a separate reference table.*

[下载完整技能包](https://github.com/PENGBOMR/graph-value-digitizer/releases/download/v0.12.0/graph-value-digitizer-0.12.0.zip) · [GitHub 发布说明](https://github.com/PENGBOMR/graph-value-digitizer/releases/tag/v0.12.0) · [版本记录](docs/CHANGES_ZH.md) · [命令和工具](#命令和工具) · [批量提取与复核](references/batch.md)

## 0.12.0 有什么变化

- **曲线缺口会保留。** 单曲线工具和桌面界面不再默认跨空白区补点。连续曲线仍输出 `x,y`。如果结果含多段，CSV 会增加 `segment_id` 列。按段号分别绘图，避免把缺口重新连起来。
- **换图会清空旧读数。** 更换图片、修改标定或采样设置、撤销角点或提取失败后，桌面版会禁用导出，直到重新提取成功。
- **桌面版可保存复核图和点选页。** 可以撤销单个角点，查看当前取色，或将图片另存为可离线打开的点选页。

从 v0.3.0 升级时，另请查看[新增图形、批量处理和输出变化](docs/CHANGES_ZH.md)。使用旧脚本读 CSV 时，请按列名取值，并允许断线结果少于请求的采样数。

## 快速安装

需要 Python 3.11 或更高版本。先用 `python --version` 检查版本。建议用 `python -m venv .venv` 创建虚拟环境。Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活，macOS 和 Linux 用 `source .venv/bin/activate` 激活。

### 安装完整技能包

下载并解压上方的 ZIP，或用 Git 获取同一版本。

```sh
git clone --branch v0.12.0 https://github.com/PENGBOMR/graph-value-digitizer.git
```

作为 Agent Skill 使用时，请将整个 `graph-value-digitizer` 文件夹放入技能目录。仅使用桌面版时，可保存在任意项目目录。进入包含 [SKILL.md](SKILL.md) 和 `pyproject.toml` 的文件夹后再安装。

```sh
python -m pip install -e .
graph-digitizer --version
```

核对输出为 `0.12.0`。需要桌面版时改用 `python -m pip install -e ".[gui]"`，再运行 `python run_gui.py`。开发和测试使用 `python -m pip install -e ".[dev]"`。

### 只安装命令行或 MCP

可以直接安装发布页上的 Python wheel 文件。完整技能包另含 `SKILL.md`、示例和桌面启动脚本。

```sh
python -m pip install https://github.com/PENGBOMR/graph-value-digitizer/releases/download/v0.12.0/graph_value_digitizer-0.12.0-py3-none-any.whl
graph-digitizer --version
```

## 在图上标刻度和数据

有 PDF 时先试原始矢量路径和可选文字。需要手动点选时，先用 `pdf-crop` 保存一个子图。已有图片可以直接执行下面的命令。

```bash
graph-digitizer calib-view panel.png --out work/ruler.png --picker work/pick.html
```

打开 `work/pick.html`，选择手动取点。在横轴和纵轴各点两个相距较远的刻度，输入数值。图上还有刻度时各留一个做独立核对。点击数据点，加入列表，再导出 `points.json`。把下载的配置放在原图目录，执行下面的命令。

```bash
graph-digitizer extract panel.png --type points --config points.json --out-csv work/data.csv --verify work/check.png --json-out work/result.json --strict
```

点选页支持线性轴、对数轴、反向轴、单侧区间和按系列取色。可以保存草稿，再次打开时导入。程序在换算前会核对图片内容和尺寸。请用原图提取，保留各次配置和叠加图。详见[点选说明](references/offline-picker.md)。

## 按图形选择方法

| 要读什么 | 操作 |
|---|---|
| 曲线、柱形、误差棒或阴影带 | [单图设置](references/chart-jobs.md)。按需指定横坐标，检查断线处和端帽。 |
| PDF 散点与拟合线、箱线图或共用坐标轴的子图 | [矢量图设置](references/vector-jobs.md)。明确选取标记中心、箱体或路径。 |
| 热图 | [格内数字与底色](references/grid-jobs.md)。先确认两者分别代表什么。 |
| 多张图、任务中断或人工复核 | [批量处理](references/batch.md)。用新目录接着提取，保留各图的来源和设置。 |
| 已有数据表，要判断图中差多少 | [源表核对](references/reference-checks.md)。指定组名和单位，分别查看各指标的差异。 |

## 命令和工具

提供 15 个 MCP 工具和 9 个命令行子命令。所有子命令均支持 `--json-out <path>` 保存 UTF-8 JSON。

| 场景 | MCP 工具 | CLI 子命令 | 输出 |
|---|---|---|---|
| 整篇论文 PDF 扫描中英文图表与三线表 | `pdf_inspect_figures` | `pdf-inspect` | 高清图裁切 PNG、整页预览、中英文图注清单、表格 CSV |
| 多面板子图（Panel a/b/c）超清裁切 | `pdf_crop_panel` | `pdf-crop` | 350 DPI 子图 PNG + 自动附带标定网格图 `*_calib.png` |
| PDF 格内数字 | `pdf_extract_vector_plot` | `pdf-vector --type matrix` | 数字、原文、标记、行列与缺失状态 |
| 连续色标热图 | `extract_heatmap` | `extract --type heatmap` | 底色对应的估值、色差、匹配范围和未读原因 |
| 矢量箱线图、指定曲线和阴影带 | `pdf_extract_vector_plot` | `pdf-vector --type box\|curve\|ribbon` | [按图形选取及指定横坐标](references/vector-jobs.md) |
| 矢量散点与横纵误差线 | `pdf_extract_vector_plot` | `pdf-vector --type scatter` | 标记中心、端点、形状和图上位置 |
| 现代矢量 PDF 曲线 / 柱状图+误差棒直提 | `pdf_extract_vector_plot` | `pdf-vector` | CSV（混合面板含 `element_type`）+ 线性/对数拟合 $R^2$ + `*_verify.png` |
| 像素标尺、色板与交互点选 | `chart_calibration_view` | `calib-view` | 标定参考图。用 `--picker` 另存离线点选页。 |
| 局部 4× 像素放大镜 | `chart_zoom_region` | `zoom` | 带原图绝对像素坐标的 4× 细网格放大图 |
| 多曲线、柱状图+误差棒、散点图、置信阴影带 | `extract_chart_series` | `extract --type curve\|bar\|scatter\|ribbon` | 结构化 CSV/JSON + 含 `EXCL` 遮罩标记的 `*_verify.png` |
| 任意像素点换算（箱线图/黑白重叠图） | `digitize_agent_points` | `extract --type points` | 保留 `group`/`stat` 标签的 CSV/JSON + 十字准星复核图 |
| 森林图与不对称区间 | `digitize_agent_intervals` | `extract --type interval` | 自动识别同色实心标记和双端帽，也可手动指定中心和任一可见端点 |
| 与独立参考表逐行核对 | `compare_digitized_readings` | `compare` | 逐行差值、分项汇总、超差和缺失记录、离线报告 |
| 复查批次 | `verify_digitization_run` | `verify-run` | 文件变动、缺失项和输入核对结果 |
| 多图批量提取 | `digitize_batch` | `batch` | 各图数据、参数、失败原因和离线复核页 |
| V0.1 兼容基础工具与可选桌面界面 | `image_info`、`extract_graph_data`、`export_graph_data` | `run_gui.py`（需 `.[gui]`） | 保留旧版调用方式 |

## 使用示例

### 用技能或命令行提取图表

可直接请助手提取指定图号、变量和单位。下面以 PDF 第 2 页为例。先用 `pdf-inspect` 查看该页，再按实际子图位置替换示例中的四个坐标。它们依次是左、上、右、下边界占页面宽或高的比例。

```sh
graph-digitizer pdf-inspect paper.pdf --pages 2 --out-dir work --dpi 300 --json-out work/inspect.json
graph-digitizer pdf-vector paper.pdf --page 2 --rect 0.08,0.10,0.92,0.52 --out-csv work/fig2.csv --verify work/fig2_verify.png --json-out work/fig2.json --strict
```

如果是扫描图，或 PDF 中没有可用的矢量路径，先裁出单个面板。下面的命令明确指定输出文件名，可接着用上面的[点选步骤](#在图上标刻度和数据)。

```sh
graph-digitizer pdf-crop paper.pdf --page 2 --rect 0.08,0.10,0.92,0.52 --out panel.png --dpi 350
graph-digitizer zoom panel.png --box 40,420,140,520 --out work/zoom.png --scale 4
```

#### 批量处理

[单图示例](references/chart-jobs.md)包含多刻度校准、曲线断点、阴影带、描边柱、箱线图与森林图配置。[批量示例](references/batch.md)说明如何混合处理图片和 PDF。图中读到的数字应保留来源页码、图号、单位和区间定义。

```bash
graph-digitizer batch panels.json --out-dir review
```

上一次运行中断或部分设置更改后，按原始清单重跑，输出目录使用新名字。

```bash
graph-digitizer batch panels.json --out-dir review-next --reuse-from review
graph-digitizer verify-run review-next --manifest panels.json
```

打开 `review/review.html`，逐图核对刻度、颜色、掩膜、数据点和端帽。`summary.json` 列出每张图的结果。每个子目录保留该图的 `result.json`，有读数时同时保存 `data.csv` 和 `verify.png`。批量命令退出码 1 表示存在未成功提取的图，2 表示命令或清单格式错误。单图命令请检查 JSON 的 `success` 和 `warnings`。

### 将 MCP 服务接入 Codex、Antigravity 或 Cursor

MCP 服务通过标准输入输出与客户端通信。在项目目录中启动即可。

```bash
python -m graph_digitizer.mcp_server
```

参考 [codex_config.example.toml](./codex_config.example.toml) 或 [mcp_config.example.json](./mcp_config.example.json) 填入本机虚拟环境 Python 与项目路径后，客户端将自动挂载全部 15 个工具。更多架构细节见 [docs/ARCHITECTURE_ZH.md](./docs/ARCHITECTURE_ZH.md)。

### 用 PySide6 桌面界面提取单条曲线

安装可选的桌面依赖后，在项目目录运行以下命令。

```bash
python run_gui.py
```

打开图片，依次点击绘图区左下、右下、左上、右上四角。填写左、右、下、上四个端值，选择比例尺与曲线颜色。提取后可以分别保存 CSV 和复核图。换图、撤销角点、修改设置或提取失败后，旧结果会清空。选择 **另存点选页**，即可在浏览器中标注散点、区间或系列颜色。

若未安装 `PySide6`，运行桌面入口会给出明确的 `ImportError` 安装提示，但不影响核心包、CLI 与 MCP Server 正常使用。

---

## 结果怎么看

- **区间定义**　图注没有说明时，保留可见端点，不猜测是标准差、标准误或置信区间。箱线图的须端不一定是最小值或最大值。阴影带中点不等于研究报告的均值。
- **数据来源**　曲线采样点数不能当作研究样本量。从 0.12 起，单曲线工具 `extract_graph_data` 和桌面版也默认保留缺口。不同段之间不连线，输出行数可能少于请求的采样数。
- **视觉复核**　两个刻度总能定义一条直线，不能据此确认比例尺。扫描图、无文字刻度、断轴或多轴图需按子图和坐标轴分别校准，不能确认的数据留空。
- **脚本检查**　`extract` 和 `pdf-vector` 加上 `--strict` 后，提取不完整时返回退出码 1，并保留可用的部分结果。请检查 JSON 里的 `success` 和 `warnings`。

## 测试

[查看 GitHub Actions 测试记录](https://github.com/PENGBOMR/graph-value-digitizer/actions/workflows/validate.yml)。本地测试请先安装开发依赖。

```bash
# 仓库卫生检查（Python 语法、零 .pyc、零提交 PDF、零本机个人路径）
python -B tests/check_repo_hygiene.py

# 回归测试套件
python -B -m pytest -v

# 在装有 Node.js 的环境里核对点选页的换算
node tests/picker_math.cjs

# 安装可选 GUI 后，验证换图、撤销、分段、复核图和导出
python -B tests/check_desktop.py

# CLI 入口检查
graph-digitizer --help
```

GitHub Actions（[`.github/workflows/validate.yml`](./.github/workflows/validate.yml)）在 `ubuntu-latest` 和 `windows-latest` 的 Python 3.11、3.13 和最新稳定版 Python 3 上安装依赖，运行数值测试并检查命令行入口。每月定时重测，便于发现依赖升级造成的变化。

---

## 开源协议与第三方依赖声明

- 本仓库自身源代码采用 [MIT License](./LICENSE) 发布。
- 运行时依赖中的第三方库遵循各自原有协议：其中 `PyMuPDF`（`pymupdf`）采用 AGPL-3.0（亦提供商业授权），可选桌面界面依赖 `PySide6`（`[gui]` extra）采用 LGPL-3.0。若将本项目与 `PyMuPDF` 一并打包分发或对外提供网络服务，整体分发受 AGPL-3.0 条款约束，请按需遵守或替换该 PDF 依赖。
