"""Visual design tokens and the application stylesheet.

Dark desktop palette: deep charcoal surfaces, restrained teal accent, and
soft status tints. Styles are expressed with Qt properties (``card``,
``primary``, ``danger``, ``role``, ``nav``) so widgets opt in without ad-hoc
colour strings scattered through pages.
"""

from __future__ import annotations

from PySide6.QtGui import QColor

# Base / surfaces
BASE = "#0B0F17"
SURFACE = "#111723"
SURFACE_ALT = "#151C2A"
SURFACE_RAISED = "#181F2E"
BORDER = "rgba(255, 255, 255, 0.07)"
BORDER_STRONG = "rgba(255, 255, 255, 0.14)"

# Text
TEXT = "#E7EBF2"
MUTED = "#9AA6B8"
FAINT = "#7A889D"

# Accent (used sparingly: primary actions, focus, key indicators)
ACCENT = "#14B8A6"
ACCENT_HOVER = "#2DD4BF"
ACCENT_PRESS = "#0D9488"
ACCENT_TINT = "rgba(20, 184, 166, 0.12)"

# Status
GREEN = "#34D399"
AMBER = "#FBBF24"
RED = "#FB7185"
BLUE = "#60A5FA"

# Back-compat aliases used by pages
SLATE_950 = BASE
SLATE_900 = SURFACE
SLATE_850 = SURFACE_ALT
SLATE_800 = SURFACE_RAISED
SLATE_700 = "#232C3D"
SLATE_600 = "#334155"
ACCENT_DARK = ACCENT_PRESS
ACCENT_SOFT = "#CCFBF1"
SCROLL_HOVER = "#4B5A72"

STATUS_COLORS: dict[str, str] = {
    "analysed": GREEN,
    "pending_review": AMBER,
    "organised": ACCENT,
    "discovered": BLUE,
    "failed": RED,
    "unsupported": FAINT,
    "unavailable": RED,
    "pending": AMBER,
    "accepted": GREEN,
    "applied": ACCENT,
    "rejected": FAINT,
    "draft": BLUE,
    "approved": GREEN,
    "executing": AMBER,
    "completed": GREEN,
    "partially_completed": AMBER,
    "rolled_back": FAINT,
    "pending_analysis": BLUE,
    "extracting": BLUE,
    "analysing": BLUE,
}


def status_color(status: str) -> str:
    return STATUS_COLORS.get(status.lower(), MUTED)


def status_badge_style(status: str) -> str:
    colour = status_color(status)
    c = QColor(colour)
    # soft tinted pill
    bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.10)"
    border = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.22)"
    return (
        f"color: {colour}; background: {bg}; "
        f"border: 1px solid {border}; border-radius: 10px; "
        "padding: 3px 10px; font-size: 11px; font-weight: 600;"
    )


def confidence_color(confidence: float | None) -> str:
    if confidence is None:
        return FAINT
    if confidence >= 0.80:
        return GREEN
    if confidence >= 0.50:
        return AMBER
    return RED


def confidence_pill_style(confidence: float | None) -> str:
    colour = confidence_color(confidence)
    c = QColor(colour)
    return (
        f"color: {colour}; background: rgba({c.red()}, {c.green()}, {c.blue()}, 0.10); "
        f"border: 1px solid rgba({c.red()}, {c.green()}, {c.blue()}, 0.22); "
        "border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
    )


STYLESHEET = f"""
* {{
    font-family: "Inter", "Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif;
    outline: none;
}}
QWidget {{
    background-color: {BASE};
    color: {TEXT};
    font-size: 13px;
}}
QLabel, QCheckBox, QRadioButton {{
    background: transparent;
}}
QMainWindow, QDialog {{
    background-color: {BASE};
}}
QToolTip {{
    background: {SURFACE_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    padding: 6px 8px;
    border-radius: 6px;
}}
QFrame#Sidebar {{
    background-color: {BASE};
    border-right: 1px solid {BORDER};
}}
QFrame#Header {{
    background-color: {BASE};
    border-bottom: 1px solid {BORDER};
}}
QFrame[card="true"] {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame[card="true"][surface="plain"] {{
    background-color: transparent;
    border: none;
}}
QFrame[card="true"]:hover {{
    border-color: {BORDER_STRONG};
}}
QFrame[divider="true"] {{
    background-color: {BORDER};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}
QLabel[role="brand"] {{
    color: {TEXT};
    font-size: 15px;
    font-weight: 650;
    letter-spacing: 0.2px;
}}
QLabel[role="brandMark"] {{
    background: rgba(20, 184, 166, 0.14);
    color: {ACCENT};
    border: 1px solid rgba(20, 184, 166, 0.24);
    border-radius: 8px;
    font-size: 13px;
    font-weight: 700;
}}
QLabel[role="pageTitle"] {{
    color: {TEXT};
    font-size: 24px;
    font-weight: 600;
}}
QLabel[role="pageSubtitle"] {{
    color: {MUTED};
    font-size: 13px;
}}
QLabel[role="sectionLabel"] {{
    color: {FAINT};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.08em;
}}
QLabel[role="cardTitle"] {{
    color: {TEXT};
    font-size: 14px;
    font-weight: 600;
}}
QLabel[role="stat"] {{
    color: {TEXT};
    font-size: 28px;
    font-weight: 600;
}}
QLabel[role="hint"] {{
    color: {FAINT};
    font-size: 12px;
}}
QLabel[role="muted"] {{
    color: {MUTED};
}}
QLabel[role="warning"] {{
    color: {AMBER};
    font-size: 12px;
}}
QLabel[role="danger"] {{
    color: {RED};
    font-size: 12px;
}}
QLabel[role="detail"] {{
    color: {TEXT};
    font-size: 13px;
}}
QLabel[role="surface"] {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel[role="field"] {{
    color: {MUTED};
    font-size: 12px;
    font-weight: 500;
}}
QLabel[role="code"] {{
    color: {FAINT};
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
}}
QTextBrowser {{
    background: transparent;
    border: none;
    color: {TEXT};
    padding: 0;
}}
QTextBrowser a {{
    color: {BLUE};
    text-decoration: none;
}}
QPushButton {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {SURFACE_RAISED};
    border-color: rgba(255,255,255,0.20);
}}
QPushButton:pressed {{
    background-color: #1D2636;
}}
QPushButton:disabled {{
    color: {FAINT};
    background-color: {SURFACE};
    border-color: {BORDER};
}}
QPushButton[primary="true"] {{
    background-color: {ACCENT_PRESS};
    color: #F3FFFD;
    border-color: {ACCENT_PRESS};
    font-weight: 600;
}}
QPushButton[primary="true"]:hover {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
QPushButton[primary="true"]:disabled {{
    background-color: rgba(13, 148, 136, 0.25);
    color: rgba(204, 251, 241, 0.6);
    border-color: rgba(13, 148, 136, 0.25);
}}
QPushButton[danger="true"] {{
    color: {RED};
    border-color: rgba(251, 113, 133, 0.28);
    background: rgba(251, 113, 133, 0.06);
}}
QPushButton[danger="true"]:hover {{
    background: rgba(251, 113, 133, 0.12);
}}
QPushButton[flat="true"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    text-align: left;
    padding: 8px 10px;
}}
QPushButton[flat="true"]:hover {{
    color: {TEXT};
    background: rgba(255,255,255,0.04);
}}
QPushButton[nav="true"] {{
    background: transparent;
    border: none;
    border-left: 2px solid transparent;
    border-radius: 6px;
    color: {MUTED};
    text-align: left;
    padding: 9px 12px 9px 10px;
    font-weight: 500;
}}
QPushButton[nav="true"]:hover {{
    color: {TEXT};
    background: rgba(255,255,255,0.04);
}}
QPushButton[nav="true"]:checked {{
    color: {TEXT};
    background: rgba(255,255,255,0.05);
    border-left: 2px solid {ACCENT};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: #0F1520;
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 8px 10px;
    selection-background-color: rgba(20, 184, 166, 0.28);
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border-color: rgba(20, 184, 166, 0.65);
    background-color: #101926;
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {FAINT};
    background: {SURFACE};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER_STRONG};
    selection-background-color: rgba(20, 184, 166, 0.22);
    color: {TEXT};
    padding: 4px;
}}
QCheckBox {{
    color: {MUTED};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    background: #0F1520;
}}
QCheckBox::indicator:checked {{
    background: {ACCENT_PRESS};
    border-color: {ACCENT_PRESS};
}}
QTableWidget, QTableView {{
    background-color: transparent;
    alternate-background-color: rgba(255,255,255,0.015);
    border: none;
    gridline-color: {BORDER};
    selection-background-color: rgba(20, 184, 166, 0.10);
    selection-color: {TEXT};
}}
QTableWidget::item {{
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {BORDER};
}}
QTableWidget::item:selected {{
    background: rgba(20, 184, 166, 0.10);
}}
QHeaderView::section {{
    background-color: transparent;
    color: {FAINT};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 8px 10px;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.04em;
}}
QHeaderView {{
    background-color: transparent;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba(255,255,255,0.10);
    min-height: 30px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(255,255,255,0.18);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(255,255,255,0.10);
    min-width: 30px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background: rgba(255,255,255,0.18);
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0px;
}}
QProgressBar {{
    border: none;
    border-radius: 4px;
    background-color: rgba(255,255,255,0.06);
    color: transparent;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 4px;
}}
QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    background: transparent;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 9px 14px;
    border-bottom: 2px solid transparent;
    margin-right: 4px;
    font-weight: 500;
}}
QTabBar::tab:selected {{
    color: {TEXT};
    border-bottom: 2px solid {ACCENT};
}}
QTabBar::tab:hover:!selected {{
    color: {TEXT};
}}
QStatusBar {{
    background: {BASE};
    color: {FAINT};
    border-top: 1px solid {BORDER};
}}
QStatusBar::item {{
    border: none;
}}
QMenu {{
    background: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 7px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: rgba(255,255,255,0.06);
}}
"""
