# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Real-time MIDI byte-stream decoder and live monitor for M-VAVE Chocolate."""

from __future__ import annotations

import os
import select
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .device import RawMidiTransport, open_pedal
from .models import ChocolateError

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def format_note(note: int) -> str:
    octave = (note // 12) - 1
    return f"{NOTE_NAMES[note % 12]}{octave} ({note})"


@dataclass(frozen=True)
class MidiEvent:
    """Decoded MIDI event captured from the device."""

    timestamp: float
    raw: bytes
    kind: str  # "PC", "CC", "Note On", "Note Off", "Pitch Bend", "SysEx", etc.
    channel: int | None = None
    data1: int | None = None
    data2: int | None = None

    def summary(self) -> str:
        ch = f"ch {self.channel:2d} | " if self.channel is not None else ""
        if self.kind == "PC" and self.data1 is not None:
            return f"{ch}PC {self.data1}"
        if self.kind == "CC" and self.data1 is not None and self.data2 is not None:
            return f"{ch}CC {self.data1} = {self.data2}"
        if self.kind in ("Note On", "Note Off") and self.data1 is not None and self.data2 is not None:
            return f"{ch}{self.kind} {format_note(self.data1)} vel={self.data2}"
        if self.kind == "Pitch Bend" and self.data1 is not None and self.data2 is not None:
            val = ((self.data2 << 7) | self.data1) - 8192
            return f"{ch}Pitch Bend {val:+d}"
        if self.kind == "SysEx":
            return f"SysEx ({len(self.raw)} bytes)"
        return f"{ch}{self.kind} {self.raw.hex(' ').upper()}"


class MidiStreamParser:
    """Stateful MIDI 1.0 byte-stream parser supporting running status and SysEx."""

    def __init__(self) -> None:
        self._running_status: int | None = None
        self._in_sysex = False
        self._sysex_buf = bytearray()
        self._data_buf = bytearray()

    @staticmethod
    def _expected_data_len(status: int) -> int:
        high = status & 0xF0
        if high in (0xC0, 0xD0):
            return 1
        if high in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
            return 2
        if status in (0xF1, 0xF3):
            return 1
        if status == 0xF2:
            return 2
        return 0

    @staticmethod
    def _decode_channel_msg(status: int, data: bytes, ts: float) -> MidiEvent:
        high = status & 0xF0
        ch = (status & 0x0F) + 1
        raw = bytes([status]) + data
        if high == 0x80:
            return MidiEvent(ts, raw, "Note Off", ch, data[0], data[1])
        if high == 0x90:
            kind = "Note Off" if data[1] == 0 else "Note On"
            return MidiEvent(ts, raw, kind, ch, data[0], data[1])
        if high == 0xA0:
            return MidiEvent(ts, raw, "Poly Aftertouch", ch, data[0], data[1])
        if high == 0xB0:
            return MidiEvent(ts, raw, "CC", ch, data[0], data[1])
        if high == 0xC0:
            return MidiEvent(ts, raw, "PC", ch, data[0])
        if high == 0xD0:
            return MidiEvent(ts, raw, "Channel Pressure", ch, data[0])
        if high == 0xE0:
            return MidiEvent(ts, raw, "Pitch Bend", ch, data[0], data[1])
        return MidiEvent(ts, raw, f"Status 0x{status:02X}")

    def feed(self, chunk: bytes, timestamp: float | None = None) -> list[MidiEvent]:
        ts = time.time() if timestamp is None else timestamp
        events: list[MidiEvent] = []
        for b in chunk:
            # System Real-Time messages (0xF8..0xFF) can appear anywhere without affecting state
            if b >= 0xF8:
                rt_names = {
                    0xF8: "Clock",
                    0xFA: "Start",
                    0xFB: "Continue",
                    0xFC: "Stop",
                    0xFE: "Active Sensing",
                    0xFF: "System Reset",
                }
                events.append(MidiEvent(ts, bytes([b]), rt_names.get(b, f"RT 0x{b:02X}")))
                continue

            if b == 0xF0:
                self._in_sysex = True
                self._sysex_buf = bytearray([0xF0])
                self._running_status = None
                self._data_buf.clear()
                continue

            if b == 0xF7:
                if self._in_sysex:
                    self._sysex_buf.append(0xF7)
                    events.append(MidiEvent(ts, bytes(self._sysex_buf), "SysEx"))
                    self._sysex_buf.clear()
                    self._in_sysex = False
                continue

            if self._in_sysex:
                if b & 0x80:
                    # Unexpected status aborts SysEx
                    self._in_sysex = False
                    self._sysex_buf.clear()
                else:
                    self._sysex_buf.append(b)
                    continue

            if b & 0x80:
                self._data_buf.clear()
                if b < 0xF0:
                    self._running_status = b
                else:
                    self._running_status = None
                    if self._expected_data_len(b) == 0:
                        events.append(MidiEvent(ts, bytes([b]), f"System 0x{b:02X}"))
                    else:
                        self._running_status = b
                continue

            if self._running_status is None:
                continue

            self._data_buf.append(b)
            need = self._expected_data_len(self._running_status)
            if len(self._data_buf) >= need:
                data = bytes(self._data_buf[:need])
                self._data_buf.clear()
                if self._running_status < 0xF0:
                    events.append(self._decode_channel_msg(self._running_status, data, ts))
                else:
                    events.append(
                        MidiEvent(ts, bytes([self._running_status]) + data, f"System 0x{self._running_status:02X}")
                    )
                    self._running_status = None
        return events


def monitor_pedal(
    callback: Callable[[MidiEvent], None],
    *,
    device_path: str | None = None,
    stop_event: threading.Event | None = None,
    duration: float | None = None,
) -> tuple[str, str, str]:
    """Connect to the Chocolate pedal and stream decoded MIDI events to `callback`.

    Returns (model_title, firmware, port_path) once monitoring finishes.
    """
    with open_pedal(device_path, allow_seq_fallback=False) as dev:
        if not isinstance(dev.transport, RawMidiTransport):
            raise ChocolateError("Live MIDI monitor requires direct Raw MIDI access (/dev/snd/midiC*D*)")
        model_title = dev.model.title
        firmware = dev.firmware
        port = dev.path
        fd = dev.transport.fd
        dev.transport.clear_input()

        parser = MidiStreamParser()
        deadline = (time.monotonic() + duration) if duration is not None else None

        while True:
            if stop_event is not None and stop_event.is_set():
                break
            if deadline is not None and time.monotonic() >= deadline:
                break
            timeout = 0.15
            if deadline is not None:
                timeout = min(timeout, max(0.01, deadline - time.monotonic()))
            ready, _, _ = select.select([fd], [], [], timeout)
            if ready:
                try:
                    chunk = os.read(fd, 4096)
                except BlockingIOError:
                    chunk = b""
                if chunk:
                    for ev in parser.feed(chunk):
                        callback(ev)

        return model_title, firmware, port
