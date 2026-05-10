"""QAbstractTableModel backed by a ring buffer of FrameLogEntry."""
from collections import deque
from typing import Deque

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, Qt

from charger.worker import FrameLogEntry


COLUMNS = ("时间", "方向", "PGN", "名称", "原始字节", "摘要")
# Frames whose bytes stay identical for long stretches in the steady state
# (so collapsing duplicates makes the log readable). CCS is intentionally
# NOT here: voltage/current/time-in-minutes all evolve, and dropping the
# repeats made it look like CCS had stopped firing when it hadn't.
PERIODIC_NAMES = {"CHM", "BCL"}


class FrameLogModel(QAbstractTableModel):
    def __init__(self, capacity: int = 5000, collapse_periodic: bool = True,
                 parent=None):
        super().__init__(parent)
        self._capacity = capacity
        self._collapse_periodic = collapse_periodic
        self._rows: Deque[FrameLogEntry] = deque()
        # last raw bytes seen per (direction, name) for collapsing
        self._last_raw: dict = {}

    # -- Qt overrides ------------------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid() or role != Qt.DisplayRole:
            return None
        e = self._rows[index.row()]
        col = index.column()
        if col == 0: return f"{e.timestamp:6.3f}"
        if col == 1: return e.direction
        if col == 2: return f"0x{e.pgn:06X}"
        if col == 3: return e.name
        if col == 4: return " ".join(f"{b:02X}" for b in e.raw)
        if col == 5: return e.summary
        return None

    def entry_at(self, row: int) -> FrameLogEntry:
        return self._rows[row]

    # -- public mutators ---------------------------------------------------

    def append(self, entry: FrameLogEntry) -> None:
        if (self._collapse_periodic
                and entry.name in PERIODIC_NAMES):
            key = (entry.direction, entry.name)
            if self._last_raw.get(key) == entry.raw:
                return
            self._last_raw[key] = entry.raw

        if len(self._rows) >= self._capacity:
            self.beginRemoveRows(QModelIndex(), 0, 0)
            self._rows.popleft()
            self.endRemoveRows()

        end = len(self._rows)
        self.beginInsertRows(QModelIndex(), end, end)
        self._rows.append(entry)
        self.endInsertRows()

    def clear(self) -> None:
        if not self._rows:
            return
        self.beginRemoveRows(QModelIndex(), 0, len(self._rows) - 1)
        self._rows.clear()
        self._last_raw.clear()
        self.endRemoveRows()

    def set_collapse_periodic(self, on: bool) -> None:
        self._collapse_periodic = on
