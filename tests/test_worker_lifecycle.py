import time

import pytest

from PyQt5.QtCore import QCoreApplication, QEventLoop

from charger.worker import ChargingWorker, FrameLogEntry
from config_manager import ChargerConfig


@pytest.fixture(scope="module")
def qapp():
    app = QCoreApplication.instance() or QCoreApplication([])
    yield app


def test_worker_starts_and_stops_cleanly_with_fake_bus(qapp):
    cfg = ChargerConfig()
    fake_bus = _FakeBus()
    w = ChargingWorker(bus=fake_bus, config=cfg)
    received = []
    w.frameLogged.connect(received.append)
    w.start()
    time.sleep(0.05)
    qapp.processEvents()
    w.request_stop()
    w.wait(2000)
    assert not w.isRunning()


def test_worker_emits_state_changed_when_started_via_operator_signal(qapp):
    cfg = ChargerConfig()
    fake_bus = _FakeBus()
    w = ChargingWorker(bus=fake_bus, config=cfg)
    states = []
    w.stateChanged.connect(lambda src, dst: states.append((src, dst)))
    w.start()
    time.sleep(0.02)
    w.cmd_start()
    time.sleep(0.05)
    qapp.processEvents()
    w.request_stop()
    w.wait(2000)
    assert any(dst.name == "HANDSHAKE" for _src, dst in states)


class _FakeBus:
    """Minimal stand-in for ZlgCanBus — never returns frames."""
    is_open = True
    sent = []
    def open(self): return True
    def close(self): pass
    def send(self, cid, data): self.sent.append((cid, data))
    def recv(self): return []
