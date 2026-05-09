from charger.can_bus import encode_29bit_id
from charger.j1939_transport import J1939Transport
from charger.protocol_tables import PGN_TP_CM, PGN_TP_DT, TP_CM_BAM, PGN_BRM


def _bam_cm(pgn: int, src: int, total_len: int, n_packets: int) -> tuple:
    cm = bytes([TP_CM_BAM,
                total_len & 0xFF, (total_len >> 8) & 0xFF,
                n_packets, 0xFF,
                pgn & 0xFF, (pgn >> 8) & 0xFF, (pgn >> 16) & 0xFF])
    cid = encode_29bit_id(6, PGN_TP_CM, 0xFF, src)
    return cid, cm


def _dt(seq: int, src: int, chunk: bytes) -> tuple:
    cid = encode_29bit_id(6, PGN_TP_DT, 0xFF, src)
    return cid, bytes([seq]) + chunk.ljust(7, b"\xFF")


def test_single_frame_passes_through_as_complete_pgn():
    completes = []
    tp = J1939Transport(send_can=lambda *a: None, src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, src, p: completes.append((pgn, src, p)))
    cid = encode_29bit_id(6, 0x001E11, 0xF4, 0x56)
    tp.on_can_frame(cid, b"\x01\x02\x03\x04\x05\x06\x07\x08")
    # decode_29bit_id returns pgn=0x001E00 for PDU1 frames (pf=0x1E, ps=dst=0xF4);
    # the original 0x11 sub-function byte is overwritten by the destination in PDU1 encoding.
    assert completes == [(0x001E00, 0x56, b"\x01\x02\x03\x04\x05\x06\x07\x08")]


def test_bam_reassembles_brm_17_bytes():
    completes = []
    tp = J1939Transport(send_can=lambda *a: None, src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, src, p: completes.append((pgn, src, p)))
    payload = bytes(range(17))
    tp.on_can_frame(*_bam_cm(PGN_BRM, src=0xF4, total_len=17, n_packets=3))
    assert completes == []                              # not yet
    tp.on_can_frame(*_dt(1, 0xF4, payload[0:7]))
    tp.on_can_frame(*_dt(2, 0xF4, payload[7:14]))
    tp.on_can_frame(*_dt(3, 0xF4, payload[14:17]))
    assert len(completes) == 1
    pgn, src, data = completes[0]
    assert pgn == PGN_BRM and src == 0xF4
    assert data == payload


def test_out_of_order_dt_aborts_session():
    completes = []
    tp = J1939Transport(send_can=lambda *a: None, src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, s, p: completes.append((pgn, s, p)))
    tp.on_can_frame(*_bam_cm(PGN_BRM, src=0xF4, total_len=17, n_packets=3))
    tp.on_can_frame(*_dt(2, 0xF4, b"\x07" * 7))         # expected 1
    tp.on_can_frame(*_dt(3, 0xF4, b"\x0E" * 7))
    assert completes == []                              # session aborted


def test_concurrent_bam_from_two_sources_kept_separate():
    completes = []
    tp = J1939Transport(send_can=lambda *a: None, src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, s, p: completes.append((pgn, s, p)))
    pl_a = bytes(range(10))      # src 0xF4, 2 packets
    pl_b = bytes(range(50, 65))  # src 0xF1, 3 packets (15 bytes)
    tp.on_can_frame(*_bam_cm(PGN_BRM, 0xF4, 10, 2))
    tp.on_can_frame(*_bam_cm(PGN_BRM, 0xF1, 15, 3))
    tp.on_can_frame(*_dt(1, 0xF4, pl_a[0:7]))
    tp.on_can_frame(*_dt(1, 0xF1, pl_b[0:7]))
    tp.on_can_frame(*_dt(2, 0xF4, pl_a[7:10]))
    assert (PGN_BRM, 0xF4, pl_a) in completes
    tp.on_can_frame(*_dt(2, 0xF1, pl_b[7:14]))
    tp.on_can_frame(*_dt(3, 0xF1, pl_b[14:15]))
    assert (PGN_BRM, 0xF1, pl_b) in completes


def test_rx_timeout_clears_partial_session():
    completes = []
    now = [0.0]
    tp = J1939Transport(send_can=lambda *a: None, src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: now[0],
                        on_pgn_complete=lambda pgn, s, p: completes.append((pgn, s, p)),
                        rx_timeout_s=0.5)
    tp.on_can_frame(*_bam_cm(PGN_BRM, 0xF4, 17, 3))
    tp.on_can_frame(*_dt(1, 0xF4, bytes(range(7))))
    now[0] = 0.6
    tp.tick()                                           # > rx_timeout
    # late seq=2 should be ignored because session was cleared
    tp.on_can_frame(*_dt(2, 0xF4, bytes(range(7, 14))))
    tp.on_can_frame(*_dt(3, 0xF4, bytes(range(14, 17))))
    assert completes == []
