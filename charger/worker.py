"""Background worker that owns CAN + J1939 + state machine on its own thread."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

from PyQt5.QtCore import QThread, pyqtSignal, pyqtSlot, Qt, QMetaObject

from charger.can_bus import ZlgCanBus, encode_29bit_id, decode_29bit_id, CanError
from charger.j1939_transport import J1939Transport
from charger.protocol import FRAME_CLASSES, PGN_TO_NAME
from charger.power_supply import MockPowerSupply, PowerSupply
from charger.state_machine import (
    ChargeStateMachine, ChargeState, Mode,
    SendFrame, StateChanged, Error, Info,
)
from config_manager import ChargerConfig


TICK_INTERVAL_S = 0.005


@dataclass
class FrameLogEntry:
    timestamp: float            # monotonic seconds from worker start
    direction: str              # "TX" or "RX"
    can_id: int
    pgn: int
    name: str                   # frame name or "TP.CM"/"TP.DT"/"UNKNOWN"
    raw: bytes
    summary: str                # one-line decoded summary or ""


class ChargingWorker(QThread):
    # ---- signals (worker -> UI, queued) -------------------------------
    frameLogged       = pyqtSignal(object)              # FrameLogEntry
    lastFrameUpdated  = pyqtSignal(str, object)         # (name, frame)
    stateChanged      = pyqtSignal(object, object)      # (ChargeState, ChargeState)
    errorRaised       = pyqtSignal(str, str)            # (category, detail)
    infoRaised        = pyqtSignal(str)
    psuReadingsTicked = pyqtSignal(float, float)        # (volts, amps)

    def __init__(self, bus, config: ChargerConfig,
                 psu: Optional[PowerSupply] = None, parent=None):
        super().__init__(parent)
        self._bus = bus
        self._cfg = config
        self._psu = psu or MockPowerSupply(
            ramp_v_per_s=config.mock_psu_ramp_v_per_s,
            clock=time.monotonic)
        self._stop_evt = threading.Event()
        self._t0 = 0.0

        self._transport: Optional[J1939Transport] = None
        self._sm: Optional[ChargeStateMachine] = None

        # operator commands (set on UI thread, drained on worker thread)
        self._pending_cmd_lock = threading.Lock()
        self._pending_cmds: list = []

    # ---- public operator API (callable from any thread) --------------

    def cmd_start(self):  self._enqueue("start")
    def cmd_pause(self):  self._enqueue("pause")
    def cmd_resume(self): self._enqueue("resume")
    def cmd_step(self):   self._enqueue("step")
    def cmd_skip(self):   self._enqueue("skip")
    def cmd_abort(self):  self._enqueue("abort")
    def cmd_reset(self):  self._enqueue("reset")

    def _enqueue(self, name: str):
        with self._pending_cmd_lock:
            self._pending_cmds.append(name)

    def request_stop(self):
        self._stop_evt.set()

    # ---- thread entry ------------------------------------------------

    def run(self):
        self._t0 = time.monotonic()
        clock = lambda: time.monotonic() - self._t0
        self._transport = J1939Transport(
            send_can=self._send_can_logged,
            src=self._cfg.src_addr,
            priority=self._cfg.priority,
            dt_interval_s=self._cfg.tp_dt_interval_ms / 1000.0,
            clock=clock,
            on_pgn_complete=self._on_pgn_complete,
        )
        self._sm = ChargeStateMachine(
            psu=self._psu, config=self._cfg, clock=clock)

        next_tick = time.monotonic()
        while not self._stop_evt.is_set():
            # 1. drain operator commands
            self._drain_commands()
            # 2. drain CAN RX
            self._drain_rx()
            # 3. tick transport (DT pump + RX timeouts)
            self._transport.tick()
            # 4. tick state machine
            now = clock()
            actions = self._sm.tick(now)
            self._dispatch_actions(actions)
            # 5. emit PSU readings at ~20 Hz piggybacking on the tick
            self.psuReadingsTicked.emit(
                self._psu.read_voltage(), self._psu.read_current())
            # 6. sleep until next tick
            next_tick += TICK_INTERVAL_S
            sleep_s = next_tick - time.monotonic()
            if sleep_s > 0:
                self._stop_evt.wait(sleep_s)

        # graceful shutdown
        try:
            self._psu.output_off()
        finally:
            pass

    # ---- internal helpers --------------------------------------------

    def _drain_commands(self):
        with self._pending_cmd_lock:
            cmds, self._pending_cmds = self._pending_cmds, []
        for cmd in cmds:
            method = {
                "start":  self._sm.start,
                "pause":  lambda: (self._sm.pause(), [])[1],
                "resume": lambda: (self._sm.resume(), [])[1],
                "step":   self._sm.step,
                "skip":   self._sm.skip,
                "abort":  self._sm.abort,
                "reset":  self._sm.reset,
            }.get(cmd)
            if method is None:
                continue
            actions = method()
            self._dispatch_actions(actions or [])

    def _drain_rx(self):
        try:
            frames = self._bus.recv()
        except CanError as e:
            self.errorRaised.emit("can", str(e))
            self._stop_evt.set()
            return
        for cid, data in frames:
            self._log_frame_rx(cid, data)
            self._transport.on_can_frame(cid, data)

    def _send_can_logged(self, cid: int, data: bytes):
        try:
            self._bus.send(cid, data)
        except CanError as e:
            self.errorRaised.emit("can", str(e))
            self._stop_evt.set()
            return
        self._log_frame_tx(cid, data)

    def _on_pgn_complete(self, pgn: int, src: int, payload: bytes):
        # NOTE: PGN value accuracy depends on GB/T 27930-2015 Appendix A.
        # With the current placeholder PGN values (e.g. PGN_BCL=0x001E11,
        # which is PDU1 with non-zero PS), encode_29bit_id overwrites the PS
        # byte with the destination address, and decode_29bit_id cannot
        # recover the original PGN. A BCL frame from the BMS would arrive
        # here with PGN 0x001E00 (BCP), not 0x001E11 (BCL). Verify all PGN
        # values against the standard (likely they should be PDU2, PF>=0xF0)
        # before live testing.
        name = PGN_TO_NAME.get(pgn, f"PGN_{pgn:#x}")
        cls = FRAME_CLASSES.get(name)
        if cls is None:
            return
        try:
            frame = cls.from_bytes(payload)
        except Exception as e:
            self.errorRaised.emit("can", f"decode {name} failed: {e}")
            return
        self.lastFrameUpdated.emit(name, frame)
        actions = self._sm.on_frame(name, frame)
        self._dispatch_actions(actions)

    def _dispatch_actions(self, actions):
        for a in actions:
            if isinstance(a, SendFrame):
                cid = encode_29bit_id(self._cfg.priority, FRAME_CLASSES[a.name].pgn,
                                       a.dst, self._cfg.src_addr)
                # Multi-frame frames go through transport (BAM); short ones direct
                payload = a.payload
                if len(payload) > 8:
                    self._transport.send_pgn(FRAME_CLASSES[a.name].pgn, a.dst, payload)
                else:
                    self._send_can_logged(cid, payload.ljust(8, b"\xFF"))
            elif isinstance(a, StateChanged):
                self.stateChanged.emit(a.src, a.dst)
            elif isinstance(a, Error):
                self.errorRaised.emit(a.category, a.detail)
            elif isinstance(a, Info):
                self.infoRaised.emit(a.detail)

    def _log_frame_tx(self, cid: int, data: bytes):
        name, pgn, summary = self._classify(cid, data)
        self.frameLogged.emit(FrameLogEntry(
            timestamp=time.monotonic() - self._t0, direction="TX",
            can_id=cid, pgn=pgn, name=name, raw=bytes(data), summary=summary))

    def _log_frame_rx(self, cid: int, data: bytes):
        name, pgn, summary = self._classify(cid, data)
        self.frameLogged.emit(FrameLogEntry(
            timestamp=time.monotonic() - self._t0, direction="RX",
            can_id=cid, pgn=pgn, name=name, raw=bytes(data), summary=summary))

    def _classify(self, cid: int, data: bytes):
        from charger.protocol_tables import PGN_TP_CM, PGN_TP_DT
        _prio, pgn, _dst, _src = decode_29bit_id(cid)
        if pgn == PGN_TP_CM:
            return "TP.CM", pgn, ""
        if pgn == PGN_TP_DT:
            return "TP.DT", pgn, ""
        name = PGN_TO_NAME.get(pgn, "UNKNOWN")
        return name, pgn, ""
