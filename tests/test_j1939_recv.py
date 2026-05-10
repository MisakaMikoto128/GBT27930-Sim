from charger.can_bus import encode_29bit_id
from charger.j1939_transport import J1939Transport
from charger.protocol_tables import (
    PGN_TP_CM, PGN_TP_DT, TP_CM_BAM, TP_CM_RTS, TP_CM_CTS, TP_CM_EOM_ACK,
    TP_CM_ABORT, PGN_BRM,
)


def _rts_cm(pgn: int, src: int, total_len: int, n_packets: int,
            dst: int = 0x56) -> tuple:
    cm = bytes([TP_CM_RTS,
                total_len & 0xFF, (total_len >> 8) & 0xFF,
                n_packets, 0xFF,
                pgn & 0xFF, (pgn >> 8) & 0xFF, (pgn >> 16) & 0xFF])
    cid = encode_29bit_id(6, PGN_TP_CM, dst, src)
    return cid, cm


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


# ---------------------------------------------------------------------------
# CMDT (Connection Mode) — peer-to-peer with handshake.  Real GB/T 27930
# BMSes routinely use CMDT instead of BAM for BRM/BCP/BCS.  See worker
# log capture: BMS sent control byte 0x10 (RTS), not 0x20 (BAM).
# ---------------------------------------------------------------------------


def test_cmdt_rts_triggers_cts_response():
    """RTS from BMS must elicit a CTS reply addressed back to the BMS."""
    sent = []
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0)
    # BMS at 0xF4 wants to send 49-byte BRM in 7 packets, addressed to charger 0x56.
    tp.on_can_frame(*_rts_cm(PGN_BRM, src=0xF4, total_len=49, n_packets=7))
    assert len(sent) == 1
    cts_cid, cts_data = sent[0]
    # CTS payload: ctrl=17, n_packets=7, next_seq=1, FF FF, PGN(LE).
    assert cts_data[0] == TP_CM_CTS
    assert cts_data[1] == 7
    assert cts_data[2] == 1
    assert cts_data[5:8] == (PGN_BRM).to_bytes(3, "little")
    # CTS must be sent BACK to the BMS (dst=0xF4, src=0x56).
    expected_cid = encode_29bit_id(6, PGN_TP_CM, 0xF4, 0x56)
    assert cts_cid == expected_cid


def test_cmdt_full_brm_reassembly_then_eom_ack():
    """After all DT packets arrive, charger must send EOM ACK and surface payload."""
    sent = []
    completes = []
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, s, p: completes.append((pgn, s, p)))
    payload = bytes(range(49))
    # Stage 1: BMS RTS, charger replies CTS.
    tp.on_can_frame(*_rts_cm(PGN_BRM, src=0xF4, total_len=49, n_packets=7))
    assert sent[-1][1][0] == TP_CM_CTS
    # Stage 2: BMS sends 7 DT packets.
    for seq in range(1, 8):
        tp.on_can_frame(*_dt(seq, 0xF4, payload[(seq - 1) * 7:seq * 7]))
    # Last DT triggers EOM ACK + on_pgn_complete.
    eom_cid, eom_data = sent[-1]
    assert eom_data[0] == TP_CM_EOM_ACK
    assert eom_data[1] == 49 and eom_data[2] == 0     # total_len LE
    assert eom_data[3] == 7                           # n_packets
    assert eom_data[5:8] == (PGN_BRM).to_bytes(3, "little")
    # EOM ACK must go back to the BMS.
    assert eom_cid == encode_29bit_id(6, PGN_TP_CM, 0xF4, 0x56)
    # Reassembled payload makes it to the application.
    assert completes == [(PGN_BRM, 0xF4, payload)]


def test_cmdt_abort_from_peer_clears_session_silently():
    sent = []
    completes = []
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0,
                        on_pgn_complete=lambda pgn, s, p: completes.append((pgn, s, p)))
    tp.on_can_frame(*_rts_cm(PGN_BRM, src=0xF4, total_len=49, n_packets=7))
    sent.clear()
    abort_cid = encode_29bit_id(6, PGN_TP_CM, 0x56, 0xF4)
    tp.on_can_frame(abort_cid, bytes([TP_CM_ABORT, 1, 0xFF, 0xFF, 0xFF,
                                      PGN_BRM & 0xFF, 0x02, 0x00]))
    # Late DTs from the aborted session must be dropped.
    tp.on_can_frame(*_dt(1, 0xF4, bytes(range(7))))
    assert completes == []
    assert sent == []                                  # no echo back


def test_cmdt_bad_sequence_aborts_with_reason_code_2():
    sent = []
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6,
                        dt_interval_s=0.021, clock=lambda: 0.0)
    tp.on_can_frame(*_rts_cm(PGN_BRM, src=0xF4, total_len=49, n_packets=7))
    sent.clear()
    # BMS sends seq=2 first instead of seq=1 → charger should abort.
    tp.on_can_frame(*_dt(2, 0xF4, bytes(range(7))))
    assert len(sent) == 1
    assert sent[0][1][0] == TP_CM_ABORT
    assert sent[0][1][1] == 2                          # bad sequence reason
