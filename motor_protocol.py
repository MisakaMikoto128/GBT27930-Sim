"""CAN frame encode/decode and scheduling for the 250kW motor protocol."""
import struct
import time
from typing import Callable, Optional

# Bit layout for 29-bit extended ID:
#   D28-D26  priority (3 bits)
#   D25-D13  receiver node id (13 bits)
#   D12-D8   sender node id (5 bits)
#   D7       data/status flag (1 bit, 0 = data)
#   D6-D0    msg_no (7 bits)

_CTRL_TO_MOTOR_BASE = (0b011 << 26) | (0x0400 << 13) | (0x01 << 8)
_MOTOR_TO_CTRL_BASE = (0b010 << 26) | (0x0001 << 13) | (0x0E << 8)

STATUS0_QUERY_ID = _CTRL_TO_MOTOR_BASE | 1   # 0x0C800101
SPEED_CMD_ID     = _CTRL_TO_MOTOR_BASE | 2   # 0x0C800102
STATUS1_QUERY_ID = _CTRL_TO_MOTOR_BASE | 3   # 0x0C800103

STATUS0_RESP_ID  = _MOTOR_TO_CTRL_BASE | 1   # 0x08002E01
STATUS1_RESP_ID  = _MOTOR_TO_CTRL_BASE | 2   # 0x08002E02

STATUS0_QUERY_PAYLOAD = b"\xF0\x0F"
STATUS1_QUERY_PAYLOAD = b"\xF2\x2F"


def encode_speed(rpm) -> bytes:
    """Encode an int16 r/min value as 2 bytes big-endian (two's complement)."""
    rpm = int(rpm)
    rpm = max(-32768, min(32767, rpm))
    raw = rpm & 0xFFFF
    return bytes([(raw >> 8) & 0xFF, raw & 0xFF])


def decode_status0(data: bytes):
    """Returns (rpm, bus_voltage, bus_current, flags1_byte, flags4_byte)."""
    if len(data) < 8:
        raise ValueError(f"status0 payload too short: {len(data)}")
    flags1 = data[0]
    rpm = struct.unpack(">h", data[1:3])[0]
    flags4 = data[3]
    volt = struct.unpack(">h", data[4:6])[0]
    curr = struct.unpack(">h", data[6:8])[0]
    return rpm, volt, curr, flags1, flags4


def decode_status1(data: bytes):
    """Returns (ia, ib, motor_temp_1, motor_temp_2, flags1_byte, flags2_byte)."""
    if len(data) < 8:
        raise ValueError(f"status1 payload too short: {len(data)}")
    flags1 = data[0]
    flags2 = data[1]
    ia = struct.unpack(">h", data[2:4])[0]
    ib = struct.unpack(">h", data[4:6])[0]
    t1 = data[6]
    t2 = data[7]
    return ia, ib, t1, t2, flags1, flags2


from motor_state import (
    MotorState,
    STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
    STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS,
)


def _apply_byte_flags(flags_dict, byte_val: int, bit_table):
    """Bit table is in Bit7..Bit0 order; apply to flags_dict."""
    for i, (key, label) in enumerate(bit_table):
        bit_index = 7 - i
        flags_dict[key] = bool((byte_val >> bit_index) & 1)


class MotorProtocol:
    """Encodes outgoing commands and decodes incoming status frames into MotorState.

    Pure logic class; timer wiring lives in MotorWidget.
    """

    def __init__(self, can, state: MotorState, channel: int = 0):
        self._can = can
        self._state = state
        self._channel = channel

    def send_speed_setpoint(self, rpm: int) -> None:
        self._can.send_data(self._channel, SPEED_CMD_ID, encode_speed(rpm))

    def send_query0(self) -> None:
        self._can.send_data(self._channel, STATUS0_QUERY_ID, STATUS0_QUERY_PAYLOAD)

    def send_query1(self) -> None:
        self._can.send_data(self._channel, STATUS1_QUERY_ID, STATUS1_QUERY_PAYLOAD)

    def on_rx(self, msg) -> None:
        cid = msg.can_id & 0x1FFFFFFF
        if cid == STATUS0_RESP_ID:
            self._handle_status0(msg.data)
        elif cid == STATUS1_RESP_ID:
            self._handle_status1(msg.data)

    def _handle_status0(self, data: bytes) -> None:
        try:
            rpm, volt, curr, f1, f4 = decode_status0(data)
        except ValueError:
            return
        s = self._state
        s.actual_rpm = rpm
        s.bus_voltage = volt
        s.bus_current = curr
        _apply_byte_flags(s.flags, f1, STATUS0_FLAGS1_BITS)
        _apply_byte_flags(s.flags, f4, STATUS0_FLAGS4_BITS)
        s.last_rx_status0_ts = time.time()
        s.has_received = True

    def _handle_status1(self, data: bytes) -> None:
        try:
            ia, ib, t1, t2, f1, f2 = decode_status1(data)
        except ValueError:
            return
        s = self._state
        s.phase_current_a = ia
        s.phase_current_b = ib
        s.motor_temp_1 = t1
        s.motor_temp_2 = t2
        _apply_byte_flags(s.flags, f1, STATUS1_FLAGS1_BITS)
        _apply_byte_flags(s.flags, f2, STATUS1_FLAGS2_BITS)
        s.last_rx_status1_ts = time.time()
        s.has_received = True
