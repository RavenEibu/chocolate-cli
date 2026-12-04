# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Data models, hardware specifications, global modes, and pedal working modes."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import protocol as P

PEDALS = ("A", "B", "C", "D")
SLOTS = 16
SLOT_LEN = 5  # [active, channel-1, msg_type, data1, data2]

MODE_ADDR = 0
FLASH_PAGE = 256
WRITE_PAUSE = 0.2
SETTLE_SECONDS = 2.0

# MIDI message types stored in pedal bank slots
MSG_TYPE_PC = 0
MSG_TYPE_CC = 1
MSG_TYPE_NOTE_ON = 2
MSG_TYPE_NOTE_OFF = 3

MSG_TYPE_LABELS: dict[int, str] = {
    MSG_TYPE_PC: "PC",
    MSG_TYPE_CC: "CC",
    MSG_TYPE_NOTE_ON: "Note On",
    MSG_TYPE_NOTE_OFF: "Note Off",
}

# Pedal working modes (byte 0 of each pedal record)
WORKING_MODES: dict[int, tuple[str, str, str, str]] = {
    # code: (slug, display_name, bank_a_label, bank_b_label)
    0: ("single-step", "Single Step (Bank A only)", "Step (Bank A)", "Bank B (unused)"),
    1: ("step-switch", "Step Switch (Toggle A / B)", "Toggle A (Bank A)", "Toggle B (Bank B)"),
    2: ("press-release", "Press Down / Release", "Press Down (Bank A)", "Release (Bank B)"),
    3: ("mode-3", "Mode 3 (Custom)", "Bank A", "Bank B"),
    4: ("short-long", "Short Press / Long Press", "Short Press (Bank A)", "Long Press (Bank B)"),
}

WORKING_MODE_BY_SLUG: dict[str, int] = {
    slug: code for code, (slug, _, _, _) in WORKING_MODES.items()
}

# Global modes per model (byte 0 of device memory)
CHOCOLATE_GLOBAL_MODES: dict[int, tuple[str, str]] = {
    0: ("program-change-a", "Program Change A"),
    1: ("program-change-b", "Program Change B"),
    2: ("touch-screen", "Touch Screen"),
    3: ("keyboard-a", "Keyboard A"),
    4: ("keyboard-b", "Keyboard B"),
    5: ("multimedia", "MultiMedia Keyboard"),
    6: ("manufacturer-control", "Manufacturer Control"),
    7: ("custom-control", "Custom Control"),
    9: ("advanced-custom", "Advanced Custom Mode"),
    11: ("program-change-c", "Program Change C"),
}

PLUS_GLOBAL_MODES: dict[int, tuple[str, str]] = {
    2: ("custom", "Custom Mode"),
    3: ("advanced-custom", "Advanced Custom Mode"),
}

INTERFACES: dict[str, int] = {
    "expression": 0,
    "trs-midi": 1,
}
INTERFACE_NAMES: dict[int, str] = {v: k for k, v in INTERFACES.items()}


class ChocolateError(Exception):
    """Base error for chocolate-cli operations."""


@dataclass(frozen=True)
class HardwareModel:
    """Memory layout and capability specification for a supported pedal model."""

    key: str
    id_name: str
    title: str
    mem_size: int
    mode_advanced: int
    rec0: int
    rec_len: int
    bank_b_offset: int
    groups: int
    interface_addr: int
    codes_addr: int
    codes_region: tuple[int, int]
    global_modes: dict[int, tuple[str, str]]
    group_count_addr: int | None = None
    current_group_addr: int | None = None
    polarity_addr: int | None = None

    def blocks(self) -> list[tuple[int, int]]:
        return [
            (addr, min(P.MAX_CHUNK, self.mem_size - addr))
            for addr in range(0, self.mem_size, P.MAX_CHUNK)
        ]

    def rec_addr(self, group: int, pedal: int) -> int:
        """Byte address for (group 1..N, pedal 0..3)."""
        return self.rec0 + self.rec_len * (4 * (group - 1) + pedal)

    def global_mode_slug(self, value: int) -> str:
        entry = self.global_modes.get(value)
        return entry[0] if entry else str(value)

    def global_mode_label(self, value: int) -> str:
        entry = self.global_modes.get(value)
        return f"{entry[1]} ({value})" if entry else f"Mode {value}"

    def parse_global_mode(self, raw: str | int) -> int:
        if isinstance(raw, int) and not isinstance(raw, bool):
            if 0 <= raw <= 255:
                return raw
            raise ChocolateError(f"Global mode must be 0..255, got {raw}")
        if isinstance(raw, str):
            norm = raw.strip().lower()
            for code, (slug, label) in self.global_modes.items():
                if norm == slug or norm == label.lower():
                    return code
            if norm.isdigit():
                val = int(norm)
                if 0 <= val <= 255:
                    return val
        valid = ", ".join(slug for slug, _ in self.global_modes.values())
        raise ChocolateError(f"Unknown global mode '{raw}'. Known modes: {valid} (or 0..255)")


CHOCOLATE = HardwareModel(
    key="chocolate",
    id_name="FootCtrl",
    title="M-VAVE Chocolate",
    mem_size=1858,
    mode_advanced=9,
    rec0=13,
    rec_len=161,
    bank_b_offset=81,
    groups=1,
    interface_addr=12,
    codes_addr=658,
    codes_region=(657, 161),
    global_modes=CHOCOLATE_GLOBAL_MODES,
)

CHOCOLATE_PLUS = HardwareModel(
    key="plus",
    id_name="FootCtrlPlus",
    title="M-VAVE Chocolate Plus",
    mem_size=23646,
    mode_advanced=3,
    rec0=93,
    rec_len=417,
    bank_b_offset=81,
    groups=8,
    interface_addr=1,
    codes_addr=13,
    codes_region=(13, 80),
    global_modes=PLUS_GLOBAL_MODES,
    group_count_addr=23639,
    current_group_addr=23640,
    polarity_addr=23642,
)

MODELS_BY_ID: dict[str, HardwareModel] = {
    m.id_name: m for m in (CHOCOLATE, CHOCOLATE_PLUS)
}
MODELS_BY_KEY: dict[str, HardwareModel] = {
    m.key: m for m in (CHOCOLATE, CHOCOLATE_PLUS)
}


def working_mode_slug(code: int) -> str:
    entry = WORKING_MODES.get(code)
    return entry[0] if entry else str(code)


def working_mode_label(code: int) -> str:
    entry = WORKING_MODES.get(code)
    return entry[1] if entry else f"Mode {code}"


def bank_labels_for_mode(code: int) -> tuple[str, str]:
    entry = WORKING_MODES.get(code)
    if entry:
        return entry[2], entry[3]
    return "Bank A", "Bank B"


def parse_working_mode(raw: str | int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        if 0 <= raw <= 255:
            return raw
        raise ChocolateError(f"Working mode must be 0..255, got {raw}")
    if isinstance(raw, str):
        norm = raw.strip().lower()
        if norm in WORKING_MODE_BY_SLUG:
            return WORKING_MODE_BY_SLUG[norm]
        for code, (_, label, _, _) in WORKING_MODES.items():
            if norm == label.lower():
                return code
        if norm.isdigit():
            val = int(norm)
            if 0 <= val <= 255:
                return val
    valid = ", ".join(WORKING_MODE_BY_SLUG)
    raise ChocolateError(f"Unknown working mode '{raw}'. Known modes: {valid} (or 0..255)")


@dataclass
class BankMessage:
    """Single MIDI message inside a pedal bank slot."""

    channel: int  # 1..16
    msg_type: int  # 0=PC, 1=CC, 2=NoteOn, 3=NoteOff, or raw 0..255
    data1: int  # 0..127 (program, CC#, or note)
    data2: int = 0  # 0..127 (CC value or velocity; 0 for PC)

    def summary(self) -> str:
        ch_part = f" ch{self.channel}" if self.channel != 1 else ""
        if self.msg_type == MSG_TYPE_PC:
            return f"PC {self.data1}{ch_part}"
        if self.msg_type == MSG_TYPE_CC:
            return f"CC {self.data1}={self.data2}{ch_part}"
        if self.msg_type == MSG_TYPE_NOTE_ON:
            return f"NoteOn {self.data1} vel={self.data2}{ch_part}"
        if self.msg_type == MSG_TYPE_NOTE_OFF:
            return f"NoteOff {self.data1} vel={self.data2}{ch_part}"
        return f"Raw(type={self.msg_type}, d1={self.data1}, d2={self.data2}){ch_part}"

    def to_toml_inline(self) -> str:
        ch_s = "" if self.channel == 1 else f", ch = {self.channel}"
        if self.msg_type == MSG_TYPE_PC:
            return f"{{ pc = {self.data1}{ch_s} }}"
        if self.msg_type == MSG_TYPE_CC:
            return f"{{ cc = {self.data1}, value = {self.data2}{ch_s} }}"
        if self.msg_type == MSG_TYPE_NOTE_ON:
            return f"{{ note_on = {self.data1}, velocity = {self.data2}{ch_s} }}"
        if self.msg_type == MSG_TYPE_NOTE_OFF:
            return f"{{ note_off = {self.data1}, velocity = {self.data2}{ch_s} }}"
        return (
            f"{{ raw_type = {self.msg_type}, data1 = {self.data1}, "
            f"data2 = {self.data2}{ch_s} }}"
        )


@dataclass
class ExpressionCode:
    """Single entry in the Expression Pedal / TRS-MIDI codes table."""

    channel: int  # 1..16
    cc: int  # 0..127
    loose: int  # 0..127 (value when released)
    step_on: int  # 0..127 (value when pressed)

    def to_toml_inline(self) -> str:
        ch_s = "" if self.channel == 1 else f", ch = {self.channel}"
        return f"{{ cc = {self.cc}, loose = {self.loose}, step_on = {self.step_on}{ch_s} }}"

    def summary(self) -> str:
        ch_part = f" ch{self.channel}" if self.channel != 1 else ""
        return f"CC {self.cc}: {self.loose} -> {self.step_on}{ch_part}"


@dataclass
class PedalConfig:
    """Configuration of a single footswitch (A..D) in a group."""

    working_mode: int = 4  # Default: Short Press / Long Press
    bank_a: list[BankMessage] = field(default_factory=list)
    bank_b: list[BankMessage] = field(default_factory=list)

    def summary(self) -> str:
        a_str = ", ".join(m.summary() for m in self.bank_a) or "-"
        b_str = ", ".join(m.summary() for m in self.bank_b) or "-"
        if self.working_mode == 0:
            return f"[{working_mode_slug(self.working_mode)}] {a_str}"
        return f"[{working_mode_slug(self.working_mode)}] A: {a_str} | B: {b_str}"


@dataclass
class InterfaceConfig:
    """External jack configuration (Expression Pedal or TRS-MIDI)."""

    interface_type: int = 1  # 0=expression, 1=trs-midi
    codes: list[ExpressionCode] = field(default_factory=list)
    polarity_reversal: bool | None = None


@dataclass
class DeviceConfig:
    """Full high-level editable configuration for a Chocolate / Chocolate Plus pedal."""

    model_key: str = "chocolate"
    global_mode: int = 9
    interface: InterfaceConfig = field(default_factory=InterfaceConfig)
    pedals: dict[tuple[int, int], PedalConfig] = field(default_factory=dict)
    groups: int | None = None
    current_group: int | None = None
    description: str = ""

    @property
    def model(self) -> HardwareModel:
        return MODELS_BY_KEY[self.model_key]

    @classmethod
    def default_for_model(cls, model: HardwareModel) -> DeviceConfig:
        pedals: dict[tuple[int, int], PedalConfig] = {}
        for g in range(1, model.groups + 1):
            for p in range(len(PEDALS)):
                pedals[(g, p)] = PedalConfig(working_mode=4)
        itf = InterfaceConfig(
            interface_type=1,
            codes=[],
            polarity_reversal=False if model.polarity_addr is not None else None,
        )
        return cls(
            model_key=model.key,
            global_mode=model.mode_advanced,
            interface=itf,
            pedals=pedals,
            groups=model.groups if model.groups > 1 else None,
            current_group=1 if model.groups > 1 else None,
        )
