# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""SysEx protocol for M-VAVE Chocolate (FootCtrl) and Chocolate Plus (FootCtrlPlus).

See PROTOCOL.md for the full reverse-engineered specification and memory maps.

Memory read/write SysEx frame format:

    F0 00 32 | type | c | n 00 00 02 | addr (4) | len<<4 (4) | payload | F7

- type: 0x0D (read request & response), 0x09 (write), 0x01 (write ACK).
- c, n: encode V = 8 + len(data):
        c = 0x01 | ((V & 0xF) << 3), n = V >> 4.
        Read request has V = 8 (c = 0x41, n = 0).
        Note: len(data) == 80 also gives c = 0x41 (with n = 5), so always inspect V.
- addr, len<<4: 28-bit little-endian integers packed as 4 seven-bit MIDI bytes.
- payload: data bytes + 1 checksum byte, bit-packed as a continuous 7-bit LSB-first stream.
- checksum = (0xFB - sum(addr_le32) - sum(len_le32) - sum(data)) & 0xFF.

Write ACK frame: F0 00 32 01 08 00 00 00 00 7F 01 F7
Identity request: F0 00 32 45 00 00 00 40 7F F7
Identity response contains 7-bit packed ASCII such as "FootCtrl_031" or "FootCtrlPlus_013".
"""

from __future__ import annotations

import re

HEADER = bytes([0xF0, 0x00, 0x32])
T_READ = 0x0D
T_WRITE = 0x09
T_ACK = 0x01
T_ID = 0x45

ACK = bytes.fromhex("f0 00 32 01 08 00 00 00 00 7f 01 f7")
ID_REQUEST = bytes.fromhex("f0 00 32 45 00 00 00 40 7f f7")

MAX_CHUNK = 1009  # Largest memory block read/written by the official app


def pack7(data: bytes) -> bytes:
    """Pack 8-bit bytes into a continuous LSB-first 7-bit MIDI byte stream."""
    out = bytearray()
    acc = 0
    bits = 0
    for b in data:
        acc |= b << bits
        bits += 8
        while bits >= 7:
            out.append(acc & 0x7F)
            acc >>= 7
            bits -= 7
    if bits:
        out.append(acc & 0x7F)
    return bytes(out)


def unpack7(data: bytes) -> bytes:
    """Unpack a continuous LSB-first 7-bit MIDI byte stream back into 8-bit bytes."""
    out = bytearray()
    acc = 0
    bits = 0
    for b in data:
        acc |= (b & 0x7F) << bits
        bits += 7
        while bits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            bits -= 8
    return bytes(out)


def enc28(value: int) -> bytes:
    """Encode an unsigned integer as 4 little-endian 7-bit MIDI bytes."""
    return bytes((value >> (7 * i)) & 0x7F for i in range(4))


def dec28(raw: bytes) -> int:
    """Decode 4 little-endian 7-bit MIDI bytes into an integer."""
    return sum((raw[i] & 0x7F) << (7 * i) for i in range(4))


def checksum(addr: int, length: int, data: bytes = b"") -> int:
    """Compute the 8-bit protocol checksum for a memory frame."""
    total = (
        sum(addr.to_bytes(4, "little"))
        + sum(length.to_bytes(4, "little"))
        + sum(data)
    )
    return (0xFB - total) & 0xFF


def _frame(frame_type: int, addr: int, length: int, data: bytes) -> bytes:
    v = 8 + len(data)
    body = (
        bytes([frame_type, 0x01 | ((v & 0xF) << 3), v >> 4, 0, 0, 2])
        + enc28(addr)
        + enc28(length << 4)
    )
    payload = pack7(data + bytes([checksum(addr, length, data)]))
    return HEADER + body + payload + b"\xF7"


def read_request(addr: int, length: int) -> bytes:
    """Build a SysEx request to read `length` bytes starting at `addr`."""
    return _frame(T_READ, addr, length, b"")


def write_request(addr: int, data: bytes) -> bytes:
    """Build a SysEx request to write `data` starting at `addr`."""
    return _frame(T_WRITE, addr, len(data), data)


def header_v(msg: bytes) -> int:
    """Extract V = 8 + data_len from header bytes c and n."""
    return ((msg[4] >> 3) & 0xF) | (msg[5] << 4)


def has_data(msg: bytes) -> bool:
    """Return True if `msg` is a read/write SysEx frame carrying a data payload."""
    return (
        len(msg) > 18
        and msg[:3] == HEADER
        and msg[3] in (T_READ, T_WRITE)
        and header_v(msg) > 8
    )


def parse_data(msg: bytes) -> tuple[int, bytes]:
    """Decode a data-bearing SysEx frame, validating its checksum.

    Returns (addr, data). Raises ValueError on malformed or corrupted frames.
    """
    if not has_data(msg) or msg[-1] != 0xF7:
        raise ValueError(f"Unexpected SysEx frame: {msg[:20].hex(' ')}")
    addr = dec28(msg[9:13])
    length = dec28(msg[13:17]) >> 4
    raw = unpack7(msg[17:-1])
    if len(raw) < length + 1:
        raise ValueError(f"Truncated SysEx frame: {len(raw)} < {length + 1}")
    data, chk = raw[:length], raw[length]
    if chk != checksum(addr, length, data):
        raise ValueError(f"Invalid checksum at addr={addr}")
    return addr, data


def parse_id(msg: bytes) -> tuple[str, str] | None:
    """Extract (model_id, firmware_version) from an identity response frame.

    Example: ("FootCtrl", "031") or ("FootCtrlPlus", "013").
    """
    if msg[:4] != HEADER + bytes([T_ID]) or len(msg) < 12:
        return None
    val = sum((b & 0x7F) << (7 * i) for i, b in enumerate(msg[4:-1]))
    byte_len = len(msg) * 7 // 8 + 1
    for shift in range(8):
        raw = (val >> shift).to_bytes(byte_len, "little")
        match = re.search(rb"(FootCtrl[A-Za-z]*)_(\d+)", raw)
        if match:
            return match.group(1).decode("ascii"), match.group(2).decode("ascii")
    return None
