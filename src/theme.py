"""Modernes, halbtransparentes Design im Stil von ROB RUN (dunkel, Lindgruen-Akzent, schmale fette Schrift)."""
import sys
from PySide6.QtCore import Qt, QPoint, Signal, QTimer
from PySide6.QtGui import QPainter, QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QSizeGrip,
                               QButtonGroup, QFrame, QScrollArea)

ACCENT = "#C8F03C"          # Lindgruen wie die aktiven Spiel-Reiter
BG = (18, 19, 21)           # Panel-Hintergrund
FONT = "Bahnschrift" if sys.platform == "win32" else "DejaVu Sans"

QSS = f"""
* {{ font-family: "{FONT}", "Segoe UI", sans-serif; font-size: 13px; color: #E6E6E6; }}
QWidget#content, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QLabel#h1 {{ font-size: 22px; font-weight: 700; font-style: italic; color: #FFFFFF; letter-spacing: 0.5px; }}
QLabel#h2 {{ font-size: 14px; font-weight: 700; font-style: italic; color: #BDBDBD; text-transform: uppercase; }}
QLabel#hint {{ color: #9A9A9A; font-size: 12px; }}
QLabel#toast {{ color: {ACCENT}; font-weight: 600; }}
QPushButton {{ background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.10); border-radius: 6px;
              padding: 7px 14px; font-weight: 600; }}
QPushButton:hover {{ background: rgba(255,255,255,0.12); border-color: rgba(200,240,60,0.6); }}
QPushButton:pressed {{ background: rgba(200,240,60,0.25); }}
QPushButton#primary {{ background: {ACCENT}; color: #111; border: none; font-weight: 700; text-transform: uppercase; }}
QPushButton#primary:hover {{ background: #D8FF5A; }}
QPushButton#close {{ background: rgba(0,0,0,0.35); border: 1px solid rgba(255,255,255,0.12); padding: 4px 10px; font-weight: 700; }}
QPushButton#nav {{ background: transparent; border: none; border-radius: 6px; text-align: left; padding: 10px 14px;
                   font-size: 14px; font-weight: 700; font-style: italic; color: #BDBDBD; }}
QPushButton#nav:hover {{ background: rgba(255,255,255,0.07); color: #FFFFFF; }}
QPushButton#nav:checked {{ background: {ACCENT}; color: #111; }}
QLineEdit, QSpinBox, QComboBox {{ background: rgba(0,0,0,0.35); border: 1px solid rgba(255,255,255,0.12); border-radius: 6px;
                                  padding: 5px 8px; selection-background-color: {ACCENT}; selection-color: #111; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: #1C1D20; border: 1px solid rgba(255,255,255,0.12); selection-background-color: {ACCENT};
                               selection-color: #111; outline: none; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QTreeView::indicator, QTableView::indicator {{ width: 16px; height: 16px; border-radius: 4px;
                      border: 1px solid rgba(255,255,255,0.25); background: rgba(0,0,0,0.35); }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QTableView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QTreeView::indicator:indeterminate {{ background: rgba(200,240,60,0.45); border-color: {ACCENT}; }}
QListWidget {{ background: rgba(0,0,0,0.25); border: 1px solid rgba(255,255,255,0.06); border-radius: 8px; outline: none; }}
QTableWidget, QTreeWidget {{ background: rgba(0,0,0,0.25); alternate-background-color: rgba(255,255,255,0.03);
                             border: 1px solid rgba(255,255,255,0.06); border-radius: 8px; gridline-color: transparent; outline: none; }}
QTableWidget::item, QTreeWidget::item {{ padding: 3px 6px; border: none; }}
QTableWidget::item:selected, QTreeWidget::item:selected {{ background: rgba(200,240,60,0.18); color: #FFFFFF; }}
QHeaderView::section {{ background: transparent; color: #8C8C8C; border: none; border-bottom: 1px solid rgba(255,255,255,0.08);
                        padding: 6px; font-size: 11px; font-weight: 700; text-transform: uppercase; }}
QHeaderView {{ background: transparent; border: none; }}
QTreeWidget QHeaderView::section, QTableWidget QHeaderView::section {{ background: rgba(0,0,0,0.35); }}
QTableCornerButton::section {{ background: transparent; border: none; }}
QGroupBox {{ border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; margin-top: 18px; padding: 12px 10px 10px 10px;
             background: rgba(255,255,255,0.025); }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #BDBDBD; font-weight: 700; font-style: italic; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.18); border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: rgba(255,255,255,0.18); border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QToolTip {{ background: #1C1D20; color: #E6E6E6; border: 1px solid {ACCENT}; padding: 4px; }}
QMessageBox, QInputDialog {{ background: #1C1D20; }}
"""


class GameWindow(QWidget):
    """Rahmenloses, halbtransparentes Panel mit Titelzeile im Spiel-Stil (verschiebbar, ESC schliesst)."""

    def __init__(self, title, opacity=0.88, parent=None):
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground); self._drag = None; self.opacity = opacity
        root = QVBoxLayout(self); root.setContentsMargins(18, 12, 18, 14); root.setSpacing(10)
        bar = QHBoxLayout(); self.title = QLabel(title.upper()); self.title.setObjectName("h1"); bar.addWidget(self.title)
        bar.addStretch(); self.toast = QLabel(""); self.toast.setObjectName("toast"); bar.addWidget(self.toast)
        close = QPushButton("ESC  SCHLIESSEN"); close.setObjectName("close"); close.clicked.connect(self.close); bar.addWidget(close)
        root.addLayout(bar)
        self.body = QVBoxLayout(); self.body.setSpacing(10); root.addLayout(self.body, 1)
        grip = QHBoxLayout(); grip.addStretch(); grip.addWidget(QSizeGrip(self)); root.addLayout(grip)

    def set_opacity(self, o): self.opacity = o; self.update()

    def notify(self, text, ms=2500):
        self.toast.setText(text); QTimer.singleShot(ms, lambda: self.toast.setText(""))

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        p.fillPath(path, QColor(*BG, int(255 * self.opacity)))
        p.setPen(QPen(QColor(255, 255, 255, 28), 1)); p.drawPath(path)
        p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT)); p.drawRoundedRect(18, 0, 64, 3, 1, 1)   # Akzent-Strich oben

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape: self.close()
        else: super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < 52: self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None: self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e): self._drag = None


class NavTabs(QWidget):
    """Seitenleiste + Inhalt; gleiche Schnittstelle wie QTabWidget (addTab, setCurrentIndex, currentIndex)."""
    currentChanged = Signal(int)

    def __init__(self):
        super().__init__(); self.setObjectName("content")
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(14)
        self.side = QVBoxLayout(); self.side.setSpacing(4); side_w = QWidget(); side_w.setLayout(self.side); side_w.setFixedWidth(190)
        self.side.addStretch(); lay.addWidget(side_w)
        line = QFrame(); line.setFixedWidth(1); line.setStyleSheet("background: rgba(255,255,255,0.08);"); lay.addWidget(line)
        self.stack = QStackedWidget(); lay.addWidget(self.stack, 1)
        self.group = QButtonGroup(self); self.group.setExclusive(True); self.group.idClicked.connect(self.setCurrentIndex)

    def addTab(self, widget, title):
        if widget.minimumSizeHint().height() > 560:          # lange Seite: scrollen, damit das Fenster auch auf 1080p-Bildschirme passt
            r = QScrollArea(); r.setWidget(widget); r.setWidgetResizable(True); r.setFrameShape(QFrame.NoFrame); r.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            r.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget#seite { background: transparent; }"); widget.setObjectName("seite"); widget = r
        i = self.stack.addWidget(widget)
        b = QPushButton(title.upper()); b.setObjectName("nav"); b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
        self.group.addButton(b, i); self.side.insertWidget(self.side.count() - 1, b)
        if i == 0: b.setChecked(True)
        return i

    def setCurrentIndex(self, i):
        self.stack.setCurrentIndex(i); self.group.button(i).setChecked(True); self.currentChanged.emit(i)

    def currentIndex(self): return self.stack.currentIndex()

    def add_footer(self, widget): self.side.addWidget(widget)
