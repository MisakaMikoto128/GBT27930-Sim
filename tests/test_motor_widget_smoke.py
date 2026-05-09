"""Optional UI smoke tests using pytest-qt.

Skipped on CI (no PyQt). Run locally to verify MotorWidget initialization
and core button interactions.
"""
import pytest

# Module-level: if pytest-qt is not installed, skip the whole file at collection.
pytest.importorskip("pytestqt")


class FakeCAN:
    """Mock CAN device for testing without real hardware."""

    def __init__(self):
        self.sent = []
        self.isCanOpen = False

    def open_device(self):
        self.isCanOpen = True
        return True

    def close_device(self):
        self.isCanOpen = False

    def send_data(self, channel, can_id, data):
        self.sent.append((channel, can_id, bytes(data)))

    def read_ch(self, channel):
        return [], 0


def _new_widget(qtbot):
    """Create a MotorWidget with fake CAN for testing."""
    from config_manager import AppConfig
    from motor_widget import MotorWidget

    can = FakeCAN()
    w = MotorWidget(can_device=can, config=AppConfig())
    qtbot.addWidget(w)
    return w, can


def test_widget_launches(qtbot):
    """Verify widget initializes with disconnected state."""
    w, _ = _new_widget(qtbot)
    assert w.isWindow() is False  # embedded widget
    assert w._state.running is False


def test_set_button_updates_setpoint(qtbot):
    """Verify Set button updates state.set_rpm from spinbox."""
    w, _ = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()  # opens fake CAN
    w._on_start_clicked()  # enables Set and spinbox
    w.spn_set.setValue(1500)
    w._on_set_clicked()
    assert w._state.set_rpm == 1500


def test_stop_resets_setpoint_and_sends_twice(qtbot):
    """Verify Stop button sends two zero-speed frames and resets state."""
    w, can = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()
    w._on_start_clicked()
    w._state.set_rpm = 1500
    can.sent.clear()
    w._on_stop_clicked()
    assert w._state.set_rpm == 0
    assert w._state.running is False
    # last two sends must be zero-speed (b"\x00\x00")
    last_two = [d for _, cid, d in can.sent[-2:]]
    assert last_two == [b"\x00\x00", b"\x00\x00"]


def test_start_uses_min_rpm(qtbot):
    """Verify Start button sets speed to speed_min_setpoint."""
    w, _ = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()
    w._state.set_rpm = 0
    w._on_start_clicked()
    assert w._state.set_rpm == 10  # default speed_min_setpoint
    assert w.spn_set.value() == 10
