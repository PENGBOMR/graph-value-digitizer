# Graph Value Digitizer：给 ChatGPT / Codex 的项目说明

> 这是一份可以直接提供给 ChatGPT、Codex 或其他编程助手阅读的项目背景说明。它描述了当前已经实现的版本、如何运行、MCP 能做什么，以及下一步应该怎样扩展。

## 1. 项目目标

本项目要做一个类似 GetData Graph Digitizer 的 Windows 软件：把论文、报告或截图中的二维图表转换成可编辑的数据。

典型输入是一张曲线图，例如 PNG、JPG、BMP 或 TIFF。用户打开图片后，指定绘图区和坐标范围，软件识别曲线像素，将像素位置换算成真实的 X/Y 数值，最后导出 CSV 或 JSON。

当前版本优先处理“单条、颜色相对明确的二维曲线”。它的设计重点是可复核：识别结果会叠加回原图，用户可以先检查曲线是否贴合，再导出数据。

## 2. MCP 在这个项目中的作用

MCP（Model Context Protocol，模型上下文协议）是 AI 客户端调用外部工具的一种标准接口。

在本项目中，MCP 不负责替代图像算法，也不负责凭空看懂所有图表。它负责把本地软件的能力暴露给 Codex 或其他支持 MCP 的客户端：

```text
用户的自然语言请求
        |
        v
Codex / 支持 MCP 的 AI 客户端
        |
        | MCP（stdio）
        v
本地 graph_digitizer.mcp_server
        |
        v
OpenCV / NumPy / Pillow 图像处理核心
        |
        v
CSV / JSON 数据
```

例如，配置成功后可以让 Codex 执行类似请求：

> 查看 `C:\data\figure.png` 的尺寸，使用给定的坐标标定提取红色曲线，重采样为 200 个点，并导出到 `C:\data\curve.csv`。

AI 负责理解请求、填写参数和调用工具；本地程序负责确定性地读取图片、匹配颜色、转换坐标和写文件。

## 3. 当前 MCP 工具

### `image_info`

读取图片的基本信息，并估计可能的前景曲线颜色。

输入：

```json
{
  "image_path": "C:\\data\\figure.png"
}
```

返回内容包括：图片绝对路径、宽度、高度、估计的 RGB 颜色。

### `extract_graph_data`

在用户提供坐标标定后提取曲线数据。

主要参数：

```json
{
  "image_path": "C:\\data\\figure.png",
  "calibration": {
    "x_pixel_min": 120,
    "x_pixel_max": 930,
    "y_pixel_top": 80,
    "y_pixel_bottom": 620,
    "x_data_min": 0,
    "x_data_max": 100,
    "y_data_min": 0,
    "y_data_max": 1,
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "color": [220, 50, 50],
  "tolerance": 70,
  "samples": 200,
  "roi": [120, 80, 930, 620],
  "output_csv": "C:\\data\\figure_curve.csv"
}
```

说明：

- `x_pixel_min` 和 `x_pixel_max` 是绘图区左、右边界的像素 X 坐标。
- `y_pixel_top` 和 `y_pixel_bottom` 是绘图区上、下边界的像素 Y 坐标。
- `x_data_*`、`y_data_*` 是对应坐标轴的真实数值范围。
- `x_scale`、`y_scale` 可以是 `linear` 或 `log`。
- `color` 是目标曲线颜色，顺序为 RGB。
- `tolerance` 越大，允许的颜色差异越大；过大可能把网格线或其他曲线一起识别。
- `samples` 是输出点数。
- `roi` 是可选的像素区域 `[left, top, right, bottom]`。
- 指定 `output_csv` 后，工具会直接写出 CSV，并在返回值中给出路径。

返回内容包括：标定参数、使用的颜色、点数和形如 `[{"x": ..., "y": ...}]` 的数据点。

### `export_graph_data`

把已经得到的数据点写成 CSV 或 JSON。

```json
{
  "points": [
    {"x": 0.0, "y": 0.25},
    {"x": 1.0, "y": 0.31}
  ],
  "output_path": "C:\\data\\curve.json",
  "format": "json"
}
```

`format` 支持 `csv` 和 `json`。

## 4. Windows 本地运行

项目目录：

```text
E:\codex_work\codex-test\graph_value_digitizer
```

安装依赖：

```powershell
cd E:\codex_work\codex-test\graph_value_digitizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

启动桌面界面：

```powershell
python run_gui.py
```

也可以直接运行项目中的 `start_gui.ps1`。

GUI 操作顺序：

1. 打开图片。
2. 按顺序点击绘图区的左下、右下、左上、右上四个角点。
3. 填写 X/Y 轴真实范围。
4. 选择线性或对数坐标。
5. 选择曲线 RGB 颜色，调整颜色容差。
6. 点击“提取曲线”。
7. 检查原图上的青色叠加线。
8. 确认后导出 CSV。

## 5. Codex MCP 配置

项目提供了 `codex_config.example.toml`。把其中两个路径替换成机器上的真实路径，然后加入 Codex CLI 配置：

```toml
[mcp_servers.graph_value_digitizer]
command = "E:\\codex_work\\codex-test\\graph_value_digitizer\\.venv\\Scripts\\python.exe"
args = ["-m", "graph_digitizer.mcp_server"]
cwd = "E:\\codex_work\\codex-test\\graph_value_digitizer"
```

MCP Server 使用 stdio，不需要手动占用端口。也可以手动检查：

```powershell
cd E:\codex_work\codex-test\graph_value_digitizer
python -m graph_digitizer.mcp_server
```

注意：不同 Codex、ChatGPT、Cursor 或其他客户端的 MCP 配置位置和字段名称可能不同，应以对应客户端的当前文档为准。OpenAI 官方 MCP 文档见：

<https://developers.openai.com/api/docs/mcp>

## 6. ChatGPT 与本地 MCP 的边界

把这份说明发给 ChatGPT，可以让 ChatGPT 理解项目架构、接口和下一步开发任务；但普通的云端 ChatGPT 对话不会因为读到了本说明，就自动获得你电脑上的文件访问权，也不会自动连接到本地 MCP Server。

要真正调用本地工具，必须满足以下条件：

- 当前 AI 客户端本身支持 MCP。
- 客户端允许启动本地 stdio Server，或允许连接一个已部署的 MCP Server。
- 你明确配置了项目的 Python 路径和工作目录。
- 目标图片路径对本地 Server 可读，输出目录可写。

因此，“给 ChatGPT 看说明”与“让 ChatGPT 实际调用电脑上的 MCP”是两件事。前者只需要这份文档；后者还需要在支持本地 MCP 的客户端中完成配置和权限授权。

## 7. 给 ChatGPT 的推荐提问模板

可以把下面这段和本说明一起发给 ChatGPT：

```text
请阅读《给ChatGPT的项目说明.md》。这是一个 Windows 二维曲线数字化项目，已经有 PySide6 GUI、NumPy/Pillow 图像核心和 stdio MCP Server。

请在不破坏现有功能的前提下，优先帮我完成以下任务：
1. 检查当前实现是否能正确处理我的样例图片；
2. 如果不能，说明是坐标标定、颜色分割、重采样还是 MCP 配置的问题；
3. 给出最小可验证的代码修改；
4. 保持 MCP 工具参数向后兼容；
5. 修改后运行现有测试，并补充针对新行为的测试。

当前阶段不要假设云端 ChatGPT 自动拥有本地文件权限。需要读取图片时，请明确告诉我应该在本地 MCP 客户端中执行什么配置或命令。
```

## 8. 当前已验证内容

当前项目已经验证：

- 核心坐标换算测试通过。
- 线性和对数坐标测试通过。
- 合成红色曲线提取测试通过。
- CSV/JSON 导出测试通过。
- MCP 工具直接调用测试通过。
- MCP stdio 握手和工具列表测试通过。
- PySide6 GUI 无窗口实例化和绘制检查通过。

运行测试：

```powershell
cd E:\codex_work\codex-test\graph_value_digitizer
python -m pytest -q
```

预期结果：`7 passed`。

## 9. 当前限制与后续路线

当前版本不是全自动的 GetData 商业级替代品，主要限制是：

- 需要用户手动标定绘图区和真实坐标范围。
- 当前主要针对单条颜色相对明确的曲线。
- 尚未实现坐标轴数字 OCR 自动标定。
- 尚未实现多曲线自动分离。
- 尚未实现表格 OCR、柱状图和复杂重叠曲线的专用算法。

推荐的后续开发顺序：

1. 增加 OCR 自动读取坐标轴刻度。
2. 增加颜色聚类和图例辅助的多曲线分离。
3. 增加散点图、柱状图和表格识别模式。
4. 增加 GUI 中的点删除、拖拽修正和局部重提取。
5. 使用 PyInstaller 打包成无需 Python 环境的 Windows 安装包。

## 10. 安全说明

MCP 工具可以读取本地图片并写入用户指定的 CSV/JSON 路径。配置到 AI 客户端时，只应授权必要的项目目录；不要把整个磁盘或包含敏感资料的目录开放给 Server。对任何写文件操作，都应先确认输出路径和文件内容。
