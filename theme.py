"""
Modulo di stile centralizzato (QSS e palette PyQt6).
Definisce palette ad alto contrasto, spaziature modulari (multipli di 4px)
e varianti semantiche per tutti i widget dell'applicazione.
"""

__author__ = "Enrico Martini"

from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication, QWidget

# --- PALETTE PRINCIPALE (Clean Slate / WCAG AA) ---
BG_APP = "#f1f5f9"
BG_CARD = "#ffffff"
BG_SUBTLE = "#f8fafc"
BORDER_CARD = "#e2e8f0"
BORDER_INPUT = "#cbd5e1"

TEXT_PRIMARY = "#0f172a"
TEXT_SECONDARY = "#475569"
TEXT_MUTED = "#64748b"

ACCENT_PRIMARY = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
ACCENT_PRESSED = "#1e40af"

SEMANTIC_SUCCESS = "#16a34a"
SEMANTIC_SUCCESS_BG = "#dcfce7"
SEMANTIC_SUCCESS_TEXT = "#166534"

SEMANTIC_WARNING = "#d97706"
SEMANTIC_WARNING_BG = "#fef3c7"
SEMANTIC_WARNING_TEXT = "#92400e"

SEMANTIC_DANGER = "#dc2626"
SEMANTIC_DANGER_BG = "#fee2e2"
SEMANTIC_DANGER_TEXT = "#991b1b"


APP_QSS = f"""
QMainWindow, QDialog, QMessageBox {{
    background-color: {BG_APP};
    color: {TEXT_PRIMARY};
}}

QMenuBar {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border-bottom: 1px solid {BORDER_CARD};
    padding: 4px 8px;
    font-size: 13px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}}
QMenuBar::item:selected {{
    background-color: #eff6ff;
    color: {ACCENT_HOVER};
}}

QMenu {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_INPUT};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: #eff6ff;
    color: {ACCENT_HOVER};
}}

QFrame[card="true"] {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_CARD};
    border-radius: 8px;
}}

QFrame[kpi="true"] {{
    background-color: {BG_SUBTLE};
    border: 1px solid {BORDER_CARD};
    border-radius: 8px;
}}

QFrame[banner="true"] {{
    background-color: {BG_SUBTLE};
    border: 1px solid {BORDER_CARD};
    border-radius: 6px;
}}

QFrame#box_legenda {{
    background-color: {BG_SUBTLE};
    border: 1px solid {BORDER_CARD};
    border-radius: 6px;
}}

QLabel {{
    font-size: 13px;
    color: {TEXT_PRIMARY};
    background: transparent;
}}
QLabel[role="section-title"] {{
    font-size: 13px;
    font-weight: 700;
    color: {TEXT_PRIMARY};
}}
QLabel[role="muted"] {{
    font-size: 12px;
    color: {TEXT_SECONDARY};
}}
QLabel[role="caption"] {{
    font-size: 11px;
    color: {TEXT_MUTED};
}}
QLabel[role="kpi-title"] {{
    font-size: 11px;
    font-weight: 700;
    color: {TEXT_SECONDARY};
}}
QLabel[role="kpi-value"] {{
    font-size: 22px;
    font-weight: 700;
    color: {SEMANTIC_SUCCESS};
}}
QLabel[role="kpi-value"][state="danger"] {{
    color: {SEMANTIC_DANGER};
}}
QLabel#lbl_legenda {{
    font-size: 12px;
    color: #334155;
}}
QLabel#lbl_badge_futuri, QLabel#lbl_avviso_residuo {{
    background-color: {SEMANTIC_WARNING_BG};
    color: {SEMANTIC_WARNING_TEXT};
    border: 1px solid #f59e0b;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#lbl_avviso {{
    background-color: {SEMANTIC_DANGER_BG};
    color: {SEMANTIC_DANGER_TEXT};
    border: 1px solid #fca5a5;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 700;
}}
QLabel#lbl_stato_salvataggio {{
    background-color: {SEMANTIC_SUCCESS_BG};
    color: {SEMANTIC_SUCCESS_TEXT};
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#lbl_stato_salvataggio[state="dirty"] {{
    background-color: {SEMANTIC_WARNING_BG};
    color: {SEMANTIC_WARNING_TEXT};
}}

QCheckBox {{
    font-size: 13px;
    color: {TEXT_PRIMARY};
    spacing: 6px;
}}
QCheckBox:disabled {{
    color: #94a3b8;
}}

QLineEdit, QDateEdit, QDoubleSpinBox, QComboBox, QTextEdit {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    padding: 5px 8px;
    border: 1px solid {BORDER_INPUT};
    border-radius: 6px;
    font-size: 13px;
    min-height: 20px;
}}
QLineEdit:hover, QDateEdit:hover, QDoubleSpinBox:hover, QComboBox:hover, QTextEdit:hover {{
    border-color: #94a3b8;
}}
QLineEdit:focus, QDateEdit:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus {{
    border: 1.5px solid {ACCENT_PRIMARY};
}}
QLineEdit:disabled, QDateEdit:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QTextEdit:disabled {{
    background-color: {BG_APP};
    color: #94a3b8;
    border-color: {BORDER_CARD};
}}

QComboBox QAbstractItemView, QCalendarWidget QWidget {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    selection-background-color: #dbeafe;
    selection-color: {TEXT_PRIMARY};
}}

QPushButton {{
    background-color: {ACCENT_PRIMARY};
    color: #ffffff;
    border: 1px solid {ACCENT_PRIMARY};
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 13px;
    min-height: 20px;
}}
QPushButton:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton:focus {{
    border: 2px solid #93c5fd;
}}
QPushButton:disabled {{
    background-color: #cbd5e1;
    border-color: #cbd5e1;
    color: #f8fafc;
}}

QPushButton[variant="secondary"] {{
    background-color: {BG_CARD};
    color: #1e293b;
    border: 1px solid {BORDER_INPUT};
}}
QPushButton[variant="secondary"]:hover {{
    background-color: {BG_SUBTLE};
    border-color: #94a3b8;
}}
QPushButton[variant="secondary"]:pressed {{
    background-color: {BG_APP};
}}
QPushButton[variant="secondary"]:disabled {{
    background-color: {BG_SUBTLE};
    color: #94a3b8;
    border-color: {BORDER_CARD};
}}

QPushButton[variant="danger"] {{
    background-color: #fef2f2;
    color: {SEMANTIC_DANGER_TEXT};
    border: 1px solid #fecaca;
}}
QPushButton[variant="danger"]:hover {{
    background-color: {SEMANTIC_DANGER_BG};
    border-color: #fca5a5;
}}
QPushButton[variant="danger"]:pressed {{
    background-color: #fecaca;
}}
QPushButton[variant="danger"]:disabled {{
    background-color: {BG_SUBTLE};
    color: #94a3b8;
    border-color: {BORDER_CARD};
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: {ACCENT_PRIMARY};
    border: none;
    padding: 4px 6px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton[variant="ghost"]:hover {{
    background-color: #eff6ff;
    color: {ACCENT_HOVER};
}}
QPushButton[variant="ghost"]:pressed {{
    background-color: #dbeafe;
}}

QTableWidget {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    gridline-color: {BORDER_CARD};
    font-size: 12.5px;
    alternate-background-color: {BG_SUBTLE};
    selection-background-color: #dbeafe;
    selection-color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_CARD};
    border-radius: 6px;
}}
QTableWidget::item {{
    padding: 5px 6px;
}}
QTableWidget#tab_saldi {{
    font-size: 12px;
    background-color: {BG_CARD};
}}
QTableWidget#tab_saldi::item {{
    padding: 6px 4px;
}}

QHeaderView {{
    background-color: {BG_SUBTLE};
}}
QHeaderView::section {{
    background-color: {BG_SUBTLE};
    padding: 6px 4px;
    border: 1px solid {BORDER_CARD};
    font-weight: 700;
    font-size: 11.5px;
    color: #1e293b;
}}
QTableCornerButton::section {{
    background-color: {BG_SUBTLE};
    border: 1px solid {BORDER_CARD};
}}

QProgressBar {{
    border: none;
    border-radius: 4px;
    background-color: {BORDER_CARD};
    height: 8px;
    max-height: 8px;
}}
QProgressBar::chunk {{
    border-radius: 4px;
    background-color: {SEMANTIC_SUCCESS};
}}
QProgressBar[state="warn"]::chunk {{
    background-color: {SEMANTIC_WARNING};
}}
QProgressBar[state="danger"]::chunk {{
    background-color: {SEMANTIC_DANGER};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_INPUT};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #94a3b8;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


def configura_applicazione(app: QApplication) -> None:
    """Imposta stile Fusion, font di base e palette chiara uniforme su tutto il runtime Qt."""
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG_APP))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_PRIMARY))
    pal.setColor(QPalette.ColorRole.Base, QColor(BG_CARD))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(BG_SUBTLE))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT_PRIMARY))
    pal.setColor(QPalette.ColorRole.Button, QColor(BG_CARD))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT_PRIMARY))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT_PRIMARY))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    if hasattr(QPalette.ColorRole, "Accent"):
        pal.setColor(QPalette.ColorRole.Accent, QColor(ACCENT_PRIMARY))
    app.setPalette(pal)


def applica_tema(widget: QWidget) -> None:
    """Applica il foglio di stile centralizzato al widget radice (finestra o dialogo)."""
    widget.setStyleSheet(APP_QSS)


def imposta_proprieta_dinamica(widget: QWidget, nome: str, valore: str) -> None:
    """Aggiorna una proprietà dinamica QSS e forza il re-polish dello stile."""
    widget.setProperty(nome, valore)
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
