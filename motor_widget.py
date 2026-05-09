"""Single-page motor controller widget."""
import time

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                              QSpinBox, QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, FluentIcon as FIF,
                             IconInfoBadge, InfoBar, InfoBarPosition,
                             InfoLevel, MessageBox, PrimaryPushButton,
                             PushButton, StrongBodyLabel, TitleLabel,
                             ToggleButton)

from chart_widget import SpeedChart
from config_manager import AppConfig
from motor_protocol import MotorProtocol
from motor_state import (MotorState, STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                          STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS)


class _Metric(QFrame):
    """Caption + big value card."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setStyleSheet(
            "#MetricCard{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;padding:6px;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(2)
        self._cap = CaptionLabel(title, self)
        self._val = StrongBodyLabel("— —", self)
        v.addWidget(self._cap)
        v.addWidget(self._val)

    def set_value(self, text: str):
        self._val.setText(text)


class MotorWidget(QFrame):
    """Single-page widget for the 250kW motor controller."""

    def __init__(self, can_device, config: AppConfig, parent=None):
        super().__init__(parent)
        self.setObjectName("MotorWidget")
        self._can = can_device
        self._cfg = config
        self._state = MotorState()
        self._protocol = MotorProtocol(
            can=self._can, state=self._state, channel=config.can_channel)
        self._prev_active_keys: set = set()  # for fault InfoBar trigger

        self._build_ui()
        self._wire_signals()
        self._build_timers()
        self._set_disconnected_state()

    # -- UI build --------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addLayout(self._build_top_bar())
        root.addLayout(self._build_metric_row())

        # body row: chart on left, control panel on right
        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(self._build_chart(), stretch=3)
        body.addWidget(self._build_control_panel(), stretch=0)
        root.addLayout(body, stretch=1)

        root.addWidget(self._build_fault_grid())

    def _build_top_bar(self):
        h = QHBoxLayout()
        self.btn_can = ToggleButton("打开 CAN", self)
        h.addWidget(self.btn_can)
        h.addWidget(BodyLabel("CAN1", self))
        self.bdg_can = IconInfoBadge.info(FIF.WIFI, parent=self)
        h.addWidget(self.bdg_can)
        h.addWidget(BodyLabel("链路", self))
        self.bdg_link = IconInfoBadge.info(FIF.LINK, parent=self)
        h.addWidget(self.bdg_link)
        h.addStretch()
        h.addWidget(StrongBodyLabel(self._cfg.device_name, self))
        return h

    def _build_metric_row(self):
        g = QGridLayout()
        g.setSpacing(8)
        self.m_volt = _Metric("母线电压 (V)")
        self.m_curr = _Metric("母线电流 (A)")
        self.m_phase = _Metric("相电流 Ia / Ib (A)")
        self.m_temp = _Metric("电机温度 T1 / T2 (℃)")
        g.addWidget(self.m_volt, 0, 0)
        g.addWidget(self.m_curr, 0, 1)
        g.addWidget(self.m_phase, 0, 2)
        g.addWidget(self.m_temp, 0, 3)
        for i in range(4):
            g.setColumnStretch(i, 1)
        return g

    def _build_chart(self):
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else 0
        self.chart = SpeedChart(
            y_min=smin,
            y_max=self._cfg.speed_max,
            window_seconds=self._cfg.chart_window_seconds,
            parent=self,
        )
        return self.chart

    def _build_control_panel(self):
        panel = QFrame(self)
        panel.setObjectName("ControlPanel")
        panel.setMinimumWidth(280)
        panel.setMaximumWidth(320)
        panel.setStyleSheet(
            "#ControlPanel{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(8)

        v.addWidget(CaptionLabel("实际转速 (r/min)", panel))
        self.lbl_actual = TitleLabel("0", panel)
        big = QFont(self.lbl_actual.font())
        big.setPointSize(36)
        big.setBold(True)
        self.lbl_actual.setFont(big)
        self.lbl_actual.setAlignment(Qt.AlignCenter)
        v.addWidget(self.lbl_actual)

        v.addSpacing(6)
        v.addWidget(CaptionLabel("设定转速 (r/min)", panel))
        row = QHBoxLayout()
        self.spn_set = QSpinBox(panel)
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else 0
        self.spn_set.setRange(smin, self._cfg.speed_max)
        self.spn_set.setSingleStep(10)
        self.spn_set.setValue(0)
        self.btn_set = PushButton("Set", panel)
        row.addWidget(self.spn_set, stretch=1)
        row.addWidget(self.btn_set)
        v.addLayout(row)

        self.lbl_setpoint = CaptionLabel("当前生效: 0 r/min", panel)
        v.addWidget(self.lbl_setpoint)

        v.addSpacing(6)
        self.btn_start = PrimaryPushButton(FIF.PLAY, " Start", panel)
        self.btn_stop = PushButton(FIF.PAUSE, " Stop", panel)
        v.addWidget(self.btn_start)
        v.addWidget(self.btn_stop)

        self.lbl_run_state = CaptionLabel("状态: 停机", panel)
        v.addWidget(self.lbl_run_state)
        v.addStretch()
        return panel

    def _build_fault_grid(self):
        wrap = QFrame(self)
        wrap.setObjectName("FaultBox")
        wrap.setStyleSheet(
            "#FaultBox{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(4)
        outer.addWidget(StrongBodyLabel("故障状态", wrap))

        grid = QGridLayout()
        grid.setSpacing(6)
        self._fault_badges = {}  # key -> IconInfoBadge

        all_bits = []
        all_bits += [(k, lbl) for k, lbl in STATUS0_FLAGS1_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS0_FLAGS4_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS1_FLAGS1_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS1_FLAGS2_BITS if lbl]

        cols = 5
        for idx, (key, label) in enumerate(all_bits):
            row = idx // cols
            col = idx % cols
            cell = QHBoxLayout()
            cell.setSpacing(4)
            badge = IconInfoBadge.info(FIF.INFO, parent=wrap)
            self._fault_badges[key] = badge
            cell.addWidget(badge)
            cell.addWidget(BodyLabel(label, wrap), stretch=1)
            holder = QFrame(wrap)
            holder.setLayout(cell)
            grid.addWidget(holder, row, col)
        outer.addLayout(grid)
        return wrap

    # -- timers / signals (filled in Task 14) ---------------------------

    def _wire_signals(self):
        self.btn_can.clicked.connect(self._toggle_can)
        self.btn_set.clicked.connect(self._on_set_clicked)
        self.btn_start.clicked.connect(self._on_start_clicked)
        self.btn_stop.clicked.connect(self._on_stop_clicked)

    def _toggle_can(self):
        if self.btn_can.isChecked():
            if self._can.open_device():
                self.btn_can.setText("关闭 CAN")
                self._set_connected_state()
                self._start_timers()
            else:
                self.btn_can.setChecked(False)
                InfoBar.error(
                    title="CAN 打开失败",
                    content="请检查 USB-CAN 设备是否插入",
                    orient=Qt.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP_RIGHT,
                    duration=4000,
                    parent=self,
                )
        else:
            self._teardown_can(reason=None)

    def _set_connected_state(self):
        self.spn_set.setEnabled(False)  # only enabled while running
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.bdg_can.setLevel(InfoLevel.SUCCESS)
        self.bdg_link.setLevel(InfoLevel.INFOAMTION)

    def _on_set_clicked(self):
        v = int(self.spn_set.value())
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else self._cfg.speed_min_setpoint
        smax = self._cfg.speed_max
        if v < smin or v > smax:
            InfoBar.warning(
                title="转速越界",
                content=f"允许范围 [{smin}, {smax}]",
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=3000,
                parent=self,
            )
            return
        self._state.set_rpm = v

    def _on_start_clicked(self):
        # Start always pulls setpoint up to speed_min_setpoint
        v = self._cfg.speed_min_setpoint
        self._state.set_rpm = v
        self.spn_set.blockSignals(True)
        self.spn_set.setValue(v)
        self.spn_set.blockSignals(False)
        self._state.running = True
        self.spn_set.setEnabled(True)
        self.btn_set.setEnabled(True)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

    def _on_stop_clicked(self):
        # 1) flip running off, zero set_rpm and SpinBox
        self._state.running = False
        self._state.set_rpm = 0
        self.spn_set.blockSignals(True)
        self.spn_set.setValue(0)
        self.spn_set.blockSignals(False)
        # 2) immediately send two zero-speed frames
        self._protocol.send_speed_setpoint(0)
        QApplication.processEvents()
        self._protocol.send_speed_setpoint(0)
        # 3) disable Set/SpinBox; Start re-enabled
        self.spn_set.setEnabled(False)
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def _build_timers(self):
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(self._cfg.heartbeat_interval_ms)
        self._heartbeat_timer.timeout.connect(self._on_heartbeat)

        self._query_timer = QTimer(self)
        self._query_timer.setInterval(self._cfg.query_interval_ms)
        self._query_timer.timeout.connect(self._on_query)

        self._rx_pump_timer = QTimer(self)
        self._rx_pump_timer.setInterval(self._cfg.rx_pump_interval_ms)
        self._rx_pump_timer.timeout.connect(self._pump_rx)

        self._link_timer = QTimer(self)
        self._link_timer.setInterval(self._cfg.link_timeout_ms)
        self._link_timer.timeout.connect(self._check_link)

        # single-shot timer to grey-out CAN1 badge after 500ms of no RX
        self._can_alive_timer = QTimer(self)
        self._can_alive_timer.setSingleShot(True)
        self._can_alive_timer.timeout.connect(
            lambda: self.bdg_can.setLevel(InfoLevel.INFOAMTION))

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(self._cfg.ui_refresh_interval_ms)
        self._ui_timer.timeout.connect(self._refresh_ui)
        self._ui_timer.start()  # always refresh; safe when disconnected

        # chart push: 150ms tick (matches SpeedChart._PUSH_MS)
        self._chart_timer = QTimer(self)
        self._chart_timer.setInterval(150)
        self._chart_timer.timeout.connect(self._push_chart)

    def _start_timers(self):
        self._heartbeat_timer.start()
        self._query_timer.start()
        self._rx_pump_timer.start()
        self._link_timer.start()
        self._chart_timer.start()

    def _stop_timers(self):
        for t in (self._heartbeat_timer, self._query_timer,
                  self._rx_pump_timer, self._link_timer,
                  self._can_alive_timer, self._chart_timer):
            t.stop()

    def _teardown_can(self, reason: str):
        # safety: send two zeros if we were running
        if self._state.running and self._can.isCanOpen:
            self._state.running = False
            self._state.set_rpm = 0
            try:
                self._protocol.send_speed_setpoint(0)
                QApplication.processEvents()
                self._protocol.send_speed_setpoint(0)
            except Exception:
                pass
        self._stop_timers()
        if self._can.isCanOpen:
            self._can.close_device()
        self.btn_can.setChecked(False)
        self.btn_can.setText("打开 CAN")
        self._state.has_received = False
        self._set_disconnected_state()
        if reason:
            InfoBar.warning(
                title="CAN 已断开",
                content=reason,
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=4000,
                parent=self,
            )

    def _set_disconnected_state(self):
        self.btn_can.setText("打开 CAN")
        self.spn_set.setEnabled(False)
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.bdg_can.setLevel(InfoLevel.INFOAMTION)
        self.bdg_link.setLevel(InfoLevel.INFOAMTION)

    def _on_heartbeat(self):
        rpm = self._state.set_rpm if self._state.running else 0
        self._protocol.send_speed_setpoint(rpm)

    def _on_query(self):
        self._protocol.send_query0()
        self._protocol.send_query1()

    def _pump_rx(self):
        if not self._can.isCanOpen:
            return
        msgs, ret = self._can.read_ch(self._cfg.can_channel)
        if ret < 0:
            self._teardown_can(reason="CAN 读取失败，已自动断开")
            return
        if ret > 0:
            self.bdg_can.setLevel(InfoLevel.SUCCESS)
            self._can_alive_timer.start(500)
        for m in msgs:
            self._protocol.on_rx(m)

    def _check_link(self):
        s = self._state
        if not s.has_received:
            self.bdg_link.setLevel(InfoLevel.INFOAMTION)
            return
        last = max(s.last_rx_status0_ts, s.last_rx_status1_ts)
        if (time.time() - last) * 1000 > self._cfg.link_timeout_ms:
            self.bdg_link.setLevel(InfoLevel.INFOAMTION)
        else:
            self.bdg_link.setLevel(InfoLevel.SUCCESS)

    def _push_chart(self):
        if not self._can.isCanOpen:
            return
        self.chart.push(self._state.actual_rpm, self._state.set_rpm)

    def _refresh_ui(self):
        s = self._state
        if s.has_received:
            self.lbl_actual.setText(str(s.actual_rpm))
            self.m_volt.set_value(f"{s.bus_voltage}")
            self.m_curr.set_value(f"{s.bus_current}")
            self.m_phase.set_value(f"{s.phase_current_a} / {s.phase_current_b}")
            self.m_temp.set_value(f"{s.motor_temp_1} / {s.motor_temp_2}")
        else:
            self.lbl_actual.setText("0")
            for m in (self.m_volt, self.m_curr, self.m_phase, self.m_temp):
                m.set_value("— —")
        self.lbl_setpoint.setText(f"当前生效: {s.set_rpm} r/min")
        self.lbl_run_state.setText("状态: 运行中" if s.running else "状态: 停机")
        self._refresh_faults()

    def _refresh_faults(self):
        active = set()
        active_labels = []
        for badge_key, badge in self._fault_badges.items():
            on = self._state.flags.get(badge_key, False)
            if on:
                active.add(badge_key)
                badge.setLevel(InfoLevel.ERROR)
            else:
                badge.setLevel(InfoLevel.INFOAMTION)
        # find newly-raised faults
        newly = active - self._prev_active_keys
        if newly:
            label_map = {k: lbl for tab in (
                STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS) for k, lbl in tab if lbl}
            content = "激活: " + ", ".join(label_map[k] for k in newly if k in label_map)
            InfoBar.error(
                title="故障",
                content=content,
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=3000,
                parent=self,
            )
        self._prev_active_keys = active

    def closeEvent(self, event):
        self._teardown_can(reason=None)
        super().closeEvent(event)
