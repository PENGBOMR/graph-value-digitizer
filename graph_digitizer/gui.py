"""PySide6 desktop interface for the graph digitizer MVP (optional ``[gui]`` extra)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

from .core import AxisCalibration, extract_curve_points, load_image_rgb, write_points_csv

_DESKTOP_STYLE = """
.QWidget#root {background:#f2f6f4;color:#19352e}
QWidget#sidebar{background:#ffffff;border:1px solid #d5e3de;border-radius:12px}
QLabel{color:#293f3a;font-size:13px}
QLabel#title {font-size:18px;color:#153d34;font-weight:600}
QLabel#hint {font-size:12px;color:#536964}
QLabel#progress {font-weight:600;color:#0a6652}
QLabel#status {font-size:12px;color:#215f50;background:#e9f5ee;padding:10px;border-radius:8px}
QPushButton{background:#ffffff;color:#25473d;border:1px solid #cadbd3;border-radius:6px;min-height:22px;padding:5px 8px;font-size:13px;font-weight:500}
QPushButton:hover{background:#eaf6f0;border-color:#52917d}
QPushButton:pressed{background:#daeee5}
QPushButton:disabled{color:#7c9089;background:#f4f7f6;border-color:#e3ebe7}
QPushButton#extract{background:#096852;color:white;border-color:#096852;font-weight:600}
QPushButton#extract:hover{background:#054c3c}
QPushButton#extract:disabled{background:#97b9b0;border-color:#97b9b0}
QSpinBox,QDoubleSpinBox,QComboBox{padding:4px 7px;min-height:19px;border-radius:5px;border:1px solid #cfddd8;color:#183c33;background:white}
QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus,QPushButton:focus{border-color:#08735a}
QComboBox QAbstractItemView{background:white;color:#163f34;selection-background-color:#e5f4ed;selection-color:#105541}
"""

_PYSIDE6_INSTALL_HINT = (
    "PySide6 is required for the optional desktop GUI. "
    'Install GUI dependencies with: pip install -e ".[gui]" '
    '(or: pip install "graph-value-digitizer[gui]").'
)

_CACHED_CLASSES: tuple[Any, Any, Any] | None = None
_CACHED_QT_KEY: tuple[Any, Any] | None = None


def _import_pyside6() -> dict[str, Any]:
    """Lazily import PySide6 classes or raise a clear ImportError with install hint."""
    try:
        from PySide6.QtCore import QPointF, QRectF, Qt, Signal
        from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
        from PySide6.QtWidgets import (
            QApplication,
            QColorDialog,
            QComboBox,
            QDoubleSpinBox,
            QFileDialog,
            QFormLayout,
            QHBoxLayout,
            QLabel,
            QMainWindow,
            QMessageBox,
            QPushButton,
            QSpinBox,
            QVBoxLayout,
            QWidget,
        )
    except ImportError as exc:
        raise ImportError(_PYSIDE6_INSTALL_HINT) from exc

    return {
        "QPointF": QPointF,
        "QRectF": QRectF,
        "Qt": Qt,
        "Signal": Signal,
        "QColor": QColor,
        "QImage": QImage,
        "QPainter": QPainter,
        "QPen": QPen,
        "QPixmap": QPixmap,
        "QApplication": QApplication,
        "QColorDialog": QColorDialog,
        "QComboBox": QComboBox,
        "QDoubleSpinBox": QDoubleSpinBox,
        "QFileDialog": QFileDialog,
        "QFormLayout": QFormLayout,
        "QHBoxLayout": QHBoxLayout,
        "QLabel": QLabel,
        "QMainWindow": QMainWindow,
        "QMessageBox": QMessageBox,
        "QPushButton": QPushButton,
        "QSpinBox": QSpinBox,
        "QVBoxLayout": QVBoxLayout,
        "QWidget": QWidget,
    }


def _load_gui_classes() -> tuple[Any, Any, Any]:
    """Return ``(QApplication, ImageCanvas, DigitizerWindow)`` after verifying PySide6."""
    global _CACHED_CLASSES, _CACHED_QT_KEY

    qt = _import_pyside6()
    QPointF = qt["QPointF"]
    QRectF = qt["QRectF"]
    Qt = qt["Qt"]
    Signal = qt["Signal"]
    QColor = qt["QColor"]
    QImage = qt["QImage"]
    QPainter = qt["QPainter"]
    QPen = qt["QPen"]
    QPixmap = qt["QPixmap"]
    QApplication = qt["QApplication"]
    QColorDialog = qt["QColorDialog"]
    QComboBox = qt["QComboBox"]
    QDoubleSpinBox = qt["QDoubleSpinBox"]
    QFileDialog = qt["QFileDialog"]
    QFormLayout = qt["QFormLayout"]
    QHBoxLayout = qt["QHBoxLayout"]
    QLabel = qt["QLabel"]
    QMainWindow = qt["QMainWindow"]
    QMessageBox = qt["QMessageBox"]
    QPushButton = qt["QPushButton"]
    QSpinBox = qt["QSpinBox"]
    QVBoxLayout = qt["QVBoxLayout"]
    QWidget = qt["QWidget"]

    qt_key = (QWidget, QMainWindow)
    if _CACHED_CLASSES is not None and _CACHED_QT_KEY == qt_key:
        return _CACHED_CLASSES

    class ImageCanvas(QWidget):
        point_added = Signal(float, float)

        def __init__(self) -> None:
            super().__init__()
            self.setMinimumSize(720, 520)
            self.setMouseTracking(True)
            self._pixmap: QPixmap | None = None
            self._image_size = (0, 0)
            self._draw_rect = QRectF()
            self._calibration_points: list[tuple[float, float]] = []
            self._data_points: list[dict[str, float]] = []
            self._calibration: AxisCalibration | None = None

        def set_image(self, path: str | Path, rgb: np.ndarray | None = None) -> None:
            # Use the same decoded pixels as extraction, even for a transparent PNG.
            pixels = np.ascontiguousarray(load_image_rgb(path) if rgb is None else rgb)
            h, w = pixels.shape[:2]
            image = QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGB888)
            pixmap = QPixmap.fromImage(image.copy())
            if pixmap.isNull():
                raise ValueError(f"Unable to open image: {path}")
            self._pixmap = pixmap
            self._image_size = (w, h)
            self._draw_rect = QRectF()
            self.clear_points()
            self.update()

        def clear_points(self) -> None:
            self._calibration_points = []
            self.clear_data()

        def clear_data(self) -> None:
            self._data_points = []
            self._calibration = None
            self.update()

        def set_data_points(self, points: list[dict[str, float]], calibration: AxisCalibration) -> None:
            self._data_points = points
            self._calibration = calibration
            self.update()

        def image_point_from_widget(self, position: QPointF) -> tuple[float, float] | None:
            if self._pixmap is None or self._draw_rect.isEmpty():
                return None
            if not self._draw_rect.contains(position):
                return None
            x = (position.x() - self._draw_rect.left()) * self._image_size[0] / self._draw_rect.width()
            y = (position.y() - self._draw_rect.top()) * self._image_size[1] / self._draw_rect.height()
            return (
                float(min(self._image_size[0] - 1, max(0, x - 0.5))),
                float(min(self._image_size[1] - 1, max(0, y - 0.5))),
            )

        def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt API)
            if event.button() == Qt.MouseButton.LeftButton:
                point = self.image_point_from_widget(event.position())
                if point is not None and len(self._calibration_points) < 4:
                    self._calibration_points.append(point)
                    self.point_added.emit(*point)
                    self.update()
            super().mousePressEvent(event)

        def undo_point(self) -> None:
            if self._calibration_points:
                self._calibration_points.pop()
                self.clear_data()

        def calibration_points(self) -> list[tuple[float, float]]:
            return list(self._calibration_points)

        def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor("#20252b"))
            if self._pixmap is None:
                painter.setPen(QColor("#c9d1d9"))
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "打开图片开始")
                return
            scale = min(
                (self.width() - 20) / self._pixmap.width(), (self.height() - 20) / self._pixmap.height()
            )
            scale = max(0.01, scale)
            draw_size = self._pixmap.size() * scale
            self._draw_rect = QRectF(
                (self.width() - draw_size.width()) / 2,
                (self.height() - draw_size.height()) / 2,
                draw_size.width(),
                draw_size.height(),
            )
            painter.drawPixmap(self._draw_rect, self._pixmap, QRectF(self._pixmap.rect()))

            def widget_point(x: float, y: float) -> QPointF:
                return QPointF(
                    self._draw_rect.left() + (x + 0.5) * self._draw_rect.width() / self._image_size[0],
                    self._draw_rect.top() + (y + 0.5) * self._draw_rect.height() / self._image_size[1],
                )

            painter.setPen(QPen(QColor("#ffd166"), 2))
            for index, (x, y) in enumerate(self._calibration_points, start=1):
                point = widget_point(x, y)
                painter.drawEllipse(point, 5, 5)
                painter.drawText(point + QPointF(7, -7), str(index))

            if self._data_points and self._calibration is not None:
                x_data = np.asarray([point["x"] for point in self._data_points])
                y_data = np.asarray([point["y"] for point in self._data_points])
                px, py = self._calibration.data_to_pixel(x_data, y_data)
                painter.setPen(QPen(QColor("#00e5ff"), 2))
                previous: QPointF | None = None
                prior_segment = None
                for row, x, y in zip(self._data_points, px, py):
                    current = widget_point(float(x), float(y))
                    segment = row.get("segment_id", 1)
                    if previous is not None and prior_segment == segment:
                        painter.drawLine(previous, current)
                    else:
                        painter.drawPoint(current)
                    previous = current
                    prior_segment = segment

    class DigitizerWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Graph Value Digitizer")
            self.resize(1220, 805)
            self.setStyleSheet(_DESKTOP_STYLE)
            self.image_path: Path | None = None
            self.image_rgb: np.ndarray | None = None
            self.points: list[dict[str, float]] = []
            self.color = (220, 50, 50)

            self.canvas = ImageCanvas()
            self.canvas.point_added.connect(self._on_point_added)
            self.point_label = QLabel("标定点：0/4")
            self.status_label = QLabel("打开图像，在左侧画布上标出绘图区四角。")
            self.status_label.setObjectName("status")
            self.status_label.setTextFormat(Qt.TextFormat.PlainText)
            self.status_label.setWordWrap(True)
            self.point_label.setObjectName("progress")
            self.source_label = QLabel("尚未选择图片")
            self.source_label.setObjectName("hint")
            self.source_label.setTextFormat(Qt.TextFormat.PlainText)
            self.source_label.setWordWrap(True)

            open_button = QPushButton("打开图片")
            open_button.clicked.connect(self.open_image)
            open_button.setShortcut("Ctrl+O")
            self.picker_button = QPushButton("另存点选页")
            self.picker_button.setEnabled(False)
            self.picker_button.clicked.connect(self.save_picker)
            undo_button = QPushButton("撤销一点")
            undo_button.clicked.connect(self.undo_calibration)
            undo_button.setShortcut("Ctrl+Z")
            reset_button = QPushButton("清除标定")
            reset_button.clicked.connect(self.reset_calibration)
            color_button = QPushButton("选择曲线颜色")
            color_button.clicked.connect(self.choose_color)
            run_button = QPushButton("提取曲线")
            run_button.clicked.connect(self.extract)
            run_button.setObjectName("extract")
            self.run_button = run_button
            self.run_button.setEnabled(False)
            export_button = QPushButton("导出 CSV")
            export_button.clicked.connect(self.export_csv)
            self.export_button = export_button
            self.export_button.setEnabled(False)
            self.export_button.setShortcut("Ctrl+S")
            self.overlay_button = QPushButton("保存复核图")
            self.overlay_button.clicked.connect(self.export_overlay)
            self.overlay_button.setEnabled(False)
            self.color_swatch = QLabel()
            self.color_swatch.setFixedSize(34, 32)
            self._refresh_color()

            self.x_min = self._number_box(0)
            self.x_max = self._number_box(100)
            self.y_min = self._number_box(0)
            self.y_max = self._number_box(100)
            self.tolerance = QSpinBox()
            self.tolerance.setRange(1, 442)
            self.tolerance.setValue(70)
            self.samples = QSpinBox()
            self.samples.setRange(2, 10000)
            self.samples.setValue(200)
            self.x_scale = QComboBox()
            self.x_scale.addItems(["linear", "log"])
            self.y_scale = QComboBox()
            self.y_scale.addItems(["linear", "log"])

            for field in (self.x_min, self.x_max, self.y_min, self.y_max, self.tolerance, self.samples):
                field.valueChanged.connect(self._invalidate_results)
            for scale_box in (self.x_scale, self.y_scale):
                scale_box.currentTextChanged.connect(self._invalidate_results)

            form = QFormLayout()
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(6)
            form.addRow("X 左端值", self.x_min)
            form.addRow("X 右端值", self.x_max)
            form.addRow("Y 下端值", self.y_min)
            form.addRow("Y 上端值", self.y_max)
            form.addRow("X 坐标", self.x_scale)
            form.addRow("Y 坐标", self.y_scale)
            form.addRow("颜色容差", self.tolerance)
            form.addRow("采样点数", self.samples)

            panel = QVBoxLayout()
            panel.setContentsMargins(19, 16, 19, 16)
            panel.setSpacing(9)

            def pair(first, second):
                row = QHBoxLayout()
                row.setSpacing(8)
                row.addWidget(first)
                row.addWidget(second)
                panel.addLayout(row)

            heading = QLabel("单曲线读数")
            heading.setObjectName("title")
            panel.addWidget(heading)
            panel.addWidget(self.source_label)
            pair(open_button, self.picker_button)
            guide = QLabel("按顺序点击左下、右下、左上、右上四个角。")
            guide.setObjectName("hint")
            guide.setWordWrap(True)
            panel.addWidget(guide)
            panel.addWidget(self.point_label)
            pair(undo_button, reset_button)
            panel.addLayout(form)
            pair(self.color_swatch, color_button)
            panel.addWidget(run_button)
            pair(export_button, self.overlay_button)
            panel.addStretch(1)
            panel.addWidget(self.status_label)

            root = QWidget()
            root.setObjectName("root")
            layout = QHBoxLayout(root)
            layout.setContentsMargins(14, 14, 14, 14)
            layout.setSpacing(14)
            layout.addWidget(self.canvas, 1)
            side = QWidget()
            side.setObjectName("sidebar")
            side.setLayout(panel)
            side.setFixedWidth(326)
            layout.addWidget(side)
            self.setCentralWidget(root)

        @staticmethod
        def _number_box(value: float) -> QDoubleSpinBox:
            box = QDoubleSpinBox()
            box.setRange(-1e15, 1e15)
            box.setDecimals(8)
            box.setValue(value)
            return box

        def _invalidate_results(self, *_: Any) -> None:
            if self.points:
                self.status_label.setText("设置已改变，请重新提取曲线")
            self.points = []
            self.canvas.clear_data()
            self.export_button.setEnabled(False)
            self.overlay_button.setEnabled(False)

        def _refresh_color(self):
            r, g, b = self.color
            self.color_swatch.setStyleSheet(
                f"background:rgb({r},{g},{b});border-radius:6px;border:1px solid #cddbd5;"
            )
            self.color_swatch.setToolTip(f"RGB {r}, {g}, {b}")

        def _on_point_added(self, x: float, y: float) -> None:
            count = len(self.canvas.calibration_points())
            self.point_label.setText(f"标定点：{count}/4 ({x:.1f}, {y:.1f})")
            self.run_button.setEnabled(count == 4)
            self.status_label.setText(
                "核对四个端值和曲线颜色，然后提取。" if count == 4 else "继续点击下一角。"
            )

        def undo_calibration(self) -> None:
            if not self.canvas.calibration_points():
                self.status_label.setText("还没有可撤销的标定点。")
                return
            self._invalidate_results()
            self.canvas.undo_point()
            self.run_button.setEnabled(False)
            self.point_label.setText(f"标定点：{len(self.canvas.calibration_points())}/4")
            self.status_label.setText("已撤销一个标定点。" if self.image_path else "请先打开图片。")

        def open_image(self) -> None:
            filename, _ = QFileDialog.getOpenFileName(
                self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
            )
            if not filename:
                return
            self._invalidate_results()
            try:
                pixels = load_image_rgb(filename)
                self.canvas.set_image(filename, pixels)
                self.image_rgb = pixels
                self.image_path = Path(filename).resolve()
                self.point_label.setText("标定点：0/4")
                self.source_label.setText(self.image_path.name)
                self.source_label.setToolTip(str(self.image_path))
                self.run_button.setEnabled(False)
                self.picker_button.setEnabled(True)
                self.status_label.setText(f"原图 {pixels.shape[1]} × {pixels.shape[0]} 像素。请标出四角。")
            except Exception as exc:  # pragma: no cover - GUI error path
                self.status_label.setText("打开失败，已清除上次读数")
                QMessageBox.critical(self, "打开失败", str(exc))

        def reset_calibration(self) -> None:
            self._invalidate_results()
            self.canvas.clear_points()
            self.run_button.setEnabled(False)
            self.point_label.setText("标定点：0/4")
            self.status_label.setText("已清除")

        def choose_color(self) -> None:
            selected = QColorDialog.getColor(QColor(*self.color), self, "选择曲线颜色")
            if selected.isValid():
                self._invalidate_results()
                self.color = (selected.red(), selected.green(), selected.blue())
                self._refresh_color()
                self.status_label.setText(f"已选择 RGB {self.color}。请重新提取。")

        def _make_calibration(self) -> AxisCalibration:
            points = self.canvas.calibration_points()
            if len(points) != 4:
                raise ValueError("请先按顺序点击四个坐标区域角点")
            bl, br, tl, tr = points
            if not (bl[0] < br[0] and tl[0] < tr[0] and tl[1] < bl[1] and tr[1] < br[1]):
                raise ValueError("角点顺序不正确。请按左下、右下、左上、右上的顺序重新标定。")
            left = (points[0][0] + points[2][0]) / 2
            right = (points[1][0] + points[3][0]) / 2
            bottom = (points[0][1] + points[1][1]) / 2
            top = (points[2][1] + points[3][1]) / 2
            return AxisCalibration(
                left,
                right,
                top,
                bottom,
                self.x_min.value(),
                self.x_max.value(),
                self.y_min.value(),
                self.y_max.value(),
                self.x_scale.currentText(),
                self.y_scale.currentText(),
            )

        def extract(self) -> None:
            if self.image_rgb is None:
                QMessageBox.warning(self, "缺少图片", "请先打开图片")
                return
            self._invalidate_results()
            try:
                calibration = self._make_calibration()
                self.points = extract_curve_points(
                    self.image_rgb,
                    calibration,
                    color=self.color,
                    tolerance=self.tolerance.value(),
                    roi=[
                        calibration.x_pixel_min,
                        calibration.y_pixel_top,
                        calibration.x_pixel_max,
                        calibration.y_pixel_bottom,
                    ],
                    samples=self.samples.value(),
                )
                if not self.points:
                    self.status_label.setText("没有匹配的曲线，请核对颜色和标定范围")
                    return
                self.canvas.set_data_points(self.points, calibration)
                self.export_button.setEnabled(True)
                self.overlay_button.setEnabled(True)
                segments = len({p.get("segment_id", 1) for p in self.points})
                bl, br, tl, tr = self.canvas.calibration_points()
                offset = (
                    max(abs(bl[0] - tl[0]), abs(br[0] - tr[0]), abs(bl[1] - br[1]), abs(tl[1] - tr[1])) / 2
                )
                note = (
                    f"角点与矩形边线相差 {offset:.1f} 像素，请重新核对四角。"
                    if offset > 2
                    else "请检查原图。"
                )
                self.status_label.setText(f"提取了 {len(self.points)} 个点，共 {segments} 段。" + note)
            except Exception as exc:  # pragma: no cover - GUI error path
                self._invalidate_results()
                self.status_label.setText("提取失败，已清除上次读数")
                QMessageBox.critical(self, "提取失败", str(exc))

        def _save_destination(self, title, suffix, default):
            filename, _ = QFileDialog.getSaveFileName(self, title, default, f"{suffix.upper()} (*.{suffix})")
            if not filename:
                return None
            name = Path(filename)
            if not name.suffix:
                name = name.with_suffix("." + suffix)
                # The native save dialog approved only the path without a suffix.
                if name.exists():
                    raise ValueError(f"{name.name} 已存在，请另选文件名。")
            if name.suffix.lower() != "." + suffix:
                raise ValueError(f"请使用 .{suffix} 文件名。")
            dest = name.resolve()
            if self.image_path is not None and (
                dest == self.image_path
                or (dest.exists() and self.image_path.exists() and dest.samefile(self.image_path))
            ):
                raise ValueError("输出文件不能覆盖原图，请另选文件名。")
            return dest

        def save_picker(self):
            if self.image_path is None or self.image_rgb is None:
                return
            from .picker import write_picker

            try:
                dest = self._save_destination("另存点选页", "html", "pick.html")
                if dest:
                    write_picker(self.image_path, self.image_rgb, dest)
                    self.status_label.setText("已保存点选页。可在浏览器中打开，标记散点或区间。")
            except (ValueError, OSError) as exc:
                QMessageBox.critical(self, "保存失败", str(exc))

        def export_overlay(self):
            if not self.points or self.image_rgb is None:
                return
            from .extractors import render_verification_overlay

            try:
                dest = self._save_destination("保存复核图", "png", "curve_check.png")
                if dest:
                    render_verification_overlay(
                        self.image_rgb, self._make_calibration(), dest, curves=self.points
                    )
                    self.status_label.setText(f"复核图已保存到 {dest.name}")
            except (ValueError, OSError) as exc:
                QMessageBox.critical(self, "保存失败", str(exc))

        def export_csv(self) -> None:
            if not self.points:
                QMessageBox.information(self, "没有数据", "请先提取曲线")
                return
            try:
                dest = self._save_destination("导出 CSV", "csv", "curve_data.csv")
                if dest:
                    write_points_csv(self.points, dest)
                    self.status_label.setText(f"已导出 {dest.name}")
            except (ValueError, OSError) as exc:
                QMessageBox.critical(self, "导出失败", str(exc))

    _CACHED_CLASSES = (QApplication, ImageCanvas, DigitizerWindow)
    _CACHED_QT_KEY = qt_key
    return _CACHED_CLASSES


def __getattr__(name: str) -> Any:
    if name == "ImageCanvas":
        return _load_gui_classes()[1]
    if name == "DigitizerWindow":
        return _load_gui_classes()[2]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main() -> int:
    q_application, _, digitizer_window = _load_gui_classes()
    app = q_application(sys.argv)
    window = digitizer_window()
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
