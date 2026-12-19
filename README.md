# Graph Value Digitizer 0.10

从论文 PDF 和二维图表提取数据，导出 CSV、JSON 和叠加在原图上的复核标记。支持中文、英文图注与表格、曲线、阴影带、散点、横竖柱图、误差棒、箱线图、森林图和热图。

*Digitize scientific plots and PDF tables locally with calibrated coordinates, reproducible batch jobs and visual checks.*

[安装](#快速安装) · [命令和工具](#命令和工具) · [单图配置](references/chart-jobs.md) · [PDF 矢量图](references/vector-jobs.md) · [热图配置](references/grid-jobs.md) · [源表核对](references/reference-checks.md) · [批量提取与复核](references/batch.md)

## 0.10 的新功能

用 `compare` 按组名和编号逐项核对读数与参考表。程序保留两边的原值和行号，分开列出超差、缺行、无法解析的读数及已确认的缺失项。每个变量单独设置单位和容差，分别报告平均绝对差与最大绝对差。不要把误差线长度与上端点直接比较。

```bash
graph-digitizer compare readings.csv reference.csv --config check.json --out-csv differences.csv --html comparison.html --json-out comparison.json
```

[配置示例](references/reference-checks.md)说明如何匹配站点和处理组、指定不同列名并核对热图。报告支持中文和英文。核对不会修改原读数。

## 0.9 的新功能

- 用 `pdf-vector --type matrix` 读取 PDF 热图中可选中的数字，保留行列名、列分组、百分号和星号。空格、真实的 0、低于检出限的写法分开处理。
- 用 `extract --type heatmap` 按连续色标估读底色。格内数字和底色可能表示不同的量，例如均值和相对对照组的差值。请核对图注，分别保存两份结果。
- 复核页可以按读数状态筛选格子，悬停查看内容，点击定位表格行。相同颜色对应多个刻度、接近边界又无法确认或颜色混杂时，数值留空。详见[热图示例](references/grid-jobs.md)。

## 0.8 的新功能

- 长批次中断后，向新目录重跑并加 `--reuse-from`。程序核对原图、设置、代码、依赖版本和上次的结果文件。只复用一致且完整的读数。未完成、已损坏或条件改变的子图会重新提取。
- `verify-run` 检查文件是否变动和各图是否提全。加 `--manifest` 可以再比对源文件。核对文件不能代替对照原图检查数值。
- 识别带深色描边的彩色柱时，程序检查顶边和两侧边线，按边线中心读数。灰色填充也会列在标定图的色板里。粗边框不应计作另一端误差线。
- `extract` 和 `pdf-vector` 可加 `--strict`，提取不全时仍保留部分结果，同时返回退出码 1。JSON 配置不接受重复键和非有限数。

## 0.7 的新功能

批次目录内的 `review.html` 是中英文复核页。用浏览器打开，原图、标记图和数据表都从本机读取。点击数据行会标出原图位置，点击图上的标记也能找回对应行。可以按住空格暂看原图，放大后拖动查看细节。

复核结论按子图保存。点击保存记录会下载 JSON，下一次从同一批次导入。只有标为已确认的子图才会进入合并 CSV。提取不全的子图不能确认，原始数据和复核图保留。移动或复制结果时，请保留整个批次目录。

## 0.6 的新功能

- 用 `pdf-vector --type box` 读取矩形箱线图，分别导出中位数、两个四分位数和可见的须端。不会把均值符号或离群点当成须端。
- 用 `pdf-vector --type curve` 或 `--type ribbon` 按颜色挑出指定曲线或阴影带。只在能确认中心线时报告矢量带的中间值。
- 曲线和阴影带支持 `x_values`，按用户指定的时间、浓度或深度读数。断线、遮挡或同色曲线交叠处的缺失位置会写入 `x_coverage`。
- 如果 PDF 轴上只有两个正值，程序会查次刻度能否区分线性和对数间距。无法判断时，需用图中明确的比例尺单独校准。

## 0.5 的新功能

用 `pdf-vector --type scatter` 单独读取 PDF 的圆形、方形、三角形和菱形标记。拟合线与连接线不会混进点表。支持横纵两向误差线、按形状和颜色分组、排除图例和重复位置提示。共享坐标轴的子图可以按刻度校准后继续读原始矢量图形。详见[配置示例](references/vector-jobs.md)。

## 0.4 的改进

- **坐标轴**。每条轴可以用两个以上的刻度拟合，另留刻度独立核对。输出逐刻度的像素偏差，默认最大允许偏差为 2 像素。PDF 矢量图会检查常见的科学计数倍率、偏移量及两侧坐标轴。遇到冲突的双轴就停止自动换算。
- **缺失读数**。曲线和阴影带默认保留断点，排除区内不补点。反向轴的误差上下限按数值排序。单侧区间只记录可见端。点读和区间模式还给出读数移动 1 像素的数值范围，方便判断应保留几位小数。
- **批量处理**。同一份清单可以混合 PDF 矢量图、指定页面裁切图和图片。每个子图保存参数、来源、结果和复核图，离线网页集中显示缺图、漏组和数量不符的情况。单图失败后继续处理下一张。
- **复核要求**。拟合优度不能判断刻度倍率、单位或图例是否读对。矢量路径也会有排版和坐标换算误差。生成复核图后仍需对照原图检查。

## 命令和工具

15 个 MCP 工具和 9 个命令行子命令提供以下操作。

所有 CLI 子命令均内置 Windows UTF-8 控制台安全输出，并支持 `--json-out <path>` 将完整 UTF-8 JSON 结果写入文件。

| 场景 | MCP 工具 | CLI 子命令 | 输出 |
|---|---|---|---|
| 整篇论文 PDF 扫描中英文图表与三线表 | `pdf_inspect_figures` | `pdf-inspect` | 高清图裁切 PNG、整页预览、中英文图注清单、表格 CSV |
| 多面板子图（Panel a/b/c）超清裁切 | `pdf_crop_panel` | `pdf-crop` | 350 DPI 子图 PNG + 自动附带标定网格图 `*_calib.png` |
| PDF 格内数字 | `pdf_extract_vector_plot` | `pdf-vector --type matrix` | 数字、原文、标记、行列与缺失状态 |
| 连续色标热图 | `extract_heatmap` | `extract --type heatmap` | 底色对应的估值、色差、匹配范围和未读原因 |
| 矢量箱线图、指定曲线和阴影带 | `pdf_extract_vector_plot` | `pdf-vector --type box\|curve\|ribbon` | [按图形选取及指定横坐标](references/vector-jobs.md) |
| 矢量散点与横纵误差线 | `pdf_extract_vector_plot` | `pdf-vector --type scatter` | 标记中心、端点、形状和图上位置 |
| 现代矢量 PDF 曲线 / 柱状图+误差棒直提 | `pdf_extract_vector_plot` | `pdf-vector` | CSV（混合面板含 `element_type`）+ 线性/对数拟合 $R^2$ + `*_verify.png` |
| 光栅图生成标定标尺与色板图 | `chart_calibration_view` | `calib-view` | 带像素坐标网格、自动轴框与 RGB 色板的参考图 |
| 局部 4× 像素放大镜 | `chart_zoom_region` | `zoom` | 带原图绝对像素坐标的 4× 细网格放大图 |
| 多曲线、柱状图+误差棒、散点图、置信阴影带 | `extract_chart_series` | `extract --type curve\|bar\|scatter\|ribbon` | 结构化 CSV/JSON + 含 `EXCL` 遮罩标记的 `*_verify.png` |
| 任意像素点换算（箱线图/黑白重叠图） | `digitize_agent_points` | `extract --type points` | 保留 `group`/`stat` 标签的 CSV/JSON + 十字准星复核图 |
| 森林图与不对称区间 | `digitize_agent_intervals` | `extract --type interval` | 自动识别同色实心标记和双端帽，也可手动指定中心和任一可见端点 |
| 与独立参考表逐行核对 | `compare_digitized_readings` | `compare` | 逐行差值、分项汇总、超差和缺失记录、离线报告 |
| 复查批次 | `verify_digitization_run` | `verify-run` | 文件变动、缺失项和输入核对结果 |
| 多图批量提取 | `digitize_batch` | `batch` | 各图数据、参数、失败原因和离线复核页 |
| V0.1 兼容基础工具与可选桌面界面 | `image_info`、`extract_graph_data`、`export_graph_data` | `run_gui.py`（需 `.[gui]`） | 保留旧版调用方式 |

---

## 快速安装

要求 **Python 3.11+**。已下载完整安装包时，解压并进入含 `SKILL.md` 的文件夹，跳过下方的 `git clone` 和 `cd`。V0.3 已将 `PySide6` 移入可选依赖 `.[gui]`，核心 CLI、MCP Server 与无头 CI 环境无需安装 Qt。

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

将整个仓库放在技能目录下的 `graph-value-digitizer` 文件夹中，保留 [SKILL.md](./SKILL.md)、`references` 和 `graph_digitizer`。先在仓库目录运行 `python -B -m graph_digitizer.cli --version` 核对版本。已安装命令行工具时也可运行 `graph-digitizer --version`。

```bash
# 1. 扫描论文 PDF（支持中英文图注与三线表），保存结构化 JSON 清单
graph-digitizer pdf-inspect paper.pdf --out-dir ./work --dpi 300 --json-out ./work/inspect.json

# 2. 优先读取 PDF 矢量路径（自动支持对数轴、水平柱、白色描边柱与贝塞尔曲线）
graph-digitizer pdf-vector paper.pdf --page 2 --rect 0.08,0.10,0.92,0.52 \
  --out-csv ./work/fig2.csv --verify ./work/fig2_verify.png --json-out ./work/fig2_vec.json

# 3. 扫描件、光栅图或复杂子图：生成像素标尺与 RGB 色板图供 Agent 视觉读取
graph-digitizer calib-view ./work/page_02_fig_01.png --out ./work/fig2_calib.png

# 4. 对刻度或箱线图关键点做 4x 放大读数
graph-digitizer zoom ./work/page_02_fig_01.png --box 40,420,140,520 --out ./work/origin_zoom.png

# 5. 执行提取并生成复核图（--type 支持 curve | bar | scatter | ribbon | points | interval | heatmap）
graph-digitizer extract ./work/page_02_fig_01.png --type bar --config job.json \
  --out-csv ./work/fig2_bars.csv --verify ./work/fig2_verify.png
```

#### 选择配置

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

### 方式二：作为本地 MCP Server 接入 Codex / Antigravity / Cursor

MCP Server 使用 stdio 通信，无需监听网络端口：

```bash
python -m graph_digitizer.mcp_server
```

参考 [codex_config.example.toml](./codex_config.example.toml) 或 [mcp_config.example.json](./mcp_config.example.json) 填入本机虚拟环境 Python 与项目路径后，客户端将自动挂载全部 15 个工具。更多架构细节见 [docs/ARCHITECTURE_ZH.md](./docs/ARCHITECTURE_ZH.md)。

### 方式三：可选 PySide6 桌面界面

先安装可选依赖 `pip install -e ".[gui]"`，再运行：

```bash
python run_gui.py
```

若未安装 `PySide6`，运行桌面入口会给出明确的 `ImportError` 安装提示，但不影响核心包、CLI 与 MCP Server 正常使用。

---

## 结果怎么看

- **区间定义**。图注没有说明时，保留可见端点，不猜测是标准差、标准误或置信区间。箱线图的须端不一定是最小值或最大值。阴影带中点不等于研究报告的均值。
- **数据来源**。曲线采样点数不能当作研究样本量。旧版单曲线工具 `extract_graph_data` 会跨断点插值，提取有缺口的曲线请用 `extract_chart_series` 或 `extract --type curve`。
- **视觉复核**。两个刻度总能定义一条直线，不能据此确认比例尺。扫描图、无文字刻度、断轴或多轴图需按子图和坐标轴分别校准，不能确认的数据留空。
- **升级兼容**。保留原有 6 个子命令和 10 个 MCP 工具。新版会拒绝重复或不一致的刻度、拼错的图形选项和落在排除区内的手动标点。断线输出可能少于指定采样数，分段时会增加 `segment_id` 列。

## 测试

```bash
# 仓库卫生检查（Python 语法、零 .pyc、零提交 PDF、零本机个人路径）
python -B tests/check_repo_hygiene.py

# 回归测试套件
python -B -m pytest -v

# CLI 入口检查
graph-digitizer --help
```

GitHub Actions（[`.github/workflows/validate.yml`](./.github/workflows/validate.yml)）在 `ubuntu-latest` 和 `windows-latest` 的 Python 3.11、3.13 和最新稳定版 Python 3 上安装依赖，运行数值测试并检查命令行入口。每月定时重测，便于发现依赖升级造成的变化。

---

## 开源协议与第三方依赖声明

- 本仓库自身源代码采用 [MIT License](./LICENSE) 发布。
- 运行时依赖中的第三方库遵循各自原有协议：其中 `PyMuPDF`（`pymupdf`）采用 AGPL-3.0（亦提供商业授权），可选桌面界面依赖 `PySide6`（`[gui]` extra）采用 LGPL-3.0。若将本项目与 `PyMuPDF` 一并打包分发或对外提供网络服务，整体分发受 AGPL-3.0 条款约束，请按需遵守或替换该 PDF 依赖。
