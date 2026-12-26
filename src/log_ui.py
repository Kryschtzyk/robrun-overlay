"""Fenster „Log senden“: kurz beschreiben, abschicken, Kennung bekommen."""
import threading, time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton
import appsettings, logversand
from theme import GameWindow

BILD = logversand.DATEN / "letztes_bild.jpg"


class LogFenster(GameWindow):
    def __init__(self, engine):
        super().__init__("Log senden", opacity=0.96); self.engine = engine; self.setWindowTitle("RobRun-Overlay: Log senden"); self.resize(620, 470); b = self.body
        h = QLabel("Was ist passiert? (freiwillig)"); h.setObjectName("h2"); b.addWidget(h)
        self.text = QPlainTextEdit(); self.text.setPlaceholderText("z. B.: Schwarzmarkt geöffnet, danach blieb die Übersicht stehen"); self.text.setStyleSheet("QPlainTextEdit { background: rgba(0,0,0,0.35); border: 1px solid rgba(255,255,255,0.12); border-radius: 6px; padding: 6px; }"); b.addWidget(self.text, 1)
        z = QHBoxLayout(); self.bild = QCheckBox("Letztes Bild vom Inventar mitschicken"); z.addWidget(self.bild, 1); self.vorschau = QLabel(); z.addWidget(self.vorschau); b.addLayout(z)
        self.bild.toggled.connect(self._vorschau)
        t = QLabel(f"Mitgeschickt werden: {logversand.INHALT}. Darin können Spielernamen stehen. Codes, Tokens und dein Windows-Name werden vorher entfernt. Lesen kann es nur, wer den Server des Overlays betreibt; gelöscht wird es nach 60 Tagen.")
        t.setObjectName("hint"); t.setWordWrap(True); b.addWidget(t)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.hide(); b.addWidget(self.info)
        r = QHBoxLayout(); r.addStretch(); self.knopf = QPushButton("Senden"); self.knopf.setObjectName("primary"); self.knopf.setCursor(Qt.PointingHandCursor); self.knopf.clicked.connect(self._senden); r.addWidget(self.knopf); b.addLayout(r)
        self.erg = None; self.uhr = QTimer(self); self.uhr.timeout.connect(self._schauen); self._vorschau()

    def oeffnen(self):
        self.info.hide(); self.knopf.setEnabled(True); self.knopf.setText("Senden"); self.bild.setChecked(False); self._vorschau(); self.show(); self.raise_(); self.activateWindow(); self.text.setFocus()

    def _vorschau(self, *_):
        da = BILD.is_file(); self.bild.setEnabled(da)
        self.bild.setText(f"Letztes Bild vom Inventar mitschicken (ganzer Bildschirm, {time.strftime('%d.%m. %H:%M', time.localtime(BILD.stat().st_mtime))} Uhr)" if da else "Kein Bild vom Inventar vorhanden")
        self.vorschau.setPixmap(QPixmap(str(BILD)).scaledToHeight(80, Qt.SmoothTransformation) if da and self.bild.isChecked() else QPixmap())

    def _senden(self):
        self.knopf.setEnabled(False); self.knopf.setText("sende …"); self.erg = None; text, mit = self.text.toPlainText(), self.bild.isChecked(); E = self.engine
        def machen():
            try:
                import sync, umgebung
                name = appsettings.load().get("sync_name") or "ohne Namen"; s = getattr(E, "sync", None); a = umgebung.bericht(getattr(E, "cap", None))
                if s: a += ["", f"Team: {s.status}", f"Clan: {s.clan_status}"]
                b = None
                if mit:
                    b = BILD.read_bytes()
                    if len(b) > 4_500_000:
                        import cv2, numpy as np
                        b = cv2.imencode(".jpg", cv2.imdecode(np.frombuffer(b, np.uint8), 1), [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
                p = logversand.packen(text, name, a, b); gut, w = logversand.senden(p, name)
                self.erg = (True, w, None) if gut else (False, w, logversand.ablegen(p))
            except Exception as e: self.erg = (False, f"Unerwarteter Fehler: {type(e).__name__}: {e}", None)
        threading.Thread(target=machen, daemon=True).start(); self.uhr.start(150)

    def _schauen(self):
        if self.erg is None: return
        self.uhr.stop(); gut, w, datei = self.erg; self.info.show()
        if gut:
            QGuiApplication.clipboard().setText(w); self.info.setText(f"<span style='color:#8FD16A'><b>✓ Angekommen.</b></span> Kennung: <b>{w}</b> (schon kopiert)"); self.knopf.setText("Gesendet"); self.text.clear()
        else:
            self.info.setText(f"<span style='color:#FF6B5E'><b>✗ Nicht gesendet.</b></span> {w}" + (f"<br>→ Der Log liegt jetzt als <b>{datei.name}</b> im Overlay-Ordner und lässt sich von Hand weiterschicken." if datei else "")); self.knopf.setEnabled(True); self.knopf.setText("Nochmal senden")
