# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless UI/UX, WCAG contrast, TUI, and PyQt6 GUI usability tests."""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from pathlib import Path

from chocolate_cli.models import (
    CHOCOLATE,
    CHOCOLATE_PLUS,
    MSG_TYPE_CC,
    MSG_TYPE_PC,
    BankMessage,
    DeviceConfig,
    PedalConfig,
)
from chocolate_cli.monitor import MidiEvent
from chocolate_cli.profiles import ProfileStore
from chocolate_cli.theme import DARK_TOKENS, LIGHT_TOKENS, contrast_ratio
from chocolate_cli.tui import ChocolateTUI


class TestThemeAccessibility(unittest.TestCase):
    def test_wcag_aa_contrast_ratios_dark_and_light(self) -> None:
        for tokens in (DARK_TOKENS, LIGHT_TOKENS):
            # Normal text >= 4.5:1 against canvas, surface, and input backgrounds
            self.assertGreaterEqual(contrast_ratio(tokens.text_primary, tokens.canvas), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.text_primary, tokens.surface), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.text_primary, tokens.input_bg), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.text_muted, tokens.surface), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.accent_text, tokens.accent), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.danger_text, tokens.danger), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.warning_text, tokens.warning_bg), 4.5, tokens.name)
            self.assertGreaterEqual(contrast_ratio(tokens.success, tokens.canvas), 4.5, tokens.name)


class TestTuiAndGuiUsability(unittest.TestCase):
    def test_tui_offline_undo_and_copy_paste(self) -> None:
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
            tui.config = copy.deepcopy(cfg)
            tui.pedal_idx = 0
            tui.copy_current_pedal()
            tui.pedal_idx = 1
            self.assertTrue(tui.paste_current_pedal())
            self.assertEqual(tui.config.pedals[(1, 1)], cfg.pedals[(1, 0)])

            self.assertTrue(tui.undo())
            self.assertNotEqual(tui.config.pedals[(1, 1)], cfg.pedals[(1, 0)])

    def test_gui_full_usability_workflow_offscreen(self) -> None:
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
            cfg.description = "HeadRush MX5 live"
            cfg.pedals[(1, 0)] = PedalConfig(
                working_mode=2,
                bank_a=[BankMessage(1, MSG_TYPE_CC, 50, 127)],
                bank_b=[BankMessage(1, MSG_TYPE_CC, 50, 0)],
            )
            store.save_profile("headrush-mx5", cfg)
            store.save_profile("ardour-daw", DeviceConfig.default_for_model(CHOCOLATE))

            win = ChocolateMainWindow(store=store, offline=True)
            win.show()
            app.processEvents()

            # 1. Profile search filter
            self.assertEqual(win.profile_list.count(), 2)
            win.profile_filter.setText("headrush")
            self.assertEqual(win.profile_list.count(), 1)
            win.profile_list.setCurrentRow(0)
            win._load_selected_profile()
            self.assertEqual(win.config.pedals[(1, 0)].working_mode, 2)
            self.assertIn("Press Down", win.bank_a_editor.title())
            self.assertIn("Release", win.bank_b_editor.title())

            # 2. Progressive disclosure: switch to Global & Interface tab
            win.tabs.setCurrentIndex(1)
            app.processEvents()
            self.assertFalse(win.g_form.isRowVisible(win.max_groups_spin))
            self.assertFalse(win.g_form.isRowVisible(win.polarity_check))
            self.assertTrue(win.cc_box.isVisible())
            win.tabs.setCurrentIndex(0)
            app.processEvents()

            # 3. Copy Pedal A -> Paste Pedal B + Undo / Redo
            win._select_pedal(0)
            win._copy_current_pedal()
            win._select_pedal(1)
            win._paste_into_current_pedal()
            self.assertEqual(win.config.pedals[(1, 1)].working_mode, 2)
            self.assertEqual(win.config.pedals[(1, 1)].bank_a[0].data1, 50)
            self.assertTrue(win.undo_btn.isEnabled())

            win._undo()
            self.assertEqual(win.config.pedals[(1, 1)].working_mode, 4)
            self.assertTrue(win.redo_btn.isEnabled())
            win._redo()
            self.assertEqual(win.config.pedals[(1, 1)].working_mode, 2)

            # 4. Working mode Single Step dims Bank B
            idx_single = win.wm_combo.findData(0)
            win.wm_combo.setCurrentIndex(idx_single)
            self.assertTrue(win.bank_b_editor.property("dimmed"))
            self.assertTrue(win.bank_b_editor.unused_lbl.isVisible())

            # 5. Contextual banner appears when Global Mode != Advanced Custom, 1-click fixes it
            self.assertFalse(win.context_banner.isVisible())
            idx_cc = win.global_mode_combo.findData(7)
            win.global_mode_combo.setCurrentIndex(idx_cc)
            self.assertTrue(win.context_banner.isVisible())
            win._switch_to_advanced_mode()
            self.assertFalse(win.context_banner.isVisible())
            self.assertEqual(win.config.global_mode, CHOCOLATE.mode_advanced)

            # 6. Dynamic Preview & Write (N) badge when connected with pending changes
            win.connected = True
            win.device_cfg = copy.deepcopy(cfg)
            win.device_mem = bytearray(CHOCOLATE.mem_size)
            win._sync_ui_from_config()
            self.assertIn("Preview && Write (", win.write_btn.text())

            # 7. Live MIDI Monitor event rendering
            win._on_midi_event(MidiEvent(1000.5, bytes([0xB0, 50, 127]), "CC", 1, 50, 127))
            win._on_midi_event(MidiEvent(1001.0, bytes([0xC0, 4]), "PC", 1, 4))
            self.assertEqual(win.mon_count_lbl.text(), "Events: 2")
            self.assertIn("CC 50 = 127", win.mon_log.toPlainText())

            # 8. Theme toggle Dark <-> Light
            win._toggle_theme()
            self.assertEqual(win.theme_name, "light")
            win._toggle_theme()
            self.assertEqual(win.theme_name, "dark")

            # 9. Switch to Chocolate Plus offline reveals Plus rows
            win.connected = False
            plus_idx = win.model_combo.findData(CHOCOLATE_PLUS.key)
            win.model_combo.setCurrentIndex(plus_idx)
            self.assertTrue(win.g_form.isRowVisible(win.max_groups_spin))
            self.assertTrue(win.g_form.isRowVisible(win.polarity_check))

            # Clear pending diff before closing so closeEvent doesn't block in headless test
            win.connected = False
            win.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
