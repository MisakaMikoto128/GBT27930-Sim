"""Cards showing the last-received BHM/BRM/BCP/BCL/BCS values."""
from typing import Dict, Optional

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout
from qfluentwidgets import BodyLabel, CaptionLabel, StrongBodyLabel


class _Card(QFrame):
    HIGHLIGHT_MS = 600

    def __init__(self, title: str, fields: Dict[str, str], parent=None):
        super().__init__(parent)
        self.setObjectName("LastFrameCard")
        self.setStyleSheet(
            "#LastFrameCard{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        self._fields = fields
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(4)
        v.addWidget(StrongBodyLabel(title, self))
        self._labels: Dict[str, BodyLabel] = {}
        for fname, ftitle in fields.items():
            row = QHBoxLayout(); row.setSpacing(6)
            row.addWidget(CaptionLabel(ftitle, self))
            val = BodyLabel("— —", self)
            self._labels[fname] = val
            row.addWidget(val); row.addStretch()
            v.addLayout(row)

    def update(self, frame) -> None:
        for fname in self._fields:
            v = getattr(frame, fname, None)
            if v is None:
                continue
            text = f"{v:.2f}" if isinstance(v, float) else str(v)
            label = self._labels[fname]
            old = label.text()
            label.setText(text)
            if old != "— —" and old != text:
                self._flash(label)

    def _flash(self, label: BodyLabel):
        label.setStyleSheet("background:#fff5cc;border-radius:3px;")
        QTimer.singleShot(self.HIGHLIGHT_MS,
                          lambda: label.setStyleSheet(""))


class LastFramePanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        g = QGridLayout(self)
        g.setSpacing(6)
        self._cards: Dict[str, _Card] = {
            "BHM": _Card("BHM 握手", {
                "max_battery_voltage_v": "最高允许总压 (V)",
            }),
            "BRM": _Card("BRM 辨识", {
                "battery_type": "电池类型",
                "capacity_ah":  "容量 (Ah)",
                "nominal_total_voltage_v": "标称总压 (V)",
            }),
            "BCP": _Card("BCP 充电参数", {
                "max_total_voltage_v":      "最高允许总压 (V)",
                "max_charge_current_a":     "最大充电电流 (A)",
                "max_temperature_c":        "最高温度 (℃)",
                "current_battery_voltage_v":"当前电池总压 (V)",
                "soc":                       "SOC (%)",
            }),
            "BCL": _Card("BCL 需求", {
                "voltage_demand_v": "需求电压 (V)",
                "current_demand_a": "需求电流 (A)",
                "charge_mode":      "模式",
                "soc":              "SOC (%)",
            }),
            "BCS": _Card("BCS 状态", {
                "voltage_v":          "实际电压 (V)",
                "current_a":          "实际电流 (A)",
                "max_cell_voltage_v": "最高单体 (V)",
                "soc":                "SOC (%)",
                "remaining_time_min": "剩余 (min)",
            }),
        }
        g.addWidget(self._cards["BHM"], 0, 0)
        g.addWidget(self._cards["BRM"], 0, 1)
        g.addWidget(self._cards["BCP"], 1, 0, 1, 2)
        g.addWidget(self._cards["BCL"], 2, 0)
        g.addWidget(self._cards["BCS"], 2, 1)

    def on_last_frame(self, name: str, frame):
        card = self._cards.get(name)
        if card is not None:
            card.update(frame)
