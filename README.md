# Graph Value Digitizer

一个面向 Windows 的二维图片曲线数字化 MVP，目标是替代手工从图中读取数值的重复工作，并通过本地 MCP Server 让支持 MCP 的 Codex 客户端调用识别能力。

## 已实现

- PNG、JPG、BMP、TIFF 图片加载
- 四点标定二维坐标区域：左下、右下、左上、右上
- 线性坐标和对数坐标
- 按 RGB 颜色和容差提取单条曲线
- 可重采样为指定点数
- 在原图上叠加提取曲线，便于人工核对
- CSV、JSON 导出
- MCP 工具：`image_info`、`extract_graph_data`、`export_graph_data`

## 安装

在 PowerShell 中运行：

```powershell
cd E:\codex_work\codex-test\graph_value_digitizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果 PowerShell 禁止执行虚拟环境脚本，可以直接使用 `.venv\Scripts\python.exe` 执行下面的命令。

## 启动桌面软件

```powershell
python run_gui.py
```

使用顺序：打开图片，按顺序点击绘图区四个角点，填写坐标实际范围，选择曲线颜色，点击“提取曲线”，确认叠加线后导出 CSV。

## 启动 MCP Server

MCP Server 使用 stdio，不需要监听端口：

```powershell
python -m graph_digitizer.mcp_server
```

将 `codex_config.example.toml` 中的 Python 路径和项目路径替换成实际路径，然后把这一段加入 Codex CLI 的配置文件。对于其他 MCP 客户端，可以参考 `mcp_config.example.json`。不同客户端的配置文件位置和外层字段可能不同，但核心配置是：使用项目虚拟环境的 Python，工作目录指向本项目，参数为 `-m graph_digitizer.mcp_server`。

### `extract_graph_data` 示例参数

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
  "output_csv": "C:\\data\\figure_curve.csv"
}
```

## 当前边界

这版优先保证可解释、可复核的二维单曲线提取。自动识别坐标轴文字、多曲线分离、表格 OCR、柱状图和复杂重叠曲线属于下一阶段；MCP 是调用层，不能替代这些图像算法。

## 测试

```powershell
python -m pytest
```
