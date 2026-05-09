"""Frame log view: TableView + filter row + byte inspector below."""
from PyQt5.QtCore import (QSortFilterProxyModel, Qt, pyqtSignal)
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QLineEdit, QPushButton, QTableView,
    QVBoxLayout, QWidget,
)
from qfluentwidgets import (BodyLabel, CaptionLabel, CheckBox, PushButton,
                             StrongBodyLabel)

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
        self.btn_clear  = PushButton("清空", self)
        self.btn_follow = CheckBox("跟随尾部", self); self.btn_follow.setChecked(True)
        h.addWidget(self.btn_follow); h.addWidget(self.btn_clear)
        v.addLayout(h)

        # table
        self.table = QTableView(self)
        self.table.setModel(self._proxy)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setStretchLastSection(True)
        mono = QFont("Consolas"); mono.setStyleHint(QFont.Monospace)
        self.table.setFont(mono)
        v.addWidget(self.table, stretch=1)

        # byte inspector
        self.inspector = StrongBodyLabel("选中一行查看字节级解析", self)
        self.inspector.setWordWrap(True)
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
        self.table.selectionModel().currentRowChanged.connect(self._on_row_selected)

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

    @staticmethod
    def _format_inspector(e: FrameLogEntry) -> str:
        parts = [f"{e.name}  PGN=0x{e.pgn:06X}  {e.direction}",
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
