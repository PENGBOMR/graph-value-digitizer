"""Exercise the optional Qt UI with real widgets and synthetic images, without a display server.

Run with python -B tests/check_desktop.py in an environment with the gui extra.
Only native file/color dialogs and modal notifications are substituted.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QColorDialog, QFileDialog, QMessageBox, QPushButton

from graph_digitizer.gui import _load_gui_classes


def run(folder):
    rgb = np.full((150, 200, 3), 255, dtype=np.uint8)
    rgb[50:54, 22:180] = [220, 50, 50]
    continuous = folder / "完整曲线.png"
    Image.fromarray(rgb).save(continuous)
    rgb[:, 80:126] = 255
    broken = folder / "断线.png"
    Image.fromarray(rgb).save(broken)
    source_bytes = broken.read_bytes()

    Application, _, Window = _load_gui_classes()
    app = Application([])
    # Windows' offscreen plugin can start with an empty font database.
    if os.name == "nt" and not QFontDatabase.families():
        for name in ("msyh.ttc", "msyhbd.ttc"):
            font = Path(os.environ["WINDIR"]) / "Fonts" / name
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
        if "Microsoft YaHei" in QFontDatabase.families():
            app.setFont(QFont("Microsoft YaHei", 10))
    w = Window()
    w.show()
    app.processEvents()

    def click(text):
        button = next(b for b in w.findChildren(QPushButton) if b.text() == text)
        assert button.isEnabled(), text
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        app.processEvents()

    def open_file(f):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(f), "")):
            click("打开图片")

    def export(text, dest):
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
            click(text)

    def mark(x, y):
        box = w.canvas._draw_rect
        pt = QPoint(
            round(box.left() + (x + 0.5) * box.width() / 200),
            round(box.top() + (y + 0.5) * box.height() / 150),
        )
        QTest.mouseClick(w.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
        app.processEvents()

    def four_corners():
        assert not w.run_button.isEnabled()
        for x, y in [(20, 130), (180, 130), (20, 10), (180, 10)]:
            mark(x, y)
        assert w.run_button.isEnabled()
        assert len(w.canvas.calibration_points()) == 4

    def stale_blocked():
        assert not w.points and not w.canvas._data_points
        assert not w.export_button.isEnabled() and not w.overlay_button.isEnabled()

    with patch.object(QMessageBox, "critical") as error, patch.object(QMessageBox, "information") as info:
        stale_blocked()
        open_file(broken)
        four_corners()
        click("提取曲线")
        n = len(w.points)
        assert 0 < n < 200
        assert not any(40 < r["x"] < 60 for r in w.points)
        assert {p["segment_id"] for p in w.points} == {1, 2}
        assert w.export_button.isEnabled() and w.overlay_button.isEnabled()
        # In the widget itself, no cyan line may cross the missing region.
        visible = w.canvas.grab().toImage()
        box = w.canvas._draw_rect
        x = round(box.left() + box.width() / 2)
        assert all(
            visible.pixelColor(x, k) == QColor("white")
            for k in range(round(box.top()) + 1, round(box.bottom()) - 1)
        )
        table = folder / "curve.csv"
        export("导出 CSV", table)
        with table.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == n and {r["segment_id"] for r in rows} == {"1", "2"}
        overlay = folder / "check.png"
        export("保存复核图", overlay)
        with Image.open(overlay) as chart:
            assert chart.size == (200, 150) and np.asarray(chart)[50:55, 96:105, :].min() == 255
        picker = folder / "interactive.html"
        export("另存点选页", picker)
        assert "PickMath" in picker.read_text("utf8")
        assert not error.called
        occupied = folder / "occupied.csv"
        occupied.write_text("existing", encoding="utf8")
        export("导出 CSV", folder / "occupied")
        assert error.called and occupied.read_text("utf8") == "existing"
        error.reset_mock()
        export("保存复核图", broken)
        assert error.called and broken.read_bytes() == source_bytes
        error.reset_mock()

        click("撤销一点")
        stale_blocked()
        assert len(w.canvas.calibration_points()) == 3 and not w.run_button.isEnabled()
        mark(180, 10)
        click("提取曲线")
        assert len(w.points) == n
        open_file(continuous)
        stale_blocked()
        assert "0/4" in w.point_label.text() and not w.canvas.calibration_points()
        with patch.object(QFileDialog, "getSaveFileName") as dialog:
            w.export_csv()
            assert info.called and not dialog.called

        four_corners()
        click("提取曲线")
        assert len(w.points) == 200 and not error.called
        second = folder / "continuous.csv"
        export("导出 CSV", second)
        assert second.read_text(encoding="utf8").splitlines()[0] == "x,y"
        for field, value in [(w.samples, 90), (w.x_min, 1), (w.y_max, 120), (w.tolerance, 40)]:
            field.setValue(value)
            stale_blocked()
            click("提取曲线")
            assert len(w.points) == 90
        w.x_scale.setCurrentText("log")
        stale_blocked()
        click("提取曲线")
        assert len(w.points) == 90
        w.x_min.setValue(0)
        click("提取曲线")
        stale_blocked()
        assert error.called
        error.reset_mock()
        w.x_scale.setCurrentText("linear")
        click("提取曲线")
        assert len(w.points) == 90
        with patch.object(QColorDialog, "getColor", return_value=QColor(0, 140, 225)):
            click("选择曲线颜色")
        stale_blocked()
        click("提取曲线")
        stale_blocked()
        assert "没有匹配" in w.status_label.text()
        click("清除标定")
        assert not w.run_button.isEnabled() and not w.canvas.calibration_points()
        assert not error.called
        for xy in [(20, 10), (180, 10), (20, 130), (180, 130)]:
            mark(*xy)
        click("提取曲线")
        assert error.called
        error.reset_mock()
        stale_blocked()
        open_file(folder / "does-not-exist.png")
        assert error.called
        stale_blocked()
    w.close()
    app.quit()
    print(
        f"Qt offscreen OK. Segmented {n} rows, 0 rows in blank band. Tested reload, edit, undo, invalid scale, color, CSV, overlay and picker."
    )


if __name__ == "__main__":
    with TemporaryDirectory(prefix="digitizer-qt-") as tmp:
        run(Path(tmp))
