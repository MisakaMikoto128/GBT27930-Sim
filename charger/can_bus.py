"""ZLG ControlCAN wrapper + J1939 29-bit ID utilities."""
from typing import Optional, Tuple

from HDL_CAN import CANDev, CANMsg


def is_pdu1(pgn: int) -> bool:
    """PDU1 (PF<0xF0): PGN's low byte is the destination address."""
    return ((pgn >> 8) & 0xFF) < 0xF0


def is_pdu2(pgn: int) -> bool:
    return not is_pdu1(pgn)


def encode_29bit_id(priority: int, pgn: int, dst: int, src: int) -> int:
    """Build a 29-bit J1939 CAN identifier.

    PDU1: low byte of PGN is forced to `dst`.
    PDU2: low byte of PGN is the group-extension byte (broadcast).
    """
    if is_pdu1(pgn):
        pgn_field = (pgn & 0x3FF00) | (dst & 0xFF)
    else:
        pgn_field = pgn & 0x3FFFF
    return ((priority & 0x7) << 26) | (pgn_field << 8) | (src & 0xFF)


def decode_29bit_id(cid: int) -> Tuple[int, int, int, int]:
    """Return (priority, pgn, dst, src). For PDU2, dst is set to 0xFF."""
    prio = (cid >> 26) & 0x7
    src  = cid & 0xFF
    pf   = (cid >> 16) & 0xFF
    ps   = (cid >> 8)  & 0xFF
    if pf < 0xF0:
        pgn = (pf << 8)         # PDU1: ps belongs to dst
        dst = ps
    else:
        pgn = (pf << 8) | ps    # PDU2: ps is part of PGN
        dst = 0xFF
    # data-page bit (top bit of upper PGN byte) is implied 0 for GB/T 27930
    return prio, pgn, dst, src


# ZlgCanBus is implemented in Task 7.
class ZlgCanBus:
    pass  # filled in next task
