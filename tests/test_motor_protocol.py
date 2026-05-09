import struct
import time

import pytest

from motor_protocol import (
    STATUS0_QUERY_ID, SPEED_CMD_ID, STATUS1_QUERY_ID,
    STATUS0_RESP_ID, STATUS1_RESP_ID,
    encode_speed,
    decode_status0,
    decode_status1,
)
from motor_state import MotorState
from motor_protocol import MotorProtocol


class FakeCAN:
    def __init__(self):
        self.sent = []  # list of (channel, can_id, bytes)

    def send_data(self, channel, can_id, data):
        self.sent.append((channel, can_id, bytes(data)))


class FakeMsg:
    def __init__(self, can_id, data):
        self.can_id = can_id
        self.data = bytes(data)


def test_can_id_status0_query():
    assert STATUS0_QUERY_ID == 0x0C800101


def test_can_id_speed_cmd():
    assert SPEED_CMD_ID == 0x0C800102


def test_can_id_status1_query():
    assert STATUS1_QUERY_ID == 0x0C800103


def test_can_id_status0_resp():
    assert STATUS0_RESP_ID == 0x08002E01


def test_can_id_status1_resp():
    assert STATUS1_RESP_ID == 0x08002E02


def test_encode_speed_zero():
    assert encode_speed(0) == b"\x00\x00"


def test_encode_speed_positive():
    assert encode_speed(1500) == b"\x05\xDC"


def test_encode_speed_negative():
    # -1500 in two's complement (16-bit) = 0xFA24
    assert encode_speed(-1500) == b"\xFA\x24"


def test_encode_speed_clamps_high():
    assert encode_speed(99999) == b"\x7F\xFF"  # 32767


def test_encode_speed_clamps_low():
    assert encode_speed(-99999) == b"\x80\x00"  # -32768


def test_encode_speed_accepts_float():
    assert encode_speed(1500.7) == b"\x05\xDC"  # truncated to int


def test_decode_status0_normal():
    # flags1=0, rpm=1862 (0x0746), flags4=0, volt=524 (0x020C), curr=138 (0x008A)
    data = bytes([0x00, 0x07, 0x46, 0x00, 0x02, 0x0C, 0x00, 0x8A])
    rpm, volt, curr, f1, f4 = decode_status0(data)
    assert rpm == 1862
    assert volt == 524
    assert curr == 138
    assert f1 == 0
    assert f4 == 0


def test_decode_status0_negative_rpm():
    # rpm = -1952 in two's complement = 0xF860
    data = bytes([0x00, 0xF8, 0x60, 0x00, 0x00, 0x00, 0x00, 0x00])
    rpm, *_ = decode_status0(data)
    assert rpm == -1952


def test_decode_status0_flags1():
    # 0b10000001 -> Bit7=bus_sw_oc, Bit0=pc_hw_oc
    data = bytes([0b10000001, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    _, _, _, f1, _ = decode_status0(data)
    assert f1 == 0x81


def test_decode_status0_rejects_short():
    with pytest.raises(ValueError):
        decode_status0(b"\x00\x01\x02")


def test_decode_status1_normal():
    # flags1=0, flags2=0, ia=93 (0x005D), ib=91 (0x005B), t1=78, t2=76
    data = bytes([0x00, 0x00, 0x00, 0x5D, 0x00, 0x5B, 0x4E, 0x4C])
    ia, ib, t1, t2, f1, f2 = decode_status1(data)
    assert ia == 93
    assert ib == 91
    assert t1 == 78
    assert t2 == 76
    assert f1 == 0 and f2 == 0


def test_decode_status1_flags():
    data = bytes([0xFF, 0xC3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    _, _, _, _, f1, f2 = decode_status1(data)
    assert f1 == 0xFF
    assert f2 == 0xC3


def test_decode_status1_rejects_short():
    with pytest.raises(ValueError):
        decode_status1(b"\x00")


def test_send_speed_writes_correct_id_and_payload():
    fc = FakeCAN()
    state = MotorState()
    p = MotorProtocol(can=fc, state=state, channel=0)
    p.send_speed_setpoint(2000)
    assert fc.sent == [(0, SPEED_CMD_ID, b"\x07\xD0")]


def test_send_speed_uses_configured_channel():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=1)
    p.send_speed_setpoint(0)
    assert fc.sent[0][0] == 1


def test_send_query0_payload():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=0)
    p.send_query0()
    assert fc.sent == [(0, STATUS0_QUERY_ID, b"\xF0\x0F")]


def test_send_query1_payload():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=0)
    p.send_query1()
    assert fc.sent == [(0, STATUS1_QUERY_ID, b"\xF2\x2F")]


def test_dispatch_unknown_id_does_not_change_state():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    p.on_rx(FakeMsg(0xDEADBEEF, b"\x00" * 8))
    assert state.actual_rpm == 0
    assert state.has_received is False


def test_dispatch_status0_updates_state_and_timestamp():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0x00, 0x07, 0x46, 0b01000000, 0x02, 0x0C, 0x00, 0x8A])
    before = time.time()
    p.on_rx(FakeMsg(STATUS0_RESP_ID, data))
    assert state.actual_rpm == 1862
    assert state.bus_voltage == 524
    assert state.bus_current == 138
    assert state.flags["bus_ov"] is True
    assert state.flags["ctrl_oc"] is False
    assert state.last_rx_status0_ts >= before
    assert state.has_received is True


def test_dispatch_status1_updates_state():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0b10000000, 0b01000000, 0x00, 0x5D, 0x00, 0x5B, 0x4E, 0x4C])
    p.on_rx(FakeMsg(STATUS1_RESP_ID, data))
    assert state.phase_current_a == 93
    assert state.phase_current_b == 91
    assert state.motor_temp_1 == 78
    assert state.motor_temp_2 == 76
    assert state.flags["ntc1_err"] is True
    assert state.flags["fault_temp1"] is True


def test_dispatch_clears_old_flags():
    state = MotorState()
    state.flags["bus_ov"] = True
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])  # all zero
    p.on_rx(FakeMsg(STATUS0_RESP_ID, data))
    assert state.flags["bus_ov"] is False
