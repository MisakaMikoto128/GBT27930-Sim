import pytest

from PyQt5.QtCore import QCoreApplication, Qt

from charger.worker import FrameLogEntry
from ui.frame_log_model import FrameLogModel


@pytest.fixture(scope="module")
def qapp():
    app = QCoreApplication.instance() or QCoreApplication([])
    yield app


def _entry(ts: float, name: str = "BHM", direction: str = "RX"):
    return FrameLogEntry(timestamp=ts, direction=direction, can_id=0,
                         pgn=0x00AA58, name=name, raw=b"\x00" * 8, summary="")


def test_initial_model_is_empty(qapp):
    m = FrameLogModel(capacity=100)
    assert m.rowCount() == 0
    assert m.columnCount() == 6


def test_append_entries_grow_until_capacity(qapp):
    m = FrameLogModel(capacity=3)
    m.append(_entry(0.1)); m.append(_entry(0.2)); m.append(_entry(0.3))
    assert m.rowCount() == 3


def test_ring_buffer_drops_oldest_after_capacity(qapp):
    m = FrameLogModel(capacity=3)
    for i in range(5):
        m.append(_entry(i * 0.1))
    assert m.rowCount() == 3
    # oldest visible row should now be the third entry (ts=0.2)
    idx = m.index(0, 0)
    assert "0.20" in m.data(idx, Qt.DisplayRole)


def test_clear_removes_everything(qapp):
    m = FrameLogModel(capacity=10)
    m.append(_entry(0.1)); m.append(_entry(0.2))
    m.clear()
    assert m.rowCount() == 0


def test_collapse_periodic_skips_unchanged_periodic_frames(qapp):
    m = FrameLogModel(capacity=100, collapse_periodic=True)
    m.append(_entry(0.0, "BCS"))
    m.append(_entry(0.05, "BCS"))     # identical raw -> collapsed
    m.append(_entry(0.10, "BCS"))     # identical raw -> collapsed
    assert m.rowCount() == 1
    # Different raw -> kept
    diff = FrameLogEntry(timestamp=0.15, direction="RX", can_id=0,
                         pgn=0x001E13, name="BCS", raw=b"\x01" * 8, summary="")
    m.append(diff)
    assert m.rowCount() == 2
