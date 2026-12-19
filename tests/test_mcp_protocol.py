import os
from pathlib import Path
import sys

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def _check_stdio_server() -> list[str]:
    project_root = Path(__file__).resolve().parents[1]
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "graph_digitizer.mcp_server"],
        cwd=str(project_root),
        env=os.environ.copy(),
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            return [tool.name for tool in tools.tools]


def test_mcp_stdio_protocol() -> None:
    names = anyio.run(_check_stdio_server)
    expected_v1 = {"image_info", "extract_graph_data", "export_graph_data"}
    expected_v2 = {
        "pdf_inspect_figures",
        "pdf_crop_panel",
        "pdf_extract_vector_plot",
        "chart_calibration_view",
        "chart_zoom_region",
        "extract_chart_series",
        "digitize_agent_points",
    }
    assert expected_v1.issubset(set(names))
    assert expected_v2.issubset(set(names))
    assert {"digitize_agent_intervals", "digitize_batch"}.issubset(names)
    assert {"verify_digitization_run", "extract_heatmap", "compare_digitized_readings"}.issubset(names)
