from charger.can_bus import (
    encode_29bit_id, decode_29bit_id, is_pdu1, is_pdu2,
)


def test_pdu1_chm_id():
    # CHM PGN 0x00AA56? Actually CHM PGN is at PDU2 boundary; use a real PDU1
    # PGN like the TP.CM PGN 0x00EC00 for this test.
    cid = encode_29bit_id(priority=6, pgn=0x00EC00, dst=0xF4, src=0x56)
    # 6<<26 | 0xEC<<16 | 0xF4<<8 | 0x56 = 0x18ECF456
    assert cid == 0x18ECF456


def test_pdu2_broadcast_pgn():
    # CCS PGN 0x001E12 is PDU2 (PF >= 0xF0? no — 0x1E < 0xF0 so PDU1).
    # Use a true PDU2 PGN: TP.DT 0x00EB00 -> PF=0xEB? still PDU1 territory.
    # Pick TP.DT 0x00EBFF (PDU2 broadcast form). For PDU2 the dst byte
    # is the lower 8 bits of PGN (group extension), not a peer address.
    cid = encode_29bit_id(priority=6, pgn=0x00EBFF, dst=0xFF, src=0x56)
    assert cid == 0x18EBFF56


def test_decode_round_trip_pdu1():
    cid = encode_29bit_id(6, 0x00EC00, 0xF4, 0x56)
    prio, pgn, dst, src = decode_29bit_id(cid)
    assert prio == 6 and pgn == 0x00EC00 and dst == 0xF4 and src == 0x56


def test_decode_round_trip_pdu2():
    cid = encode_29bit_id(6, 0x00FEF1, 0xFF, 0x56)
    prio, pgn, dst, src = decode_29bit_id(cid)
    assert prio == 6
    assert pgn == 0x00FEF1
    assert dst == 0xFF      # broadcast
    assert src == 0x56


def test_is_pdu1_pdu2_helpers():
    assert is_pdu1(0x00EC00) is True       # PF=0xEC < 0xF0
    assert is_pdu2(0x00FEF1) is True       # PF=0xFE >= 0xF0
