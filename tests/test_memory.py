# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for memory encoding, TOML round-trips, diffs, and flash page splitting."""

from __future__ import annotations

import unittest

from chocolate_cli.memory import (
    apply_device_config,
    config_to_toml,
    decode_memory,
    diff_configs,
    parse_toml,
    plan_writes,
    split_pages,
)
from chocolate_cli.models import (
    CHOCOLATE,
    CHOCOLATE_PLUS,
    FLASH_PAGE,
    MSG_TYPE_CC,
    MSG_TYPE_NOTE_OFF,
    MSG_TYPE_NOTE_ON,
    MSG_TYPE_PC,
    BankMessage,
    ChocolateError,
    DeviceConfig,
    ExpressionCode,
    PedalConfig,
)


class TestMemoryAndToml(unittest.TestCase):
    def test_chocolate_roundtrip_preserves_working_modes_and_unmapped_bytes(self) -> None:
        base = bytearray(CHOCOLATE.mem_size)
        # Put sentinel bytes in unmapped regions to ensure they are preserved
        base[10] = 0xAA
        base[657] = 0x55
        base[1000] = 0x77

        cfg = DeviceConfig.default_for_model(CHOCOLATE)
        cfg.global_mode = 9
        cfg.description = "MX5 live"
        cfg.interface.interface_type = 1
        cfg.interface.codes = [ExpressionCode(channel=2, cc=7, loose=0, step_on=127)]
        cfg.pedals[(1, 0)] = PedalConfig(
            working_mode=2,
            bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)],
            bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 0)],
        )
        cfg.pedals[(1, 1)] = PedalConfig(
            working_mode=1,
            bank_a=[BankMessage(3, MSG_TYPE_PC, 12)],
            bank_b=[BankMessage(3, MSG_TYPE_PC, 13)],
        )
        cfg.pedals[(1, 2)] = PedalConfig(
            working_mode=0,
            bank_a=[BankMessage(1, MSG_TYPE_NOTE_ON, 60, 100)],
            bank_b=[],
        )
        cfg.pedals[(1, 3)] = PedalConfig(
            working_mode=4,
            bank_a=[BankMessage(1, MSG_TYPE_CC, 52, 127)],
            bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 127), BankMessage(2, MSG_TYPE_NOTE_OFF, 60, 0)],
        )

        mem = apply_device_config(CHOCOLATE, base, cfg)
        self.assertEqual(mem[10], 0xAA)
        self.assertEqual(mem[657], 0x55)
        self.assertEqual(mem[1000], 0x77)

        decoded = decode_memory(CHOCOLATE, mem)
        decoded.description = cfg.description
        self.assertEqual(decoded, cfg)

        toml_text = config_to_toml(cfg)
        reparsed = parse_toml(toml_text, expected_model=CHOCOLATE)
        self.assertEqual(reparsed, cfg)

        mem2 = apply_device_config(CHOCOLATE, mem, reparsed)
        self.assertEqual(mem2, mem)
        self.assertEqual(plan_writes(CHOCOLATE, mem, mem2), [])

    def test_chocolate_plus_roundtrip(self) -> None:
        base = bytearray(CHOCOLATE_PLUS.mem_size)
        base[10] = 0x33
        base[20000] = 0x44

        cfg = DeviceConfig.default_for_model(CHOCOLATE_PLUS)
        cfg.groups = 3
        cfg.current_group = 2
        cfg.interface.polarity_reversal = True
        cfg.pedals[(2, 1)] = PedalConfig(
            working_mode=2,
            bank_a=[BankMessage(1, MSG_TYPE_CC, 10, 127)],
            bank_b=[BankMessage(1, MSG_TYPE_CC, 10, 0)],
        )

        mem = apply_device_config(CHOCOLATE_PLUS, base, cfg)
        self.assertEqual(mem[10], 0x33)
        self.assertEqual(mem[20000], 0x44)

        decoded = decode_memory(CHOCOLATE_PLUS, mem)
        self.assertEqual(decoded, cfg)
        reparsed = parse_toml(config_to_toml(cfg), expected_model=CHOCOLATE_PLUS)
        self.assertEqual(reparsed, cfg)

    def test_legacy_short_long_and_press_release_aliases(self) -> None:
        toml_str = """
model = "chocolate"
[A]
press = [{ cc = 50, value = 127 }]
release = [{ cc = 50, value = 0 }]
[D]
short = [{ pc = 4 }]
long = [{ cc = 1, value = 64 }]
"""
        cfg = parse_toml(toml_str, expected_model=CHOCOLATE)
        self.assertEqual(cfg.pedals[(1, 0)].working_mode, 2)
        self.assertEqual(cfg.pedals[(1, 0)].bank_a[0].data1, 50)
        self.assertEqual(cfg.pedals[(1, 3)].working_mode, 4)
        self.assertEqual(cfg.pedals[(1, 3)].bank_a[0].data1, 4)

    def test_split_pages_never_crosses_boundary_or_writes_aligned_multi_byte(self) -> None:
        test_cases = [
            (0, 1),
            (0, 256),
            (13, 161),
            (496, 161),  # crosses 512 boundary
            (93, 417),   # Plus pedal record crossing 256 and 512
            (256, 300),  # starts aligned at 256
        ]
        for start, length in test_cases:
            payload = bytes((i % 251) for i in range(length))
            chunks = split_pages(start, payload)
            reconstructed = bytearray(length)
            for addr, data in chunks:
                self.assertGreater(len(data), 0)
                # Never crosses a 256-byte page boundary
                self.assertEqual(addr // FLASH_PAGE, (addr + len(data) - 1) // FLASH_PAGE)
                # Never starts at page offset 0 with length > 1
                if addr % FLASH_PAGE == 0:
                    self.assertEqual(len(data), 1)
                reconstructed[addr - start : addr - start + len(data)] = data
            self.assertEqual(bytes(reconstructed), payload)

    def test_diff_configs_reports_changes(self) -> None:
        c1 = DeviceConfig.default_for_model(CHOCOLATE)
        c2 = DeviceConfig.default_for_model(CHOCOLATE)
        c2.global_mode = 0
        c2.pedals[(1, 0)] = PedalConfig(working_mode=2, bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)])
        diffs = diff_configs(c1, c2)
        self.assertTrue(any("Global Mode" in d for d in diffs))
        self.assertTrue(any("Pedal A" in d for d in diffs))

    def test_unchanged_bank_avoids_spurious_writes_on_inactive_slot_bytes(self) -> None:
        base = bytearray(CHOCOLATE.mem_size)
        base[0] = CHOCOLATE.mode_advanced
        # Pedal C starts at 13 + 161*2 = 335; offset 8 is msg_type of inactive slot 1
        base[335 + 8] = 0x04
        cfg = decode_memory(CHOCOLATE, base)
        rebuilt = apply_device_config(CHOCOLATE, base, cfg)
        self.assertEqual(rebuilt, base)
        self.assertEqual(plan_writes(CHOCOLATE, base, rebuilt), [])

    def test_custom_control_header_bytes_roundtrip(self) -> None:
        base = bytearray(CHOCOLATE.mem_size)
        base[0] = 7  # custom-control
        base[2:10] = bytes([50, 1, 51, 0, 52, 1, 69, 1])
        cfg = decode_memory(CHOCOLATE, base)
        self.assertIsNotNone(cfg.custom_control)
        self.assertEqual([(e.cc, e.toggle) for e in cfg.custom_control], [(50, True), (51, False), (52, True), (69, True)])

        toml_text = config_to_toml(cfg)
        self.assertIn("[custom_control]", toml_text)
        reparsed = parse_toml(toml_text, expected_model=CHOCOLATE)
        self.assertEqual(reparsed.custom_control, cfg.custom_control)

        # Modify Pedal B toggle -> plan_writes should touch only byte 5
        reparsed.custom_control[1].toggle = True
        new_mem = apply_device_config(CHOCOLATE, base, reparsed)
        writes = plan_writes(CHOCOLATE, base, new_mem)
        self.assertEqual(writes, [(5, b"\x01")])

    def test_invalid_toml_rejected(self) -> None:
        with self.assertRaises(ChocolateError):
            parse_toml('model = "unknown"\n')
        with self.assertRaises(ChocolateError):
            parse_toml('model = "chocolate"\n[Z]\nbank_a = []\n')


if __name__ == "__main__":
    unittest.main()
