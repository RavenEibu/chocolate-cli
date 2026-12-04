# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for ProfileStore, PedalConnection (mock transport), and CLI helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from chocolate_cli import protocol as P
from chocolate_cli.cli import _parse_msg_spec, main as cli_main
from chocolate_cli.device import MidiTransport, PedalConnection
from chocolate_cli.memory import apply_device_config, decode_memory
from chocolate_cli.models import (
    CHOCOLATE,
    MSG_TYPE_CC,
    MSG_TYPE_PC,
    BankMessage,
    ChocolateError,
    DeviceConfig,
    PedalConfig,
)
from chocolate_cli.profiles import ProfileStore


class MockPedalTransport(MidiTransport):
    """In-memory emulator of an M-VAVE Chocolate responding to real SysEx frames."""

    transport_name = "mock"
    can_write = True

    def __init__(self, mem: bytearray | None = None, fail_readback: bool = False):
        self.mem = bytearray(mem) if mem is not None else bytearray(CHOCOLATE.mem_size)
        self.mem[0] = CHOCOLATE.mode_advanced
        self.fail_readback = fail_readback
        self.responses: list[bytes] = []
        self.writes_seen: list[tuple[int, bytes]] = []
        self.closed = False

    def clear_input(self) -> None:
        self.responses.clear()

    def close(self) -> None:
        self.closed = True

    def send(self, msg: bytes) -> None:
        if msg == P.ID_REQUEST:
            self.responses.append(
                bytes.fromhex(
                    "F0 00 32 45 58 01 00 00 23 6F 5E 51 1B 44 4E 1C 36 5F 60 4C 09 03 "
                    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 60 37 F7"
                )
            )
            return
        if msg[3] == P.T_READ and not P.has_data(msg):
            addr = P.dec28(msg[9:13])
            length = P.dec28(msg[13:17]) >> 4
            data = bytearray(self.mem[addr : addr + length])
            if self.fail_readback and self.writes_seen:
                data[0] ^= 0xFF
            self.responses.append(P._frame(P.T_READ, addr, length, bytes(data)))
            return
        if msg[3] == P.T_WRITE and P.has_data(msg):
            addr, data = P.parse_data(msg)
            self.mem[addr : addr + len(data)] = data
            self.writes_seen.append((addr, data))
            self.responses.append(P.ACK)
            return
        raise AssertionError(f"Unexpected SysEx: {msg.hex(' ')}")

    def recv_sysex(self, timeout: float = 3.0) -> bytes:
        if not self.responses:
            raise ChocolateError("No mock response queued")
        return self.responses.pop(0)


class TestProfilesAndDevice(unittest.TestCase):
    def test_profile_store_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            cfg = DeviceConfig.default_for_model(CHOCOLATE)
            cfg.description = "Test rig"
            path = store.save_profile("my-rig", cfg)
            self.assertTrue(path.exists())

            listed = store.list_profiles()
            self.assertEqual([p.name for p in listed], ["my-rig"])
            self.assertEqual(listed[0].description, "Test rig")

            loaded = store.load_profile("my-rig")
            self.assertEqual(loaded, cfg)

            store.rename_profile("my-rig", "live-rig")
            self.assertEqual([p.name for p in store.list_profiles()], ["live-rig"])

            store.delete_profile("live-rig")
            self.assertEqual(store.list_profiles(), [])

            with self.assertRaises(ChocolateError):
                store.validate_name("../evil")

    def test_mock_pedal_read_and_safe_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            transport = MockPedalTransport()
            with PedalConnection(transport, "mock://0") as conn:
                self.assertEqual(conn.model, CHOCOLATE)
                self.assertEqual(conn.firmware, "031")
                old_mem = conn.read_all(verify=True)
                cfg = decode_memory(conn.model, old_mem)
                cfg.pedals[(1, 0)] = PedalConfig(
                    working_mode=2,
                    bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)],
                    bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 0)],
                )
                new_mem = apply_device_config(conn.model, old_mem, cfg)
                bk, count = conn.safe_write(
                    old_mem, new_mem, backup_fn=store.save_backup, pause=0.0, settle=0.0
                )
                self.assertIsNotNone(bk)
                self.assertTrue(bk.exists())
                self.assertGreater(count, 0)
                self.assertEqual(conn.read_all(), new_mem)

    def test_safe_write_detects_verification_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            transport = MockPedalTransport(fail_readback=True)
            with PedalConnection(transport, "mock://0") as conn:
                old_mem = conn.read_all()
                cfg = decode_memory(conn.model, old_mem)
                cfg.global_mode = 0
                new_mem = apply_device_config(conn.model, old_mem, cfg)
                with self.assertRaises(ChocolateError):
                    conn.safe_write(old_mem, new_mem, backup_fn=store.save_backup, pause=0.0, settle=0.0)

    def test_cli_parse_msg_spec_and_profile_commands(self) -> None:
        self.assertEqual(_parse_msg_spec("pc:5"), BankMessage(1, MSG_TYPE_PC, 5, 0))
        self.assertEqual(_parse_msg_spec("cc:50=127@2"), BankMessage(2, MSG_TYPE_CC, 50, 127))
        with self.assertRaises(ChocolateError):
            _parse_msg_spec("bad:1")

        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            store.save_profile("demo", DeviceConfig.default_for_model(CHOCOLATE))
            self.assertEqual(cli_main(["--config-dir", tmp, "profile", "list"]), 0)
            self.assertEqual(cli_main(["--config-dir", tmp, "profile", "rename", "demo", "demo2"]), 0)
            self.assertEqual(cli_main(["--config-dir", tmp, "profile", "delete", "demo2"]), 0)


if __name__ == "__main__":
    unittest.main()
