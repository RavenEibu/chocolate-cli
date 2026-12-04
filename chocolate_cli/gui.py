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
    from PyQt6.QtGui import QAction, QFont, QKeySequence, QShortcut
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
        QMenu,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QSplitter,
        QStackedWidget,
        QStatusBar,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QToolButton,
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
from .profiles import ProfileInfo, ProfileStore
from .theme import DARK_TOKENS, ThemeTokens, apply_theme

MAX_UNDO_STEPS = 50


# ------------------------------------------------------------------ Worker Threads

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
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)

        self.type_combo = QComboBox()
        for code in (MSG_TYPE_CC, MSG_TYPE_PC, MSG_TYPE_NOTE_ON, MSG_TYPE_NOTE_OFF):
            self.type_combo.addItem(MSG_TYPE_LABELS[code], code)

        self.ch_spin = QSpinBox()
        self.ch_spin.setRange(1, 16)

        self.d1_label = QLabel("CC Number (0-127):")
        self.d1_spin = QSpinBox()
        self.d1_spin.setRange(0, 127)

        self.d2_label = QLabel("CC Value (0-127):")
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
            self.d2_label.setText("Value (unused for PC):")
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
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)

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


class ShortcutsDialog(QDialog):
    """Keyboard shortcuts cheat sheet (F1 / Ctrl+?)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        rows = [
            ("Ctrl + Z", "Undo last configuration edit"),
            ("Ctrl + Shift + Z", "Redo undone edit"),
            ("Ctrl + S", "Save current setup as a profile"),
            ("Ctrl + Shift + W", "Preview changes & write to pedal"),
            ("Ctrl + R", "Re-read configuration from pedal"),
            ("Ctrl + 1 .. 4", "Switch between workspace tabs"),
            ("Alt + A .. D", "Select footswitch A, B, C, or D"),
            ("F1", "Show this keyboard shortcuts reference"),
        ]
        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["Shortcut", "Action"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i, (key, desc) in enumerate(rows):
            k_item = QTableWidgetItem(key)
            k_item.setFont(QFont("monospace", 10, QFont.Weight.Bold))
            table.setItem(i, 0, k_item)
            table.setItem(i, 1, QTableWidgetItem(desc))
        layout.addWidget(table)

        close_btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_btn.rejected.connect(self.reject)
        layout.addWidget(close_btn)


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
        layout.setSpacing(10)
        header = QLabel(
            f"The following changes will be written ({num_chunks} flash chunk(s)).\n"
            "An automatic verified backup of your current pedal memory is saved before writing."
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        self.diff_box = QPlainTextEdit()
        self.diff_box.setReadOnly(True)
        self.diff_box.setFont(QFont("monospace", 10))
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
        self.write_btn = QPushButton("Backup && Write to Pedal")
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
    """Table + empty-state + selection-aware controls for editing Bank A or Bank B."""

    about_to_change = pyqtSignal(str)
    changed = pyqtSignal()

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(title, parent)
        self._messages: list[BankMessage] = []
        self._dimmed = False

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.unused_lbl = QLabel("Not triggered in this working mode.")
        self.unused_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.unused_lbl.setVisible(False)
        layout.addWidget(self.unused_lbl)

        self.stack = QStackedWidget()
        self.empty_lbl = QLabel("No MIDI messages yet.\nClick '+ Add' below to assign a PC, CC, or Note action.")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Type", "Ch", "Data 1", "Data 2"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.doubleClicked.connect(self._edit_selected)
        self.table.itemSelectionChanged.connect(self._update_button_states)

        self.stack.addWidget(self.empty_lbl)
        self.stack.addWidget(self.table)
        layout.addWidget(self.stack, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.add_btn = QPushButton("+ Add")
        self.edit_btn = QPushButton("Edit")
        self.del_btn = QPushButton("Remove")
        self.up_btn = QPushButton("↑")
        self.up_btn.setToolTip("Move selected message up")
        self.up_btn.setFixedWidth(34)
        self.down_btn = QPushButton("↓")
        self.down_btn.setToolTip("Move selected message down")
        self.down_btn.setFixedWidth(34)

        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.edit_btn)
        btn_row.addWidget(self.del_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.up_btn)
        btn_row.addWidget(self.down_btn)
        layout.addLayout(btn_row)

        self.add_btn.clicked.connect(self._add_msg)
        self.edit_btn.clicked.connect(self._edit_selected)
        self.del_btn.clicked.connect(self._delete_selected)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        self._update_button_states()

    def apply_muted_style(self, muted_color: str) -> None:
        style = f"color: {muted_color}; font-style: italic; padding: 14px;"
        self.empty_lbl.setStyleSheet(style)
        self.unused_lbl.setStyleSheet(f"color: {muted_color}; font-style: italic; padding: 2px;")

    def set_dimmed(self, dimmed: bool) -> None:
        self._dimmed = dimmed
        self.setProperty("dimmed", dimmed)
        self.unused_lbl.setVisible(dimmed)
        if dimmed:
            self.table.clearSelection()
        self.style().unpolish(self)
        self.style().polish(self)
        self._update_button_states()

    def set_messages(self, messages: list[BankMessage]) -> None:
        self._messages = messages
        self.refresh()

    def refresh(self) -> None:
        sel = self.table.currentRow()
        if not self._messages:
            self.table.setRowCount(0)
            self.stack.setCurrentWidget(self.empty_lbl)
        else:
            self.stack.setCurrentWidget(self.table)
            self.table.setRowCount(len(self._messages))
            for i, m in enumerate(self._messages):
                t_lbl = MSG_TYPE_LABELS.get(m.msg_type, f"Raw({m.msg_type})")
                d2_txt = "—" if m.msg_type == MSG_TYPE_PC else str(m.data2)
                vals = [str(i + 1), t_lbl, str(m.channel), str(m.data1), d2_txt]
                for c, txt in enumerate(vals):
                    item = QTableWidgetItem(txt)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(i, c, item)
            if not self._dimmed:
                if 0 <= sel < len(self._messages):
                    self.table.selectRow(sel)
                else:
                    self.table.selectRow(0)
            else:
                self.table.clearSelection()
        self._update_button_states()

    def _update_button_states(self) -> None:
        row = self.table.currentRow()
        has_sel = 0 <= row < len(self._messages)
        self.add_btn.setEnabled(len(self._messages) < SLOTS)
        self.edit_btn.setEnabled(has_sel)
        self.del_btn.setEnabled(has_sel)
        self.up_btn.setEnabled(has_sel and row > 0)
        self.down_btn.setEnabled(has_sel and row < len(self._messages) - 1)

    def _add_msg(self) -> None:
        if len(self._messages) >= SLOTS:
            QMessageBox.warning(self, "Bank Full", f"A pedal bank supports at most {SLOTS} messages.")
            return
        dlg = MessageDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            msg = dlg.get_message()
            self.about_to_change.emit(f"Add {msg.summary()}")
            self._messages.append(msg)
            self.refresh()
            self.table.selectRow(len(self._messages) - 1)
            self.changed.emit()

    def _edit_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._messages):
            return
        dlg = MessageDialog(self, existing=self._messages[row])
        if dlg.exec() == QDialog.DialogCode.Accepted:
            msg = dlg.get_message()
            self.about_to_change.emit(f"Edit message #{row + 1}")
            self._messages[row] = msg
            self.refresh()
            self.table.selectRow(row)
            self.changed.emit()

    def _delete_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._messages):
            return
        removed = self._messages[row]
        self.about_to_change.emit(f"Remove {removed.summary()}")
        self._messages.pop(row)
        self.refresh()
        self.changed.emit()

    def _move(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < len(self._messages)):
            return
        self.about_to_change.emit("Reorder messages")
        self._messages[row], self._messages[target] = self._messages[target], self._messages[row]
        self.refresh()
        self.table.selectRow(target)
        self.changed.emit()


# ------------------------------------------------------------------ Main Window

class ChocolateMainWindow(QMainWindow):
    """Streamlined, accessible desktop application for M-VAVE Chocolate Studio."""

    def __init__(
        self,
        store: ProfileStore,
        device_path: str | None = None,
        offline: bool = False,
        theme_name: str = "dark",
    ):
        super().__init__()
        self.store = store
        self.device_path = device_path
        self.theme_name = theme_name
        self.tokens: ThemeTokens = DARK_TOKENS

        self.connected = False
        self.firmware = "-"
        self.port_label = "Offline"
        self.device_mem: bytearray | None = None
        self.device_cfg: DeviceConfig | None = None
        self.config: DeviceConfig = DeviceConfig.default_for_model(CHOCOLATE)
        self.current_group = 1
        self.current_pedal_idx = 0
        self._updating_ui = False

        self._undo_stack: list[tuple[DeviceConfig, str]] = []
        self._redo_stack: list[tuple[DeviceConfig, str]] = []
        self._copied_pedal: PedalConfig | None = None
        self._all_profiles: list[ProfileInfo] = []

        self.monitor_worker: MonitorWorker | None = None
        self._monitor_count = 0

        self.setWindowTitle(f"M-VAVE Chocolate Studio v{__version__}")
        self.resize(1180, 770)
        self.setMinimumSize(940, 620)
        self._build_ui()
        self._setup_shortcuts()
        self._apply_window_theme(theme_name)
        self._refresh_profile_list()

        if offline:
            self._sync_ui_from_config()
            self.statusBar().showMessage("Started in offline mode — load or create a profile to edit.")
        else:
            self.connect_and_read()

    # ------------------------------------------------------------------ UI Layout

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(10)

        # ---- Top Toolbar (clean hierarchy: Status | Undo/Redo | Read | Write | Menu)
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self.conn_badge = QLabel("● Offline")
        self.mod_badge = QLabel("")

        self.undo_btn = QPushButton("↶ Undo")
        self.undo_btn.setToolTip("Undo last edit (Ctrl+Z)")
        self.redo_btn = QPushButton("↷ Redo")
        self.redo_btn.setToolTip("Redo edit (Ctrl+Shift+Z)")
        self.read_btn = QPushButton("Read")
        self.read_btn.setToolTip("Re-read current configuration from pedal (Ctrl+R)")
        self.write_btn = QPushButton("Preview && Write")
        self.write_btn.setObjectName("primaryBtn")
        self.write_btn.setToolTip("Preview diff, auto-backup, and write to pedal (Ctrl+Shift+W)")

        self.menu_btn = QPushButton("More ▾")
        self.more_menu = QMenu(self)
        self.act_connect = QAction("Connect / Refresh USB", self)
        self.act_backup = QAction("Backup Full Memory (.bin)...", self)
        self.act_restore = QAction("Restore Backup (.bin)...", self)
        self.act_theme = QAction("Switch to Light Theme", self)
        self.act_shortcuts = QAction("Keyboard Shortcuts (F1)", self)
        self.more_menu.addAction(self.act_connect)
        self.more_menu.addSeparator()
        self.more_menu.addAction(self.act_backup)
        self.more_menu.addAction(self.act_restore)
        self.more_menu.addSeparator()
        self.more_menu.addAction(self.act_theme)
        self.more_menu.addAction(self.act_shortcuts)
        self.menu_btn.setMenu(self.more_menu)

        top_bar.addWidget(self.conn_badge)
        top_bar.addWidget(self.mod_badge)
        top_bar.addStretch()
        for w in (self.undo_btn, self.redo_btn, self.read_btn, self.write_btn, self.menu_btn):
            top_bar.addWidget(w)
        root.addLayout(top_bar)

        # ---- Main Splitter: Left = Profiles Sidebar, Right = Workspace Tabs
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(8)
        root.addWidget(splitter, 1)

        # Left Panel: Streamlined Profiles Sidebar
        prof_panel = QGroupBox("Profiles")
        prof_layout = QVBoxLayout(prof_panel)
        prof_layout.setSpacing(8)

        self.profile_filter = QLineEdit()
        self.profile_filter.setPlaceholderText("Filter profiles...")
        self.profile_filter.setClearButtonEnabled(True)
        prof_layout.addWidget(self.profile_filter)

        self.profile_list = QListWidget()
        self.profile_list.setWordWrap(True)
        self.profile_list.setSpacing(3)
        self.profile_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.profile_list.itemDoubleClicked.connect(self._load_selected_profile)
        prof_layout.addWidget(self.profile_list, 1)

        p_row = QHBoxLayout()
        p_row.setSpacing(6)
        self.load_prof_btn = QPushButton("Load")
        self.load_prof_btn.setToolTip("Load selected profile into editor (does not write to pedal)")
        self.save_prof_btn = QPushButton("Save...")
        self.save_prof_btn.setObjectName("primaryBtn")
        self.save_prof_btn.setToolTip("Save current editor state as a profile (Ctrl+S)")

        self.prof_more_btn = QPushButton("⋯")
        self.prof_more_btn.setToolTip("More profile actions")
        self.prof_more_btn.setFixedWidth(38)
        prof_menu = QMenu(self)
        self.act_prof_new = QAction("New Blank Template", self)
        self.act_prof_dup = QAction("Duplicate Selected", self)
        self.act_prof_ren = QAction("Rename Selected...", self)
        self.act_prof_imp = QAction("Import TOML File...", self)
        self.act_prof_exp = QAction("Export Current as TOML...", self)
        self.act_prof_del = QAction("Delete Selected...", self)
        prof_menu.addAction(self.act_prof_new)
        prof_menu.addAction(self.act_prof_dup)
        prof_menu.addAction(self.act_prof_ren)
        prof_menu.addSeparator()
        prof_menu.addAction(self.act_prof_imp)
        prof_menu.addAction(self.act_prof_exp)
        prof_menu.addSeparator()
        prof_menu.addAction(self.act_prof_del)
        self.prof_more_btn.setMenu(prof_menu)

        p_row.addWidget(self.load_prof_btn, 1)
        p_row.addWidget(self.save_prof_btn, 1)
        p_row.addWidget(self.prof_more_btn)
        prof_layout.addLayout(p_row)

        prof_panel.setMinimumWidth(230)
        prof_panel.setMaximumWidth(310)
        splitter.addWidget(prof_panel)

        # Right Panel: Workspace Tabs
        self.tabs = QTabWidget()
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(1, 1)

        # ---- Tab 1: Pedals & Banks
        pedals_tab = QWidget()
        pt_layout = QVBoxLayout(pedals_tab)
        pt_layout.setContentsMargins(12, 12, 12, 12)
        pt_layout.setSpacing(10)

        # Contextual banner (shown only when Global Mode != Advanced Custom Mode)
        self.context_banner = QFrame()
        self.context_banner.setObjectName("contextBanner")
        cb_layout = QHBoxLayout(self.context_banner)
        cb_layout.setContentsMargins(10, 6, 10, 6)
        self.context_banner_lbl = QLabel("")
        self.context_banner_lbl.setObjectName("contextBannerText")
        self.context_banner_lbl.setWordWrap(True)
        self.context_switch_btn = QPushButton("Switch to Advanced Custom Mode")
        self.context_switch_btn.setObjectName("bannerBtn")
        cb_layout.addWidget(self.context_banner_lbl, 1)
        cb_layout.addWidget(self.context_switch_btn)
        self.context_banner.setVisible(False)
        pt_layout.addWidget(self.context_banner)

        # Visual Hardware Pedalboard Chassis
        chassis = QFrame()
        chassis.setObjectName("pedalChassis")
        ch_layout = QVBoxLayout(chassis)
        ch_layout.setContentsMargins(14, 10, 14, 12)
        ch_layout.setSpacing(10)

        ch_top = QHBoxLayout()
        self.chassis_brand_lbl = QLabel("M-VAVE CHOCOLATE")
        self.chassis_brand_lbl.setStyleSheet("font-weight: 700; letter-spacing: 1px;")
        self.model_combo = QComboBox()
        self.model_combo.addItem("M-VAVE Chocolate", "chocolate")
        self.model_combo.addItem("M-VAVE Chocolate Plus", "plus")
        self.group_label = QLabel("Group:")
        self.group_combo = QComboBox()
        for g in range(1, 9):
            self.group_combo.addItem(f"Group {g}", g)
        self.chassis_led_lbl = QLabel("09 · ADV")
        self.chassis_led_lbl.setObjectName("chassisLedDisplay")
        self.chassis_led_lbl.setToolTip("Current Global Mode")

        ch_top.addWidget(self.chassis_brand_lbl)
        ch_top.addSpacing(8)
        ch_top.addWidget(self.model_combo)
        ch_top.addWidget(self.group_label)
        ch_top.addWidget(self.group_combo)
        ch_top.addStretch()
        ch_top.addWidget(self.chassis_led_lbl)
        ch_layout.addLayout(ch_top)

        fs_row = QHBoxLayout()
        fs_row.setSpacing(10)
        self.pedal_buttons: list[QPushButton] = []
        for idx, name in enumerate(PEDALS):
            btn = QPushButton(f"Pedal {name}")
            btn.setProperty("footswitch", True)
            btn.setProperty("selected", idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self._select_pedal(i))
            fs_row.addWidget(btn, 1)
            self.pedal_buttons.append(btn)
        ch_layout.addLayout(fs_row)
        pt_layout.addWidget(chassis)

        # Pedal Inspector Row (Pedal title | Working Mode | Copy / Paste)
        wm_row = QHBoxLayout()
        wm_row.setSpacing(8)
        self.pedal_title_lbl = QLabel("Pedal A")
        self.pedal_title_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        wm_row.addWidget(self.pedal_title_lbl)
        wm_row.addSpacing(8)
        wm_row.addWidget(QLabel("Behavior:"))
        self.wm_combo = QComboBox()
        for code, (_, label, _, _) in sorted(WORKING_MODES.items()):
            self.wm_combo.addItem(f"{label}  ·  #{code}", code)
        self.wm_combo.setMinimumWidth(260)
        wm_row.addWidget(self.wm_combo)
        wm_row.addStretch()

        self.copy_pedal_btn = QPushButton("Copy Pedal")
        self.copy_pedal_btn.setToolTip("Copy current pedal's working mode and banks")
        self.paste_pedal_btn = QPushButton("Paste Pedal")
        self.paste_pedal_btn.setToolTip("Paste copied pedal into the currently selected switch")
        self.paste_pedal_btn.setEnabled(False)
        wm_row.addWidget(self.copy_pedal_btn)
        wm_row.addWidget(self.paste_pedal_btn)
        pt_layout.addLayout(wm_row)

        self.wm_desc_lbl = QLabel("")
        self.wm_desc_lbl.setWordWrap(True)
        pt_layout.addWidget(self.wm_desc_lbl)

        # Bank A & Bank B side by side
        banks_row = QHBoxLayout()
        banks_row.setSpacing(10)
        self.bank_a_editor = BankEditorWidget("Bank A")
        self.bank_b_editor = BankEditorWidget("Bank B")
        banks_row.addWidget(self.bank_a_editor, 1)
        banks_row.addWidget(self.bank_b_editor, 1)
        pt_layout.addLayout(banks_row, 1)

        self.tabs.addTab(pedals_tab, "Pedals && Banks")

        # ---- Tab 2: Global & External Interface (Progressive Disclosure)
        global_tab = QWidget()
        gt_layout = QVBoxLayout(global_tab)
        gt_layout.setContentsMargins(12, 12, 12, 12)
        gt_layout.setSpacing(10)

        g_box = QGroupBox("Device && Global Mode")
        self.g_form = QFormLayout(g_box)
        self.g_form.setSpacing(10)

        self.global_mode_combo = QComboBox()
        self.global_mode_desc_lbl = QLabel("")
        self.global_mode_desc_lbl.setWordWrap(True)
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Optional notes for this profile (e.g. HeadRush MX5 live rig)")
        self.interface_combo = QComboBox()
        self.interface_combo.addItem("Expression Pedal (0)", 0)
        self.interface_combo.addItem("TRS-MIDI (1)", 1)
        self.max_groups_spin = QSpinBox()
        self.max_groups_spin.setRange(1, 8)
        self.cur_group_spin = QSpinBox()
        self.cur_group_spin.setRange(1, 8)
        self.polarity_check = QCheckBox("Enable Polarity Reversal")

        self.g_form.addRow("Global Mode:", self.global_mode_combo)
        self.g_form.addRow("", self.global_mode_desc_lbl)
        self.g_form.addRow("Profile Notes:", self.desc_edit)
        self.g_form.addRow("External Jack:", self.interface_combo)
        self.g_form.addRow("Max Group Count:", self.max_groups_spin)
        self.g_form.addRow("Current Group:", self.cur_group_spin)
        self.g_form.addRow("Expression Polarity:", self.polarity_check)
        gt_layout.addWidget(g_box)

        # Custom Control (Mode 7) panel — Chocolate only
        self.cc_box = QGroupBox("Custom Control (Mode 7 — Simple CC per Footswitch)")
        cc_row = QHBoxLayout(self.cc_box)
        cc_row.setSpacing(12)
        self.cc_spins: list[QSpinBox] = []
        self.cc_toggles: list[QCheckBox] = []
        for name in PEDALS:
            sub_box = QVBoxLayout()
            sub_box.setSpacing(6)
            lbl = QLabel(f"Pedal {name}")
            lbl.setStyleSheet("font-weight: 700;")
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

        # Expression / TRS-MIDI codes
        c_box = QGroupBox("Expression Pedal / TRS-MIDI Codes (up to 16)")
        c_layout = QVBoxLayout(c_box)
        c_layout.setSpacing(8)
        self.codes_stack = QStackedWidget()
        self.codes_empty_lbl = QLabel("No Expression / TRS-MIDI mappings configured. Click '+ Add Code' to add one.")
        self.codes_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.codes_table = QTableWidget(0, 5)
        self.codes_table.setHorizontalHeaderLabels(["#", "Channel", "CC #", "Loose", "Step On"])
        self.codes_table.verticalHeader().setVisible(False)
        self.codes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.codes_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.codes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.codes_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.codes_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.codes_table.doubleClicked.connect(self._edit_code)
        self.codes_table.itemSelectionChanged.connect(self._update_code_buttons)
        self.codes_stack.addWidget(self.codes_empty_lbl)
        self.codes_stack.addWidget(self.codes_table)
        c_layout.addWidget(self.codes_stack, 1)

        c_btns = QHBoxLayout()
        self.add_code_btn = QPushButton("+ Add Code")
        self.edit_code_btn = QPushButton("Edit")
        self.del_code_btn = QPushButton("Remove")
        c_btns.addWidget(self.add_code_btn)
        c_btns.addWidget(self.edit_code_btn)
        c_btns.addWidget(self.del_code_btn)
        c_btns.addStretch()
        c_layout.addLayout(c_btns)
        gt_layout.addWidget(c_box, 1)

        self.tabs.addTab(global_tab, "Global && Interface")

        # ---- Tab 3: TOML & Diff
        preview_tab = QWidget()
        pv_layout = QVBoxLayout(preview_tab)
        pv_layout.setContentsMargins(12, 12, 12, 12)
        pv_layout.setSpacing(10)
        pv_split = QSplitter(Qt.Orientation.Vertical)

        toml_box = QGroupBox("Generated TOML Profile")
        tb_layout = QVBoxLayout(toml_box)
        tb_top = QHBoxLayout()
        tb_top.addStretch()
        self.copy_toml_btn = QPushButton("Copy TOML")
        tb_top.addWidget(self.copy_toml_btn)
        tb_layout.addLayout(tb_top)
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
        pv_split.setSizes([420, 180])

        pv_layout.addWidget(pv_split)
        self.tabs.addTab(preview_tab, "TOML && Diff")

        # ---- Tab 4: Live MIDI Monitor
        mon_tab = QWidget()
        mon_layout = QVBoxLayout(mon_tab)
        mon_layout.setContentsMargins(12, 12, 12, 12)
        mon_layout.setSpacing(10)

        mon_bar = QHBoxLayout()
        self.mon_start_btn = QPushButton("Start Monitor")
        self.mon_start_btn.setObjectName("primaryBtn")
        self.mon_stop_btn = QPushButton("Stop")
        self.mon_stop_btn.setEnabled(False)
        self.mon_clear_btn = QPushButton("Clear")
        self.mon_raw_chk = QCheckBox("Show raw hex bytes")
        self.mon_raw_chk.setChecked(True)
        self.mon_count_lbl = QLabel("Events: 0")
        mon_bar.addWidget(self.mon_start_btn)
        mon_bar.addWidget(self.mon_stop_btn)
        mon_bar.addWidget(self.mon_clear_btn)
        mon_bar.addSpacing(12)
        mon_bar.addWidget(self.mon_raw_chk)
        mon_bar.addStretch()
        mon_bar.addWidget(self.mon_count_lbl)
        mon_layout.addLayout(mon_bar)

        self.mon_log = QPlainTextEdit()
        self.mon_log.setReadOnly(True)
        self.mon_log.setFont(QFont("monospace", 10))
        self.mon_log.setPlaceholderText(
            "Click 'Start Monitor' and press footswitches A, B, C, or D on your M-VAVE Chocolate "
            "to inspect the exact MIDI messages emitted in real time."
        )
        mon_layout.addWidget(self.mon_log, 1)
        self.tabs.addTab(mon_tab, "Live MIDI Monitor")

        self.setStatusBar(QStatusBar())

        # ---- Signal Connections
        self.undo_btn.clicked.connect(self._undo)
        self.redo_btn.clicked.connect(self._redo)
        self.read_btn.clicked.connect(self.connect_and_read)
        self.write_btn.clicked.connect(self._open_write_dialog)

        self.act_connect.triggered.connect(self.connect_and_read)
        self.act_backup.triggered.connect(self._do_backup)
        self.act_restore.triggered.connect(self._do_restore)
        self.act_theme.triggered.connect(self._toggle_theme)
        self.act_shortcuts.triggered.connect(self._show_shortcuts)

        self.profile_filter.textChanged.connect(self._apply_profile_filter)
        self.load_prof_btn.clicked.connect(self._load_selected_profile)
        self.save_prof_btn.clicked.connect(self._save_profile_dialog)
        self.act_prof_new.triggered.connect(self._new_empty_config)
        self.act_prof_dup.triggered.connect(self._duplicate_selected_profile)
        self.act_prof_ren.triggered.connect(self._rename_selected_profile)
        self.act_prof_imp.triggered.connect(self._import_toml)
        self.act_prof_exp.triggered.connect(self._export_toml)
        self.act_prof_del.triggered.connect(self._delete_selected_profile)

        self.context_switch_btn.clicked.connect(self._switch_to_advanced_mode)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.group_combo.currentIndexChanged.connect(self._on_group_changed)
        self.wm_combo.currentIndexChanged.connect(self._on_wm_changed)
        self.copy_pedal_btn.clicked.connect(self._copy_current_pedal)
        self.paste_pedal_btn.clicked.connect(self._paste_into_current_pedal)

        self.bank_a_editor.about_to_change.connect(self._push_undo)
        self.bank_b_editor.about_to_change.connect(self._push_undo)
        self.bank_a_editor.changed.connect(self._on_config_edited)
        self.bank_b_editor.changed.connect(self._on_config_edited)

        self.global_mode_combo.currentIndexChanged.connect(self._on_global_changed)
        self.desc_edit.editingFinished.connect(self._on_desc_committed)
        self.interface_combo.currentIndexChanged.connect(self._on_global_changed)
        self.max_groups_spin.valueChanged.connect(self._on_global_changed)
        self.cur_group_spin.valueChanged.connect(self._on_global_changed)
        self.polarity_check.stateChanged.connect(self._on_global_changed)
        for spin in self.cc_spins:
            spin.valueChanged.connect(self._on_global_changed)
        for chk in self.cc_toggles:
            chk.stateChanged.connect(self._on_global_changed)

        self.add_code_btn.clicked.connect(self._add_code)
        self.edit_code_btn.clicked.connect(self._edit_code)
        self.del_code_btn.clicked.connect(self._del_code)
        self.copy_toml_btn.clicked.connect(self._copy_toml)

        self.mon_start_btn.clicked.connect(self._start_monitor)
        self.mon_stop_btn.clicked.connect(self._stop_monitor)
        self.mon_clear_btn.clicked.connect(self._clear_monitor)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self._undo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self._redo)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self._save_profile_dialog)
        QShortcut(QKeySequence("Ctrl+Shift+W"), self, activated=self._open_write_dialog)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.connect_and_read)
        QShortcut(QKeySequence("F1"), self, activated=self._show_shortcuts)
        for i in range(4):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda idx=i: self.tabs.setCurrentIndex(idx))
        for i, letter in enumerate(PEDALS):
            QShortcut(QKeySequence(f"Alt+{letter}"), self, activated=lambda idx=i: self._select_pedal(idx))

    # ------------------------------------------------------------------ Theme

    def _apply_window_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        if app is not None:
            self.tokens = apply_theme(app, theme_name)
        self.theme_name = self.tokens.name
        self.act_theme.setText("Switch to Light Theme" if self.theme_name == "dark" else "Switch to Dark Theme")
        muted = f"color: {self.tokens.text_muted}; font-style: italic;"
        self.wm_desc_lbl.setStyleSheet(muted + " padding-left: 2px;")
        self.global_mode_desc_lbl.setStyleSheet(muted)
        self.codes_empty_lbl.setStyleSheet(muted + " padding: 14px;")
        self.mon_count_lbl.setStyleSheet(f"color: {self.tokens.text_muted}; font-weight: 600;")
        self.bank_a_editor.apply_muted_style(self.tokens.text_muted)
        self.bank_b_editor.apply_muted_style(self.tokens.text_muted)
        self._update_status_badges()

    def _toggle_theme(self) -> None:
        next_theme = "light" if self.theme_name == "dark" else "dark"
        self._apply_window_theme(next_theme)
        self.statusBar().showMessage(f"Switched to {next_theme.title()} theme.")

    def _show_shortcuts(self) -> None:
        ShortcutsDialog(self).exec()

    # ------------------------------------------------------------------ Undo / Redo

    def _push_undo(self, label: str) -> None:
        self._undo_stack.append((copy.deepcopy(self.config), label))
        if len(self._undo_stack) > MAX_UNDO_STEPS:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_buttons()

    def _undo(self) -> None:
        if not self._undo_stack:
            return
        prev_cfg, label = self._undo_stack.pop()
        self._redo_stack.append((copy.deepcopy(self.config), label))
        self.config = prev_cfg
        self._sync_ui_from_config()
        self.statusBar().showMessage(f"Undone: {label}")

    def _redo(self) -> None:
        if not self._redo_stack:
            return
        next_cfg, label = self._redo_stack.pop()
        self._undo_stack.append((copy.deepcopy(self.config), label))
        self.config = next_cfg
        self._sync_ui_from_config()
        self.statusBar().showMessage(f"Redone: {label}")

    def _update_undo_buttons(self) -> None:
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))
        if self._undo_stack:
            self.undo_btn.setToolTip(f"Undo: {self._undo_stack[-1][1]} (Ctrl+Z)")
        else:
            self.undo_btn.setToolTip("Nothing to undo (Ctrl+Z)")
        if self._redo_stack:
            self.redo_btn.setToolTip(f"Redo: {self._redo_stack[-1][1]} (Ctrl+Shift+Z)")
        else:
            self.redo_btn.setToolTip("Nothing to redo (Ctrl+Shift+Z)")

    # ------------------------------------------------------------------ Live Monitor

    def _start_monitor(self) -> None:
        if self.monitor_worker is not None and self.monitor_worker.isRunning():
            return
        self.mon_start_btn.setEnabled(False)
        self.mon_stop_btn.setEnabled(True)
        self.mon_log.appendPlainText("--- Monitor started ---")
        self.monitor_worker = MonitorWorker(self.device_path)
        self.monitor_worker.event_received.connect(self._on_midi_event)
        self.monitor_worker.failed.connect(self._on_monitor_error)
        self.monitor_worker.stopped.connect(self._on_monitor_stopped)
        self.monitor_worker.start()

    def _stop_monitor(self) -> None:
        if self.monitor_worker is not None and self.monitor_worker.isRunning():
            self.monitor_worker.stop()
            self.monitor_worker.wait(1500)

    def _clear_monitor(self) -> None:
        self.mon_log.clear()
        self._monitor_count = 0
        self.mon_count_lbl.setText("Events: 0")

    def _on_midi_event(self, ev: MidiEvent) -> None:
        self._monitor_count += 1
        self.mon_count_lbl.setText(f"Events: {self._monitor_count}")
        ts = time.strftime("%H:%M:%S", time.localtime(ev.timestamp))
        ms = int((ev.timestamp % 1.0) * 1000)
        summary = ev.summary()
        raw_s = f"   [{ev.raw.hex(' ').upper()}]" if self.mon_raw_chk.isChecked() else ""
        line = f"{ts}.{ms:03d}  {summary:<26}{raw_s}".rstrip()
        self.mon_log.appendPlainText(line)

    def _on_monitor_error(self, err: str) -> None:
        self.mon_log.appendPlainText(f"Error: {err}")

    def _on_monitor_stopped(self) -> None:
        self.mon_start_btn.setEnabled(True)
        self.mon_stop_btn.setEnabled(False)

    def _pending_changes(self) -> list[str]:
        if self.connected and self.device_cfg is not None:
            return diff_configs(self.device_cfg, self.config)
        return []

    def closeEvent(self, event) -> None:
        changes = self._pending_changes()
        if changes:
            reply = QMessageBox.question(
                self,
                "Unsaved Changes",
                f"You have {len(changes)} change(s) not yet written to your pedal.\n\nClose without writing?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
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
                self._undo_stack.clear()
                self._redo_stack.clear()
                self.connected = True
                self.firmware = dev.firmware
                self.port_label = f"{dev.path} ({dev.transport.transport_name})"
                self.current_group = self.config.current_group or 1
                self.statusBar().showMessage(f"Read {len(mem)} bytes from {dev.model.title} (fw {dev.firmware}).")
        except ChocolateError as exc:
            self.connected = False
            self.device_mem = None
            self.device_cfg = None
            self.statusBar().showMessage(f"Offline: {exc}")
        self._sync_ui_from_config()

    def _do_backup(self) -> None:
        self._stop_monitor()
        try:
            with open_pedal(self.device_path) as dev:
                mem = dev.read_all(verify=True)
                self.store.ensure_dirs()
                default_path = str(self.store.backups_dir / f"{dev.model.key}-backup.bin")
                path, _ = QFileDialog.getSaveFileName(
                    self, "Save Verified Pedal Backup", default_path, "Binary Backups (*.bin)"
                )
                if not path:
                    return
                saved = self.store.save_backup(dev.model, mem, path)
                self.statusBar().showMessage(f"Verified backup saved to {saved}")
                QMessageBox.information(
                    self, "Backup Saved", f"Verified backup ({len(mem)} bytes) saved to:\n{saved}"
                )
        except ChocolateError as exc:
            QMessageBox.warning(self, "Backup Failed", str(exc))

    def _do_restore(self) -> None:
        self._stop_monitor()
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

    def _update_status_badges(self) -> None:
        if self.connected:
            self.conn_badge.setText(f"● {self.config.model.title}  fw {self.firmware}")
            self.conn_badge.setToolTip(f"Connected on {self.port_label}")
            self.conn_badge.setStyleSheet(f"font-weight: 700; color: {self.tokens.success}; padding: 4px 6px;")
        else:
            self.conn_badge.setText("● Offline")
            self.conn_badge.setToolTip("No pedal connected — editing offline")
            self.conn_badge.setStyleSheet(f"font-weight: 700; color: {self.tokens.text_muted}; padding: 4px 6px;")

        changes = self._pending_changes()
        if changes:
            self.mod_badge.setText(f"● {len(changes)} Unsaved")
            self.mod_badge.setStyleSheet(f"font-weight: 700; color: {self.tokens.warning}; padding: 4px 6px;")
            self.write_btn.setText(f"Preview && Write ({len(changes)})")
        else:
            self.mod_badge.setText("")
            self.write_btn.setText("Preview && Write")

    def _sync_ui_from_config(self) -> None:
        self._updating_ui = True
        try:
            model = self.config.model
            is_plus = model.groups > 1

            # Chassis header & progressive disclosure
            self.chassis_brand_lbl.setText(model.title.upper())
            self.model_combo.setVisible(not self.connected)
            m_idx = self.model_combo.findData(model.key)
            if m_idx >= 0:
                self.model_combo.setCurrentIndex(m_idx)

            self.group_label.setVisible(is_plus)
            self.group_combo.setVisible(is_plus)

            # Hide Plus-only rows completely on standard Chocolate (GNOME/KDE HIG progressive disclosure)
            self.g_form.setRowVisible(self.max_groups_spin, is_plus)
            self.g_form.setRowVisible(self.cur_group_spin, is_plus)
            self.g_form.setRowVisible(self.polarity_check, model.polarity_addr is not None)

            if is_plus:
                self.current_group = max(1, min(self.current_group, model.groups))
                self.group_combo.setCurrentIndex(self.current_group - 1)
                self.max_groups_spin.setValue(self.config.groups or model.groups)
                self.cur_group_spin.setValue(self.config.current_group or 1)
            else:
                self.current_group = 1

            # Simulated LED display on chassis with crisp short mode codes
            led_short_map = {
                "program-change-a": "PC-A",
                "program-change-b": "PC-B",
                "program-change-c": "PC-C",
                "touch-screen": "TOUCH",
                "keyboard-a": "KEY-A",
                "keyboard-b": "KEY-B",
                "multimedia": "MEDIA",
                "manufacturer-control": "M-VAVE",
                "custom-control": "CC-MOD",
                "video-model": "VIDEO",
                "advanced-custom": "ADV",
                "custom-keyboard": "C-KEY",
                "custom": "CUSTOM",
            }
            slug = model.global_mode_slug(self.config.global_mode)
            led_code = led_short_map.get(slug, slug.upper()[:6])
            self.chassis_led_lbl.setText(f"{self.config.global_mode:02d} · {led_code}")

            # Contextual warning banner when Global Mode != Advanced Custom Mode
            not_advanced = self.config.global_mode != model.mode_advanced
            self.context_banner.setVisible(not_advanced)
            if not_advanced:
                self.context_banner_lbl.setText(
                    f"Global Mode is '{model.global_mode_label(self.config.global_mode)}'. "
                    "Bank settings below only apply in Advanced Custom Mode."
                )

            # Global mode dropdown (no double parentheses)
            self.global_mode_combo.clear()
            for code, (_, label) in sorted(model.global_modes.items()):
                self.global_mode_combo.addItem(f"{label}  ·  #{code}", code)
            gm_idx = self.global_mode_combo.findData(self.config.global_mode)
            if gm_idx < 0:
                self.global_mode_combo.addItem(f"Custom Mode  ·  #{self.config.global_mode}", self.config.global_mode)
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

            # Update visual footswitch pads
            for idx, name in enumerate(PEDALS):
                pcfg = self.config.pedals.get((self.current_group, idx), PedalConfig())
                selected = idx == self.current_pedal_idx
                led = "●" if selected else "○"
                a_sum = ", ".join(m.summary() for m in pcfg.bank_a[:2]) or "—"
                if pcfg.working_mode in (0, 3):
                    line2 = f"Action: {a_sum}"
                    line3 = "(single bank)"
                else:
                    b_sum = ", ".join(m.summary() for m in pcfg.bank_b[:2]) or "—"
                    line2 = f"A: {a_sum}"
                    line3 = f"B: {b_sum}"
                btn = self.pedal_buttons[idx]
                btn.setText(f"{led}  PEDAL {name}   [{working_mode_slug(pcfg.working_mode)}]\n{line2}\n{line3}")
                btn.setProperty("selected", selected)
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
            self.bank_a_editor.set_dimmed(False)
            self.bank_b_editor.set_dimmed(pcfg.working_mode in (0, 3))
            self.bank_a_editor.set_messages(pcfg.bank_a)
            self.bank_b_editor.set_messages(pcfg.bank_b)

            # Expression codes table
            codes = self.config.interface.codes
            if not codes:
                self.codes_table.setRowCount(0)
                self.codes_stack.setCurrentWidget(self.codes_empty_lbl)
            else:
                self.codes_stack.setCurrentWidget(self.codes_table)
                self.codes_table.setRowCount(len(codes))
                for i, c in enumerate(codes):
                    for col, val in enumerate((str(i + 1), str(c.channel), str(c.cc), str(c.loose), str(c.step_on))):
                        item = QTableWidgetItem(val)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        self.codes_table.setItem(i, col, item)
            self._update_code_buttons()

            # TOML & Diff previews
            self.toml_preview.setPlainText(config_to_toml(self.config))
            changes = self._pending_changes()
            if self.connected and self.device_cfg is not None:
                if changes:
                    self.diff_preview.setPlainText("\n".join(f"• {c}" for c in changes))
                else:
                    self.diff_preview.setPlainText("No pending changes. Editor matches connected pedal.")
            else:
                self.diff_preview.setPlainText("Offline mode — connect your pedal via USB to compare & write.")

            self.write_btn.setEnabled(self.connected)
            self.act_backup.setEnabled(self.connected)
            self.act_restore.setEnabled(self.connected)
            self._update_status_badges()
            self._update_undo_buttons()
        finally:
            self._updating_ui = False

    # ------------------------------------------------------------------ Event Handlers

    def _select_pedal(self, idx: int) -> None:
        self.current_pedal_idx = idx
        self._sync_ui_from_config()

    def _switch_to_advanced_mode(self) -> None:
        self._push_undo("Switch to Advanced Custom Mode")
        self.config.global_mode = self.config.model.mode_advanced
        self._sync_ui_from_config()
        self.statusBar().showMessage("Global Mode switched to Advanced Custom Mode.")

    def _copy_current_pedal(self) -> None:
        pcfg = self.config.pedals.get((self.current_group, self.current_pedal_idx), PedalConfig())
        self._copied_pedal = copy.deepcopy(pcfg)
        self.paste_pedal_btn.setEnabled(True)
        self.statusBar().showMessage(f"Copied Pedal {PEDALS[self.current_pedal_idx]}.")

    def _paste_into_current_pedal(self) -> None:
        if self._copied_pedal is None:
            return
        name = PEDALS[self.current_pedal_idx]
        self._push_undo(f"Paste into Pedal {name}")
        self.config.pedals[(self.current_group, self.current_pedal_idx)] = copy.deepcopy(self._copied_pedal)
        self._sync_ui_from_config()
        self.statusBar().showMessage(f"Pasted configuration into Pedal {name}.")

    def _on_model_changed(self) -> None:
        if self._updating_ui or self.connected:
            return
        key = self.model_combo.currentData()
        if key in MODELS_BY_KEY and key != self.config.model_key:
            self._push_undo(f"Switch model to {key}")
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
        name = PEDALS[self.current_pedal_idx]
        self._push_undo(f"Change Pedal {name} mode")
        pcfg = self.config.pedals.setdefault((self.current_group, self.current_pedal_idx), PedalConfig())
        pcfg.working_mode = int(self.wm_combo.currentData())
        self._sync_ui_from_config()

    def _on_desc_committed(self) -> None:
        if self._updating_ui:
            return
        new_desc = self.desc_edit.text().strip()
        if new_desc != self.config.description:
            self._push_undo("Edit profile notes")
            self.config.description = new_desc
            self._sync_ui_from_config()

    def _on_global_changed(self) -> None:
        if self._updating_ui:
            return
        self._push_undo("Edit global settings")
        if self.global_mode_combo.currentData() is not None:
            self.config.global_mode = int(self.global_mode_combo.currentData())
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

    def _update_code_buttons(self) -> None:
        row = self.codes_table.currentRow()
        has_sel = 0 <= row < len(self.config.interface.codes)
        self.add_code_btn.setEnabled(len(self.config.interface.codes) < SLOTS)
        self.edit_code_btn.setEnabled(has_sel)
        self.del_code_btn.setEnabled(has_sel)

    def _add_code(self) -> None:
        if len(self.config.interface.codes) >= SLOTS:
            QMessageBox.warning(self, "Full", f"Maximum {SLOTS} expression codes allowed.")
            return
        dlg = ExpressionCodeDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_undo("Add expression code")
            self.config.interface.codes.append(dlg.get_code())
            self._sync_ui_from_config()

    def _edit_code(self) -> None:
        row = self.codes_table.currentRow()
        if row < 0 or row >= len(self.config.interface.codes):
            return
        dlg = ExpressionCodeDialog(self, existing=self.config.interface.codes[row])
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_undo(f"Edit expression code #{row + 1}")
            self.config.interface.codes[row] = dlg.get_code()
            self._sync_ui_from_config()

    def _del_code(self) -> None:
        row = self.codes_table.currentRow()
        if row < 0 or row >= len(self.config.interface.codes):
            return
        self._push_undo(f"Remove expression code #{row + 1}")
        self.config.interface.codes.pop(row)
        self._sync_ui_from_config()

    def _copy_toml(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.toml_preview.toPlainText())
            self.statusBar().showMessage("Copied TOML profile to clipboard.")

    # ------------------------------------------------------------------ Profiles

    def _refresh_profile_list(self) -> None:
        self._all_profiles = self.store.list_profiles()
        self._apply_profile_filter(self.profile_filter.text())

    def _apply_profile_filter(self, query: str) -> None:
        needle = query.strip().lower()
        self.profile_list.clear()
        for info in self._all_profiles:
            haystack = f"{info.name} {info.model_key} {info.description}".lower()
            if needle and needle not in haystack:
                continue
            label = f"{info.name}  [{info.model_key}]"
            if info.description:
                label += f"\n{info.description}"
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
            self._push_undo(f"Load profile '{name}'")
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
        self._push_undo("New blank template")
        self.config = DeviceConfig.default_for_model(self.config.model)
        self.current_group = 1
        self.current_pedal_idx = 0
        self._sync_ui_from_config()
        self.statusBar().showMessage("Reset editor to blank template (pedal untouched until written).")

    def _duplicate_selected_profile(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        new_name, ok = QInputDialog.getText(
            self, "Duplicate Profile", f"New name for copy of '{name}':", text=f"{name}-copy"
        )
        if not ok or not new_name.strip():
            return
        try:
            cfg = self.store.load_profile(name)
            self.store.save_profile(new_name.strip(), cfg, overwrite=False)
            self._refresh_profile_list()
            self.statusBar().showMessage(f"Duplicated '{name}' -> '{new_name.strip()}'.")
        except ChocolateError as exc:
            QMessageBox.warning(self, "Duplicate Failed", str(exc))

    def _rename_selected_profile(self) -> None:
        old_name = self._selected_profile_name()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, "Rename Profile", f"New name for '{old_name}':", text=old_name
        )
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
            self,
            "Delete Profile",
            f"Permanently delete profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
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
            self._push_undo(f"Import {Path(path).name}")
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


def run_gui(
    store: ProfileStore | None = None,
    device_path: str | None = None,
    offline: bool = False,
) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    apply_theme(app, "dark")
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
