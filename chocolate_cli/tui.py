# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Interactive curses Terminal UI (TUI) for M-VAVE Chocolate & Chocolate Plus."""

from __future__ import annotations

import copy
import curses
import sys
from pathlib import Path

from .device import PedalConnection, open_pedal
from .memory import (
    apply_device_config,
    decode_memory,
    diff_configs,
    plan_writes,
)
from .models import (
    CHOCOLATE,
    INTERFACE_NAMES,
    MSG_TYPE_CC,
    MSG_TYPE_NOTE_OFF,
    MSG_TYPE_NOTE_ON,
    MSG_TYPE_PC,
    PEDALS,
    SLOTS,
    WORKING_MODES,
    BankMessage,
    ChocolateError,
    DeviceConfig,
    ExpressionCode,
    PedalConfig,
    bank_labels_for_mode,
    working_mode_description,
    working_mode_label,
    working_mode_slug,
)
from .profiles import ProfileInfo, ProfileStore


class ChocolateTUI:
    """Full-featured curses TUI supporting online and offline editing."""

    TABS = ("1:Pedals", "2:Global", "3:Profiles", "4:Sync/Diff")

    def __init__(
        self,
        store: ProfileStore,
        device_path: str | None = None,
        offline: bool = False,
    ):
        self.store = store
        self.device_path = device_path
        self.offline = offline

        self.connected = False
        self.port_label = "Offline"
        self.firmware = "-"
        self.device_mem: bytearray | None = None
        self.device_cfg: DeviceConfig | None = None
        self.config: DeviceConfig = DeviceConfig.default_for_model(CHOCOLATE)

        self.tab = 0
        self.group = 1
        self.pedal_idx = 0
        self.active_bank = 0  # 0 = Bank A, 1 = Bank B
        self.msg_cursor = [0, 0]
        self.global_cursor = 0
        self.code_cursor = 0
        self.profile_cursor = 0
        self.profiles: list[ProfileInfo] = []
        self._undo_stack: list[tuple[DeviceConfig, str]] = []
        self._copied_pedal: PedalConfig | None = None
        self.status_msg = "Ready. Press '?' for help, 'q' to quit."

        self.refresh_profiles()
        if not offline:
            self.connect_and_read()

    # ------------------------------------------------------------------ Hardware & Data

    def refresh_profiles(self) -> None:
        self.profiles = self.store.list_profiles()
        if self.profiles:
            self.profile_cursor = max(0, min(self.profile_cursor, len(self.profiles) - 1))
        else:
            self.profile_cursor = 0

    def connect_and_read(self) -> None:
        try:
            with open_pedal(self.device_path) as dev:
                mem = dev.read_all()
                self.device_mem = bytearray(mem)
                self.device_cfg = decode_memory(dev.model, mem)
                self.config = copy.deepcopy(self.device_cfg)
                self.connected = True
                self.port_label = f"{dev.path} ({dev.transport.transport_name})"
                self.firmware = dev.firmware
                self.group = self.config.current_group or 1
                self.status_msg = f"Connected to {dev.model.title} (fw {dev.firmware})"
        except ChocolateError as exc:
            self.connected = False
            self.port_label = "Offline"
            self.firmware = "-"
            self.status_msg = f"Offline: {exc}"

    def is_modified(self) -> bool:
        if self.device_cfg is None:
            return False
        return self.config != self.device_cfg

    def current_pedal(self) -> PedalConfig:
        key = (self.group, self.pedal_idx)
        if key not in self.config.pedals:
            self.config.pedals[key] = PedalConfig()
        return self.config.pedals[key]

    def current_bank_list(self) -> list[BankMessage]:
        p = self.current_pedal()
        return p.bank_a if self.active_bank == 0 else p.bank_b

    def push_undo(self, label: str) -> None:
        self._undo_stack.append((copy.deepcopy(self.config), label))
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)

    def undo(self) -> bool:
        if not self._undo_stack:
            self.status_msg = "Nothing to undo."
            return False
        prev, label = self._undo_stack.pop()
        self.config = prev
        self.status_msg = f"Undone: {label}"
        return True

    def copy_current_pedal(self) -> None:
        self._copied_pedal = copy.deepcopy(self.current_pedal())
        self.status_msg = f"Copied Pedal {PEDALS[self.pedal_idx]}."

    def paste_current_pedal(self) -> bool:
        if self._copied_pedal is None:
            self.status_msg = "Nothing copied yet (press 'y' on a pedal first)."
            return False
        self.push_undo(f"Paste into Pedal {PEDALS[self.pedal_idx]}")
        self.config.pedals[(self.group, self.pedal_idx)] = copy.deepcopy(self._copied_pedal)
        self.status_msg = f"Pasted into Pedal {PEDALS[self.pedal_idx]}."
        return True

    # ------------------------------------------------------------------ Curses Helpers

    @staticmethod
    def _safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
        h, w = win.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        max_len = w - x - 1
        if max_len <= 0:
            return
        try:
            win.addstr(y, x, text[:max_len], attr)
        except curses.error:
            pass

    def _prompt_string(self, stdscr: curses.window, title: str, initial: str = "") -> str | None:
        h, w = stdscr.getmaxyx()
        pw = min(max(50, len(title) + 8), w - 4)
        ph = 5
        py = max(1, (h - ph) // 2)
        px = max(2, (w - pw) // 2)
        win = curses.newwin(ph, pw, py, px)
        win.keypad(True)
        buf = list(initial)
        curses.curs_set(1)
        try:
            while True:
                win.erase()
                win.box()
                self._safe_addstr(win, 0, 2, f" {title} ", curses.A_BOLD)
                self._safe_addstr(win, 2, 2, "".join(buf)[-(pw - 5):])
                self._safe_addstr(win, 3, 2, "Enter: confirm  Esc: cancel", curses.A_DIM)
                win.move(2, min(2 + len(buf), pw - 3))
                win.refresh()
                ch = win.getch()
                if ch in (27,):
                    return None
                if ch in (10, 13, curses.KEY_ENTER):
                    return "".join(buf).strip()
                if ch in (curses.KEY_BACKSPACE, 127, 8):
                    if buf:
                        buf.pop()
                elif 32 <= ch <= 126:
                    buf.append(chr(ch))
        finally:
            curses.curs_set(0)

    def _prompt_choice(
        self, stdscr: curses.window, title: str, options: list[tuple[str, object]], current: object = None
    ) -> object | None:
        h, w = stdscr.getmaxyx()
        pw = min(max(44, max((len(lbl) for lbl, _ in options), default=20) + 8), w - 4)
        ph = min(len(options) + 4, h - 4)
        py = max(1, (h - ph) // 2)
        px = max(2, (w - pw) // 2)
        win = curses.newwin(ph, pw, py, px)
        win.keypad(True)
        idx = 0
        for i, (_, val) in enumerate(options):
            if val == current:
                idx = i
                break
        while True:
            win.erase()
            win.box()
            self._safe_addstr(win, 0, 2, f" {title} ", curses.A_BOLD)
            visible = ph - 3
            start = max(0, idx - visible + 1)
            for row in range(visible):
                item_i = start + row
                if item_i >= len(options):
                    break
                lbl, _ = options[item_i]
                attr = curses.A_REVERSE if item_i == idx else 0
                self._safe_addstr(win, 1 + row, 2, f" {lbl:<{pw - 6}}", attr)
            self._safe_addstr(win, ph - 2, 2, "Up/Down: select  Enter: OK  Esc: cancel", curses.A_DIM)
            win.refresh()
            ch = win.getch()
            if ch == 27:
                return None
            if ch in (curses.KEY_UP, ord("k")):
                idx = (idx - 1) % len(options)
            elif ch in (curses.KEY_DOWN, ord("j")):
                idx = (idx + 1) % len(options)
            elif ch in (10, 13, curses.KEY_ENTER):
                return options[idx][1]

    def _prompt_confirm(self, stdscr: curses.window, question: str) -> bool:
        h, w = stdscr.getmaxyx()
        pw = min(max(46, len(question) + 6), w - 4)
        ph = 5
        py = max(1, (h - ph) // 2)
        px = max(2, (w - pw) // 2)
        win = curses.newwin(ph, pw, py, px)
        win.keypad(True)
        win.erase()
        win.box()
        self._safe_addstr(win, 1, 2, question, curses.A_BOLD)
        self._safe_addstr(win, 3, 2, "Press 'y' to confirm, any other key to cancel.")
        win.refresh()
        return win.getch() in (ord("y"), ord("Y"))

    def _edit_message_dialog(
        self, stdscr: curses.window, existing: BankMessage | None = None
    ) -> BankMessage | None:
        mtype = self._prompt_choice(
            stdscr,
            "MIDI Message Type",
            [
                ("Control Change (CC)", MSG_TYPE_CC),
                ("Program Change (PC)", MSG_TYPE_PC),
                ("Note On", MSG_TYPE_NOTE_ON),
                ("Note Off", MSG_TYPE_NOTE_OFF),
            ],
            current=existing.msg_type if existing else MSG_TYPE_CC,
        )
        if mtype is None:
            return None
        assert isinstance(mtype, int)

        ch_s = self._prompt_string(
            stdscr, "MIDI Channel (1-16)", str(existing.channel if existing else 1)
        )
        if ch_s is None:
            return None
        if not ch_s.isdigit() or not (1 <= int(ch_s) <= 16):
            self.status_msg = "Invalid channel (must be 1..16)."
            return None
        ch = int(ch_s)

        d1_label = {
            MSG_TYPE_PC: "Program Number (0-127)",
            MSG_TYPE_CC: "CC Number (0-127)",
            MSG_TYPE_NOTE_ON: "Note Number (0-127)",
            MSG_TYPE_NOTE_OFF: "Note Number (0-127)",
        }[mtype]
        d1_s = self._prompt_string(stdscr, d1_label, str(existing.data1 if existing else 0))
        if d1_s is None:
            return None
        if not d1_s.isdigit() or not (0 <= int(d1_s) <= 127):
            self.status_msg = "Invalid value (must be 0..127)."
            return None
        d1 = int(d1_s)

        d2 = 0
        if mtype != MSG_TYPE_PC:
            d2_label = "CC Value (0-127)" if mtype == MSG_TYPE_CC else "Velocity (0-127)"
            default_d2 = existing.data2 if existing else (127 if mtype != MSG_TYPE_NOTE_OFF else 0)
            d2_s = self._prompt_string(stdscr, d2_label, str(default_d2))
            if d2_s is None:
                return None
            if not d2_s.isdigit() or not (0 <= int(d2_s) <= 127):
                self.status_msg = "Invalid value (must be 0..127)."
                return None
            d2 = int(d2_s)

        return BankMessage(channel=ch, msg_type=mtype, data1=d1, data2=d2)

    def _edit_expression_code_dialog(
        self, stdscr: curses.window, existing: ExpressionCode | None = None
    ) -> ExpressionCode | None:
        ch_s = self._prompt_string(stdscr, "Channel (1-16)", str(existing.channel if existing else 1))
        if ch_s is None or not ch_s.isdigit() or not (1 <= int(ch_s) <= 16):
            return None
        cc_s = self._prompt_string(stdscr, "CC Number (0-127)", str(existing.cc if existing else 7))
        if cc_s is None or not cc_s.isdigit() or not (0 <= int(cc_s) <= 127):
            return None
        loose_s = self._prompt_string(stdscr, "Loose / Released Value (0-127)", str(existing.loose if existing else 0))
        if loose_s is None or not loose_s.isdigit() or not (0 <= int(loose_s) <= 127):
            return None
        step_s = self._prompt_string(stdscr, "Step On / Pressed Value (0-127)", str(existing.step_on if existing else 127))
        if step_s is None or not step_s.isdigit() or not (0 <= int(step_s) <= 127):
            return None
        return ExpressionCode(int(ch_s), int(cc_s), int(loose_s), int(step_s))

    # ------------------------------------------------------------------ Drawing

    def _draw_header(self, stdscr: curses.window, w: int) -> None:
        mod_tag = " [MODIFIED]" if self.is_modified() else ""
        conn = (
            f"CONNECTED: {self.config.model.title} fw {self.firmware} ({self.port_label})"
            if self.connected
            else f"OFFLINE ({self.config.model.title})"
        )
        title = f" M-VAVE Chocolate Studio TUI | {conn}{mod_tag}"
        self._safe_addstr(stdscr, 0, 0, title.ljust(w - 1), curses.color_pair(1) | curses.A_BOLD)

        x = 1
        for i, label in enumerate(self.TABS):
            attr = (curses.color_pair(2) | curses.A_BOLD) if i == self.tab else curses.A_DIM
            txt = f" [{label}] "
            self._safe_addstr(stdscr, 1, x, txt, attr)
            x += len(txt) + 1
        self._safe_addstr(stdscr, 2, 0, "-" * max(1, w - 1), curses.A_DIM)

    def _draw_footer(self, stdscr: curses.window, h: int, w: int) -> None:
        hints = {
            0: "a-d:Pedal Space:Bank m:Mode n:Add e:Edit x:Del y/p:Copy/Paste z:Undo Tab:Next q:Quit",
            1: "Up/Down:Field  Enter:Edit  n:Add Code  e:Edit Code  x:Del Code  z:Undo  Tab:NextTab  q:Quit",
            2: "Up/Down:Select  Enter:Load  s:Save Current  r:Rename  x:Delete  z:Undo  Tab:NextTab  q:Quit",
            3: "w:Write to Pedal  R:Re-read Pedal  B:Backup .bin  C:Reconnect  Tab:NextTab  q:Quit",
        }[self.tab]
        self._safe_addstr(stdscr, h - 2, 0, f" {self.status_msg}".ljust(w - 1), curses.color_pair(3))
        self._safe_addstr(stdscr, h - 1, 0, f" {hints}".ljust(w - 1), curses.A_DIM)

    def _draw_pedals_tab(self, stdscr: curses.window, h: int, w: int) -> None:
        model = self.config.model
        y = 3
        if self.config.global_mode != model.mode_advanced:
            self._safe_addstr(
                stdscr,
                y,
                2,
                f"NOTE: Global mode is '{model.global_mode_label(self.config.global_mode)}' (banks only apply in Advanced Custom Mode).",
                curses.color_pair(3) | curses.A_BOLD,
            )
            y += 1
        if model.groups > 1:
            self._safe_addstr(
                stdscr, y, 2, f"Group: {self.group} / {self.config.groups or model.groups}  ([ / ] to switch)", curses.A_BOLD
            )
            y += 1

        # Draw 4 footswitch cards across the top
        card_w = max(16, (w - 6) // 4)
        for idx, name in enumerate(PEDALS):
            pcfg = self.config.pedals.get((self.group, idx), PedalConfig())
            cx = 2 + idx * card_w
            selected = idx == self.pedal_idx
            attr = (curses.color_pair(2) | curses.A_BOLD) if selected else curses.A_NORMAL
            border = ">" if selected else " "
            self._safe_addstr(stdscr, y, cx, f"{border} Pedal {name} [{working_mode_slug(pcfg.working_mode)}]", attr)
            a_sum = ", ".join(m.summary() for m in pcfg.bank_a[:2]) or "(empty)"
            b_sum = ", ".join(m.summary() for m in pcfg.bank_b[:2]) or "(empty)"
            self._safe_addstr(stdscr, y + 1, cx + 2, f"A: {a_sum[:card_w - 6]}", curses.A_DIM)
            self._safe_addstr(stdscr, y + 2, cx + 2, f"B: {b_sum[:card_w - 6]}", curses.A_DIM)

        y += 4
        pcfg = self.current_pedal()
        lbl_a, lbl_b = bank_labels_for_mode(pcfg.working_mode)
        self._safe_addstr(
            stdscr,
            y,
            2,
            f"Editing Pedal {PEDALS[self.pedal_idx]} | Working Mode: {working_mode_label(pcfg.working_mode)} (press 'm' to change)",
            curses.A_BOLD,
        )
        self._safe_addstr(
            stdscr,
            y + 1,
            2,
            working_mode_description(pcfg.working_mode),
            curses.A_DIM,
        )
        y += 3

        col_w = max(30, (w - 6) // 2)
        for b_idx, (title, msgs) in enumerate(((lbl_a, pcfg.bank_a), (lbl_b, pcfg.bank_b))):
            bx = 2 + b_idx * (col_w + 2)
            is_active = self.active_bank == b_idx
            hdr_attr = (curses.color_pair(2) | curses.A_BOLD) if is_active else curses.A_BOLD
            marker = "*" if is_active else " "
            self._safe_addstr(stdscr, y, bx, f"{marker} {title} ({len(msgs)}/{SLOTS})", hdr_attr)
            self._safe_addstr(stdscr, y + 1, bx, "-" * min(col_w - 2, 42), curses.A_DIM)
            max_rows = max(1, h - y - 5)
            if not msgs:
                self._safe_addstr(stdscr, y + 2, bx + 2, "(empty - press 'n' to add)", curses.A_DIM)
            else:
                cur = min(self.msg_cursor[b_idx], len(msgs) - 1)
                self.msg_cursor[b_idx] = cur
                for row_i, msg in enumerate(msgs[:max_rows]):
                    row_attr = curses.A_REVERSE if (is_active and row_i == cur) else 0
                    self._safe_addstr(
                        stdscr,
                        y + 2 + row_i,
                        bx + 1,
                        f" {row_i + 1:2d}. {msg.summary():<{col_w - 9}}",
                        row_attr,
                    )

    def _draw_global_tab(self, stdscr: curses.window, h: int, w: int) -> None:
        model = self.config.model
        it_name = INTERFACE_NAMES.get(self.config.interface.interface_type, str(self.config.interface.interface_type))
        fields = [
            f"Global Mode:        {model.global_mode_label(self.config.global_mode)}",
            f"Interface Type:     {it_name}",
            f"Description:        {self.config.description or '(none)'}",
        ]
        if model.groups > 1:
            fields.append(f"Max Group Count:    {self.config.groups}")
            fields.append(f"Current Group:      {self.config.current_group}")
        if model.polarity_addr is not None:
            fields.append(f"Polarity Reversal:  {self.config.interface.polarity_reversal}")

        y = 4
        self._safe_addstr(stdscr, y - 1, 2, "Device & Global Settings (Enter to edit)", curses.A_BOLD)
        for idx, line in enumerate(fields):
            attr = curses.A_REVERSE if idx == self.global_cursor else 0
            self._safe_addstr(stdscr, y + idx, 3, f" {line:<60}", attr)
        self._safe_addstr(
            stdscr,
            y + len(fields) + 1,
            3,
            f"Mode info: {model.global_mode_description(self.config.global_mode)}",
            curses.A_DIM,
        )

        cy = y + len(fields) + 3
        codes = self.config.interface.codes
        self._safe_addstr(
            stdscr, cy, 2, f"Expression / TRS-MIDI Codes ({len(codes)}/{SLOTS})  [n:Add e:Edit x:Del]", curses.A_BOLD
        )
        if not codes:
            self._safe_addstr(stdscr, cy + 1, 4, "(none)", curses.A_DIM)
        else:
            self.code_cursor = max(0, min(self.code_cursor, len(codes) - 1))
            for i, code in enumerate(codes[: max(1, h - cy - 4)]):
                attr = curses.A_REVERSE if i == self.code_cursor else 0
                self._safe_addstr(stdscr, cy + 1 + i, 4, f" {i + 1:2d}. {code.summary():<40}", attr)

    def _draw_profiles_tab(self, stdscr: curses.window, h: int, w: int) -> None:
        self._safe_addstr(
            stdscr, 4, 2, f"Saved Profiles ({self.store.profiles_dir})", curses.A_BOLD
        )
        if not self.profiles:
            self._safe_addstr(stdscr, 6, 4, "(No profiles yet. Press 's' to save current config as a profile.)", curses.A_DIM)
            return
        max_rows = max(1, h - 9)
        for i, info in enumerate(self.profiles[:max_rows]):
            attr = curses.A_REVERSE if i == self.profile_cursor else 0
            desc = f" - {info.description}" if info.description else ""
            line = f" {info.name:<22} [{info.model_key:<9}]{desc}"
            self._safe_addstr(stdscr, 6 + i, 3, line[: w - 6].ljust(min(w - 6, 74)), attr)

    def _draw_sync_tab(self, stdscr: curses.window, h: int, w: int) -> None:
        self._safe_addstr(stdscr, 4, 2, "Preview & Hardware Sync", curses.A_BOLD)
        if not self.connected or self.device_cfg is None or self.device_mem is None:
            self._safe_addstr(
                stdscr, 6, 4, "Not connected to a pedal. Press 'C' to probe and connect via USB.", curses.A_DIM
            )
            return
        changes = diff_configs(self.device_cfg, self.config)
        new_mem = apply_device_config(self.config.model, self.device_mem, self.config)
        writes = plan_writes(self.config.model, self.device_mem, new_mem)
        if not changes and not writes:
            self._safe_addstr(stdscr, 6, 4, "No pending changes. Editor matches connected pedal.", curses.color_pair(2))
            return
        self._safe_addstr(
            stdscr, 6, 4, f"Pending changes ({len(writes)} flash write chunk(s)):", curses.A_BOLD
        )
        for i, line in enumerate(changes[: max(1, h - 11)]):
            self._safe_addstr(stdscr, 8 + i, 6, f"- {line}")

    # ------------------------------------------------------------------ Key Handling

    def _handle_pedals_key(self, stdscr: curses.window, ch: int) -> None:
        if ch in (curses.KEY_LEFT, ord("h")) and self.active_bank == 0:
            self.pedal_idx = (self.pedal_idx - 1) % 4
        elif ch in (curses.KEY_RIGHT, ord("l")) and self.active_bank == 1:
            self.pedal_idx = (self.pedal_idx + 1) % 4
        elif ch == curses.KEY_LEFT:
            self.pedal_idx = (self.pedal_idx - 1) % 4
        elif ch == curses.KEY_RIGHT:
            self.pedal_idx = (self.pedal_idx + 1) % 4
        elif ch in (ord("a"), ord("A")):
            self.pedal_idx = 0
        elif ch in (ord("b"), ord("B")):
            self.pedal_idx = 1
        elif ch in (ord("c"), ord("C")):
            self.pedal_idx = 2
        elif ch in (ord("d"), ord("D")):
            self.pedal_idx = 3
        elif ch == ord("[") and self.config.model.groups > 1:
            self.group = max(1, self.group - 1)
        elif ch == ord("]") and self.config.model.groups > 1:
            self.group = min(self.config.groups or self.config.model.groups, self.group + 1)
        elif ch == ord(" "):
            self.active_bank = 1 - self.active_bank
        elif ch == curses.KEY_UP:
            msgs = self.current_bank_list()
            if msgs:
                self.msg_cursor[self.active_bank] = (self.msg_cursor[self.active_bank] - 1) % len(msgs)
        elif ch == curses.KEY_DOWN:
            msgs = self.current_bank_list()
            if msgs:
                self.msg_cursor[self.active_bank] = (self.msg_cursor[self.active_bank] + 1) % len(msgs)
        elif ch == ord("m"):
            opts = [(f"{label} ({code})", code) for code, (_, label, _, _) in sorted(WORKING_MODES.items())]
            chosen = self._prompt_choice(stdscr, "Select Pedal Working Mode", opts, current=self.current_pedal().working_mode)
            if isinstance(chosen, int):
                self.push_undo(f"Change Pedal {PEDALS[self.pedal_idx]} mode")
                self.current_pedal().working_mode = chosen
                self.status_msg = f"Pedal {PEDALS[self.pedal_idx]} mode set to {working_mode_label(chosen)}."
        elif ch == ord("y"):
            self.copy_current_pedal()
        elif ch == ord("p"):
            self.paste_current_pedal()
        elif ch == ord("n"):
            msgs = self.current_bank_list()
            if len(msgs) >= SLOTS:
                self.status_msg = f"Bank is full (max {SLOTS} messages)."
                return
            msg = self._edit_message_dialog(stdscr)
            if msg is not None:
                self.push_undo(f"Add {msg.summary()}")
                msgs.append(msg)
                self.msg_cursor[self.active_bank] = len(msgs) - 1
                self.status_msg = f"Added {msg.summary()}."
        elif ch in (ord("e"), 10, 13, curses.KEY_ENTER):
            msgs = self.current_bank_list()
            if not msgs:
                return
            idx = self.msg_cursor[self.active_bank]
            msg = self._edit_message_dialog(stdscr, existing=msgs[idx])
            if msg is not None:
                self.push_undo(f"Edit message #{idx + 1}")
                msgs[idx] = msg
                self.status_msg = f"Updated message #{idx + 1}."
        elif ch in (ord("x"), curses.KEY_DC):
            msgs = self.current_bank_list()
            if msgs:
                self.push_undo("Remove message")
                removed = msgs.pop(self.msg_cursor[self.active_bank])
                self.msg_cursor[self.active_bank] = max(0, min(self.msg_cursor[self.active_bank], len(msgs) - 1))
                self.status_msg = f"Removed {removed.summary()}."
        elif ch == ord("u"):
            msgs = self.current_bank_list()
            idx = self.msg_cursor[self.active_bank]
            if msgs and idx > 0:
                msgs[idx - 1], msgs[idx] = msgs[idx], msgs[idx - 1]
                self.msg_cursor[self.active_bank] = idx - 1
        elif ch == ord("j"):
            msgs = self.current_bank_list()
            idx = self.msg_cursor[self.active_bank]
            if msgs and idx < len(msgs) - 1:
                msgs[idx + 1], msgs[idx] = msgs[idx], msgs[idx + 1]
                self.msg_cursor[self.active_bank] = idx + 1

    def _handle_global_key(self, stdscr: curses.window, ch: int) -> None:
        model = self.config.model
        num_fields = 3 + (2 if model.groups > 1 else 0) + (1 if model.polarity_addr is not None else 0)
        if ch == curses.KEY_UP:
            self.global_cursor = (self.global_cursor - 1) % num_fields
        elif ch == curses.KEY_DOWN:
            self.global_cursor = (self.global_cursor + 1) % num_fields
        elif ch in (10, 13, curses.KEY_ENTER):
            if self.global_cursor == 0:
                opts = [(f"{label} ({code})", code) for code, (_, label) in sorted(model.global_modes.items())]
                chosen = self._prompt_choice(stdscr, "Global Mode", opts, current=self.config.global_mode)
                if isinstance(chosen, int):
                    self.config.global_mode = chosen
                    self.status_msg = f"Global mode set to {model.global_mode_label(chosen)}."
            elif self.global_cursor == 1:
                chosen = self._prompt_choice(
                    stdscr,
                    "External Interface Type",
                    [("Expression Pedal (0)", 0), ("TRS-MIDI (1)", 1)],
                    current=self.config.interface.interface_type,
                )
                if isinstance(chosen, int):
                    self.config.interface.interface_type = chosen
            elif self.global_cursor == 2:
                desc = self._prompt_string(stdscr, "Profile Description", self.config.description)
                if desc is not None:
                    self.config.description = desc
            elif model.groups > 1 and self.global_cursor == 3:
                val = self._prompt_string(stdscr, f"Max Group Count (1-{model.groups})", str(self.config.groups or 1))
                if val and val.isdigit() and 1 <= int(val) <= model.groups:
                    self.config.groups = int(val)
                    if self.config.current_group and self.config.current_group > self.config.groups:
                        self.config.current_group = self.config.groups
            elif model.groups > 1 and self.global_cursor == 4:
                max_g = self.config.groups or model.groups
                val = self._prompt_string(stdscr, f"Current Group (1-{max_g})", str(self.config.current_group or 1))
                if val and val.isdigit() and 1 <= int(val) <= max_g:
                    self.config.current_group = int(val)
            elif model.polarity_addr is not None:
                self.config.interface.polarity_reversal = not bool(self.config.interface.polarity_reversal)
        elif ch == ord("n"):
            if len(self.config.interface.codes) >= SLOTS:
                self.status_msg = f"Max {SLOTS} expression codes reached."
                return
            code = self._edit_expression_code_dialog(stdscr)
            if code is not None:
                self.config.interface.codes.append(code)
                self.code_cursor = len(self.config.interface.codes) - 1
        elif ch == ord("e") and self.config.interface.codes:
            code = self._edit_expression_code_dialog(stdscr, self.config.interface.codes[self.code_cursor])
            if code is not None:
                self.config.interface.codes[self.code_cursor] = code
        elif ch in (ord("x"), curses.KEY_DC) and self.config.interface.codes:
            self.config.interface.codes.pop(self.code_cursor)
            self.code_cursor = max(0, min(self.code_cursor, len(self.config.interface.codes) - 1))

    def _handle_profiles_key(self, stdscr: curses.window, ch: int) -> None:
        if ch == curses.KEY_UP and self.profiles:
            self.profile_cursor = (self.profile_cursor - 1) % len(self.profiles)
        elif ch == curses.KEY_DOWN and self.profiles:
            self.profile_cursor = (self.profile_cursor + 1) % len(self.profiles)
        elif ch in (10, 13, curses.KEY_ENTER, ord("l")) and self.profiles:
            info = self.profiles[self.profile_cursor]
            try:
                loaded = self.store.load_profile(
                    info.name,
                    expected_model=self.config.model if self.connected else None,
                    base_config=self.device_cfg,
                )
                self.config = loaded
                self.group = self.config.current_group or 1
                self.status_msg = f"Loaded profile '{info.name}' into editor (go to Sync/Diff to write)."
            except ChocolateError as exc:
                self.status_msg = f"Load failed: {exc}"
        elif ch == ord("s"):
            name = self._prompt_string(stdscr, "Save Profile Name (e.g. headrush-mx5)")
            if not name:
                return
            desc = self._prompt_string(stdscr, "Description (optional)", self.config.description)
            if desc is not None:
                self.config.description = desc
            try:
                path = self.store.save_profile(name, self.config, overwrite=True)
                self.refresh_profiles()
                self.status_msg = f"Saved profile '{name}' to {path}."
            except ChocolateError as exc:
                self.status_msg = f"Save failed: {exc}"
        elif ch in (ord("x"), curses.KEY_DC) and self.profiles:
            info = self.profiles[self.profile_cursor]
            if self._prompt_confirm(stdscr, f"Delete profile '{info.name}'?"):
                self.store.delete_profile(info.name)
                self.refresh_profiles()
                self.status_msg = f"Deleted profile '{info.name}'."
        elif ch == ord("r") and self.profiles:
            info = self.profiles[self.profile_cursor]
            new_name = self._prompt_string(stdscr, f"Rename '{info.name}' to", info.name)
            if new_name and new_name != info.name:
                try:
                    self.store.rename_profile(info.name, new_name)
                    self.refresh_profiles()
                    self.status_msg = f"Renamed '{info.name}' -> '{new_name}'."
                except ChocolateError as exc:
                    self.status_msg = f"Rename failed: {exc}"

    def _handle_sync_key(self, stdscr: curses.window, ch: int) -> None:
        if ch in (ord("C"), ord("c")):
            self.connect_and_read()
        elif ch == ord("R"):
            if self._prompt_confirm(stdscr, "Re-read from pedal and discard local edits?"):
                self.connect_and_read()
        elif ch == ord("B"):
            try:
                with open_pedal(self.device_path) as dev:
                    mem = dev.read_all(verify=True)
                    path = self.store.save_backup(dev.model, mem)
                    self.status_msg = f"Verified backup saved: {path}"
            except ChocolateError as exc:
                self.status_msg = f"Backup failed: {exc}"
        elif ch == ord("w"):
            if not self.connected or self.device_mem is None:
                self.status_msg = "Connect to the pedal first ('C')."
                return
            new_mem = apply_device_config(self.config.model, self.device_mem, self.config)
            writes = plan_writes(self.config.model, self.device_mem, new_mem)
            if not writes:
                self.status_msg = "Nothing to write: pedal already matches editor."
                return
            if not self._prompt_confirm(
                stdscr, f"Backup and write {len(writes)} flash chunk(s) to pedal?"
            ):
                self.status_msg = "Write cancelled."
                return
            try:
                with open_pedal(self.device_path, allow_seq_fallback=False) as dev:
                    bk, count = dev.safe_write(
                        self.device_mem,
                        new_mem,
                        backup_fn=self.store.save_backup,
                    )
                    self.device_mem = bytearray(new_mem)
                    self.device_cfg = copy.deepcopy(self.config)
                    self.status_msg = f"Wrote {count} chunk(s) & verified! Backup: {bk}"
            except ChocolateError as exc:
                self.status_msg = f"Write error: {exc}"

    def run(self, stdscr: curses.window) -> None:
        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(2, curses.COLOR_CYAN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        stdscr.keypad(True)

        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            if h < 16 or w < 60:
                self._safe_addstr(stdscr, 0, 0, "Terminal too small (need at least 60x16).")
                stdscr.refresh()
                if stdscr.getch() == ord("q"):
                    return
                continue

            self._draw_header(stdscr, w)
            if self.tab == 0:
                self._draw_pedals_tab(stdscr, h, w)
            elif self.tab == 1:
                self._draw_global_tab(stdscr, h, w)
            elif self.tab == 2:
                self._draw_profiles_tab(stdscr, h, w)
            elif self.tab == 3:
                self._draw_sync_tab(stdscr, h, w)
            self._draw_footer(stdscr, h, w)
            stdscr.refresh()

            ch = stdscr.getch()
            if ch == ord("q"):
                if not self.is_modified() or self._prompt_confirm(stdscr, "Discard unwritten changes and quit?"):
                    return
            elif ch == ord("\t"):
                self.tab = (self.tab + 1) % len(self.TABS)
            elif ch == ord("1"):
                self.tab = 0
            elif ch == ord("2"):
                self.tab = 1
            elif ch == ord("3"):
                self.tab = 2
            elif ch == ord("4"):
                self.tab = 3
            elif ch == ord("z"):
                self.undo()
            elif ch == ord("?"):
                self.status_msg = "Tabs: 1=Pedals 2=Global 3=Profiles 4=Sync | Tab switches tabs | q quits"
            else:
                if self.tab == 0:
                    self._handle_pedals_key(stdscr, ch)
                elif self.tab == 1:
                    self._handle_global_key(stdscr, ch)
                elif self.tab == 2:
                    self._handle_profiles_key(stdscr, ch)
                elif self.tab == 3:
                    self._handle_sync_key(stdscr, ch)


def run_tui(
    store: ProfileStore | None = None,
    device_path: str | None = None,
    offline: bool = False,
) -> None:
    app = ChocolateTUI(store=store or ProfileStore(), device_path=device_path, offline=offline)
    curses.wrapper(app.run)


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="chocolate-tui", description="TUI for M-VAVE Chocolate pedals.")
    ap.add_argument("-d", "--device", help="MIDI device path or ALSA sequencer port")
    ap.add_argument("--config-dir", type=Path, help="Override profiles/backups directory")
    ap.add_argument("--offline", action="store_true", help="Start in offline mode")
    args = ap.parse_args(argv)
    run_tui(store=ProfileStore(args.config_dir), device_path=args.device, offline=args.offline)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
