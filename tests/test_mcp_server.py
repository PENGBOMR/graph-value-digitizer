import numpy as np
from PIL import Image

from graph_digitizer.mcp_server import extract_graph_data, image_info


def test_mcp_tools_call_core(tmp_path) -> None:
    image = np.full((40, 50, 3), 255, dtype=np.uint8)
    image[20:23, 5:46] = [220, 20, 20]
    path = tmp_path / "plot.png"
    Image.fromarray(image).save(path)
    info = image_info(str(path))
    assert info["width"] == 50
    result = extract_graph_data(
        str(path),
        {
            "x_pixel_min": 5,
            "x_pixel_max": 45,
            "y_pixel_top": 5,
            "y_pixel_bottom": 35,
            "x_data_min": 0,
            "x_data_max": 10,
            "y_data_min": 0,
            "y_data_max": 1,
        },
        color=[220, 20, 20],
        tolerance=5,
        samples=5,
    )
    assert result["point_count"] == 5
    assert result["points"][0]["x"] == 0
