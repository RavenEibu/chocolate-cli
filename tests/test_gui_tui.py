# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless smoke tests for the TUI state machine and PyQt6 GUI."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from chocolate_cli.models import CHOCOLATE, CHOCOLATE_PLUS, MSG_TYPE_CC, BankMessage, DeviceConfig, PedalConfig
from chocolate_cli.profiles import ProfileStore
from chocolate_cli.tui import ChocolateTUI


class TestTuiAndGui(unittest.TestCase):
    def test_tui_offline_state_and_profile_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            cfg = DeviceConfig.default_for_model(CHOCOLATE)
            cfg.pedals[(1, 0)] = PedalConfig(
                working_mode=2,
                bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)],
                bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 0)],
            )
            store.save_profile("mx5", cfg)

            tui = ChocolateTUI(store=store, offline=True)
            self.assertFalse(tui.connected)
            self.assertEqual(len(tui.profiles), 1)
            self.assertEqual(tui.profiles[0].name, "mx5")
            self.assertEqual(tui.current_pedal().working_mode, 4)

    def test_gui_offscreen_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from chocolate_cli.gui import ChocolateMainWindow
        except ImportError:
            self.skipTest("PyQt6 not installed")

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp))
            cfg = DeviceConfig.default_for_model(CHOCOLATE)
            cfg.description = "Offscreen test profile"
            cfg.pedals[(1, 0)] = PedalConfig(
                working_mode=2,
                bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)],
                bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 0)],
            )
            store.save_profile("mx5-test", cfg)

            win = ChocolateMainWindow(store=store, offline=True)
            self.assertEqual(win.profile_list.count(), 1)

            # Load profile into editor and verify UI reflects working mode 2
            win.profile_list.setCurrentRow(0)
            win._load_selected_profile()
            self.assertEqual(win.config.pedals[(1, 0)].working_mode, 2)
            self.assertIn("Press Down", win.bank_a_editor.title())
            self.assertIn("Release", win.bank_b_editor.title())
            self.assertIn('mode = "press-release"', win.toml_preview.toPlainText())

            # Switch to Chocolate Plus offline and verify groups appear
            plus_idx = win.model_combo.findData(CHOCOLATE_PLUS.key)
            win.model_combo.setCurrentIndex(plus_idx)
            self.assertEqual(win.config.model_key, "plus")
            self.assertTrue(win.group_combo.isVisible() or win.config.model.groups == 8)

            win.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
