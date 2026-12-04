# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""PyQt6 Desktop GUI for M-VAVE Chocolate & Chocolate Plus MIDI foot controllers."""

from __future__ import annotations

import copy
import sys
import threading
import time
from pathlib import Path

try:
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    from PyQt6.QtGui import QColor, QFont, QPalette
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QDialogButtonBox,
        QFileDialog,
        QFormLayout,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QInputDialog,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QSplitter,
        QStatusBar,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:
    raise SystemExit(
        "PyQt6 is required for the GUI. Install it (e.g. 'sudo pacman -S python-pyqt6' or 'pip install PyQt6')."
    ) from exc

from . import __version__
from .device import open_pedal
from .memory import (
    apply_device_config,
    config_to_toml,
    decode_memory,
    diff_configs,
    load_toml_file,
    plan_writes,
    regions,
    single_bytes,
)
from .models import (
    CHOCOLATE,
    CHOCOLATE_PLUS,
    INTERFACES,
    MODELS_BY_KEY,
    MSG_TYPE_CC,
    MSG_TYPE_LABELS,
    MSG_TYPE_NOTE_OFF,
    MSG_TYPE_NOTE_ON,
    MSG_TYPE_PC,
    PEDALS,
    SLOTS,
    WORKING_MODES,
    BankMessage,
    ChocolateError,
    CustomControlEntry,
    DeviceConfig,
    ExpressionCode,
    PedalConfig,
    bank_labels_for_mode,
    working_mode_description,
    working_mode_slug,
)
from .monitor import MidiEvent, monitor_pedal
from .profiles import ProfileStore

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #16181d;
    color: #e5e7eb;
}
QWidget {
    color: #e5e7eb;
    font-size: 13px;
}
QGroupBox {
    border: 1px solid #2b303b;
    border-radius: 8px;
    margin-top: 12px;
    padding: 10px;
    background-color: #1d2027;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #93c5fd;
}
QPushButton {
    background-color: #272b35;
    border: 1px solid #373d4a;
    border-radius: 6px;
    padding: 6px 12px;
    color: #f3f4f6;
}
QPushButton:hover {
    background-color: #323846;
    border-color: #4b5563;
}
QPushButton:pressed {
    background-color: #1f242d;
}
QPushButton:disabled {
    color: #6b7280;
    background-color: #1d2027;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#dangerBtn {
    background-color: #7f1d1d;
    border-color: #991b1b;
}
QPushButton#dangerBtn:hover {
    background-color: #991b1b;
}
QPushButton[footswitch="true"] {
    background-color: #20242d;
    border: 2px solid #323846;
    border-radius: 10px;
    padding: 10px;
    text-align: left;
    min-height: 76px;
}
QPushButton[footswitch="true"]:hover {
    border-color: #60a5fa;
}
QPushButton[footswitch="true"][selected="true"] {
    background-color: #1e293b;
    border: 2px solid #3b82f6;
}
QListWidget, QTableWidget, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {
    background-color: #121419;
    border: 1px solid #2e3440;
    border-radius: 6px;
    padding: 4px 6px;
    color: #f3f4f6;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #1a1d24;
    color: #f3f4f6;
    border: 1px solid #374151;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 4px 8px;
    background-color: #1a1d24;
    color: #f3f4f6;
}
QComboBox QAbstractItemView::item:selected,
QComboBox QAbstractItemView::item:hover {
    background-color: #2563eb;
    color: #ffffff;
}
QMenu, QToolTip {
    background-color: #1a1d24;
    color: #f3f4f6;
    border: 1px solid #374151;
}
QCheckBox {
    spacing: 8px;
    color: #e5e7eb;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #4b5563;
    background-color: #121419;
}
QCheckBox::indicator:hover {
    border-color: #60a5fa;
}
QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #3b82f6;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background-color: #121419;
    border: none;
    width: 10px;
    height: 10px;
    margin: 0;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background-color: #374151;
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background-color: #4b5563;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
    background: none;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: none;
}
QHeaderView::section {
    background-color: #222630;
    color: #cbd5e1;
    border: none;
    border-bottom: 1px solid #2e3440;
    padding: 5px;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #2b303b;
    border-radius: 6px;
    background-color: #191c22;
}
QTabBar::tab {
    background-color: #20242d;
    color: #9ca3af;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}
QProgressBar {
    border: 1px solid #2e3440;
    border-radius: 5px;
    text-align: center;
    background-color: #121419;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 4px;
}
"""


# ------------------------------------------------------------------ Worker Thread

class WriteWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finished_ok = pyqtSignal(str, int)
    failed = pyqtSignal(str)

    def __init__(
        self,
        device_path: str | None,
        store: ProfileStore,
        old_mem: bytearray,
        new_mem: bytearray,
    ):
        super().__init__()
        self.device_path = device_path
        self.store = store
        self.old_mem = bytearray(old_mem)
        self.new_mem = bytearray(new_mem)

    def run(self) -> None:
        try:
            with open_pedal(self.device_path, allow_seq_fallback=False) as dev:
                bk, count = dev.safe_write(
                    self.old_mem,
                    self.new_mem,
                    backup_fn=self.store.save_backup,
                    progress_cb=lambda s, t, m: self.progress.emit(s, t, m),
                )
                self.finished_ok.emit(str(bk or ""), count)
        except Exception as exc:
            self.failed.emit(str(exc))


class MonitorWorker(QThread):
    """Background worker that streams live MIDI events from the pedal."""

    event_received = pyqtSignal(object)
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    def __init__(self, device_path: str | None):
        super().__init__()
        self.device_path = device_path
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            monitor_pedal(
                lambda ev: self.event_received.emit(ev),
                device_path=self.device_path,
                stop_event=self._stop_event,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.stopped.emit()


# ------------------------------------------------------------------ Dialogs

class MessageDialog(QDialog):
    """Add or edit a single MIDI message slot."""

    def __init__(self, parent: QWidget | None = None, existing: BankMessage | None = None):
        super().__init__(parent)
        self.setWindowTitle("Edit MIDI Message" if existing else "Add MIDI Message")
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox()
        for code in (MSG_TYPE_CC, MSG_TYPE_PC, MSG_TYPE_NOTE_ON, MSG_TYPE_NOTE_OFF):
            self.type_combo.addItem(MSG_TYPE_LABELS[code], code)

        self.ch_spin = QSpinBox()
        self.ch_spin.setRange(1, 16)

        self.d1_label = QLabel("CC Number:")
        self.d1_spin = QSpinBox()
        self.d1_spin.setRange(0, 127)

        self.d2_label = QLabel("Value:")
        self.d2_spin = QSpinBox()
        self.d2_spin.setRange(0, 127)
        self.d2_spin.setValue(127)

        form.addRow("Message Type:", self.type_combo)
        form.addRow("MIDI Channel:", self.ch_spin)
        form.addRow(self.d1_label, self.d1_spin)
        form.addRow(self.d2_label, self.d2_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.type_combo.currentIndexChanged.connect(self._update_labels)

        if existing:
            idx = self.type_combo.findData(existing.msg_type)
            if idx >= 0:
                self.type_combo.setCurrentIndex(idx)
            self.ch_spin.setValue(existing.channel)
            self.d1_spin.setValue(existing.data1)
            self.d2_spin.setValue(existing.data2)
        self._update_labels()

    def _update_labels(self) -> None:
        mtype = self.type_combo.currentData()
        if mtype == MSG_TYPE_PC:
            self.d1_label.setText("Program (0-127):")
            self.d2_label.setText("Data 2 (unused):")
            self.d2_spin.setEnabled(False)
            self.d2_spin.setValue(0)
        elif mtype == MSG_TYPE_CC:
            self.d1_label.setText("CC Number (0-127):")
            self.d2_label.setText("CC Value (0-127):")
            self.d2_spin.setEnabled(True)
        else:
            self.d1_label.setText("Note Number (0-127):")
            self.d2_label.setText("Velocity (0-127):")
            self.d2_spin.setEnabled(True)

    def get_message(self) -> BankMessage:
        mtype = int(self.type_combo.currentData())
        return BankMessage(
            channel=self.ch_spin.value(),
            msg_type=mtype,
            data1=self.d1_spin.value(),
            data2=0 if mtype == MSG_TYPE_PC else self.d2_spin.value(),
        )


class ExpressionCodeDialog(QDialog):
    """Add or edit an Expression / TRS-MIDI code entry."""

    def __init__(self, parent: QWidget | None = None, existing: ExpressionCode | None = None):
        super().__init__(parent)
        self.setWindowTitle("Edit Expression Code" if existing else "Add Expression Code")
        self.setMinimumWidth(320)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.ch_spin = QSpinBox()
        self.ch_spin.setRange(1, 16)
        self.cc_spin = QSpinBox()
        self.cc_spin.setRange(0, 127)
        self.cc_spin.setValue(7)
        self.loose_spin = QSpinBox()
        self.loose_spin.setRange(0, 127)
        self.loose_spin.setValue(0)
        self.step_spin = QSpinBox()
        self.step_spin.setRange(0, 127)
        self.step_spin.setValue(127)

        form.addRow("MIDI Channel:", self.ch_spin)
        form.addRow("CC Number:", self.cc_spin)
        form.addRow("Loose (Released):", self.loose_spin)
        form.addRow("Step On (Pressed):", self.step_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if existing:
            self.ch_spin.setValue(existing.channel)
            self.cc_spin.setValue(existing.cc)
            self.loose_spin.setValue(existing.loose)
            self.step_spin.setValue(existing.step_on)

    def get_code(self) -> ExpressionCode:
        return ExpressionCode(
            channel=self.ch_spin.value(),
            cc=self.cc_spin.value(),
            loose=self.loose_spin.value(),
            step_on=self.step_spin.value(),
        )


class WritePreviewDialog(QDialog):
    """Preview changes, run safe flash write with progress bar, and verify readback."""

    def __init__(
        self,
        parent: QWidget,
        changes: list[str],
        num_chunks: int,
        device_path: str | None,
        store: ProfileStore,
        old_mem: bytearray,
        new_mem: bytearray,
    ):
        super().__init__(parent)
        self.setWindowTitle("Preview & Write to Pedal")
        self.setMinimumSize(560, 400)
        self.worker: WriteWorker | None = None
        self.backup_path: str = ""
        self.device_path = device_path
        self.store = store
        self.old_mem = old_mem
        self.new_mem = new_mem

        layout = QVBoxLayout(self)
        header = QLabel(
            f"The following changes will be written ({num_chunks} flash chunk(s)).\n"
            "An automatic backup of your current pedal memory will be saved first."
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        self.diff_box = QPlainTextEdit()
        self.diff_box.setReadOnly(True)
        self.diff_box.setPlainText("\n".join(f"• {c}" for c in changes) or "(Raw byte changes)")
        layout.addWidget(self.diff_box)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, max(1, num_chunks))
        self.progress_bar.setValue(0)
        self.progress_label = QLabel("Ready to write.")
        layout.addWidget(self.progress_label)
        layout.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel")
        self.write_btn = QPushButton("Backup & Write to Pedal")
        self.write_btn.setObjectName("primaryBtn")
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.write_btn)
        layout.addLayout(btn_row)

        self.cancel_btn.clicked.connect(self.reject)
        self.write_btn.clicked.connect(self._start_write)

    def _start_write(self) -> None:
        self.write_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.worker = WriteWorker(self.device_path, self.store, self.old_mem, self.new_mem)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.failed.connect(self._on_error)
        self.worker.start()

    def _on_progress(self, step: int, total: int, msg: str) -> None:
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(step)
        self.progress_label.setText(msg)

    def _on_done(self, backup_path: str, count: int) -> None:
        self.backup_path = backup_path
        self.progress_label.setText(f"Done! Wrote {count} chunk(s) and verified byte-for-byte.")
        QMessageBox.information(
            self,
            "Write Complete",
            f"Successfully wrote {count} chunk(s) and verified readback.\n\nBackup saved to:\n{backup_path}",
        )
        self.accept()

    def _on_error(self, err: str) -> None:
        self.progress_label.setText(f"Error: {err}")
        self.cancel_btn.setEnabled(True)
        QMessageBox.critical(self, "Write Failed", err)


# ------------------------------------------------------------------ Bank Editor Widget

class BankEditorWidget(QGroupBox):
    """Reusable table + controls for editing Bank A or Bank B messages."""

    changed = pyqtSignal()

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(title, parent)
        self._messages: list[BankMessage] = []

        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Type", "Ch", "Data 1", "Data 2"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.doubleClicked.connect(self._edit_selected)
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.edit_btn = QPushButton("Edit")
        self.del_btn = QPushButton("Remove")
        self.up_btn = QPushButton("Up")
        self.down_btn = QPushButton("Down")
        for b in (self.add_btn, self.edit_btn, self.del_btn, self.up_btn, self.down_btn):
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        self.add_btn.clicked.connect(self._add_msg)
        self.edit_btn.clicked.connect(self._edit_selected)
        self.del_btn.clicked.connect(self._delete_selected)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))

    def set_messages(self, messages: list[BankMessage]) -> None:
        self._messages = messages
        self.refresh()

    def refresh(self) -> None:
        sel = self.table.currentRow()
        self.table.setRowCount(len(self._messages))
        for i, m in enumerate(self._messages):
            t_lbl = MSG_TYPE_LABELS.get(m.msg_type, f"Raw({m.msg_type})")
            d2_txt = "-" if m.msg_type == MSG_TYPE_PC else str(m.data2)
            vals = [str(i + 1), t_lbl, str(m.channel), str(m.data1), d2_txt]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, c, item)
        if 0 <= sel < len(self._messages):
            self.table.selectRow(sel)

    def _add_msg(self) -> None:
        if len(self._messages) >= SLOTS:
            QMessageBox.warning(self, "Bank Full", f"A pedal bank supports at most {SLOTS} messages.")
            return
        dlg = MessageDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._messages.append(dlg.get_message())
            self.refresh()
            self.table.selectRow(len(self._messages) - 1)
            self.changed.emit()

    def _edit_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._messages):
            return
        dlg = MessageDialog(self, existing=self._messages[row])
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._messages[row] = dlg.get_message()
            self.refresh()
            self.table.selectRow(row)
            self.changed.emit()

    def _delete_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._messages):
            return
        self._messages.pop(row)
        self.refresh()
        self.changed.emit()

    def _move(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < len(self._messages)):
            return
        self._messages[row], self._messages[target] = self._messages[target], self._messages[row]
        self.refresh()
        self.table.selectRow(target)
        self.changed.emit()


# ------------------------------------------------------------------ Main Window

class ChocolateMainWindow(QMainWindow):
    """Main desktop application window for M-VAVE Chocolate Studio."""

    def __init__(
        self,
        store: ProfileStore,
        device_path: str | None = None,
        offline: bool = False,
    ):
        super().__init__()
        self.store = store
        self.device_path = device_path

        self.connected = False
        self.firmware = "-"
        self.port_label = "Offline"
        self.device_mem: bytearray | None = None
        self.device_cfg: DeviceConfig | None = None
        self.config: DeviceConfig = DeviceConfig.default_for_model(CHOCOLATE)
        self.current_group = 1
        self.current_pedal_idx = 0
        self._updating_ui = False
        self.monitor_worker: MonitorWorker | None = None

        self.setWindowTitle(f"M-VAVE Chocolate Studio v{__version__}")
        self.resize(1160, 760)
        self._build_ui()
        self._refresh_profile_list()

        if offline:
            self._sync_ui_from_config()
            self.statusBar().showMessage("Started in offline mode.")
        else:
            self.connect_and_read()

    # ------------------------------------------------------------------ UI Layout

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 6)
        root.setSpacing(8)

        # Top connection & action bar
        top_bar = QHBoxLayout()
        self.conn_badge = QLabel("● Disconnected")
        self.conn_badge.setStyleSheet("font-weight: 700; color: #9ca3af; padding: 4px 8px;")
        self.mod_badge = QLabel("")
        self.mod_badge.setStyleSheet("font-weight: 700; color: #f59e0b; padding: 4px 8px;")

        self.connect_btn = QPushButton("Connect / Refresh")
        self.read_btn = QPushButton("Read Pedal")
        self.write_btn = QPushButton("Preview && Write")
        self.write_btn.setObjectName("primaryBtn")
        self.backup_btn = QPushButton("Backup .bin")
        self.restore_btn = QPushButton("Restore .bin")

        top_bar.addWidget(self.conn_badge)
        top_bar.addWidget(self.mod_badge)
        top_bar.addStretch()
        for btn in (self.connect_btn, self.read_btn, self.write_btn, self.backup_btn, self.restore_btn):
            top_bar.addWidget(btn)
        root.addLayout(top_bar)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #2b303b;")
        root.addWidget(sep)

        # Main splitter: Left = Profiles, Right = Tabs
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # Left panel: Profiles
        prof_panel = QGroupBox("Profiles")
        prof_layout = QVBoxLayout(prof_panel)
        self.profile_list = QListWidget()
        self.profile_list.setWordWrap(True)
        self.profile_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.profile_list.itemDoubleClicked.connect(self._load_selected_profile)
        prof_layout.addWidget(self.profile_list, 1)

        p_row1 = QHBoxLayout()
        self.load_prof_btn = QPushButton("Load")
        self.save_prof_btn = QPushButton("Save As...")
        self.save_prof_btn.setObjectName("primaryBtn")
        p_row1.addWidget(self.load_prof_btn)
        p_row1.addWidget(self.save_prof_btn)
        prof_layout.addLayout(p_row1)

        p_row2 = QHBoxLayout()
        self.new_prof_btn = QPushButton("New")
        self.ren_prof_btn = QPushButton("Rename")
        self.del_prof_btn = QPushButton("Delete")
        self.del_prof_btn.setObjectName("dangerBtn")
        p_row2.addWidget(self.new_prof_btn)
        p_row2.addWidget(self.ren_prof_btn)
        p_row2.addWidget(self.del_prof_btn)
        prof_layout.addLayout(p_row2)

        p_row3 = QHBoxLayout()
        self.import_toml_btn = QPushButton("Import TOML")
        self.export_toml_btn = QPushButton("Export TOML")
        p_row3.addWidget(self.import_toml_btn)
        p_row3.addWidget(self.export_toml_btn)
        prof_layout.addLayout(p_row3)

        prof_panel.setMinimumWidth(240)
        prof_panel.setMaximumWidth(320)
        splitter.addWidget(prof_panel)

        # Right panel: Tabs
        self.tabs = QTabWidget()
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(1, 1)

        # Tab 1: Pedals & Banks
        pedals_tab = QWidget()
        pt_layout = QVBoxLayout(pedals_tab)

        # Group / Model bar
        gm_bar = QHBoxLayout()
        self.model_label = QLabel("Model:")
        self.model_combo = QComboBox()
        self.model_combo.addItem("M-VAVE Chocolate", "chocolate")
        self.model_combo.addItem("M-VAVE Chocolate Plus", "plus")
        self.group_label = QLabel("Group:")
        self.group_combo = QComboBox()
        for g in range(1, 9):
            self.group_combo.addItem(f"Group {g}", g)
        gm_bar.addWidget(self.model_label)
        gm_bar.addWidget(self.model_combo)
        gm_bar.addSpacing(16)
        gm_bar.addWidget(self.group_label)
        gm_bar.addWidget(self.group_combo)
        gm_bar.addStretch()
        pt_layout.addLayout(gm_bar)

        # Visual 4-footswitch strip
        fs_row = QHBoxLayout()
        self.pedal_buttons: list[QPushButton] = []
        for idx, name in enumerate(PEDALS):
            btn = QPushButton(f"Pedal {name}")
            btn.setProperty("footswitch", True)
            btn.setProperty("selected", idx == 0)
            btn.clicked.connect(lambda _checked=False, i=idx: self._select_pedal(i))
            fs_row.addWidget(btn, 1)
            self.pedal_buttons.append(btn)
        pt_layout.addLayout(fs_row)

        # Working mode selector
        wm_row = QHBoxLayout()
        self.pedal_title_lbl = QLabel("Pedal A")
        self.pedal_title_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #93c5fd;")
        wm_row.addWidget(self.pedal_title_lbl)
        wm_row.addSpacing(12)
        wm_row.addWidget(QLabel("Working Mode:"))
        self.wm_combo = QComboBox()
        for code, (_, label, _, _) in sorted(WORKING_MODES.items()):
            self.wm_combo.addItem(f"{label} ({code})", code)
        self.wm_combo.setMinimumWidth(260)
        wm_row.addWidget(self.wm_combo)
        wm_row.addStretch()
        pt_layout.addLayout(wm_row)

        self.wm_desc_lbl = QLabel("")
        self.wm_desc_lbl.setStyleSheet("color: #9ca3af; font-style: italic; padding-left: 4px;")
        self.wm_desc_lbl.setWordWrap(True)
        pt_layout.addWidget(self.wm_desc_lbl)

        # Bank A / Bank B side by side
        banks_row = QHBoxLayout()
        self.bank_a_editor = BankEditorWidget("Bank A")
        self.bank_b_editor = BankEditorWidget("Bank B")
        banks_row.addWidget(self.bank_a_editor, 1)
        banks_row.addWidget(self.bank_b_editor, 1)
        pt_layout.addLayout(banks_row, 1)

        self.tabs.addTab(pedals_tab, "Pedals && Banks")

        # Tab 2: Global & External Interface
        global_tab = QWidget()
        gt_layout = QVBoxLayout(global_tab)

        g_box = QGroupBox("Device && Global Settings")
        g_form = QFormLayout(g_box)
        self.global_mode_combo = QComboBox()
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Optional profile description (e.g. HeadRush MX5 live rig)")
        self.interface_combo = QComboBox()
        self.interface_combo.addItem("Expression Pedal (0)", 0)
        self.interface_combo.addItem("TRS-MIDI (1)", 1)
        self.max_groups_spin = QSpinBox()
        self.max_groups_spin.setRange(1, 8)
        self.cur_group_spin = QSpinBox()
        self.cur_group_spin.setRange(1, 8)
        self.polarity_check = QCheckBox("Enable Polarity Reversal (Chocolate Plus)")

        g_form.addRow("Global Mode:", self.global_mode_combo)
        self.global_mode_desc_lbl = QLabel("")
        self.global_mode_desc_lbl.setStyleSheet("color: #9ca3af; font-style: italic;")
        self.global_mode_desc_lbl.setWordWrap(True)
        g_form.addRow("", self.global_mode_desc_lbl)
        g_form.addRow("Description:", self.desc_edit)
        g_form.addRow("External Jack:", self.interface_combo)
        g_form.addRow("Max Group Count (Plus):", self.max_groups_spin)
        g_form.addRow("Current Group (Plus):", self.cur_group_spin)
        g_form.addRow("", self.polarity_check)
        gt_layout.addWidget(g_box)

        # Custom Control (Mode 7) panel for Chocolate
        self.cc_box = QGroupBox("Custom Control (Mode 7 — Simple CC per Footswitch)")
        cc_row = QHBoxLayout(self.cc_box)
        self.cc_spins: list[QSpinBox] = []
        self.cc_toggles: list[QCheckBox] = []
        for name in PEDALS:
            sub_box = QVBoxLayout()
            lbl = QLabel(f"Pedal {name}")
            lbl.setStyleSheet("font-weight: 700; color: #93c5fd;")
            spin = QSpinBox()
            spin.setRange(0, 127)
            spin.setPrefix("CC ")
            chk = QCheckBox("Latching Toggle")
            chk.setToolTip("Checked: alternates 127/0 per tap. Unchecked: momentary 127 on press, 0 on release.")
            sub_box.addWidget(lbl)
            sub_box.addWidget(spin)
            sub_box.addWidget(chk)
            cc_row.addLayout(sub_box)
            self.cc_spins.append(spin)
            self.cc_toggles.append(chk)
        gt_layout.addWidget(self.cc_box)

        c_box = QGroupBox("Expression Pedal / TRS-MIDI Codes (up to 16)")
        c_layout = QVBoxLayout(c_box)
        self.codes_table = QTableWidget(0, 5)
        self.codes_table.setHorizontalHeaderLabels(["#", "Channel", "CC #", "Loose", "Step On"])
        self.codes_table.verticalHeader().setVisible(False)
        self.codes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.codes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.codes_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.codes_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        c_layout.addWidget(self.codes_table)

        c_btns = QHBoxLayout()
        self.add_code_btn = QPushButton("Add Code")
        self.edit_code_btn = QPushButton("Edit Code")
        self.del_code_btn = QPushButton("Remove Code")
        c_btns.addWidget(self.add_code_btn)
        c_btns.addWidget(self.edit_code_btn)
        c_btns.addWidget(self.del_code_btn)
        c_btns.addStretch()
        c_layout.addLayout(c_btns)
        gt_layout.addWidget(c_box, 1)

        self.tabs.addTab(global_tab, "Global && Interface")

        # Tab 3: TOML Preview & Diff
        preview_tab = QWidget()
        pv_layout = QVBoxLayout(preview_tab)
        pv_split = QSplitter(Qt.Orientation.Vertical)

        toml_box = QGroupBox("Generated TOML Profile")
        tb_layout = QVBoxLayout(toml_box)
        self.toml_preview = QPlainTextEdit()
        self.toml_preview.setReadOnly(True)
        self.toml_preview.setFont(QFont("monospace", 10))
        tb_layout.addWidget(self.toml_preview)
        pv_split.addWidget(toml_box)

        diff_box = QGroupBox("Pending Changes vs Connected Pedal")
        db_layout = QVBoxLayout(diff_box)
        self.diff_preview = QPlainTextEdit()
        self.diff_preview.setReadOnly(True)
        self.diff_preview.setFont(QFont("monospace", 10))
        db_layout.addWidget(self.diff_preview)
        pv_split.addWidget(diff_box)

        pv_layout.addWidget(pv_split)
        self.tabs.addTab(preview_tab, "TOML && Diff")

        # Tab 4: Live MIDI Monitor
        mon_tab = QWidget()
        mon_layout = QVBoxLayout(mon_tab)
        mon_bar = QHBoxLayout()
        self.mon_start_btn = QPushButton("Start Monitor")
        self.mon_start_btn.setObjectName("primaryBtn")
        self.mon_stop_btn = QPushButton("Stop")
        self.mon_stop_btn.setEnabled(False)
        self.mon_clear_btn = QPushButton("Clear")
        self.mon_raw_chk = QCheckBox("Show raw hex bytes")
        self.mon_raw_chk.setChecked(True)
        mon_bar.addWidget(self.mon_start_btn)
        mon_bar.addWidget(self.mon_stop_btn)
        mon_bar.addWidget(self.mon_clear_btn)
        mon_bar.addSpacing(12)
        mon_bar.addWidget(self.mon_raw_chk)
        mon_bar.addStretch()
        mon_layout.addLayout(mon_bar)

        self.mon_info_lbl = QLabel(
            "Press footswitches on your connected M-VAVE Chocolate to inspect the exact MIDI messages emitted."
        )
        self.mon_info_lbl.setStyleSheet("color: #9ca3af;")
        mon_layout.addWidget(self.mon_info_lbl)

        self.mon_log = QPlainTextEdit()
        self.mon_log.setReadOnly(True)
        self.mon_log.setFont(QFont("monospace", 10))
        mon_layout.addWidget(self.mon_log, 1)
        self.tabs.addTab(mon_tab, "Live MIDI Monitor")

        self.setStatusBar(QStatusBar())

        # Wire signals
        self.connect_btn.clicked.connect(self.connect_and_read)
        self.read_btn.clicked.connect(self.connect_and_read)
        self.write_btn.clicked.connect(self._open_write_dialog)
        self.backup_btn.clicked.connect(self._do_backup)
        self.restore_btn.clicked.connect(self._do_restore)

        self.load_prof_btn.clicked.connect(self._load_selected_profile)
        self.save_prof_btn.clicked.connect(self._save_profile_dialog)
        self.new_prof_btn.clicked.connect(self._new_empty_config)
        self.ren_prof_btn.clicked.connect(self._rename_selected_profile)
        self.del_prof_btn.clicked.connect(self._delete_selected_profile)
        self.import_toml_btn.clicked.connect(self._import_toml)
        self.export_toml_btn.clicked.connect(self._export_toml)

        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.group_combo.currentIndexChanged.connect(self._on_group_changed)
        self.wm_combo.currentIndexChanged.connect(self._on_wm_changed)
        self.bank_a_editor.changed.connect(self._on_config_edited)
        self.bank_b_editor.changed.connect(self._on_config_edited)

        self.global_mode_combo.currentIndexChanged.connect(self._on_global_changed)
        self.desc_edit.textChanged.connect(self._on_global_changed)
        self.interface_combo.currentIndexChanged.connect(self._on_global_changed)
        self.max_groups_spin.valueChanged.connect(self._on_global_changed)
        self.cur_group_spin.valueChanged.connect(self._on_global_changed)
        self.polarity_check.stateChanged.connect(self._on_global_changed)

        self.add_code_btn.clicked.connect(self._add_code)
        self.edit_code_btn.clicked.connect(self._edit_code)
        self.del_code_btn.clicked.connect(self._del_code)

        for spin in self.cc_spins:
            spin.valueChanged.connect(self._on_global_changed)
        for chk in self.cc_toggles:
            chk.stateChanged.connect(self._on_global_changed)

        self.mon_start_btn.clicked.connect(self._start_monitor)
        self.mon_stop_btn.clicked.connect(self._stop_monitor)
        self.mon_clear_btn.clicked.connect(self.mon_log.clear)

    # ------------------------------------------------------------------ Live Monitor

    def _start_monitor(self) -> None:
        if self.monitor_worker is not None and self.monitor_worker.isRunning():
            return
        self.mon_start_btn.setEnabled(False)
        self.mon_stop_btn.setEnabled(True)
        self.mon_log.appendPlainText("--- Monitor started (press footswitches on your pedal) ---")
        self.monitor_worker = MonitorWorker(self.device_path)
        self.monitor_worker.event_received.connect(self._on_midi_event)
        self.monitor_worker.failed.connect(self._on_monitor_error)
        self.monitor_worker.stopped.connect(self._on_monitor_stopped)
        self.monitor_worker.start()

    def _stop_monitor(self) -> None:
        if self.monitor_worker is not None and self.monitor_worker.isRunning():
            self.monitor_worker.stop()
            self.monitor_worker.wait(1500)

    def _on_midi_event(self, ev: MidiEvent) -> None:
        ts = time.strftime("%H:%M:%S", time.localtime(ev.timestamp))
        ms = int((ev.timestamp % 1.0) * 1000)
        raw_s = f"   [{ev.raw.hex(' ').upper()}]" if self.mon_raw_chk.isChecked() else ""
        self.mon_log.appendPlainText(f"{ts}.{ms:03d}  {ev.summary()}{raw_s}")

    def _on_monitor_error(self, err: str) -> None:
        self.mon_log.appendPlainText(f"Error: {err}")

    def _on_monitor_stopped(self) -> None:
        self.mon_start_btn.setEnabled(True)
        self.mon_stop_btn.setEnabled(False)

    def closeEvent(self, event) -> None:
        self._stop_monitor()
        super().closeEvent(event)

    # ------------------------------------------------------------------ Hardware Sync

    def connect_and_read(self) -> None:
        self._stop_monitor()
        try:
            with open_pedal(self.device_path) as dev:
                mem = dev.read_all()
                self.device_mem = bytearray(mem)
                self.device_cfg = decode_memory(dev.model, mem)
                self.config = copy.deepcopy(self.device_cfg)
                self.connected = True
                self.firmware = dev.firmware
                self.port_label = f"{dev.path} ({dev.transport.transport_name})"
                self.current_group = self.config.current_group or 1
                self.conn_badge.setText(
                    f"● Connected: {dev.model.title} fw {dev.firmware} ({dev.path})"
                )
                self.conn_badge.setStyleSheet("font-weight: 700; color: #10b981; padding: 4px 8px;")
                self.statusBar().showMessage(f"Read {len(mem)} bytes from {dev.model.title}.")
        except ChocolateError as exc:
            self.connected = False
            self.device_mem = None
            self.device_cfg = None
            self.conn_badge.setText("● Offline (no pedal connected)")
            self.conn_badge.setStyleSheet("font-weight: 700; color: #9ca3af; padding: 4px 8px;")
            self.statusBar().showMessage(f"Offline: {exc}")
        self._sync_ui_from_config()

    def _do_backup(self) -> None:
        self._stop_monitor()
        try:
            with open_pedal(self.device_path) as dev:
                mem = dev.read_all(verify=True)
                default_path = str(self.store.backups_dir / f"{dev.model.key}-backup.bin")
                self.store.ensure_dirs()
                path, _ = QFileDialog.getSaveFileName(
                    self, "Save Verified Pedal Backup", default_path, "Binary Backups (*.bin)"
                )
                if not path:
                    return
                saved = self.store.save_backup(dev.model, mem, path)
                self.statusBar().showMessage(f"Verified backup saved to {saved}")
                QMessageBox.information(self, "Backup Saved", f"Verified backup ({len(mem)} bytes) saved to:\n{saved}")
        except ChocolateError as exc:
            QMessageBox.warning(self, "Backup Failed", str(exc))

    def _do_restore(self) -> None:
        self.store.ensure_dirs()
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Backup (.bin) to Restore", str(self.store.backups_dir), "Binary Backups (*.bin)"
        )
        if not path:
            return
        try:
            backup_bytes = Path(path).read_bytes()
            with open_pedal(self.device_path, allow_seq_fallback=False) as dev:
                if len(backup_bytes) != dev.model.mem_size:
                    raise ChocolateError(
                        f"Backup size ({len(backup_bytes)}) does not match {dev.model.title} ({dev.model.mem_size} bytes)."
                    )
                old_mem = dev.read_all()
                new_mem = bytearray(old_mem)
                for a in single_bytes(dev.model):
                    new_mem[a] = backup_bytes[a]
                for a, length in regions(dev.model):
                    new_mem[a : a + length] = backup_bytes[a : a + length]
                writes = plan_writes(dev.model, old_mem, new_mem)
                if not writes:
                    QMessageBox.information(self, "Restore", "Pedal already matches this backup.")
                    return
                changes = diff_configs(decode_memory(dev.model, old_mem), decode_memory(dev.model, new_mem))
                dlg = WritePreviewDialog(
                    self, changes, len(writes), self.device_path, self.store, old_mem, new_mem
                )
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    self.connect_and_read()
        except ChocolateError as exc:
            QMessageBox.warning(self, "Restore Failed", str(exc))

    def _open_write_dialog(self) -> None:
        self._stop_monitor()
        if not self.connected or self.device_mem is None or self.device_cfg is None:
            QMessageBox.warning(self, "Not Connected", "Connect your pedal via USB first.")
            return
        try:
            new_mem = apply_device_config(self.config.model, self.device_mem, self.config)
            writes = plan_writes(self.config.model, self.device_mem, new_mem)
        except ChocolateError as exc:
            QMessageBox.warning(self, "Invalid Configuration", str(exc))
            return

        if not writes:
            QMessageBox.information(self, "Up to Date", "No changes to write: pedal already matches editor.")
            return

        changes = diff_configs(self.device_cfg, self.config)
        dlg = WritePreviewDialog(
            self, changes, len(writes), self.device_path, self.store, self.device_mem, new_mem
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.device_mem = bytearray(new_mem)
            self.device_cfg = copy.deepcopy(self.config)
            self._sync_ui_from_config()

    # ------------------------------------------------------------------ UI Sync

    def _sync_ui_from_config(self) -> None:
        self._updating_ui = True
        try:
            model = self.config.model
            self.model_combo.setEnabled(not self.connected)
            m_idx = self.model_combo.findData(model.key)
            if m_idx >= 0:
                self.model_combo.setCurrentIndex(m_idx)

            is_plus = model.groups > 1
            self.group_label.setVisible(is_plus)
            self.group_combo.setVisible(is_plus)
            self.max_groups_spin.setEnabled(is_plus)
            self.cur_group_spin.setEnabled(is_plus)
            self.polarity_check.setEnabled(model.polarity_addr is not None)

            if is_plus:
                self.current_group = max(1, min(self.current_group, model.groups))
                self.group_combo.setCurrentIndex(self.current_group - 1)
                self.max_groups_spin.setValue(self.config.groups or model.groups)
                self.cur_group_spin.setValue(self.config.current_group or 1)
            else:
                self.current_group = 1

            # Global mode dropdown
            self.global_mode_combo.clear()
            for code, (_, label) in sorted(model.global_modes.items()):
                self.global_mode_combo.addItem(f"{label} ({code})", code)
            gm_idx = self.global_mode_combo.findData(self.config.global_mode)
            if gm_idx < 0:
                self.global_mode_combo.addItem(f"Custom Mode ({self.config.global_mode})", self.config.global_mode)
                gm_idx = self.global_mode_combo.count() - 1
            self.global_mode_combo.setCurrentIndex(gm_idx)
            self.global_mode_desc_lbl.setText(model.global_mode_description(self.config.global_mode))

            self.desc_edit.setText(self.config.description)
            it_idx = self.interface_combo.findData(self.config.interface.interface_type)
            if it_idx >= 0:
                self.interface_combo.setCurrentIndex(it_idx)
            self.polarity_check.setChecked(bool(self.config.interface.polarity_reversal))

            has_cc = model.custom_control_addr is not None
            self.cc_box.setVisible(has_cc)
            if has_cc:
                entries = self.config.custom_control or [
                    CustomControlEntry(cc=50 + i, toggle=False) for i in range(4)
                ]
                for i in range(4):
                    self.cc_spins[i].setValue(entries[i].cc)
                    self.cc_toggles[i].setChecked(entries[i].toggle)

            # Update footswitch cards
            for idx, name in enumerate(PEDALS):
                pcfg = self.config.pedals.get((self.current_group, idx), PedalConfig())
                a_sum = ", ".join(m.summary() for m in pcfg.bank_a[:2]) or "(empty)"
                b_sum = ", ".join(m.summary() for m in pcfg.bank_b[:2]) or "(empty)"
                btn = self.pedal_buttons[idx]
                btn.setText(f"Pedal {name}  [{working_mode_slug(pcfg.working_mode)}]\nA: {a_sum}\nB: {b_sum}")
                btn.setProperty("selected", idx == self.current_pedal_idx)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

            # Selected pedal editor
            key = (self.current_group, self.current_pedal_idx)
            pcfg = self.config.pedals.setdefault(key, PedalConfig())
            prefix = f"Group {self.current_group} · " if is_plus else ""
            self.pedal_title_lbl.setText(f"{prefix}Pedal {PEDALS[self.current_pedal_idx]}")

            wm_idx = self.wm_combo.findData(pcfg.working_mode)
            if wm_idx < 0:
                self.wm_combo.addItem(f"Mode {pcfg.working_mode} ({pcfg.working_mode})", pcfg.working_mode)
                wm_idx = self.wm_combo.count() - 1
            self.wm_combo.setCurrentIndex(wm_idx)
            self.wm_desc_lbl.setText(working_mode_description(pcfg.working_mode))

            lbl_a, lbl_b = bank_labels_for_mode(pcfg.working_mode)
            self.bank_a_editor.setTitle(lbl_a)
            self.bank_b_editor.setTitle(lbl_b)
            self.bank_a_editor.set_messages(pcfg.bank_a)
            self.bank_b_editor.set_messages(pcfg.bank_b)

            # Expression codes table
            codes = self.config.interface.codes
            self.codes_table.setRowCount(len(codes))
            for i, c in enumerate(codes):
                for col, val in enumerate((str(i + 1), str(c.channel), str(c.cc), str(c.loose), str(c.step_on))):
                    item = QTableWidgetItem(val)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.codes_table.setItem(i, col, item)

            # TOML & Diff previews
            self.toml_preview.setPlainText(config_to_toml(self.config))
            if self.connected and self.device_cfg is not None:
                changes = diff_configs(self.device_cfg, self.config)
                if changes:
                    self.diff_preview.setPlainText("\n".join(f"• {c}" for c in changes))
                    self.mod_badge.setText("● Unsaved Changes")
                else:
                    self.diff_preview.setPlainText("No pending changes. Editor matches connected pedal.")
                    self.mod_badge.setText("")
            else:
                self.diff_preview.setPlainText("Offline mode — connect your pedal via USB to compare & write.")
                self.mod_badge.setText("")

            self.write_btn.setEnabled(self.connected)
            self.backup_btn.setEnabled(self.connected)
            self.restore_btn.setEnabled(self.connected)
        finally:
            self._updating_ui = False

    # ------------------------------------------------------------------ Event Handlers

    def _select_pedal(self, idx: int) -> None:
        self.current_pedal_idx = idx
        self._sync_ui_from_config()

    def _on_model_changed(self) -> None:
        if self._updating_ui or self.connected:
            return
        key = self.model_combo.currentData()
        if key in MODELS_BY_KEY and key != self.config.model_key:
            self.config = DeviceConfig.default_for_model(MODELS_BY_KEY[key])
            self.current_group = 1
            self.current_pedal_idx = 0
            self._sync_ui_from_config()

    def _on_group_changed(self) -> None:
        if self._updating_ui:
            return
        self.current_group = int(self.group_combo.currentData())
        self._sync_ui_from_config()

    def _on_wm_changed(self) -> None:
        if self._updating_ui:
            return
        pcfg = self.config.pedals.setdefault((self.current_group, self.current_pedal_idx), PedalConfig())
        pcfg.working_mode = int(self.wm_combo.currentData())
        self._sync_ui_from_config()

    def _on_global_changed(self) -> None:
        if self._updating_ui:
            return
        if self.global_mode_combo.currentData() is not None:
            self.config.global_mode = int(self.global_mode_combo.currentData())
        self.config.description = self.desc_edit.text().strip()
        if self.interface_combo.currentData() is not None:
            self.config.interface.interface_type = int(self.interface_combo.currentData())
        if self.config.model.groups > 1:
            self.config.groups = self.max_groups_spin.value()
            if self.cur_group_spin.value() > self.config.groups:
                self.cur_group_spin.setValue(self.config.groups)
            self.config.current_group = self.cur_group_spin.value()
        if self.config.model.polarity_addr is not None:
            self.config.interface.polarity_reversal = self.polarity_check.isChecked()
        if self.config.model.custom_control_addr is not None:
            self.config.custom_control = [
                CustomControlEntry(cc=self.cc_spins[i].value(), toggle=self.cc_toggles[i].isChecked())
                for i in range(4)
            ]
        self._sync_ui_from_config()

    def _on_config_edited(self) -> None:
        self._sync_ui_from_config()

    def _add_code(self) -> None:
        if len(self.config.interface.codes) >= SLOTS:
            QMessageBox.warning(self, "Full", f"Maximum {SLOTS} expression codes allowed.")
            return
        dlg = ExpressionCodeDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config.interface.codes.append(dlg.get_code())
            self._sync_ui_from_config()

    def _edit_code(self) -> None:
        row = self.codes_table.currentRow()
        if row < 0 or row >= len(self.config.interface.codes):
            return
        dlg = ExpressionCodeDialog(self, existing=self.config.interface.codes[row])
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config.interface.codes[row] = dlg.get_code()
            self._sync_ui_from_config()

    def _del_code(self) -> None:
        row = self.codes_table.currentRow()
        if row < 0 or row >= len(self.config.interface.codes):
            return
        self.config.interface.codes.pop(row)
        self._sync_ui_from_config()

    # ------------------------------------------------------------------ Profiles

    def _refresh_profile_list(self) -> None:
        self.profile_list.clear()
        for info in self.store.list_profiles():
            label = f"{info.name}  [{info.model_key}]"
            if info.description:
                label += f"\n  {info.description}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, info.name)
            self.profile_list.addItem(item)

    def _selected_profile_name(self) -> str | None:
        item = self.profile_list.currentItem()
        if not item:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole))

    def _load_selected_profile(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        try:
            loaded = self.store.load_profile(
                name,
                expected_model=self.config.model if self.connected else None,
                base_config=self.device_cfg,
            )
            self.config = loaded
            self.current_group = self.config.current_group or 1
            self._sync_ui_from_config()
            self.statusBar().showMessage(
                f"Loaded profile '{name}' into editor. Click 'Preview & Write' to send to pedal."
            )
        except ChocolateError as exc:
            QMessageBox.warning(self, "Load Profile Failed", str(exc))

    def _save_profile_dialog(self) -> None:
        suggested = self._selected_profile_name() or ""
        name, ok = QInputDialog.getText(self, "Save Profile", "Profile name:", text=suggested)
        if not ok or not name.strip():
            return
        try:
            path = self.store.save_profile(name.strip(), self.config, overwrite=True)
            self._refresh_profile_list()
            self.statusBar().showMessage(f"Saved profile '{name.strip()}' to {path}")
        except ChocolateError as exc:
            QMessageBox.warning(self, "Save Failed", str(exc))

    def _new_empty_config(self) -> None:
        self.config = DeviceConfig.default_for_model(self.config.model)
        self.current_group = 1
        self.current_pedal_idx = 0
        self._sync_ui_from_config()
        self.statusBar().showMessage("Reset editor to blank template (pedal untouched until written).")

    def _rename_selected_profile(self) -> None:
        old_name = self._selected_profile_name()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(self, "Rename Profile", f"New name for '{old_name}':", text=old_name)
        if not ok or not new_name.strip() or new_name.strip() == old_name:
            return
        try:
            self.store.rename_profile(old_name, new_name.strip())
            self._refresh_profile_list()
            self.statusBar().showMessage(f"Renamed '{old_name}' -> '{new_name.strip()}'.")
        except ChocolateError as exc:
            QMessageBox.warning(self, "Rename Failed", str(exc))

    def _delete_selected_profile(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        reply = QMessageBox.question(
            self, "Delete Profile", f"Delete profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.store.delete_profile(name)
            self._refresh_profile_list()
            self.statusBar().showMessage(f"Deleted profile '{name}'.")

    def _import_toml(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import TOML Profile", "", "TOML Files (*.toml)")
        if not path:
            return
        try:
            loaded = load_toml_file(
                path,
                expected_model=self.config.model if self.connected else None,
                base_config=self.device_cfg,
            )
            self.config = loaded
            self._sync_ui_from_config()
            self.statusBar().showMessage(f"Imported {path} into editor.")
        except ChocolateError as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _export_toml(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export TOML Profile", "profile.toml", "TOML Files (*.toml)")
        if not path:
            return
        Path(path).write_text(config_to_toml(self.config), encoding="utf-8")
        self.statusBar().showMessage(f"Exported TOML to {path}.")


def _apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#16181d"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#e5e7eb"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#121419"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#1d2027"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1a1d24"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f3f4f6"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#f3f4f6"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#272b35"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#f3f4f6"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#2563eb"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6b7280"))
    app.setPalette(pal)
    app.setStyleSheet(DARK_STYLESHEET)


def run_gui(
    store: ProfileStore | None = None,
    device_path: str | None = None,
    offline: bool = False,
) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    _apply_dark_theme(app)
    win = ChocolateMainWindow(
        store=store or ProfileStore(),
        device_path=device_path,
        offline=offline,
    )
    win.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="chocolate-gui", description="PyQt6 GUI for M-VAVE Chocolate pedals.")
    ap.add_argument("-d", "--device", help="MIDI device path or ALSA sequencer port")
    ap.add_argument("--config-dir", type=Path, help="Override profiles/backups directory")
    ap.add_argument("--offline", action="store_true", help="Start in offline mode")
    args = ap.parse_args(argv)
    return run_gui(store=ProfileStore(args.config_dir), device_path=args.device, offline=args.offline)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
