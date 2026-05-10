"""Frame log view: TableView + filter row + byte inspector below.

Operator workflow notes
-----------------------
- Click a row to populate the byte inspector.
- Multi-select rows (Ctrl+click / Shift+click) and press **Ctrl+C** to
  copy them as TSV (timestamp / direction / PGN / name / raw / summary).
- Use **复制选中** to copy selected rows + the inspector parse to the
  clipboard in one go.  Paste into a chat message and the formatting
  survives.
- Use **导出 TXT** to save *all currently visible rows* (after filters
  are applied) and the inspector parse for the focused row to a file.
"""
import os
from datetime import datetime

from PyQt5.QtCore import QSortFilterProxyModel, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLineEdit,
    QShortcut, QTableView, QVBoxLayout,
)
from qfluentwidgets import BodyLabel, CheckBox, PushButton, StrongBodyLabel

from charger.protocol import FRAME_CLASSES
from charger.protocol_tables import FRAME_SPECS
from charger.worker import FrameLogEntry
from ui.frame_log_model import FrameLogModel


class _FilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._dir_filter = ""        # "" | "TX" | "RX"
        self._name_filter = ""

    def set_direction(self, d: str): self._dir_filter = d; self.invalidateFilter()
    def set_name(self, n: str):      self._name_filter = n.upper().strip(); self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent) -> bool:
        m = self.sourceModel()
        e: FrameLogEntry = m.entry_at(row)
        if self._dir_filter and e.direction != self._dir_filter:
            return False
        if self._name_filter and self._name_filter not in e.name:
            return False
        return True


class FrameLogView(QFrame):
    """Composite: filter row + table + byte inspector."""

    clearRequested = pyqtSignal()

    def __init__(self, model: FrameLogModel, parent=None):
        super().__init__(parent)
        self.setObjectName("FrameLogBox")
        self.setStyleSheet(
            "#FrameLogBox{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        self._model = model
        self._proxy = _FilterProxy(self)
        self._proxy.setSourceModel(model)
        self._build()
        # auto-follow tail when new rows append
        self._follow_tail = True
        model.rowsInserted.connect(self._maybe_scroll_to_bottom)

    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)

        # filter row
        h = QHBoxLayout()
        h.addWidget(BodyLabel("方向", self))
        self.cb_tx = CheckBox("TX", self); self.cb_tx.setChecked(True)
        self.cb_rx = CheckBox("RX", self); self.cb_rx.setChecked(True)
        h.addWidget(self.cb_tx); h.addWidget(self.cb_rx)
        h.addSpacing(12)
        h.addWidget(BodyLabel("名称", self))
        self.ed_name = QLineEdit(self); self.ed_name.setPlaceholderText("BCL,BCS,…")
        self.ed_name.setMaximumWidth(160)
        h.addWidget(self.ed_name)
        h.addSpacing(12)
        self.cb_collapse = CheckBox("折叠周期帧", self); self.cb_collapse.setChecked(True)
        h.addWidget(self.cb_collapse)
        h.addStretch()
        self.btn_copy   = PushButton("复制选中", self)
        self.btn_export = PushButton("导出 TXT", self)
        self.btn_clear  = PushButton("清空", self)
        self.btn_follow = CheckBox("跟随尾部", self); self.btn_follow.setChecked(True)
        h.addWidget(self.btn_follow)
        h.addWidget(self.btn_copy)
        h.addWidget(self.btn_export)
        h.addWidget(self.btn_clear)
        v.addLayout(h)

        # table — multi-select + native Ctrl+C support.
        self.table = QTableView(self)
        self.table.setModel(self._proxy)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setStretchLastSection(True)
        mono = QFont("Consolas"); mono.setStyleHint(QFont.Monospace)
        self.table.setFont(mono)
        v.addWidget(self.table, stretch=1)

        # byte inspector — selectable so the operator can copy from it directly.
        self.inspector = StrongBodyLabel("选中一行查看字节级解析", self)
        self.inspector.setWordWrap(True)
        self.inspector.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.inspector.setStyleSheet(
            "background:#f3f5f9;border:1px solid #d6dee9;border-radius:6px;"
            "padding:6px;font-family:Consolas;")
        self.inspector.setMinimumHeight(80)
        v.addWidget(self.inspector)

        # signals
        self.cb_tx.stateChanged.connect(self._update_filter)
        self.cb_rx.stateChanged.connect(self._update_filter)
        self.ed_name.textChanged.connect(self._proxy.set_name)
        self.cb_collapse.toggled.connect(self._model.set_collapse_periodic)
        self.btn_follow.toggled.connect(self._set_follow)
        self.btn_clear.clicked.connect(self._on_clear)
        self.btn_copy.clicked.connect(self._on_copy_selected)
        self.btn_export.clicked.connect(self._on_export_txt)
        self.table.selectionModel().currentRowChanged.connect(self._on_row_selected)

        # Ctrl+C anywhere in the table copies the selected rows as TSV.
        QShortcut(QKeySequence.Copy, self.table,
                  activated=self._on_copy_selected)

    def _update_filter(self):
        if self.cb_tx.isChecked() and self.cb_rx.isChecked():
            self._proxy.set_direction("")
        elif self.cb_tx.isChecked():
            self._proxy.set_direction("TX")
        elif self.cb_rx.isChecked():
            self._proxy.set_direction("RX")
        else:
            self._proxy.set_direction("__none__")

    def _set_follow(self, on: bool):
        self._follow_tail = on
        if on:
            self.table.scrollToBottom()

    def _maybe_scroll_to_bottom(self, *_):
        if self._follow_tail:
            self.table.scrollToBottom()

    def _on_clear(self):
        self._model.clear()

    def _on_row_selected(self, current, _previous):
        if not current.isValid():
            self.inspector.setText("选中一行查看字节级解析")
            return
        src_row = self._proxy.mapToSource(current).row()
        e = self._model.entry_at(src_row)
        self.inspector.setText(self._format_inspector(e))

    # ---- copy / export -----------------------------------------------------

    def _selected_entries(self) -> list:
        """Source-model FrameLogEntry list for the currently selected rows."""
        sel = self.table.selectionModel().selectedRows()
        rows = sorted(self._proxy.mapToSource(idx).row() for idx in sel)
        return [self._model.entry_at(r) for r in rows]

    def _visible_entries(self) -> list:
        """Source-model FrameLogEntry list for every row passing the filters."""
        out = []
        for view_row in range(self._proxy.rowCount()):
            src_row = self._proxy.mapToSource(self._proxy.index(view_row, 0)).row()
            out.append(self._model.entry_at(src_row))
        return out

    @staticmethod
    def _format_table_rows(entries: list) -> str:
        """TSV header + rows, ready to paste anywhere."""
        lines = ["ts\tdir\tCAN_id\tPGN\tname\traw\tsummary"]
        for e in entries:
            raw_hex = " ".join(f"{b:02X}" for b in e.raw)
            lines.append(
                f"{e.timestamp:.3f}\t{e.direction}\t0x{e.can_id:08X}\t"
                f"0x{e.pgn:06X}\t{e.name}\t{raw_hex}\t{e.summary}")
        return "\n".join(lines)

    def _on_copy_selected(self):
        entries = self._selected_entries()
        if not entries:
            return
        text = self._format_table_rows(entries)
        # If exactly one row is selected, also append its decoded breakdown
        # so a one-row copy is self-contained for sharing.
        if len(entries) == 1:
            text += "\n\n" + self._format_inspector(entries[0])
        QApplication.clipboard().setText(text)

    def _on_export_txt(self):
        entries = self._visible_entries()
        if not entries:
            return
        default_name = "frame_log_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".txt"
        default_dir = os.path.abspath("logs")
        os.makedirs(default_dir, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self, "导出报文日志", os.path.join(default_dir, default_name),
            "Text Files (*.txt);;All Files (*)")
        if not path:
            return
        body = self._format_table_rows(entries)
        # Append the parse of whichever row currently feeds the inspector.
        cur = self.table.selectionModel().currentIndex()
        if cur.isValid():
            src_row = self._proxy.mapToSource(cur).row()
            body += "\n\n# Decoded view of focused row:\n"
            body += self._format_inspector(self._model.entry_at(src_row))
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)

    @staticmethod
    def _format_inspector(e: FrameLogEntry) -> str:
        parts = [f"{e.name}  PGN=0x{e.pgn:06X}  CAN_id=0x{e.can_id:08X}  {e.direction}",
                 f"raw: {' '.join(f'{b:02X}' for b in e.raw)}"]
        spec = FRAME_SPECS.get(e.name)
        cls = FRAME_CLASSES.get(e.name)
        if spec and cls and len(e.raw) >= cls.payload_len:
            try:
                from charger.protocol_tables import unpack_fields
                values = unpack_fields(spec, e.raw[:cls.payload_len])
                for f in spec:
                    chunk = e.raw[f.byte_offset:f.byte_offset + f.length]
                    raw_int = int.from_bytes(chunk, "little", signed=f.signed)
                    parts.append(
                        f"  {f.name}: raw=0x{raw_int:X} -> "
                        f"{values[f.name]:.3f} {f.unit}")
            except Exception as ex:
                parts.append(f"(decode error: {ex})")
        return "\n".join(parts)
