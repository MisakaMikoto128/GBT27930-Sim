"""J1939 transport-protocol BAM sender + receiver.

Connection-mode (CMDT) is not implemented; GB/T 27930 uses BAM for BRM/BCP.
Single-thread use; called from ChargingWorker only.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, Optional, Tuple

from charger.can_bus import encode_29bit_id, decode_29bit_id, is_pdu1
from charger.protocol_tables import (
    PGN_TP_CM, PGN_TP_DT, TP_CM_BAM,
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
        self._rx_state: Dict[int, "_IncomingBam"] = {}   # keyed by src

    # -- send ---------------------------------------------------------------

    def send_pgn(self, pgn: int, dst: int, payload: bytes) -> None:
        if len(payload) <= 8:
            cid = encode_29bit_id(self._priority, pgn, dst, self._src)
            # pad to 8 bytes for fixed-length CAN frame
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
        # enqueue DTs
        bam = _OutgoingBam(pgn=pgn, dst=dst, payload=payload,
                           next_send_at=self._clock() + self._dt_interval)
        self._tx_queue.append(bam)

    def tick(self) -> None:
        now = self._clock()
        while self._tx_queue:
            bam = self._tx_queue[0]
            if now < bam.next_send_at:
                return
            self._send_dt_packet(bam)
            sent_bytes = (bam.next_seq - 1) * 7
            if sent_bytes >= len(bam.payload):
                self._tx_queue.popleft()
            else:
                bam.next_send_at = now + self._dt_interval

    def _send_dt_packet(self, bam: _OutgoingBam) -> None:
        seq = bam.next_seq
        start = (seq - 1) * 7
        chunk = bam.payload[start:start + 7].ljust(7, b"\xFF")
        data = bytes([seq]) + chunk
        dt_id = encode_29bit_id(self._priority, PGN_TP_DT, 0xFF, self._src)
        self._send_can(dt_id, data)
        bam.next_seq += 1

    # -- receive (filled in next task) -------------------------------------

    def on_can_frame(self, cid: int, data: bytes) -> Optional[Tuple[int, int, bytes]]:
        return None
