from unittest.mock import MagicMock

from charger.can_bus import ZlgCanBus


def _fake_msg(can_id: int, data: bytes):
    m = MagicMock()
    m.can_id = can_id
    m.data = data
    return m


def test_open_close_delegates_to_dev():
    dev = MagicMock()
    dev.open_device.return_value = True
    dev.isCanOpen = True
    bus = ZlgCanBus(dev, channel=0)
    assert bus.open() is True
    dev.open_device.assert_called_once()
    bus.close()
    dev.close_device.assert_called_once()


def test_send_extended_frame_uses_send_data():
    dev = MagicMock()
    bus = ZlgCanBus(dev, channel=0)
    bus.send(0x1856F456, b"\x01\x02\x03")
    dev.send_data.assert_called_once_with(0, 0x1856F456, b"\x01\x02\x03")


def test_recv_returns_list_of_id_data_tuples():
    dev = MagicMock()
    dev.read_ch.return_value = (
        [_fake_msg(0x18AAF456, b"\x02\xEE\xFF\xFF\xFF\xFF\xFF\xFF")], 1)
    bus = ZlgCanBus(dev, channel=0)
    out = bus.recv()
    assert out == [(0x18AAF456, b"\x02\xEE\xFF\xFF\xFF\xFF\xFF\xFF")]


def test_recv_empty_when_dev_returns_zero():
    dev = MagicMock()
    dev.read_ch.return_value = ([], 0)
    bus = ZlgCanBus(dev, channel=0)
    assert bus.recv() == []


def test_recv_negative_raises_can_error():
    from charger.can_bus import CanError
    dev = MagicMock()
    dev.read_ch.return_value = ([], -1)
    bus = ZlgCanBus(dev, channel=0)
    try:
        bus.recv()
    except CanError as e:
        assert "ret=-1" in str(e)
    else:
        raise AssertionError("expected CanError")
