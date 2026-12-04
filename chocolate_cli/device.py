# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Device discovery, Raw MIDI / ALSA Sequencer transports, and safe flash writing."""

from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import protocol as P
from .memory import describe_address, plan_writes
from .models import (
    MODELS_BY_ID,
    SETTLE_SECONDS,
    WRITE_PAUSE,
    ChocolateError,
    HardwareModel,
)


@dataclass(frozen=True)
class DetectedDevice:
    """Metadata for a discovered M-VAVE Chocolate / Chocolate Plus."""

    path: str
    transport: str  # "rawmidi" or "alsaseq"
    model: HardwareModel
    firmware: str


class MidiTransport:
    """Abstract SysEx transport interface."""

    transport_name: str = "unknown"
    can_write: bool = True

    def send(self, msg: bytes) -> None:
        raise NotImplementedError

    def recv_sysex(self, timeout: float = 3.0) -> bytes:
        raise NotImplementedError

    def clear_input(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class RawMidiTransport(MidiTransport):
    """Direct Linux raw MIDI transport via /dev/snd/midiC*D*."""

    transport_name = "rawmidi"
    can_write = True

    def __init__(self, path: str):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as exc:
            if exc.errno == 16:
                raise ChocolateError(
                    f"{path} is busy (likely held by PipeWire, Ardour, or CubeSuite). "
                    "Close audio/MIDI apps using it and try again."
                ) from exc
            raise ChocolateError(f"Cannot open {path}: {exc}") from exc
        self.buf = bytearray()

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def clear_input(self) -> None:
        while select.select([self.fd], [], [], 0.03)[0]:
            try:
                data = os.read(self.fd, 4096)
                if not data:
                    break
            except BlockingIOError:
                break
        self.buf.clear()

    def send(self, msg: bytes) -> None:
        view = memoryview(msg)
        while view:
            _, ready, _ = select.select([], [self.fd], [], 1.0)
            if not ready:
                raise ChocolateError(f"Timed out writing to {self.path}")
            written = os.write(self.fd, view)
            view = view[written:]

    def recv_sysex(self, timeout: float = 3.0) -> bytes:
        deadline = time.monotonic() + timeout
        while True:
            start = self.buf.find(0xF0)
            if start >= 0:
                end = self.buf.find(0xF7, start)
                if end >= 0:
                    msg = bytes(self.buf[start : end + 1])
                    del self.buf[: end + 1]
                    return msg
            left = deadline - time.monotonic()
            if left <= 0:
                raise ChocolateError("Pedal did not respond in time")
            ready, _, _ = select.select([self.fd], [], [], min(left, 0.2))
            if ready:
                try:
                    chunk = os.read(self.fd, 4096)
                    if chunk:
                        self.buf.extend(chunk)
                except BlockingIOError:
                    pass


class AlsaSeqTransport(MidiTransport):
    """Fallback transport via ALSA sequencer (aseqdump + aseqsend).

    Coexists with PipeWire when raw MIDI is busy; primarily intended for reading.
    """

    transport_name = "alsaseq"
    can_write = False

    def __init__(self, port: str):
        if not (shutil.which("aseqdump") and shutil.which("aseqsend")):
            raise ChocolateError("ALSA sequencer fallback requires 'aseqdump' and 'aseqsend'")
        self.port = port
        cmd = ["aseqdump", "-p", port]
        if shutil.which("stdbuf"):
            cmd = ["stdbuf", "-oL", *cmd]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self._text = b""
        self.buf = bytearray()
        time.sleep(0.35)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def clear_input(self) -> None:
        self.buf.clear()

    def send(self, msg: bytes) -> None:
        try:
            subprocess.run(
                ["aseqsend", "-p", self.port, msg.hex(" ").upper()],
                check=True,
                timeout=10,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except subprocess.CalledProcessError as exc:
            raise ChocolateError(f"aseqsend failed on port {self.port}: {exc.stderr.decode(errors='ignore')}") from exc

    def recv_sysex(self, timeout: float = 3.5) -> bytes:
        deadline = time.monotonic() + timeout
        assert self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        while True:
            start = self.buf.find(0xF0)
            if start >= 0:
                end = self.buf.find(0xF7, start)
                if end >= 0:
                    msg = bytes(self.buf[start : end + 1])
                    del self.buf[: end + 1]
                    return msg
            left = deadline - time.monotonic()
            if left <= 0:
                raise ChocolateError("Pedal did not respond in time (ALSA sequencer)")
            ready, _, _ = select.select([fd], [], [], min(left, 0.2))
            if ready:
                chunk = os.read(fd, 65536)
                if chunk:
                    self._text += chunk
                    *lines, self._text = self._text.split(b"\n")
                    for line in lines:
                        match = re.search(rb"System exclusive\s+(.*)", line)
                        if match:
                            self.buf.extend(bytes.fromhex(match.group(1).decode("ascii")))


class PedalConnection:
    """High-level session with an M-VAVE Chocolate / Chocolate Plus pedal."""

    def __init__(self, transport: MidiTransport, path: str):
        self.transport = transport
        self.path = path
        self.model, self.firmware = self.identify()

    def close(self) -> None:
        self.transport.close()

    def __enter__(self) -> PedalConnection:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def identify(self, timeout: float = 1.5) -> tuple[HardwareModel, str]:
        self.transport.clear_input()
        self.transport.send(P.ID_REQUEST)
        for _ in range(8):
            ident = P.parse_id(self.transport.recv_sysex(timeout=timeout))
            if ident:
                name, version = ident
                if name not in MODELS_BY_ID:
                    raise ChocolateError(f"Unsupported pedal model: {name}_{version}")
                return MODELS_BY_ID[name], version
        raise ChocolateError("Device did not respond with a valid Chocolate identity")

    def read_mem(self, addr: int, length: int) -> bytes:
        self.transport.clear_input()
        self.transport.send(P.read_request(addr, length))
        for _ in range(8):
            msg = self.transport.recv_sysex(timeout=4.0)
            if P.has_data(msg):
                got_addr, data = P.parse_data(msg)
                if got_addr == addr and len(data) == length:
                    return data
        raise ChocolateError(f"Unexpected response while reading memory at 0x{addr:04X}")

    def read_all(self, verify: bool = False) -> bytearray:
        """Read full device memory; if `verify=True`, read twice and confirm equality."""
        def _once() -> bytearray:
            mem = bytearray()
            for addr, length in self.model.blocks():
                mem.extend(self.read_mem(addr, length))
            return mem

        first = _once()
        if verify:
            second = _once()
            if first != second:
                raise ChocolateError("Two consecutive memory reads did not match; try again")
        return first

    def write_mem(self, addr: int, data: bytes) -> None:
        if not self.transport.can_write:
            raise ChocolateError(
                "Writing is not supported over ALSA sequencer fallback. "
                "Close apps holding the raw MIDI device (e.g. Ardour/PipeWire) and reconnect."
            )
        self.transport.clear_input()
        self.transport.send(P.write_request(addr, bytes(data)))
        for _ in range(8):
            if self.transport.recv_sysex(timeout=3.5) == P.ACK:
                return
        raise ChocolateError(f"Pedal did not acknowledge write at 0x{addr:04X}")

    def safe_write(
        self,
        old_mem: bytes | bytearray,
        new_mem: bytes | bytearray,
        backup_fn: Callable[[HardwareModel, bytes | bytearray], Path],
        pause: float = WRITE_PAUSE,
        settle: float = SETTLE_SECONDS,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> tuple[Path | None, int]:
        """Safely write differences from `old_mem` to `new_mem`.

        1. Computes flash-page-safe write chunks.
        2. Creates a backup of `old_mem` before sending any write.
        3. Writes chunks with pauses and ACK verification.
        4. Waits for flash settle and re-reads full memory to verify byte-for-byte.

        Returns (backup_path, num_write_ops). If nothing changed, returns (None, 0).
        """
        writes = plan_writes(self.model, old_mem, new_mem)
        if not writes:
            return None, 0

        backup_path = backup_fn(self.model, old_mem)
        total = len(writes)
        for idx, (addr, chunk) in enumerate(writes):
            if idx > 0 and pause > 0:
                time.sleep(pause)
            label = describe_address(self.model, addr)
            if progress_cb:
                progress_cb(idx + 1, total, f"Writing {label}...")
            self.write_mem(addr, chunk)

        if progress_cb:
            progress_cb(total, total, "Waiting for flash memory to settle...")
        if settle > 0:
            time.sleep(settle)

        if progress_cb:
            progress_cb(total, total, "Verifying written memory...")
        readback = self.read_all()
        if bytes(readback) != bytes(new_mem):
            raise ChocolateError(
                f"Verification failed: readback does not match written data. "
                f"Restore your previous configuration with: chocolate-cli restore {backup_path}"
            )
        return backup_path, total


def list_sinco_raw_devices() -> list[str]:
    """Return all /dev/snd/midiC*D0 paths belonging to ALSA cards named SINCO or SINCO_N."""
    try:
        cards_text = Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    cards = re.findall(r"^\s*(\d+)\s+\[SINCO(?:_\d+)?\s*\]", cards_text, re.M)
    paths = []
    for card_num in cards:
        dev = f"/dev/snd/midiC{card_num}D0"
        if os.path.exists(dev):
            paths.append(dev)
    return paths


def list_sinco_seq_ports() -> list[str]:
    """Return ALSA sequencer ports whose client name is SINCO."""
    if not shutil.which("aseqdump"):
        return []
    try:
        out = subprocess.check_output(["aseqdump", "-l"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return []
    return re.findall(r"^\s*(\d+:\d+)\s+SINCO\b", out, re.M)


def open_pedal(
    device_path: str | None = None,
    allow_seq_fallback: bool = True,
) -> PedalConnection:
    """Discover and connect to an M-VAVE Chocolate / Chocolate Plus.

    Handles multiple SINCO devices (e.g. Chocolate + M-VAVE MIDI B) by probing
    each candidate with ID_REQUEST until a supported FootCtrl model responds.
    """
    if device_path:
        if re.fullmatch(r"\d+:\d+", device_path):
            transport: MidiTransport = AlsaSeqTransport(device_path)
            try:
                return PedalConnection(transport, device_path)
            except Exception:
                transport.close()
                raise
        transport = RawMidiTransport(device_path)
        try:
            return PedalConnection(transport, device_path)
        except Exception:
            transport.close()
            raise

    raw_candidates = list_sinco_raw_devices()
    busy_paths: list[str] = []
    probe_errors: list[str] = []

    for path in raw_candidates:
        try:
            transport = RawMidiTransport(path)
        except ChocolateError as exc:
            if "busy" in str(exc).lower():
                busy_paths.append(path)
            else:
                probe_errors.append(f"{path}: {exc}")
            continue
        try:
            return PedalConnection(transport, path)
        except ChocolateError:
            transport.close()
            continue

    if allow_seq_fallback:
        for port in list_sinco_seq_ports():
            try:
                seq_t = AlsaSeqTransport(port)
            except ChocolateError:
                continue
            try:
                return PedalConnection(seq_t, port)
            except ChocolateError:
                seq_t.close()
                continue

    if busy_paths:
        raise ChocolateError(
            f"SINCO device(s) {', '.join(busy_paths)} are busy (held by PipeWire/Ardour/CubeSuite). "
            "Close apps using the pedal and try again."
        )
    if raw_candidates:
        raise ChocolateError(
            f"Found SINCO MIDI device(s) ({', '.join(raw_candidates)}), but none responded as a "
            "Chocolate pedal. Check that the pedal is powered ON, connected via USB, and "
            "disconnected from Bluetooth / CubeSuite."
        )
    raise ChocolateError(
        "No M-VAVE Chocolate pedal found (no SINCO ALSA MIDI device detected). "
        "Connect the pedal via USB and turn it on."
    )
