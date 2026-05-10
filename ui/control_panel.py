"""Bottom control panel: start/pause/step/skip/abort/reset."""
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout
from qfluentwidgets import (FluentIcon as FIF, MessageBox,
                             PrimaryPushButton, PushButton)

from charger.state_machine import ChargeState


class ControlPanel(QFrame):
    startClicked  = pyqtSignal()
    pauseClicked  = pyqtSignal()
    resumeClicked = pyqtSignal()
    stepClicked   = pyqtSignal()
    skipClicked   = pyqtSignal()
    abortClicked  = pyqtSignal()
    resetClicked  = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ControlBox")
        self.setStyleSheet(
            "#ControlBox{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        self._build()
        self.set_state(ChargeState.IDLE, paused=False)

    def _build(self):
        v = QVBoxLayout(self); v.setContentsMargins(12, 10, 12, 10); v.setSpacing(8)

        h = QHBoxLayout(); h.setSpacing(8)
        # Label spells out the side-effect: clicking this button starts the
        # 250 ms CHM transmission.  Operators new to the tool kept asking
        # "where do I send CHM?" because "开始" alone wasn't obvious.
        self.btn_start  = PrimaryPushButton(FIF.PLAY, " 开始 / 发 CHM", self)
        self.btn_pause  = PushButton(FIF.PAUSE, " 暂停", self)
        self.btn_step   = PushButton(FIF.RIGHT_ARROW, " 下一步", self)
        self.btn_skip   = PushButton(FIF.RIGHT_ARROW, " 跳过", self)
        self.btn_abort  = PushButton(FIF.CANCEL, " 中止", self)
        self.btn_reset  = PushButton(FIF.SYNC, " 复位", self)
        for b in (self.btn_start, self.btn_pause, self.btn_step,
                  self.btn_skip, self.btn_abort, self.btn_reset):
            h.addWidget(b)
        h.addStretch()
        v.addLayout(h)

        self.btn_start.clicked.connect(self.startClicked.emit)
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        self.btn_step.clicked.connect(self.stepClicked.emit)
        self.btn_skip.clicked.connect(self._on_skip_clicked)
        self.btn_abort.clicked.connect(self.abortClicked.emit)
        self.btn_reset.clicked.connect(self.resetClicked.emit)

    def _on_pause_clicked(self):
        if self.btn_pause.text().endswith("暂停"):
            self.pauseClicked.emit()
        else:
            self.resumeClicked.emit()

    def _on_skip_clicked(self):
        m = MessageBox("跳过当前状态", "强制推进到下一个状态？此操作不要求 BMS 满足推进条件。", self)
        if m.exec_():
            self.skipClicked.emit()

    def set_state(self, state: ChargeState, paused: bool):
        in_handshake = state == ChargeState.HANDSHAKE
        in_error     = state == ChargeState.ERROR
        in_chg       = state == ChargeState.CHARGING
        running      = state not in (ChargeState.IDLE, ChargeState.ERROR)
        # 开始 is allowed from anything *except* HANDSHAKE itself (already running).
        # This lets the operator restart CHM transmission from any state —
        # including ERROR — without first clicking 复位.
        self.btn_start.setEnabled(not in_handshake)
        self.btn_pause.setEnabled(running and not in_error)
        self.btn_pause.setText(" 继续" if paused and running else " 暂停")
        self.btn_step.setEnabled(running and paused and not in_chg)
        self.btn_skip.setEnabled(running and paused and not in_chg)
        self.btn_abort.setEnabled(running)
        self.btn_reset.setEnabled(in_error)
