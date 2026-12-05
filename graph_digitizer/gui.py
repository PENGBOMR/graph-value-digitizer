"""PySide6 desktop interface for the graph digitizer MVP (optional ``[gui]`` extra)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

from .core import AxisCalibration, extract_curve_points, load_image_rgb, write_points_csv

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

        def set_image(self, path: str | Path) -> None:
            self._pixmap = QPixmap(str(path))
            if self._pixmap.isNull():
                raise ValueError(f"Unable to open image: {path}")
            self._image_size = (self._pixmap.width(), self._pixmap.height())
            self.clear_points()
            self.update()

        def clear_points(self) -> None:
            self._calibration_points = []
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
            return float(x), float(y)

        def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt API)
            if event.button() == Qt.MouseButton.LeftButton:
                point = self.image_point_from_widget(event.position())
                if point is not None and len(self._calibration_points) < 4:
                    self._calibration_points.append(point)
                    self.point_added.emit(*point)
                    self.update()
            super().mousePressEvent(event)

        def calibration_points(self) -> list[tuple[float, float]]:
            return list(self._calibration_points)

        def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor("#20252b"))
            if self._pixmap is None:
                painter.setPen(QColor("#c9d1d9"))
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "打开图片开始")
                return
            scale = min((self.width() - 20) / self._pixmap.width(), (self.height() - 20) / self._pixmap.height())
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
                    self._draw_rect.left() + x * self._draw_rect.width() / self._image_size[0],
                    self._draw_rect.top() + y * self._draw_rect.height() / self._image_size[1],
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
                for x, y in zip(px, py):
                    current = widget_point(float(x), float(y))
                    if previous is not None:
                        painter.drawLine(previous, current)
                    previous = current

    class DigitizerWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Graph Value Digitizer")
            self.resize(1180, 760)
            self.image_path: Path | None = None
            self.image_rgb: np.ndarray | None = None
            self.points: list[dict[str, float]] = []
            self.color = (220, 50, 50)

            self.canvas = ImageCanvas()
            self.canvas.point_added.connect(self._on_point_added)
            self.point_label = QLabel("标定点：0/4")
            self.status_label = QLabel("准备就绪")

            open_button = QPushButton("打开图片")
            open_button.clicked.connect(self.open_image)
            reset_button = QPushButton("清除标定")
            reset_button.clicked.connect(self.reset_calibration)
            color_button = QPushButton("选择曲线颜色")
            color_button.clicked.connect(self.choose_color)
            run_button = QPushButton("提取曲线")
            run_button.clicked.connect(self.extract)
            export_button = QPushButton("导出 CSV")
            export_button.clicked.connect(self.export_csv)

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

            form = QFormLayout()
            form.addRow("X 最小值", self.x_min)
            form.addRow("X 最大值", self.x_max)
            form.addRow("Y 最小值", self.y_min)
            form.addRow("Y 最大值", self.y_max)
            form.addRow("X 坐标", self.x_scale)
            form.addRow("Y 坐标", self.y_scale)
            form.addRow("颜色容差", self.tolerance)
            form.addRow("采样点数", self.samples)

            panel = QVBoxLayout()
            panel.addWidget(open_button)
            panel.addWidget(QLabel("按顺序点击：左下、右下、左上、右上"))
            panel.addWidget(self.point_label)
            panel.addWidget(reset_button)
            panel.addLayout(form)
            panel.addWidget(color_button)
            panel.addWidget(run_button)
            panel.addWidget(export_button)
            panel.addStretch(1)
            panel.addWidget(self.status_label)

            root = QWidget()
            layout = QHBoxLayout(root)
            layout.addWidget(self.canvas, 1)
            side = QWidget()
            side.setLayout(panel)
            side.setFixedWidth(290)
            layout.addWidget(side)
            self.setCentralWidget(root)

        @staticmethod
        def _number_box(value: float) -> QDoubleSpinBox:
            box = QDoubleSpinBox()
            box.setRange(-1e15, 1e15)
            box.setDecimals(8)
            box.setValue(value)
            return box

        def _on_point_added(self, x: float, y: float) -> None:
            self.point_label.setText(f"标定点：{len(self.canvas.calibration_points())}/4 ({x:.1f}, {y:.1f})")

        def open_image(self) -> None:
            filename, _ = QFileDialog.getOpenFileName(
                self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
            )
            if not filename:
                return
            try:
                self.image_rgb = load_image_rgb(filename)
                self.canvas.set_image(filename)
                self.image_path = Path(filename)
                self.status_label.setText(f"已打开：{self.image_path.name}")
            except Exception as exc:  # pragma: no cover - GUI error path
                QMessageBox.critical(self, "打开失败", str(exc))

        def reset_calibration(self) -> None:
            self.canvas.clear_points()
            self.points = []
            self.point_label.setText("标定点：0/4")
            self.status_label.setText("已清除")

        def choose_color(self) -> None:
            selected = QColorDialog.getColor(QColor(*self.color), self, "选择曲线颜色")
            if selected.isValid():
                self.color = (selected.red(), selected.green(), selected.blue())
                self.status_label.setText(f"曲线颜色：{self.color}")

        def _make_calibration(self) -> AxisCalibration:
            points = self.canvas.calibration_points()
            if len(points) != 4:
                raise ValueError("请先按顺序点击四个坐标区域角点")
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
                self.canvas.set_data_points(self.points, calibration)
                self.status_label.setText(f"提取完成：{len(self.points)} 个点")
            except Exception as exc:  # pragma: no cover - GUI error path
                QMessageBox.critical(self, "提取失败", str(exc))

        def export_csv(self) -> None:
            if not self.points:
                QMessageBox.information(self, "没有数据", "请先提取曲线")
                return
            filename, _ = QFileDialog.getSaveFileName(self, "导出 CSV", "curve_data.csv", "CSV (*.csv)")
            if filename:
                write_points_csv(self.points, filename)
                self.status_label.setText(f"已导出：{Path(filename).name}")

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
