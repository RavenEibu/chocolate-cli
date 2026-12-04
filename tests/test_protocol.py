# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the M-VAVE Chocolate SysEx protocol."""

from __future__ import annotations

import unittest

from chocolate_cli import protocol as P


class TestProtocol(unittest.TestCase):
    def test_pack7_unpack7_roundtrip(self) -> None:
        for length in (0, 1, 2, 7, 8, 15, 80, 161, 256, 1009):
            data = bytes((i * 37 + 13) & 0xFF for i in range(length))
            packed = P.pack7(data)
            self.assertTrue(all(b < 0x80 for b in packed))
            unpacked = P.unpack7(packed)
            self.assertEqual(unpacked[:length], data)

    def test_enc28_dec28(self) -> None:
        for val in (0, 1, 127, 128, 256, 1858, 23646, 1009 << 4):
            enc = P.enc28(val)
            self.assertEqual(len(enc), 4)
            self.assertTrue(all(b < 0x80 for b in enc))
            self.assertEqual(P.dec28(enc), val)

    def test_read_request_header(self) -> None:
        msg = P.read_request(0, 1009)
        self.assertEqual(msg[:4], bytes([0xF0, 0x00, 0x32, P.T_READ]))
        self.assertEqual(P.header_v(msg), 8)
        self.assertFalse(P.has_data(msg))
        self.assertEqual(msg[-1], 0xF7)

    def test_write_request_and_parse_data_roundtrip(self) -> None:
        payload = bytes(range(80))  # Edge case: len=80 gives c=0x41, n=5
        msg = P.write_request(13, payload)
        self.assertTrue(P.has_data(msg))
        self.assertEqual(P.header_v(msg), 88)
        addr, decoded = P.parse_data(msg)
        self.assertEqual(addr, 13)
        self.assertEqual(decoded, payload)

    def test_write_request_single_byte_matches_known_frame(self) -> None:
        msg = P.write_request(0, b"\x09")
        expected = bytes.fromhex("F0 00 32 09 49 00 00 00 02 00 00 00 00 10 00 00 00 09 62 03 F7")
        self.assertEqual(msg, expected)

    def test_parse_data_rejects_bad_checksum(self) -> None:
        msg = bytearray(P.write_request(0, b"\x09"))
        msg[-2] ^= 0x01
        with self.assertRaises(ValueError):
            P.parse_data(bytes(msg))

    def test_parse_id_real_footctrl_031_frame(self) -> None:
        frame = bytes.fromhex(
            "F0 00 32 45 58 01 00 00 23 6F 5E 51 1B 44 4E 1C 36 5F 60 4C 09 03 "
            "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 60 37 F7"
        )
        self.assertEqual(P.parse_id(frame), ("FootCtrl", "031"))

    def test_parse_id_rejects_non_id_frame(self) -> None:
        self.assertIsNone(P.parse_id(P.ACK))


if __name__ == "__main__":
    unittest.main()
