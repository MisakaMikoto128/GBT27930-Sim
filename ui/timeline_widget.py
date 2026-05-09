"""8-state horizontal timeline strip showing entry timestamps and dwell time."""
import time
from typing import Dict, Optional

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtGui import QColor, QPainter, QPen, QBrush, QFont
from PyQt5.QtWidgets import QFrame

from charger.state_machine import ChargeState


_DOT_R = 7
_PAD_X = 24
_LABEL_DY = 22
_TS_DY = 36

_STATES = [
    ChargeState.IDLE, ChargeState.HANDSHAKE, ChargeState.RECOGNITION,
    ChargeState.PARAM_CONFIG, ChargeState.PRECHARGE, ChargeState.READY,
    ChargeState.CHARGING, ChargeState.STOP, ChargeState.ERROR,
]
_LABELS = {
    ChargeState.IDLE: "IDLE", ChargeState.HANDSHAKE: "HS",
    ChargeState.RECOGNITION: "REC", ChargeState.PARAM_CONFIG: "PARAM",
    ChargeState.PRECHARGE: "PRE", ChargeState.READY: "READY",
    ChargeState.CHARGING: "CHG", ChargeState.STOP: "STOP",
    ChargeState.ERROR: "ERR",
}


class TimelineWidget(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(60)
        self._entries: Dict[ChargeState, float] = {}
        self._current: Optional[ChargeState] = None
        self._t0: Optional[float] = None
        # repaint every 250ms to update the dwell timer
        self._timer = QTimer(self); self._timer.setInterval(250)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    def on_state_changed(self, src: ChargeState, dst: ChargeState):
        if self._t0 is None:
            self._t0 = time.monotonic()
        self._entries[dst] = time.monotonic() - self._t0
        self._current = dst
        self.update()

    def reset(self):
        self._entries.clear()
        self._current = None
        self._t0 = None
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width(); h = self.height()
        n = len(_STATES)
        if n < 2:
            return
        step = (w - 2 * _PAD_X) / (n - 1)
        y = _DOT_R + 6
        # connecting line
        p.setPen(QPen(QColor("#c8d0db"), 2))
        p.drawLine(int(_PAD_X), y, int(_PAD_X + (n - 1) * step), y)
        # dots + labels
        font = QFont(self.font()); font.setPointSize(8)
        p.setFont(font)
        for i, st in enumerate(_STATES):
            x = int(_PAD_X + i * step)
            entered = self._entries.get(st)
            if st == self._current:
                # ERROR is highlighted red; everything else uses the active blue.
                color = "#e83a3a" if st == ChargeState.ERROR else "#28afe9"
                p.setBrush(QBrush(QColor(color)))
                p.setPen(Qt.NoPen)
            elif entered is not None:
                p.setBrush(QBrush(QColor("#7cc7e8")))
                p.setPen(Qt.NoPen)
            else:
                p.setBrush(QBrush(QColor("#e3e8ee")))
                p.setPen(QPen(QColor("#bcc6d2"), 1))
            p.drawEllipse(x - _DOT_R, y - _DOT_R, _DOT_R * 2, _DOT_R * 2)
            # label
            p.setPen(QPen(QColor("#333")))
            p.drawText(x - 24, y + _LABEL_DY, 48, 14, Qt.AlignCenter, _LABELS[st])
            # timestamp / dwell
            if entered is not None:
                if st == self._current and self._t0 is not None:
                    dwell = (time.monotonic() - self._t0) - entered
                    label = f"{entered:5.1f}s ({dwell:4.1f})"
                else:
                    label = f"{entered:5.1f}s"
                p.setFont(QFont(self.font().family(), 7))
                p.drawText(x - 30, y + _TS_DY, 60, 12, Qt.AlignCenter, label)
                p.setFont(font)
