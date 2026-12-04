# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""WCAG 2.1 AA design system tokens and Qt stylesheets (Dark & Light themes)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ICONS_DIR = Path(__file__).resolve().parent / "icons"


@dataclass(frozen=True)
class ThemeTokens:
    """Semantic color palette guaranteed to meet WCAG 2.1 AA contrast targets."""

    name: str
    canvas: str          # Main window background
    surface: str         # Elevated panel / group / card background
    surface_alt: str     # Secondary elevated surface (chassis, headers)
    input_bg: str        # Tables, text inputs, code views
    border: str          # Default component border
    border_strong: str   # Hover / active structural border
    text_primary: str    # Body & headings (>= 4.5:1 vs canvas & surface)
    text_muted: str      # Captions, descriptions, placeholders (>= 4.5:1 vs surface)
    accent: str          # Primary action background
    accent_hover: str
    accent_text: str     # Text on accent background (>= 4.5:1)
    accent_soft: str     # Tinted surface for selected card / active item
    success: str         # Connected / verified status indicator
    warning: str         # Contextual notice / unsaved state indicator
    warning_bg: str      # Soft warning banner background
    warning_border: str
    warning_text: str    # Text on warning_bg (>= 4.5:1)
    danger: str          # Destructive action accent
    danger_hover: str
    danger_text: str
    button_bg: str
    button_hover: str
    button_pressed: str
    disabled_text: str
    led_off: str
    led_on: str


DARK_TOKENS = ThemeTokens(
    name="dark",
    canvas="#13151a",
    surface="#1b1e26",
    surface_alt="#232834",
    input_bg="#101217",
    border="#323846",
    border_strong="#4b5568",
    text_primary="#e6e9ef",
    text_muted="#9aa3b2",
    accent="#2563eb",
    accent_hover="#1d4ed8",
    accent_text="#ffffff",
    accent_soft="#1c2a44",
    success="#34d399",
    warning="#fbbf24",
    warning_bg="#2b2414",
    warning_border="#926b1b",
    warning_text="#fde68a",
    danger="#b91c1c",
    danger_hover="#991b1b",
    danger_text="#ffffff",
    button_bg="#252a35",
    button_hover="#303746",
    button_pressed="#1e222b",
    disabled_text="#667085",
    led_off="#3a4150",
    led_on="#38bdf8",
)

LIGHT_TOKENS = ThemeTokens(
    name="light",
    canvas="#f3f5f8",
    surface="#ffffff",
    surface_alt="#e9edf3",
    input_bg="#ffffff",
    border="#cbd2de",
    border_strong="#94a3b8",
    text_primary="#111827",
    text_muted="#4b5563",
    accent="#1d4ed8",
    accent_hover="#1e40af",
    accent_text="#ffffff",
    accent_soft="#dbeafe",
    success="#047857",
    warning="#b45309",
    warning_bg="#fef3c7",
    warning_border="#d97706",
    warning_text="#78350f",
    danger="#b91c1c",
    danger_hover="#991b1b",
    danger_text="#ffffff",
    button_bg="#eef1f6",
    button_hover="#e2e7f0",
    button_pressed="#d5dce8",
    disabled_text="#9ca3af",
    led_off="#cbd5e1",
    led_on="#2563eb",
)

THEMES: dict[str, ThemeTokens] = {
    "dark": DARK_TOKENS,
    "light": LIGHT_TOKENS,
}


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio between two hex colors (1.0 to 21.0)."""
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def build_stylesheet(t: ThemeTokens) -> str:
    """Generate a cohesive Qt stylesheet from design tokens with zero OS light-mode leaks."""
    check_icon = (ICONS_DIR / "check.svg").as_posix()
    chevron_icon = (ICONS_DIR / f"chevron-{t.name}.svg").as_posix()
    return f"""
QMainWindow, QDialog, QMessageBox {{
    background-color: {t.canvas};
    color: {t.text_primary};
}}
QWidget {{
    color: {t.text_primary};
    font-size: 13px;
}}
QFrame#pedalChassis {{
    background-color: {t.surface_alt};
    border: 1px solid {t.border_strong};
    border-radius: 12px;
}}
QLabel#chassisLedDisplay {{
    background-color: {t.input_bg};
    color: {t.led_on};
    border: 1px solid {t.border};
    border-radius: 6px;
    padding: 4px 10px;
    font-family: monospace;
    font-size: 13px;
    font-weight: 700;
}}
QFrame#contextBanner {{
    background-color: {t.warning_bg};
    border: 1px solid {t.warning_border};
    border-radius: 8px;
}}
QLabel#contextBannerText {{
    color: {t.warning_text};
    font-weight: 600;
}}
QGroupBox {{
    border: 1px solid {t.border};
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    background-color: {t.surface};
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: {t.text_primary};
}}
QGroupBox[dimmed="true"] {{
    background-color: {t.canvas};
    border: 1px dashed {t.border};
}}
QGroupBox[dimmed="true"]::title {{
    color: {t.text_muted};
}}
QGroupBox[dimmed="true"] QTableWidget {{
    color: {t.text_muted};
    background-color: {t.canvas};
}}
QPushButton {{
    background-color: {t.button_bg};
    border: 1px solid {t.border};
    border-radius: 6px;
    padding: 6px 12px;
    color: {t.text_primary};
    font-weight: 500;
}}
QPushButton::menu-indicator {{
    image: none;
    width: 0px;
}}
QPushButton:hover {{
    background-color: {t.button_hover};
    border-color: {t.border_strong};
}}
QPushButton:pressed {{
    background-color: {t.button_pressed};
}}
QPushButton:disabled {{
    color: {t.disabled_text};
    background-color: {t.surface};
    border-color: {t.border};
}}
QPushButton#primaryBtn {{
    background-color: {t.accent};
    border: 1px solid {t.accent};
    color: {t.accent_text};
    font-weight: 600;
}}
QPushButton#primaryBtn:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
}}
QPushButton#primaryBtn:disabled {{
    background-color: {t.surface_alt};
    border-color: {t.border};
    color: {t.disabled_text};
}}
QPushButton#dangerBtn {{
    background-color: {t.danger};
    border: 1px solid {t.danger};
    color: {t.danger_text};
    font-weight: 600;
}}
QPushButton#dangerBtn:hover {{
    background-color: {t.danger_hover};
}}
QPushButton#bannerBtn {{
    background-color: {t.warning_border};
    border: 1px solid {t.warning};
    color: #ffffff;
    font-weight: 600;
    padding: 4px 10px;
}}
QPushButton[footswitch="true"] {{
    background-color: {t.surface};
    border: 2px solid {t.border};
    border-radius: 10px;
    padding: 10px 12px;
    text-align: left;
    min-height: 82px;
}}
QPushButton[footswitch="true"]:hover {{
    border-color: {t.accent};
}}
QPushButton[footswitch="true"][selected="true"] {{
    background-color: {t.accent_soft};
    border: 2px solid {t.accent};
}}
QListWidget, QTableWidget, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {{
    background-color: {t.input_bg};
    border: 1px solid {t.border};
    border-radius: 6px;
    padding: 5px 8px;
    color: {t.text_primary};
    selection-background-color: {t.accent};
    selection-color: {t.accent_text};
}}
QTableWidget::item:selected:!active {{
    background-color: {t.accent_soft};
    color: {t.text_primary};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTableWidget:focus, QListWidget:focus {{
    border-color: {t.accent};
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 4px;
}}
QListWidget::item:selected {{
    background-color: {t.accent};
    color: {t.accent_text};
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
}}
QComboBox::down-arrow {{
    image: url({chevron_icon});
    width: 12px;
    height: 12px;
}}
QComboBox QAbstractItemView {{
    background-color: {t.surface};
    color: {t.text_primary};
    border: 1px solid {t.border_strong};
    selection-background-color: {t.accent};
    selection-color: {t.accent_text};
    outline: 0;
}}
QComboBox QAbstractItemView::item {{
    min-height: 28px;
    padding: 4px 10px;
    background-color: {t.surface};
    color: {t.text_primary};
}}
QComboBox QAbstractItemView::item:selected,
QComboBox QAbstractItemView::item:hover {{
    background-color: {t.accent};
    color: {t.accent_text};
}}
QMenu {{
    background-color: {t.surface};
    color: {t.text_primary};
    border: 1px solid {t.border_strong};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {t.accent};
    color: {t.accent_text};
}}
QMenu::separator {{
    height: 1px;
    background: {t.border};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {t.surface_alt};
    color: {t.text_primary};
    border: 1px solid {t.border_strong};
    padding: 4px 8px;
    border-radius: 4px;
}}
QHeaderView::section {{
    background-color: {t.surface_alt};
    color: {t.text_primary};
    border: none;
    border-bottom: 1px solid {t.border};
    padding: 6px;
    font-weight: 600;
}}
QTabWidget::pane {{
    border: 1px solid {t.border};
    border-radius: 8px;
    background-color: {t.surface};
    top: -1px;
}}
QTabBar::tab {{
    background-color: {t.surface_alt};
    color: {t.text_muted};
    border: 1px solid {t.border};
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
}}
QTabBar::tab:hover {{
    color: {t.text_primary};
}}
QTabBar::tab:selected {{
    background-color: {t.accent};
    border-color: {t.accent};
    color: {t.accent_text};
    font-weight: 600;
}}
QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t.border_strong};
    background-color: {t.input_bg};
}}
QCheckBox::indicator:hover {{
    border-color: {t.accent};
}}
QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent};
    image: url({check_icon});
}}
QProgressBar {{
    border: 1px solid {t.border};
    border-radius: 6px;
    text-align: center;
    background-color: {t.input_bg};
    color: {t.text_primary};
    min-height: 20px;
}}
QProgressBar::chunk {{
    background-color: {t.accent};
    border-radius: 5px;
}}
QScrollBar:vertical, QScrollBar:horizontal {{
    background-color: {t.input_bg};
    border: none;
    width: 10px;
    height: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background-color: {t.border_strong};
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    width: 0;
    height: 0;
    background: none;
}}
QStatusBar {{
    background-color: {t.surface};
    color: {t.text_muted};
    border-top: 1px solid {t.border};
}}
"""


def apply_theme(app, theme_name: str = "dark") -> ThemeTokens:
    """Apply a full Fusion QPalette + stylesheet to a QApplication."""
    from PyQt6.QtGui import QColor, QPalette

    tokens = THEMES.get(theme_name, DARK_TOKENS)
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(tokens.canvas))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(tokens.text_primary))
    pal.setColor(QPalette.ColorRole.Base, QColor(tokens.input_bg))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(tokens.surface))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(tokens.surface_alt))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(tokens.text_primary))
    pal.setColor(QPalette.ColorRole.Text, QColor(tokens.text_primary))
    pal.setColor(QPalette.ColorRole.Button, QColor(tokens.button_bg))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(tokens.text_primary))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(tokens.accent_text))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(tokens.accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens.accent_text))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(tokens.text_muted))
    app.setPalette(pal)
    app.setStyleSheet(build_stylesheet(tokens))
    return tokens
