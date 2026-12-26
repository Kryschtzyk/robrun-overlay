"""Lernmodus-Fenster: unbekannte (oder falsch erkannte) Items aus dem aktuellen Bild zuordnen."""
import cv2, numpy as np
from PySide6.QtCore import Qt, QSize, QStringListModel
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QCheckBox, QScrollArea,
                               QGridLayout, QCompleter, QInputDialog, QMessageBox, QFrame)
from learn import add_custom
from theme import GameWindow

FARBEN = ["grau", "gruen", "lila", "gold", "rot"]

def QTimer_single(ms, fn):
    from PySide6.QtCore import QTimer; QTimer.singleShot(ms, fn)

def to_pixmap(bgr, max_side=110):
    h, w = bgr.shape[:2]; s = max_side / max(h, w)
    small = cv2.resize(bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    rgb = np.ascontiguousarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
    return QPixmap.fromImage(QImage(rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1], QImage.Format_RGB888).copy())


class LearnDialog(GameWindow):
    def __init__(self, engine, lock, frame, result):
        import appsettings
        super().__init__("Lernmodus", opacity=appsettings.load().get("menue_deckkraft", 88) / 100)
        self.engine, self.lock, self.frame, self.result = engine, lock, frame, result
        self.setWindowTitle("Lernmodus – Items zuordnen"); self.resize(780, 640)
        lay = self.body
        hint = QLabel("Unbekannte Items aus dem aktuellen Bild. Item auswählen (tippen zum Suchen) → „Speichern“.\n"
                             "Beim nächsten Mal wird es sofort erkannt. Nicht bei Metaforge? → „Neues Item…“.")
        hint.setObjectName("hint"); lay.addWidget(hint)
        self.all = QCheckBox("auch erkannte Items anzeigen (zum Korrigieren von Fehlerkennungen)"); self.all.toggled.connect(self.build)
        lay.addWidget(self.all)
        self.area = QScrollArea(); self.area.setWidgetResizable(True); lay.addWidget(self.area)
        row = QHBoxLayout(); row.addStretch()
        b = QPushButton("Speichern"); b.setObjectName("primary"); b.clicked.connect(self.save); row.addWidget(b); lay.addLayout(row)
        self.build()

    def _names(self):
        cat = self.engine.catalog
        self.ids = sorted(cat, key=lambda k: (cat[k].get("name_de") or cat[k]["name"]).lower())
        return [f"{cat[k].get('name_de') or cat[k]['name']}  [{cat[k].get('farbe','')}, {cat[k].get('gruppe','')}]" for k in self.ids]

    def build(self):
        names = self._names(); self.rows = []
        w = QWidget(); g = QGridLayout(w); r = 0
        for grid in self.result["grids"]:
            for it in grid["items"]:
                if it["status"] != "unbekannt" and not self.all.isChecked(): continue
                x0, y0, x1, y1 = it["bbox"]; crop = self.frame[y0:y1, x0:x1]
                img = QLabel(); img.setPixmap(to_pixmap(crop)); img.setFixedSize(QSize(120, 120)); img.setAlignment(Qt.AlignCenter)
                info = QLabel(f"{it['farbe']} · {it['size'][0]}×{it['size'][1]} Zellen\nerkannt: {it['name']}")
                cb = QComboBox(); cb.setEditable(True); cb.addItem("— nicht ändern —"); cb.addItems(names)
                comp = QCompleter(names, cb); comp.setCaseSensitivity(Qt.CaseInsensitive); comp.setFilterMode(Qt.MatchContains); cb.setCompleter(comp)
                if it.get("id") in self.ids and self.all.isChecked(): cb.setCurrentIndex(self.ids.index(it["id"]) + 1)
                else: cb.setCurrentIndex(0)
                cb.setMinimumWidth(380)
                new = QPushButton("Neues Item…"); new.clicked.connect(lambda _=False, c=cb, f=it["farbe"]: self.new_item(c, f))
                col = QVBoxLayout(); col.addWidget(info); col.addWidget(cb); col.addWidget(new); box = QWidget(); box.setLayout(col)
                g.addWidget(img, r, 0); g.addWidget(box, r, 1)
                line = QFrame(); line.setFixedHeight(1); line.setStyleSheet("background: rgba(255,255,255,0.08);"); g.addWidget(line, r + 1, 0, 1, 2)
                self.rows.append((it, cb, it.get("id"))); r += 2
        if not self.rows: g.addWidget(QLabel("Keine unbekannten Items im aktuellen Bild. 👍"), 0, 0)
        g.setRowStretch(r, 1); self.area.setWidget(w)

    def new_item(self, cb, farbe):
        name, ok = QInputDialog.getText(self, "Neues Item", "Name des Items:")
        if not ok or not name.strip(): return
        f, ok = QInputDialog.getItem(self, "Neues Item", "Seltenheit:", FARBEN, max(0, FARBEN.index(farbe)) if farbe in FARBEN else 0, False)
        if not ok: return
        v, ok = QInputDialog.getInt(self, "Neues Item", "Wert in $ (0 = unbekannt):", 0, 0, 10_000_000)
        iid = add_custom(name.strip(), f, value=v if ok else 0)
        with self.lock: self.engine.reload()
        names = self._names(); cb.clear(); cb.addItem("— nicht ändern —"); cb.addItems(names); cb.setCurrentIndex(self.ids.index(iid) + 1)

    def save(self):
        n = 0
        with self.lock:
            for it, cb, old in self.rows:
                i = cb.currentIndex() - 1
                if i < 0 or i >= len(self.ids): continue
                iid = self.ids[i]
                if iid == old: continue
                self.engine.learn(it, iid, self.frame); n += 1
        self.notify(f"✓ {n} Vorlage(n) gespeichert"); QTimer_single(900, self.close)


class QuickLearn(GameWindow):
    """Schnell-Zuordnung fuer EIN Item (Maus drueber + F8): Spiel-Ausschnitt + beste Kandidaten als Bild-Buttons."""

    def __init__(self, engine, lock, frame, item, pitch, pos=None):
        import appsettings
        from PySide6.QtWidgets import QGridLayout, QToolButton
        from PySide6.QtCore import QSize
        super().__init__("Item zuordnen", opacity=appsettings.load().get("menue_deckkraft", 88) / 100)
        self.engine, self.lock, self.frame, self.item = engine, lock, frame, item
        self.setWindowTitle("Item zuordnen"); self.resize(560, 470)
        lay = self.body
        top = QHBoxLayout(); x0, y0, x1, y1 = item["bbox"]
        img = QLabel(); img.setPixmap(to_pixmap(frame[y0:y1, x0:x1], 130)); top.addWidget(img)
        info = QLabel(f"Erkannt: <b>{item.get('name', '?')}</b><br>{item['farbe']} · {item['size'][0]}×{item['size'][1]} Zellen<br><br>"
                      "Welches Item ist das? (Name steht im Spiel-Tooltip)<br>Klick auf den richtigen Kandidaten.")
        info.setWordWrap(True); top.addWidget(info, 1); lay.addLayout(top)
        with lock:
            cands = engine.db.match(frame, item["bbox"], item["farbe"], item["size"], pitch, top=6)
            if len(cands) < 6:   # andere Farben ergaenzen (falls die Seltenheit falsch erkannt wurde)
                cands += [c for c in engine.db.match(frame, item["bbox"], "x", item["size"], pitch, top=6) if c not in cands]
            vs = item.get("vorschlag")
            if vs:   # Vorschlag (aehnelt einer schon gelernten Variante) an erste Stelle
                cands = [(1.0, vs)] + [c for c in cands if c[1] != vs]
        grid = QGridLayout(); grid.setSpacing(8)
        from settings_ui import item_icon
        for i, (score, k) in enumerate(cands[:6]):
            meta = engine.catalog.get(k, {})
            b = QToolButton(); b.setIcon(item_icon(meta.get("icon", ""), 56)); b.setIconSize(QSize(56, 56))
            b.setText(f"{(meta.get('name_de') or meta.get('name', k))[:22]}\n" + ("★ Vorschlag (Variante)" if i == 0 and item.get("vorschlag") == k else f"{int(score * 100)} %"))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setMinimumSize(160, 100); b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QToolButton { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.10); border-radius: 8px; padding: 6px; }"
                            "QToolButton:hover { border-color: #C8F03C; background: rgba(200,240,60,0.15); }"
                            + ("QToolButton { border-color: #C8F03C; }" if i == 0 and item.get("vorschlag") == k else ""))
            b.clicked.connect(lambda _=False, kk=k: self.assign(kk)); grid.addWidget(b, i // 3, i % 3)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.cb = QComboBox(); self.cb.setEditable(True); self.ids = sorted(engine.catalog, key=lambda k: (engine.catalog[k].get("name_de") or engine.catalog[k]["name"]).lower())
        names = [f"{engine.catalog[k].get('name_de') or engine.catalog[k]['name']}  [{engine.catalog[k].get('farbe','')}]" for k in self.ids]
        self.cb.addItem("Anderes Item suchen …"); self.cb.addItems(names)
        comp = QCompleter(names, self.cb); comp.setCaseSensitivity(Qt.CaseInsensitive); comp.setFilterMode(Qt.MatchContains); self.cb.setCompleter(comp)
        self.cb.activated.connect(lambda i: self.assign(self.ids[i - 1]) if i > 0 else None); row.addWidget(self.cb, 1)
        new = QPushButton("Neues Item…"); new.clicked.connect(self.new_item); row.addWidget(new)
        lay.addLayout(row)
        if pos is not None: self.move(max(0, pos[0] + 20), max(0, pos[1] - 60))

    def assign(self, iid):
        with self.lock: self.engine.learn(self.item, iid, self.frame)
        meta = self.engine.catalog.get(iid, {})
        self.notify(f"✓ gelernt: {meta.get('name_de') or meta.get('name', iid)}"); QTimer_single(700, self.close)

    def new_item(self):
        name, ok = QInputDialog.getText(self, "Neues Item", "Name des Items (wie im Spiel):")
        if not ok or not name.strip(): return
        f, ok = QInputDialog.getItem(self, "Neues Item", "Seltenheit:", FARBEN, FARBEN.index(self.item["farbe"]) if self.item["farbe"] in FARBEN else 0, False)
        if not ok: return
        v, ok = QInputDialog.getInt(self, "Neues Item", "Wert in $ (0 = unbekannt):", 0, 0, 10_000_000)
        iid = add_custom(name.strip(), f, value=v if ok else 0)
        with self.lock: self.engine.reload()
        self.assign(iid)
