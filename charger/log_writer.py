"""Per-session CSV-style frame log + events log."""
import os
from datetime import datetime
from typing import Optional, TextIO

from charger.worker import FrameLogEntry


class SessionLogger:
    def __init__(self, log_dir: str = "logs"):
        os.makedirs(log_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self.frames_path  = os.path.join(log_dir, f"charge_session_{ts}.log")
        self.events_path  = os.path.join(log_dir, f"charge_session_{ts}.events.log")
        self._frames: Optional[TextIO] = open(self.frames_path, "w",
                                              encoding="utf-8", buffering=1)
        self._events: Optional[TextIO] = open(self.events_path, "w",
                                              encoding="utf-8", buffering=1)
        self._frames.write("ts,dir,can_id,pgn,name,raw,summary\n")

    def on_frame(self, e: FrameLogEntry):
        if self._frames is None:
            return
        raw = " ".join(f"{b:02X}" for b in e.raw)
        line = f"{e.timestamp:.3f},{e.direction},0x{e.can_id:08X},0x{e.pgn:06X},{e.name},{raw},{e.summary}\n"
        self._frames.write(line)

    def on_state_changed(self, src, dst):
        if self._events is None: return
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._events.write(f"[{ts}] state: {src.name} -> {dst.name}\n")

    def on_error(self, category: str, detail: str):
        if self._events is None: return
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._events.write(f"[{ts}] ### ERROR ### category={category} detail={detail}\n")

    def close(self):
        for f in (self._frames, self._events):
            if f is not None:
                f.close()
        self._frames = self._events = None
