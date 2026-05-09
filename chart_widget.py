# chart_widget.py
"""Single-Y-axis dual-line speed chart for the motor HMI.

Lines:
  - actual rpm (solid)
  - setpoint rpm (dashed)
"""
from collections import deque

from PyQt5.QtCore import Qt, QRect, QRectF
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                              QVBoxLayout, QWidget)
from qfluentwidgets import (CaptionLabel, CheckBox, FluentIcon as FIF,
                             StrongBodyLabel, ToolButton, isDarkTheme)

_ACTUAL_HEX = "#60a5fa"   # blue
_SET_HEX    = "#c084fc"   # purple


def _fmt_rpm(val: float) -> str:
    if abs(val) >= 1000:
        return f"{val/1000:.1f}k"
    return str(int(val))


class _ChartCanvas(QWidget):
    _LM = 56
    _RM = 12
    _TM = 16
    _BM = 28
    _TICKS = 4

    def __init__(self, chart: "SpeedChart", parent=None):
        super().__init__(parent)
        self._c = chart
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, _ev):
        dark = isDarkTheme()
        bg = QColor(22, 22, 38) if dark else QColor(247, 247, 252)
        grid_c = QColor(48, 48, 75) if dark else QColor(215, 215, 230)
        axis_c = QColor(148, 186, 252) if dark else QColor(59, 130, 246)
        tick_c = QColor(110, 110, 155) if dark else QColor(140, 140, 170)

        W, H = self.width(), self.height()
        lm, rm, tm, bm = self._LM, self._RM, self._TM, self._BM
        pw = W - lm - rm
        ph = H - tm - bm
        px, py = lm, tm

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        painter.fillRect(self.rect(), bg)
        border = QColor(55, 55, 85) if dark else QColor(200, 200, 220)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 6, 6)

        font8 = QFont("Consolas", 8)
        painter.setFont(font8)

        c = self._c
        y_min, y_max = c._y_min, c._y_max
        span = max(y_max - y_min, 1.0)

        # Horizontal grid + Y ticks (with 0 line emphasized when range covers it)
        for i in range(self._TICKS + 1):
            frac = i / self._TICKS
            y = int(py + ph * (1.0 - frac))
            painter.setPen(QPen(grid_c, 1, Qt.DashLine))
            painter.drawLine(px, y, px + pw, y)
            label = _fmt_rpm(y_min + span * frac)
            painter.setPen(axis_c)
            painter.drawText(0, y - 7, lm - 4, 14,
                              Qt.AlignRight | Qt.AlignVCenter, label)

        # X tick labels
        ws = c.WINDOW_SECONDS
        for frac, lbl in [(0.0, f"-{ws}s"), (0.5, f"-{ws // 2}s"), (1.0, "0s")]:
            x = px + int(frac * pw)
            painter.setPen(tick_c)
            painter.drawText(x - 22, py + ph + 4, 44, 20,
                              Qt.AlignCenter, lbl)

        # Y axis unit
        font_unit = QFont("Microsoft YaHei", 8)
        font_unit.setBold(True)
        painter.setFont(font_unit)
        painter.setPen(axis_c)
        painter.drawText(0, 1, lm, 12, Qt.AlignCenter, "r/min")
        painter.setFont(font8)

        painter.setClipRect(QRect(px, py, pw, ph))

        self._draw_line(painter, c._actual_data, c._show_actual,
                         _ACTUAL_HEX, y_min, span, px, py, pw, ph,
                         c._max_points, dashed=False)
        self._draw_line(painter, c._set_data, c._show_set,
                         _SET_HEX, y_min, span, px, py, pw, ph,
                         c._max_points, dashed=True)

        if c._paused:
            painter.setClipping(False)
            painter.fillRect(self.rect(), QColor(0, 0, 0, 60))
            tag_w, tag_h = 90, 26
            tag_x = W - rm - tag_w - 4
            tag_y = py + 6
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(251, 146, 60, 200))
            painter.drawRoundedRect(QRectF(tag_x, tag_y, tag_w, tag_h), 4, 4)
            font_tag = QFont("Microsoft YaHei", 9)
            font_tag.setBold(True)
            painter.setFont(font_tag)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(int(tag_x), int(tag_y), tag_w, tag_h,
                              Qt.AlignCenter, "Paused")

        painter.end()

    @staticmethod
    def _draw_line(p, data, visible, color_hex, y_min, span,
                    px, py, pw, ph, cap, dashed):
        if not visible or len(data) < 2:
            return
        pts = list(data)
        n = len(pts)
        path = QPainterPath()
        first = True
        for j, val in enumerate(pts):
            xf = (cap - n + j) / max(cap - 1, 1)
            yf = max(0.0, min(1.0, (val - y_min) / span))
            xp = px + xf * pw
            yp = py + ph * (1.0 - yf)
            if first:
                path.moveTo(xp, yp)
                first = False
            else:
                path.lineTo(xp, yp)
        style = Qt.DashLine if dashed else Qt.SolidLine
        p.setPen(QPen(QColor(color_hex), 2, style, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)


class _LegendItem(QWidget):
    def __init__(self, label, color_hex, dashed=False, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        indicator = QLabel()
        indicator.setFixedSize(20, 4)
        if dashed:
            indicator.setStyleSheet(
                f"background:transparent;"
                f"border-top:2px dashed {color_hex};"
            )
        else:
            indicator.setStyleSheet(
                f"background:{color_hex};border-radius:1px;")
        self._cb = CheckBox(label)
        self._cb.setChecked(True)
        h.addWidget(indicator)
        h.addWidget(self._cb)

    @property
    def checked(self):
        return self._cb.isChecked()

    def set_value(self, text):
        base = self._cb.text().split("  ")[0]
        self._cb.setText(f"{base}  {text}")

    def connect_toggle(self, slot):
        self._cb.stateChanged.connect(slot)


class SpeedChart(QFrame):
    """Realtime dual-line speed chart. y_min/y_max set the Y-axis range."""

    WINDOW_SECONDS = 60
    _PUSH_MS = 150

    def __init__(self, y_min: float = 0.0, y_max: float = 3000.0,
                 window_seconds: int = 60, parent=None):
        super().__init__(parent)
        self.WINDOW_SECONDS = int(window_seconds)
        cap = max(int(self.WINDOW_SECONDS * 1000 / self._PUSH_MS), 2)
        self._max_points = cap
        self._actual_data = deque(maxlen=cap)
        self._set_data = deque(maxlen=cap)
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        self._show_actual = True
        self._show_set = True
        self._paused = False
        self.setFrameShape(QFrame.NoFrame)
        self._build_ui()

    def push(self, actual: float, setpoint: float):
        if self._paused:
            return
        self._actual_data.append(float(actual))
        self._set_data.append(float(setpoint))
        self._canvas.update()
        self._actual_leg.set_value(f"{actual:.0f} r/min")
        self._set_leg.set_value(f"{setpoint:.0f} r/min")

    def set_y_range(self, y_min: float, y_max: float):
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        self._canvas.update()

    def _build_ui(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.addWidget(StrongBodyLabel("转速曲线"))
        hdr.addStretch()
        hdr.addWidget(CaptionLabel(f"窗口 {self.WINDOW_SECONDS} s"))
        self._pause_btn = ToolButton(FIF.PAUSE, self)
        self._pause_btn.setToolTip("Pause / Resume")
        self._pause_btn.setFixedSize(28, 28)
        self._pause_btn.clicked.connect(self._toggle_pause)
        hdr.addWidget(self._pause_btn)
        v.addLayout(hdr)

        self._actual_leg = _LegendItem("实际转速", _ACTUAL_HEX, dashed=False)
        self._set_leg = _LegendItem("设定转速", _SET_HEX, dashed=True)
        self._actual_leg.connect_toggle(
            lambda s: self._toggle("actual", s == Qt.Checked))
        self._set_leg.connect_toggle(
            lambda s: self._toggle("set", s == Qt.Checked))
        legend = QHBoxLayout()
        legend.setSpacing(20)
        legend.addWidget(self._actual_leg)
        legend.addWidget(self._set_leg)
        legend.addStretch()
        v.addLayout(legend)

        self._canvas = _ChartCanvas(self, self)
        v.addWidget(self._canvas, stretch=1)

    def _toggle(self, series, show):
        if series == "actual":
            self._show_actual = show
        elif series == "set":
            self._show_set = show
        self._canvas.update()

    def _toggle_pause(self):
        self._paused = not self._paused
        self._pause_btn.setIcon(FIF.PLAY if self._paused else FIF.PAUSE)
        self._canvas.update()
