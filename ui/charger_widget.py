"""Single-page composite widget: top bar + timeline + log + last-frame + control."""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout
from qfluentwidgets import (BodyLabel, FluentIcon as FIF, IconInfoBadge,
                             InfoBar, InfoBarPosition, InfoLevel,
                             StrongBodyLabel, ToggleButton)

from charger.log_writer import SessionLogger
from charger.state_machine import ChargeState
from charger.worker import ChargingWorker
from ui.control_panel import ControlPanel
from ui.frame_log_model import FrameLogModel
from ui.frame_log_view import FrameLogView
from ui.last_frame_panel import LastFramePanel
from ui.timeline_widget import TimelineWidget


class ChargerWidget(QFrame):
    def __init__(self, can_dev, config, parent=None):
        super().__init__(parent)
        self.setObjectName("ChargerWidget")
        self._cfg = config
        self._can_dev = can_dev
        self._worker: ChargingWorker | None = None
        self._logger: SessionLogger | None = None
        self._paused = False

        self._model = FrameLogModel(
            capacity=config.charger.log_ring_size,
            collapse_periodic=config.charger.log_collapse_periodic)

        self._build()

    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(10, 10, 10, 10); root.setSpacing(8)

        # ----- top bar -----
        top = QHBoxLayout(); top.setSpacing(6)
        self.btn_can = ToggleButton("打开 CAN", self)
        top.addWidget(self.btn_can)
        top.addWidget(BodyLabel("CAN1", self))
        self.bdg_can = IconInfoBadge.info(FIF.WIFI, parent=self)
        top.addWidget(self.bdg_can)
        top.addWidget(BodyLabel("链路", self))
        self.bdg_link = IconInfoBadge.info(FIF.LINK, parent=self)
        top.addWidget(self.bdg_link)
        top.addSpacing(20)
        top.addWidget(BodyLabel("当前状态", self))
        self.lbl_state = StrongBodyLabel("IDLE", self)
        top.addWidget(self.lbl_state)
        top.addStretch()
        top.addWidget(StrongBodyLabel(self._cfg.device_name, self))
        root.addLayout(top)

        # ----- timeline -----
        self.timeline = TimelineWidget(self)
        root.addWidget(self.timeline)

        # ----- middle row: log + last-frame -----
        mid = QHBoxLayout(); mid.setSpacing(8)
        self.log_view = FrameLogView(self._model, self)
        self.last_frame = LastFramePanel(self)
        mid.addWidget(self.log_view, stretch=2)
        mid.addWidget(self.last_frame, stretch=1)
        root.addLayout(mid, stretch=1)

        # ----- bottom: control panel -----
        self.control = ControlPanel(self)
        root.addWidget(self.control)

        # signals
        self.btn_can.clicked.connect(self._toggle_can)
        self.control.startClicked.connect(self._on_start)
        self.control.pauseClicked.connect(self._on_pause)
        self.control.resumeClicked.connect(self._on_resume)
        self.control.stepClicked.connect(self._on_step)
        self.control.skipClicked.connect(self._on_skip)
        self.control.abortClicked.connect(self._on_abort)
        self.control.resetClicked.connect(self._on_reset)

    # ---- worker lifecycle -------------------------------------------

    def _toggle_can(self):
        if self.btn_can.isChecked():
            self._open_can()
        else:
            self._close_can()

    def _open_can(self):
        from charger.can_bus import ZlgCanBus
        bus = ZlgCanBus(self._can_dev, channel=self._cfg.can_channel)
        if not bus.open():
            self._info("CAN 打开失败", "检查 USB-CAN 是否插入", level="error")
            self.btn_can.setChecked(False)
            return
        self.btn_can.setText("关闭 CAN")
        self.bdg_can.setLevel(InfoLevel.SUCCESS)
        self._logger = SessionLogger()
        self._worker = ChargingWorker(bus=bus, config=self._cfg.charger)
        self._worker.frameLogged.connect(self._on_frame_logged)
        self._worker.lastFrameUpdated.connect(self.last_frame.on_last_frame)
        self._worker.stateChanged.connect(self._on_state_changed)
        self._worker.errorRaised.connect(self._on_error)
        self._worker.start()
        # Default behaviour: as soon as CAN is up, start emitting CHM at
        # 250 ms. Without this the operator sees only the BMS's stray frames
        # and wonders why nothing is going out — disable in config.json
        # (charger.auto_start_on_open = false) for raw-capture mode.
        if self._cfg.charger.auto_start_on_open:
            self._worker.cmd_start()
            self._info("已开始发送 CHM",
                       "状态机自动进入 HANDSHAKE，每 250 ms 一帧。"
                       "如需手动控制，关闭 charger.auto_start_on_open。",
                       level="info")

    def _close_can(self):
        if self._worker is not None:
            self._worker.cmd_abort()
            self._worker.request_stop()
            self._worker.wait(2000)
            self._worker = None
        if self._logger is not None:
            self._logger.close(); self._logger = None
        try:
            self._can_dev.close_device()
        except Exception:
            pass
        self.btn_can.setText("打开 CAN")
        self.btn_can.setChecked(False)
        self.bdg_can.setLevel(InfoLevel.INFOAMTION)
        self.bdg_link.setLevel(InfoLevel.INFOAMTION)
        self.timeline.reset()

    # ---- operator actions -------------------------------------------

    def _on_start(self):
        if self._worker: self._worker.cmd_start()

    def _on_pause(self):
        if self._worker:
            self._worker.cmd_pause(); self._paused = True

    def _on_resume(self):
        if self._worker:
            self._worker.cmd_resume(); self._paused = False

    def _on_step(self):
        if self._worker: self._worker.cmd_step()

    def _on_skip(self):
        if self._worker: self._worker.cmd_skip()

    def _on_abort(self):
        if self._worker: self._worker.cmd_abort()

    def _on_reset(self):
        if self._worker: self._worker.cmd_reset()

    # ---- worker -> UI -----------------------------------------------

    def _on_frame_logged(self, entry):
        self._model.append(entry)
        if self._logger: self._logger.on_frame(entry)
        self.bdg_link.setLevel(InfoLevel.SUCCESS)

    def _on_state_changed(self, src, dst):
        self.lbl_state.setText(dst.name)
        self.timeline.on_state_changed(src, dst)
        if self._logger: self._logger.on_state_changed(src, dst)
        self.control.set_state(dst, paused=self._paused)
        if dst == ChargeState.ERROR:
            self._info("已进入 ERROR", "查看日志区找原因，按 [复位] 回到 IDLE", level="error")

    def _on_error(self, category, detail):
        self._info(f"{category}", detail, level="error")
        if self._logger: self._logger.on_error(category, detail)

    # ---- helpers ----------------------------------------------------

    def _info(self, title: str, content: str, level: str = "info"):
        fn = {"info": InfoBar.info, "warn": InfoBar.warning,
              "error": InfoBar.error, "success": InfoBar.success}.get(
                  level, InfoBar.info)
        fn(title=title, content=content, orient=Qt.Horizontal,
           isClosable=True, position=InfoBarPosition.TOP_RIGHT,
           duration=4000, parent=self)

    def closeEvent(self, ev):
        self._close_can()
        super().closeEvent(ev)
