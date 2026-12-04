# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the real-time MIDI byte-stream decoder."""

from __future__ import annotations

import unittest

from chocolate_cli.monitor import MidiStreamParser


class TestMidiMonitor(unittest.TestCase):
    def test_decode_cc_pc_notes_and_sysex(self) -> None:
        parser = MidiStreamParser()
        stream = bytes([
            0xB0, 50, 127,          # Ch 1 CC 50 = 127
            0xC1, 5,                # Ch 2 PC 5
            0x90, 60, 100,          # Ch 1 Note On C4 vel 100
            0x90, 60, 0,            # Ch 1 Note On vel=0 -> Note Off
            0x80, 60, 64,           # Ch 1 Note Off
            0xF0, 0x00, 0x32, 0xF7, # SysEx
        ])
        events = parser.feed(stream, timestamp=100.0)
        self.assertEqual([e.kind for e in events], ["CC", "PC", "Note On", "Note Off", "Note Off", "SysEx"])
        self.assertEqual((events[0].channel, events[0].data1, events[0].data2), (1, 50, 127))
        self.assertEqual((events[1].channel, events[1].data1), (2, 5))
        self.assertIn("CC 50 = 127", events[0].summary())
        self.assertIn("PC 5", events[1].summary())
        self.assertIn("C4 (60)", events[2].summary())

    def test_running_status_and_realtime_interleaving(self) -> None:
        parser = MidiStreamParser()
        # Running status CC on ch 1 with a MIDI Clock byte interleaved
        stream = bytes([0xB0, 50, 127, 0xF8, 50, 0])
        events = parser.feed(stream, timestamp=200.0)
        self.assertEqual([e.kind for e in events], ["CC", "Clock", "CC"])
        self.assertEqual(events[0].data2, 127)
        self.assertEqual(events[2].data2, 0)

    def test_split_across_chunks(self) -> None:
        parser = MidiStreamParser()
        self.assertEqual(parser.feed(bytes([0xB0, 52])), [])
        events = parser.feed(bytes([127]))
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].kind, events[0].data1, events[0].data2), ("CC", 52, 127))


if __name__ == "__main__":
    unittest.main()
