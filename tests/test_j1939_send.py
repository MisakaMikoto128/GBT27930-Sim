from charger.j1939_transport import J1939Transport
from charger.protocol_tables import PGN_BRM, PGN_TP_CM, PGN_TP_DT, TP_CM_BAM


class _CapturingClock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now
    def advance(self, dt): self.now += dt


def test_short_payload_sent_as_single_frame_no_tp():
    sent = []
    clk = _CapturingClock()
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6, dt_interval_s=0.021, clock=clk)
    tp.send_pgn(pgn=0x001E11, dst=0xF4, payload=b"\x01\x02\x03\x04\x05\x06\x07\x08")
    assert len(sent) == 1
    cid, data = sent[0]
    assert data == b"\x01\x02\x03\x04\x05\x06\x07\x08"
    # 0x18 (prio 6) | 0x1E11 PDU1 -> dst 0xF4 -> 0x181EF456
    assert cid == 0x181EF456


def test_brm_17_byte_payload_sends_tp_cm_then_three_dt_pumped_by_tick():
    sent = []
    clk = _CapturingClock()
    tp = J1939Transport(send_can=lambda cid, d: sent.append((cid, d)),
                        src=0x56, priority=6, dt_interval_s=0.021, clock=clk)
    payload = bytes(range(17))   # 17 bytes
    tp.send_pgn(pgn=PGN_BRM, dst=0xFF, payload=payload)

    # First call enqueues; TP.CM is sent immediately
    assert len(sent) == 1
    cid, data = sent[0]
    # TP.CM control byte 32 (BAM), total len 17, packets 3, reserved 0xFF,
    # PGN low/mid/high little-endian
    assert data[0] == TP_CM_BAM
    assert data[1] == 17 and data[2] == 0
    assert data[3] == 3                              # ceil(17/7) = 3
    pgn_le = (PGN_BRM).to_bytes(3, "little")
    assert bytes(data[5:8]) == pgn_le

    # Tick 21 ms -> first DT
    clk.advance(0.021); tp.tick()
    assert len(sent) == 2
    assert sent[1][1][0] == 1                        # seq number
    assert bytes(sent[1][1][1:8]) == payload[0:7]

    clk.advance(0.021); tp.tick()
    assert sent[2][1][0] == 2
    assert bytes(sent[2][1][1:8]) == payload[7:14]

    clk.advance(0.021); tp.tick()
    assert sent[3][1][0] == 3
    assert bytes(sent[3][1][1:4]) == payload[14:17]
    assert bytes(sent[3][1][4:8]) == b"\xff\xff\xff\xff"


def test_send_pgn_rejects_payload_over_1785():
    tp = J1939Transport(send_can=lambda *a: None,
                        src=0x56, priority=6, dt_interval_s=0.021,
                        clock=lambda: 0.0)
    try:
        tp.send_pgn(0x001E00, dst=0xFF, payload=b"\x00" * 2000)
    except ValueError as e:
        assert "1785" in str(e)
    else:
        raise AssertionError("expected ValueError")
