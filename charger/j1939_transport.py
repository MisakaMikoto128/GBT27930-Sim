"""J1939 transport-protocol BAM + CMDT receiver and BAM sender.

GB/T 27930 BMSes vary: some use BAM for BRM/BCP/BCS, others use CMDT
(Connection Mode, peer-to-peer with handshake). This implementation
receives both. The charger only initiates BAM for outgoing multi-frame
messages — it never initiates CMDT itself.

CMDT receive sequence (charger as responder):
    BMS  → charger : TP.CM RTS    (control=16, total_len, n_packets, max_per_cts, PGN)
    charger → BMS  : TP.CM CTS    (control=17, n_packets, next_seq, FF FF, PGN)
    BMS  → charger : TP.DT × n    (sequential 1..n)
    charger → BMS  : TP.CM EOMACK (control=19, total_len, n_packets, FF, PGN)

Single-thread use; called from ChargingWorker only.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, Optional

from charger.can_bus import encode_29bit_id, decode_29bit_id
from charger.protocol_tables import (
    PGN_TP_CM, PGN_TP_DT,
    TP_CM_RTS, TP_CM_CTS, TP_CM_EOM_ACK, TP_CM_BAM, TP_CM_ABORT,
)


SendCan = Callable[[int, bytes], None]
Clock = Callable[[], float]
PgnComplete = Callable[[int, int, bytes], None]


@dataclass
class _OutgoingBam:
    pgn: int
    dst: int
    payload: bytes
    next_seq: int = 1
    next_send_at: float = 0.0


@dataclass
class _IncomingSession:
    pgn: int
    total_len: int
    n_packets: int
    expected_seq: int = 1
    chunks: list = field(default_factory=list)
    deadline: float = 0.0
    is_cmdt: bool = False              # True ⇒ owe CTS / EOM_ACK to peer
    peer_addr: int = 0xFF              # source addr of BMS for CMDT replies


class J1939Transport:
    def __init__(self, send_can: SendCan, src: int, priority: int,
                 dt_interval_s: float, clock: Clock,
                 on_pgn_complete: Optional[PgnComplete] = None,
                 rx_timeout_s: float = 0.75):
        self._send_can = send_can
        self._src = src
        self._priority = priority
        self._dt_interval = dt_interval_s
        self._clock = clock
        self._on_pgn_complete = on_pgn_complete
        self._rx_timeout = rx_timeout_s

        self._tx_queue: Deque[_OutgoingBam] = deque()
        self._rx_state: Dict[int, _IncomingSession] = {}   # keyed by src

    # -- send ---------------------------------------------------------------

    def send_pgn(self, pgn: int, dst: int, payload: bytes) -> None:
        if len(payload) <= 8:
            cid = encode_29bit_id(self._priority, pgn, dst, self._src)
            data = payload.ljust(8, b"\xFF")
            self._send_can(cid, data)
            return
        if len(payload) > 1785:
            raise ValueError(
                f"BAM payload {len(payload)} > 1785 bytes (J1939 limit)")
        # send TP.CM BAM immediately
        n_packets = (len(payload) + 6) // 7
        cm = bytes([
            TP_CM_BAM,
            len(payload) & 0xFF, (len(payload) >> 8) & 0xFF,
            n_packets,
            0xFF,
            pgn & 0xFF, (pgn >> 8) & 0xFF, (pgn >> 16) & 0xFF,
        ])
        cm_id = encode_29bit_id(self._priority, PGN_TP_CM, 0xFF, self._src)
        self._send_can(cm_id, cm)
        bam = _OutgoingBam(pgn=pgn, dst=dst, payload=payload,
                           next_send_at=self._clock() + self._dt_interval)
        self._tx_queue.append(bam)

    def tick(self) -> None:
        now = self._clock()
        while self._tx_queue:
            bam = self._tx_queue[0]
            if now < bam.next_send_at:
                break
            self._send_dt_packet(bam)
            sent_bytes = (bam.next_seq - 1) * 7
            if sent_bytes >= len(bam.payload):
                self._tx_queue.popleft()
            else:
                bam.next_send_at = now + self._dt_interval
        # reap stale RX sessions; for CMDT also send an Abort to the peer
        stale = [src for src, s in self._rx_state.items() if now > s.deadline]
        for src in stale:
            sess = self._rx_state.pop(src)
            if sess.is_cmdt:
                self._send_tp_cm(sess.peer_addr, TP_CM_ABORT, [
                    1,                                  # connection abort reason
                    0xFF, 0xFF, 0xFF,
                    sess.pgn & 0xFF,
                    (sess.pgn >> 8) & 0xFF,
                    (sess.pgn >> 16) & 0xFF,
                ])

    def _send_dt_packet(self, bam: _OutgoingBam) -> None:
        seq = bam.next_seq
        start = (seq - 1) * 7
        chunk = bam.payload[start:start + 7].ljust(7, b"\xFF")
        data = bytes([seq]) + chunk
        dt_id = encode_29bit_id(self._priority, PGN_TP_DT, 0xFF, self._src)
        self._send_can(dt_id, data)
        bam.next_seq += 1

    # -- receive ------------------------------------------------------------

    def on_can_frame(self, cid: int, data: bytes) -> None:
        prio, pgn, dst, src = decode_29bit_id(cid)

        # ---- TP.CM dispatch (BAM start, CMDT RTS, abort, ...) ----
        if pgn == PGN_TP_CM and len(data) >= 8:
            ctrl = data[0]
            if ctrl == TP_CM_BAM:
                self._begin_session(src, data, is_cmdt=False)
                return
            if ctrl == TP_CM_RTS:
                self._begin_session(src, data, is_cmdt=True)
                return
            if ctrl == TP_CM_ABORT:
                # Peer told us to abort whatever session was running.
                self._rx_state.pop(src, None)
                return
            if ctrl in (TP_CM_CTS, TP_CM_EOM_ACK):
                # Charger never originates CMDT itself, so ACKs from peer
                # are ignored — no-op.
                return
            return

        # ---- TP.DT data fragment ----
        if pgn == PGN_TP_DT:
            sess = self._rx_state.get(src)
            if sess is None:
                return                                  # stray DT, ignore
            seq = data[0]
            if seq != sess.expected_seq:
                # Out-of-order. For CMDT abort the connection so the peer
                # restarts cleanly; for BAM just drop the session silently.
                if sess.is_cmdt:
                    self._send_tp_cm(sess.peer_addr, TP_CM_ABORT, [
                        2,                              # bad sequence number
                        0xFF, 0xFF, 0xFF,
                        sess.pgn & 0xFF,
                        (sess.pgn >> 8) & 0xFF,
                        (sess.pgn >> 16) & 0xFF,
                    ])
                self._rx_state.pop(src, None)
                return
            sess.chunks.append(bytes(data[1:8]))
            sess.expected_seq += 1
            sess.deadline = self._clock() + self._rx_timeout
            if seq == sess.n_packets:
                full = b"".join(sess.chunks)[: sess.total_len]
                self._rx_state.pop(src, None)
                if sess.is_cmdt:
                    # End of message acknowledgment back to the BMS.
                    self._send_tp_cm(sess.peer_addr, TP_CM_EOM_ACK, [
                        sess.total_len & 0xFF,
                        (sess.total_len >> 8) & 0xFF,
                        sess.n_packets,
                        0xFF,
                        sess.pgn & 0xFF,
                        (sess.pgn >> 8) & 0xFF,
                        (sess.pgn >> 16) & 0xFF,
                    ])
                if self._on_pgn_complete:
                    self._on_pgn_complete(sess.pgn, src, full)
            return

        # Single-frame PGN: hand straight to callback (≤8 bytes payload).
        if self._on_pgn_complete:
            self._on_pgn_complete(pgn, src, bytes(data))

    # -- internal helpers ---------------------------------------------------

    def _begin_session(self, src: int, data: bytes, *, is_cmdt: bool) -> None:
        total_len = data[1] | (data[2] << 8)
        n_packets = data[3]
        embedded_pgn = data[5] | (data[6] << 8) | (data[7] << 16)
        self._rx_state[src] = _IncomingSession(
            pgn=embedded_pgn,
            total_len=total_len,
            n_packets=n_packets,
            deadline=self._clock() + self._rx_timeout,
            is_cmdt=is_cmdt,
            peer_addr=src,
        )
        if is_cmdt:
            # Reply CTS: "send all n packets starting at seq 1".
            self._send_tp_cm(src, TP_CM_CTS, [
                n_packets,                              # max packets we can take
                1,                                      # next seq we expect
                0xFF, 0xFF,                             # reserved
                embedded_pgn & 0xFF,
                (embedded_pgn >> 8) & 0xFF,
                (embedded_pgn >> 16) & 0xFF,
            ])

    def _send_tp_cm(self, dst: int, ctrl: int, body_after_ctrl: list) -> None:
        """Build an 8-byte TP.CM frame and send it to the given peer."""
        payload = bytes([ctrl]) + bytes(body_after_ctrl)
        if len(payload) < 8:
            payload = payload.ljust(8, b"\xFF")
        cid = encode_29bit_id(self._priority, PGN_TP_CM, dst, self._src)
        self._send_can(cid, payload)
