"""Einstellungs- und Uebersichtsfenster."""
import pathlib, time
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QImage, QPixmap, QIcon, QColor, QBrush
from PySide6.QtWidgets import (QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem, QPushButton,
                               QTableWidget, QTableWidgetItem, QComboBox, QLineEdit, QLabel, QCheckBox, QSpinBox,
                               QFormLayout, QGroupBox, QHeaderView, QMessageBox, QAbstractItemView)
import appsettings
from theme import GameWindow, NavTabs

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHOICES = ["behalten", "weg", "egal"]
FARB_NAME = {"grau": "Grau", "gruen": "Grün", "lila": "Lila", "gold": "Gold", "rot": "Rot"}
GRUPPE_DE = {"Keys & Tools": "Schlüssel & Werkzeug", "Weapons": "Waffen", "Ammo & Grenades": "Munition & Granaten",
             "Medicine": "Medizin", "Armor & Bags": "Panzerung & Taschen", "Drugs": "Drogen", "Base Building": "Base-Bauteile",
             "Car Upgrades": "Auto-Upgrades", "Valuables": "Wertsachen", "Eigene": "Eigene"}
TYP_LABEL = {"team": "Mitspieler (nur Ansicht)", "neu": "neu (festlegen!)", "lager": "Lager (Base)", "fahrzeug": "Fahrzeug", "hehler": "Hehler", "fremd": "Fremd / Beute"}
TYPEN = [v for k, v in TYP_LABEL.items() if k != "team"]
EV_LABEL = {"beute": "Beute", "verkauft": "verkauft", "eingelagert": "eingelagert", "entnommen": "aus Lager geholt",
            "weggeworfen": "weggeworfen", "ausgegeben": "ausgegeben", "verloren": "verloren (Tod/Verhaftung)"}
FARBEN = ["grau", "gruen", "lila", "gold", "rot"]
FARB_QT = {"grau": QColor(170, 170, 170), "gruen": QColor(110, 210, 90), "lila": QColor(190, 120, 255),
           "gold": QColor(245, 195, 50), "rot": QColor(255, 90, 90)}
_icon_cache = {}

def item_icon(icon_file, size=28):
    if (icon_file, size) in _icon_cache: return _icon_cache[icon_file, size]
    p = ROOT / "data/icons" / icon_file if icon_file else None; ic = QIcon()
    if p is not None and p.is_file():
        im = Image.open(p).convert("RGBA"); im.thumbnail((size * 2, size * 2))
        a = np.ascontiguousarray(np.array(im)); qi = QImage(a.data, a.shape[1], a.shape[0], 4 * a.shape[1], QImage.Format_RGBA8888)
        ic = QIcon(QPixmap.fromImage(qi.copy()))
    _icon_cache[icon_file, size] = ic; return ic


class SettingsWindow(GameWindow):
    def __init__(self, engine, lock, on_apply=None):
        super().__init__("RobRun Overlay", opacity=appsettings.load().get("menue_deckkraft", 88) / 100)
        self.engine, self.lock, self.on_apply = engine, lock, on_apply
        self.setWindowTitle("RobRun Inventar-Overlay"); self.resize(1180, 760)
        self.cat = engine.catalog
        self.tabs = NavTabs(); self.body.addWidget(self.tabs, 1)
        self.tabs.addTab(self._tab_sets(), "Sammlungen")
        self.tabs.addTab(self._tab_rules(), "Regeln")
        self.tabs.addTab(self._tab_stock(), "Bestand && Lager")
        self.tabs.addTab(self._tab_log(), "Session")
        self.tabs.addTab(self._tab_friends(), "Team && Clan")
        self.tabs.addTab(self._tab_grow(), "Grow Room")
        self.tabs.addTab(self._tab_general(), "Allgemein")
        b = QPushButton("Speichern"); b.setObjectName("primary"); b.setCursor(Qt.PointingHandCursor); b.clicked.connect(self.apply)
        self.tabs.add_footer(b)
        self.v_kopf, self.v_text, self.v_knopf = QLabel(), QLabel(), QPushButton()
        self.v_text.setObjectName("hint"); self.v_text.setWordWrap(True); self.v_knopf.setCursor(Qt.PointingHandCursor)
        self.v_kopf.setStyleSheet("font-weight: 700; margin: 8px 0 0 0; padding: 0;"); self.v_kopf.setIndent(0); self.v_text.setMinimumHeight(32); self.v_text.setAlignment(Qt.AlignTop); self.v_knopf.clicked.connect(self._version_klick)
        self.l_knopf = QPushButton("Log senden"); self.l_knopf.setCursor(Qt.PointingHandCursor); self.l_knopf.setToolTip("Etwas funktioniert nicht? Protokoll an den Betreiber des Overlays schicken."); self.l_knopf.clicked.connect(self._log_senden)
        for x in (self.v_kopf, self.v_text, self.v_knopf, self.l_knopf): self.tabs.add_footer(x)
        self.v_timer = QTimer(self); self.v_timer.timeout.connect(lambda: self.isVisible() and self._version()); self.v_timer.start(500); self._version()
        for t in (self.tree, self.itbl, self.ctbl, self.stbl, self.ltbl):
            t.setAlternatingRowColors(True); t.setShowGrid(False) if hasattr(t, "setShowGrid") else None
            if hasattr(t, "verticalHeader"): t.verticalHeader().setVisible(False)

    def _version(self):
        """Unten links, in jedem Reiter: welche Version laeuft und ob es eine neuere gibt."""
        u = getattr(self.engine, "updates", None)
        if u is None: [x.hide() for x in (self.v_kopf, self.v_text, self.v_knopf)]; return
        neu = u.anzeige()
        if neu == getattr(self, "_v_alt", None): return
        self._v_alt = neu; kopf, text, farbe, knopf = neu
        self.v_kopf.setText(kopf); self.v_text.setText(text); self.v_text.setStyleSheet(f"color: {farbe};")
        self.v_knopf.setText(knopf or "suche …"); self.v_knopf.setEnabled(bool(knopf))

    def _log_senden(self):
        from log_ui import LogFenster
        if getattr(self, "_log_f", None) is None: self._log_f = LogFenster(self.engine)
        self._log_f.oeffnen()

    def _version_klick(self):
        f = getattr(self.engine, "update_klick", None)
        if f: f(); self._version()

    def name(self, iid):
        m = self.cat.get(iid); return (m.get("name_de") or m["name"]) if m else iid

    # ---------------- Sammlungen ----------------
    def _tab_sets(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); h = QLabel("Sammlungen"); h.setObjectName("h2"); l.addWidget(h)
        hint = QLabel("Öffne den Sammlungstisch – angebotene Sammlungen werden automatisch übernommen (neue werden angelegt), "
                      "der Fortschritt kommt vom Tisch. Haken = zählt für „behalten“. „abgegeben“ per Doppelklick ändern.")
        hint.setObjectName("hint"); hint.setWordWrap(True); l.addWidget(hint)
        opt = QHBoxLayout(); self.only_table = QCheckBox("nur Sammlungen zählen, die gerade am Tisch angeboten werden"); opt.addWidget(self.only_table)
        opt.addSpacing(20); opt.addWidget(QLabel("freigeschaltete Reiter:")); self.tab_free = []
        for i, n in enumerate(["Basis", "Zusatz", "Selten", "Einzigartig"]):
            c = QCheckBox(n); self.tab_free.append(c); opt.addWidget(c)
        opt.addStretch(); l.addLayout(opt)
        self.tree = QTreeWidget(); self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Sammlung / Item", "benötigt", "abgegeben", "Bestand"])
        self.tree.setIconSize(QSize(28, 28)); self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.itemDoubleClicked.connect(self._edit_done)
        l.addWidget(self.tree)
        row = QHBoxLayout()
        for txt, fn in (("Ausgewählte Sammlung abgegeben", self._deliver), ("Fortschritt zurücksetzen", self._reset),
                        ("Alle aktivieren", lambda: self._all(True)), ("Alle deaktivieren", lambda: self._all(False))):
            b = QPushButton(txt); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch(); l.addLayout(row); return w

    def _fill_sets(self):
        cfg = self.engine.rules.cfg
        self.only_table.setChecked(cfg.get("nur_tisch_sammlungen", True))
        for c, v in zip(self.tab_free, cfg.get("tisch_reiter_frei", [True] * 4)): c.setChecked(v)
        am_tisch = set(cfg.get("tisch", {}).values()); counted = {s["id"] for s in self.engine.rules.counted_sets()}
        self.tree.clear()
        stock = {k: sum(v.values()) for k, v in self.engine.storage.overview().items()}   # alle Behaelter inkl. Tasche
        tiers = {}
        for s in cfg["sets"]:
            t = tiers.get(s["stufe"])
            if t is None:
                t = QTreeWidgetItem([f"{s['stufe']}  (${s['reward']:,})".replace(",", ".")]); t.setFlags(t.flags() | Qt.ItemIsAutoTristate | Qt.ItemIsUserCheckable)
                t.setForeground(0, QBrush(FARB_QT[s["farbe"]])); self.tree.addTopLevelItem(t); tiers[s["stufe"]] = t
            done = cfg["fortschritt"].get(s["id"], {})
            complete = all(done.get(e["item"], 0) >= e["need"] for e in s["items"])
            have = sum(1 for e in s["items"] if stock.get(e["item"], 0) + done.get(e["item"], 0) >= e["need"])
            mark = "● am Tisch  " if s["id"] in am_tisch else ("" if s["id"] in counted else "(zählt nicht)  ")
            src = "  [neu vom Tisch]" if s.get("quelle") == "Sammlungstisch" else ""
            label = f"{mark}{s['id']}:  " + " · ".join(self.name(e["item"]) for e in s["items"]) + src
            si = QTreeWidgetItem([label, "", "✔ abgegeben" if complete else "", f"{have}/{len(s['items'])} vorhanden"])
            si.setData(0, Qt.UserRole, ("set", s["id"]))
            si.setFlags(si.flags() | Qt.ItemIsUserCheckable); si.setCheckState(0, Qt.Checked if s.get("aktiv", True) else Qt.Unchecked)
            t.addChild(si)
            for e in s["items"]:
                m = self.cat.get(e["item"], {})
                ii = QTreeWidgetItem([self.name(e["item"]), str(e["need"]), str(done.get(e["item"], 0)), str(stock.get(e["item"], 0))])
                ii.setData(0, Qt.UserRole, ("item", s["id"], e["item"])); ii.setIcon(0, item_icon(m.get("icon", "")))
                if stock.get(e["item"], 0) + done.get(e["item"], 0) >= e["need"]: ii.setForeground(3, QBrush(QColor(200, 240, 60)))
                si.addChild(ii)
        self.tree.expandToDepth(0)

    def _sel_set(self):
        it = self.tree.currentItem()
        while it is not None:
            d = it.data(0, Qt.UserRole)
            if d and d[0] == "set": return d[1]
            it = it.parent()

    def _deliver(self):
        sid = self._sel_set()
        if sid:
            with self.lock: self.engine.rules.deliver(sid)
            self._fill_sets()

    def _reset(self):
        sid = self._sel_set()
        if sid:
            with self.lock: self.engine.rules.reset_set(sid)
            self._fill_sets()

    def _all(self, on):
        for i in range(self.tree.topLevelItemCount()): self.tree.topLevelItem(i).setCheckState(0, Qt.Checked if on else Qt.Unchecked)

    def _edit_done(self, item, col):
        d = item.data(0, Qt.UserRole)
        if not d or d[0] != "item": return
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getInt(self, "Abgegeben", f"{item.text(0)} – schon abgegeben:", int(item.text(2)), 0, 999)
        if ok:
            with self.lock: self.engine.rules.cfg["fortschritt"].setdefault(d[1], {})[d[2]] = v
            item.setText(2, str(v))

    def _read_sets(self):
        cfg = self.engine.rules.cfg; act = {}
        for i in range(self.tree.topLevelItemCount()):
            t = self.tree.topLevelItem(i)
            for j in range(t.childCount()):
                c = t.child(j); act[c.data(0, Qt.UserRole)[1]] = c.checkState(0) == Qt.Checked
        for s in cfg["sets"]:
            if s["id"] in act: s["aktiv"] = act[s["id"]]
        cfg["nur_tisch_sammlungen"] = self.only_table.isChecked(); cfg["tisch_reiter_frei"] = [c.isChecked() for c in self.tab_free]

    # ---------------- Regeln ----------------
    def _tab_rules(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); h = QLabel("Regeln"); h.setObjectName("h2"); l.addWidget(h)
        top = QHBoxLayout()
        g1 = QGroupBox("Wertsachen ohne Sammlungsbedarf – nach Seltenheit"); f1 = QFormLayout(g1); self.farb_cb = {}
        for fa in FARBEN:
            cb = QComboBox(); cb.addItems(CHOICES); self.farb_cb[fa] = cb
            lab = QLabel(FARB_NAME[fa]); lab.setStyleSheet(f"color: {FARB_QT[fa].name()}; font-weight: 700;"); f1.addRow(lab, cb)
        g2 = QGroupBox("Andere Gegenstände – nach Gruppe"); f2 = QFormLayout(g2); self.grp_cb = {}
        for gr in ["Keys & Tools", "Weapons", "Ammo & Grenades", "Medicine", "Armor & Bags", "Drugs", "Base Building", "Car Upgrades"]:
            cb = QComboBox(); cb.addItems(CHOICES); self.grp_cb[gr] = cb; f2.addRow(QLabel(GRUPPE_DE[gr]), cb)
        top.addWidget(g1); top.addWidget(g2); l.addLayout(top)
        g3 = QGroupBox("Eigene Regel pro Item (hat Vorrang vor allem anderen)"); v3 = QVBoxLayout(g3)
        self.search = QLineEdit(); self.search.setPlaceholderText("Suchen … (Name, Kategorie)"); self.search.textChanged.connect(self._filter)
        self.only_ovr = QCheckBox("nur Items mit eigener Regel"); self.only_ovr.toggled.connect(self._filter)
        r = QHBoxLayout(); r.addWidget(self.search); r.addWidget(self.only_ovr); v3.addLayout(r)
        self.itbl = QTableWidget(0, 5); self.itbl.setHorizontalHeaderLabels(["Item", "Gruppe", "Farbe", "Wert", "Regel"])
        self.itbl.setIconSize(QSize(28, 28)); self.itbl.verticalHeader().setVisible(False)
        hh = self.itbl.horizontalHeader(); hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, wdt in ((1, 230), (2, 80), (3, 90), (4, 140)): hh.setSectionResizeMode(c, QHeaderView.Fixed); self.itbl.setColumnWidth(c, wdt)
        self.itbl.setSelectionMode(QAbstractItemView.NoSelection)
        v3.addWidget(self.itbl); l.addWidget(g3); return w

    def _fill_rules(self):
        r = self.engine.rules.cfg["regeln"]
        for fa, cb in self.farb_cb.items(): cb.setCurrentText(r["standard_pro_farbe"].get(fa, "egal"))
        for gr, cb in self.grp_cb.items(): cb.setCurrentText(r["standard_pro_gruppe"].get(gr, "egal"))
        ids = sorted(self.cat, key=lambda k: (self.cat[k].get("gruppe", ""), self.name(k)))
        self.itbl.setRowCount(len(ids)); self.ovr_cb = {}
        for i, k in enumerate(ids):
            m = self.cat[k]
            a = QTableWidgetItem(item_icon(m["icon"]), self.name(k)); a.setData(Qt.UserRole, k)
            self.itbl.setItem(i, 0, a)
            self.itbl.setItem(i, 1, QTableWidgetItem(GRUPPE_DE.get(m.get("gruppe", ""), m.get("gruppe", "")) +
                                                     (f" · {m['category']}" if m.get("category") and m.get("gruppe") == "Valuables" else "")))
            f = QTableWidgetItem(FARB_NAME.get(m.get("farbe", ""), m.get("farbe", ""))); f.setForeground(QBrush(FARB_QT.get(m.get("farbe"), QColor(0, 0, 0)))); self.itbl.setItem(i, 2, f)
            self.itbl.setItem(i, 3, QTableWidgetItem(f"${m['value']:,}".replace(",", ".") if m.get("value") else ""))
            cb = QComboBox(); cb.addItems(["Standard"] + CHOICES); cb.setCurrentText(r["item_overrides"].get(k, "Standard"))
            self.itbl.setCellWidget(i, 4, cb); self.ovr_cb[k] = cb
            self.itbl.setRowHeight(i, 32)
        self._filter()

    def _filter(self):
        q = self.search.text().lower(); only = self.only_ovr.isChecked()
        for i in range(self.itbl.rowCount()):
            k = self.itbl.item(i, 0).data(Qt.UserRole)
            txt = (self.itbl.item(i, 0).text() + " " + self.itbl.item(i, 1).text() + " " + self.cat[k]["name"]).lower()
            hide = (q and q not in txt) or (only and self.ovr_cb[k].currentText() == "Standard")
            self.itbl.setRowHidden(i, bool(hide))

    def _read_rules(self):
        r = self.engine.rules.cfg["regeln"]
        for fa, cb in self.farb_cb.items(): r["standard_pro_farbe"][fa] = cb.currentText()
        for gr, cb in self.grp_cb.items(): r["standard_pro_gruppe"][gr] = cb.currentText()
        r["item_overrides"] = {k: cb.currentText() for k, cb in self.ovr_cb.items() if cb.currentText() != "Standard"}

    # ---------------- Bestand ----------------
    def _tab_stock(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); h = QLabel("Bestand & Lager"); h.setObjectName("h2"); l.addWidget(h)
        hint = QLabel("Behälter mit deinem Namen darunter werden automatisch als eigenes Lager erkannt, andere als fremd. "
                      "Ohne Namen (Hehler, Geldautomat) einmal den Typ festlegen. Lager/Fahrzeug zählen als Bestand.")
        hint.setObjectName("hint"); hint.setWordWrap(True); l.addWidget(hint)
        self.ctbl = QTableWidget(0, 5); self.ctbl.setHorizontalHeaderLabels(["ID", "Name", "Typ", "zuletzt gesehen", "Stapel"])
        hh = self.ctbl.horizontalHeader(); hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for c, wdt in ((2, 190), (3, 150), (4, 80)): hh.setSectionResizeMode(c, QHeaderView.Fixed); self.ctbl.setColumnWidth(c, wdt)
        self.ctbl.setColumnHidden(0, True); self.ctbl.setMaximumHeight(220)
        self.ctbl.setSelectionBehavior(QAbstractItemView.SelectRows); self.ctbl.setSelectionMode(QAbstractItemView.ExtendedSelection)
        l.addWidget(self.ctbl)
        row = QHBoxLayout(); b = QPushButton("Ausgewählte vergessen"); b.clicked.connect(self._forget); row.addWidget(b)
        b2 = QPushButton("Alle Behälter zurücksetzen"); b2.clicked.connect(self._reset_all); row.addWidget(b2); row.addStretch(); l.addLayout(row)
        h3 = QLabel("Gesamtbestand"); h3.setObjectName("h2"); l.addWidget(h3)
        self.stbl = QTableWidget(0, 5); self.stbl.setHorizontalHeaderLabels(["Item", "Anzahl", "Bedarf", "Wo", "Wert"])
        self.stbl.setIconSize(QSize(28, 28)); hh = self.stbl.horizontalHeader()
        hh.setSectionResizeMode(3, QHeaderView.Stretch); self.stbl.setColumnWidth(0, 280)
        for c, wdt in ((1, 80), (2, 80), (4, 110)): self.stbl.setColumnWidth(c, wdt)
        self.stbl.setSortingEnabled(True); l.addWidget(self.stbl); return w

    def _fill_stock(self):
        st = self.engine.storage.state["container"]; self.ctbl.setRowCount(len(st))
        for i, (cid, c) in enumerate(st.items()):
            self.ctbl.setItem(i, 0, QTableWidgetItem(cid))
            n = QTableWidgetItem(self.engine.storage.anzeige(cid)); n.setData(Qt.UserRole, n.text()); self.ctbl.setItem(i, 1, n)
            if cid == "tasche":
                self.ctbl.setItem(i, 2, QTableWidgetItem("Tasche"))
            else:
                t = self.engine.storage.typ(cid); cb = QComboBox(); cb.addItems([TYP_LABEL["team"]] if t == "team" else TYPEN); cb.setCurrentText(TYP_LABEL.get(t, "neu")); cb.setEnabled(t != "team"); self.ctbl.setCellWidget(i, 2, cb)
            self.ctbl.setItem(i, 3, QTableWidgetItem(c.get("zuletzt") or "")); self.ctbl.setItem(i, 4, QTableWidgetItem(str(len(c.get("items", {})))))
        ov = self.engine.storage.overview(); need = self.engine.rules.need()
        self.stbl.setSortingEnabled(False); self.stbl.setRowCount(len(ov))
        for i, (k, where) in enumerate(sorted(ov.items(), key=lambda x: self.name(x[0]))):
            m = self.cat.get(k, {}); tot = sum(where.values())
            self.stbl.setItem(i, 0, QTableWidgetItem(item_icon(m.get("icon", "")), self.name(k)))
            a = QTableWidgetItem(); a.setData(Qt.DisplayRole, tot); self.stbl.setItem(i, 1, a)
            b = QTableWidgetItem(); b.setData(Qt.DisplayRole, need.get(k, 0)); self.stbl.setItem(i, 2, b)
            self.stbl.setItem(i, 3, QTableWidgetItem(", ".join(f"{n}: {v}" for n, v in where.items())))
            v = (m.get("value") or 0) * tot
            c = QTableWidgetItem(f"${v:,}".replace(",", ".") if v else "–"); c.setData(Qt.UserRole, v); self.stbl.setItem(i, 4, c)
            self.stbl.setRowHeight(i, 32)
        self.stbl.setSortingEnabled(True)

    def _forget(self):
        team = " Im Team verschwinden sie bei allen." if self.engine.team else ""
        cids = sorted({self.ctbl.item(i.row(), 0).text() for i in self.ctbl.selectionModel().selectedRows()} - {"tasche"})
        if not cids: return
        if (len(cids) > 1 or team) and QMessageBox.question(self, "Behälter vergessen", f"{len(cids)} Behälter vergessen?{team}") != QMessageBox.Yes: return
        with self.lock: self.engine.storage.vergessen(cids); self.engine.vergessen()
        self._fill_stock()

    def _reset_all(self):
        n = len(self.engine.storage.state["container"]) - 1
        if QMessageBox.question(self, "Alle Behälter zurücksetzen",
                                f"Alle {n} Behälter samt gespeicherter Orte löschen?\n\nDie Tasche, gelernte Items, Sammlungen und Freunde bleiben. "
                                "Lager und Fahrzeuge werden beim nächsten Öffnen neu erfasst – bis dahin fehlt dieser Bestand."
                                + ("\n\nAchtung: Du bist in einem Team. Die Lager verschwinden bei allen Mitspielern (zum Beispiel nach einem Wipe gewollt)." if self.engine.team else "")) != QMessageBox.Yes: return
        with self.lock: self.engine.storage.vergessen(); self.engine.vergessen()
        self._fill_stock()

    def _read_stock(self):
        st = self.engine.storage.state["container"]
        for i in range(self.ctbl.rowCount()):
            cid = self.ctbl.item(i, 0).text()
            if cid in st:
                n = self.ctbl.item(i, 1)
                if n.text().strip() and n.text() != n.data(Qt.UserRole): st[cid]["name"] = n.text().strip()[:40]; st[cid]["name_zeit"] = round(self.engine.storage.uhr(), 1)
                cb = self.ctbl.cellWidget(i, 2)
                if cb is not None:
                    t = {v: k for k, v in TYP_LABEL.items()}[cb.currentText()]
                    if t != "team": st[cid]["typ"] = t; st[cid]["bestand"] = t in ("lager", "fahrzeug"); st[cid].pop("art", None)

    # ---------------- Session ----------------
    def _tab_log(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); h = QLabel("Session"); h.setObjectName("h2"); l.addWidget(h)
        self.sess_sum = QLabel(); self.sess_sum.setTextFormat(Qt.RichText); l.addWidget(self.sess_sum)
        row = QHBoxLayout(); b = QPushButton("Neue Session starten"); b.clicked.connect(self._new_session); row.addWidget(b)
        self.sess_filter = QComboBox(); self.sess_filter.addItems(["alle Ereignisse"] + list(EV_LABEL.values()))
        self.sess_filter.currentIndexChanged.connect(self._fill_log); row.addWidget(self.sess_filter); row.addStretch(); l.addLayout(row)
        self.ltbl = QTableWidget(0, 4); self.ltbl.setHorizontalHeaderLabels(["Zeit", "Ereignis", "Items", "Wert"])
        hh = self.ltbl.horizontalHeader(); hh.setSectionResizeMode(QHeaderView.ResizeToContents); hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.ltbl.verticalHeader().setVisible(False); l.addWidget(self.ltbl)
        info = QLabel("Erkennung: Tasche wird beim Öffnen/Schließen des Inventars verglichen. Hehler offen → verkauft (inkl. Bonus), "
                           "eigenes Lager offen → eingelagert/geholt, Safe/Kiste → Beute, zwischendurch weg → verloren. "
                           "Munition, Medizin, Waffen und Panzerung zählen nicht (Verbrauch).")
        info.setObjectName("hint"); info.setWordWrap(True); l.addWidget(info)
        return w

    def _new_session(self):
        with self.lock: self.engine.session.reset(); self.engine.storage.save()
        self._fill_log()

    def _fill_log(self):
        st = self.engine.session.stats(); s = st["summen"]; fmt = lambda v: f"${v:,}".replace(",", ".")
        h = st["dauer_h"]
        self.sess_sum.setText(
            f"<b>Session seit {int(h * 60)} min</b> &nbsp; Beute: <b>{fmt(s.get('beute', 0))}</b>"
            + (f" ({fmt(st['pro_stunde'])}/h)" if h >= 1 / 6 else "") + " · "
            f"verkauft: <b>{fmt(s.get('verkauft', 0))}</b> · eingelagert: {fmt(s.get('eingelagert', 0))} · "
            f"<span style='color:#c33'>verloren: {fmt(s.get('verloren', 0))}</span> · weggeworfen: {fmt(s.get('weggeworfen', 0))}")
        f = self.sess_filter.currentText(); ev = list(reversed(st["events"]))
        if f != "alle Ereignisse": ev = [e for e in ev if EV_LABEL.get(e["typ"]) == f]
        self.ltbl.setRowCount(len(ev))
        for i, e in enumerate(ev):
            self.ltbl.setItem(i, 0, QTableWidgetItem(e["zeit"]))
            t = QTableWidgetItem(EV_LABEL.get(e["typ"], e["typ"]))
            if e["typ"] == "verloren": t.setForeground(QBrush(QColor(200, 50, 50)))
            self.ltbl.setItem(i, 1, t)
            self.ltbl.setItem(i, 2, QTableWidgetItem(", ".join(f"{n}× {self.name(k)}" for k, n in e["items"].items())))
            self.ltbl.setItem(i, 3, QTableWidgetItem(fmt(e["wert"])))

    # ---------------- Allgemein ----------------
    def _tab_general(self):
        w = QWidget(); outer = QVBoxLayout(w); outer.setContentsMargins(0, 0, 0, 0)
        h = QLabel("Allgemein"); h.setObjectName("h2"); outer.addWidget(h)
        f = QFormLayout(); f.setVerticalSpacing(10); f.setHorizontalSpacing(18); outer.addLayout(f); outer.addStretch()
        self.g_op = QSpinBox(); self.g_op.setRange(40, 100); self.g_op.setSuffix(" %"); f.addRow("Deckkraft dieses Fensters", self.g_op)
        self.g_keys = QLineEdit(); f.addRow("Tasten zum Öffnen (Komma-getrennt)", self.g_keys)
        self.g_int = QSpinBox(); self.g_int.setRange(100, 2000); self.g_int.setSuffix(" ms"); f.addRow("Scan-Intervall bei offenem Inventar", self.g_int)
        self.g_idle = QCheckBox("auch ohne Tastendruck prüfen (für per Maus geöffnete Lager)"); f.addRow(self.g_idle)
        self.g_idle_int = QSpinBox(); self.g_idle_int.setRange(500, 10000); self.g_idle_int.setSuffix(" ms"); f.addRow("Prüf-Intervall im Leerlauf", self.g_idle_int)
        self.g_show = {}
        namen = {"behalten": "TISCH / NEHMEN (grün) – braucht der Sammeltisch gerade", "sammlung": "BEHALTEN (blau) – für spätere Sammlungen", "genug": "ZU VIEL (orange) – grüne Items: über 10 Stück · sonst mehr, als alle Sammlungen brauchen",
                 "weg": "VERKAUFEN (rot) / WEGWERFEN (ausgegraut) – braucht keine Sammlung", "egal": "alles andere (Waffen, Munition, Medizin …)", "unbekannt": "? – nicht erkannt",
                 "warnung": "Warnung beim Hehler: wird für eine Sammlung gebraucht", "fehlt": "fehlende Items am Sammeltisch", "kumpel": "FÜR … (violett) – braucht ein Mitspieler, du nicht"}
        for st in ("tisch", "behalten", "sammlung", "genug", "weg", "egal", "unbekannt", "warnung", "fehlt", "kumpel"):
            c = QCheckBox("Vom Spiel mit Lupe markierte Items (Sammeltisch sucht sie) pulsierend hervorheben" if st == "tisch" else "Zeigen: " + namen[st])
            self.g_show[st] = c; f.addRow(c)
        self.g_vor = QSpinBox(); self.g_vor.setRange(1, 5); self.g_vor.setSuffix("× jede Sammlung"); f.addRow("ZU VIEL erst ab Vorrat für", self.g_vor)
        self.g_gmax = QSpinBox(); self.g_gmax.setRange(1, 99); self.g_gmax.setSuffix(" Stück"); f.addRow("Grüne Items: ZU VIEL erst ab mehr als", self.g_gmax)
        self.g_lbl = QCheckBox("Beschriftung an den Items (TISCH / BEHALTEN / VERKAUFEN …)"); f.addRow(self.g_lbl)
        self.g_hud = QCheckBox("Zusammenfassung unter dem Inventar"); f.addRow(self.g_hud)
        self.g_dot = QCheckBox("Statuspunkt unten rechts (grün = aktiv, orange = pausiert)"); f.addRow(self.g_dot)
        self.g_tp = QCheckBox("Sammeltisch-Leiste links neben dem Inventar (was noch fehlt + wo es liegt)"); f.addRow(self.g_tp)
        self.g_tl = QCheckBox("Tasten-Leiste unter dem Inventar anzeigen"); f.addRow(self.g_tl)
        self.g_fehlt = QCheckBox("„Fehlt in Sammlungen“ unter der Übersicht anzeigen"); f.addRow(self.g_fehlt)
        self.g_bwert = QCheckBox("Beutewert pro Feld anzeigen (hoher Wert = goldenes Schild)"); f.addRow(self.g_bwert)
        self.g_bwl = QCheckBox("… Preise auch in eigenen Lagern und Autos zeigen"); f.addRow(self.g_bwl)
        fr = QHBoxLayout(); self.g_ff = {}
        for key, nm in (("gruen", "Grün"), ("lila", "Lila"), ("gold", "Gold"), ("rot", "Rot"), ("grau", "Grau")):
            c = QCheckBox(nm); self.g_ff[key] = c; fr.addWidget(c)
        fr.addStretch(); f.addRow("   … nur diese Farben:", fr)
        self.g_mon = QSpinBox(); self.g_mon.setRange(0, 6); self.g_mon.setSpecialValueText("automatisch"); f.addRow("Monitor des Spiels", self.g_mon)
        self.g_bw = QSpinBox(); self.g_bw.setRange(1, 8); self.g_bw.setSuffix(" px"); f.addRow("Rahmenbreite", self.g_bw)
        self.g_km = QLineEdit(); f.addRow("Taste: dieses Menü öffnen (z. B. F11 oder STRG+UMSCHALT+M)", self.g_km)
        self.g_kl = QLineEdit(); f.addRow("Taste: Lernmodus (bei offenem Inventar)", self.g_kl)
        self.g_kb = QLineEdit(); f.addRow("Taste: Bestands-Übersicht", self.g_kb)
        self.g_kp = QLineEdit(); f.addRow("Taste: Overlay pausieren / fortsetzen", self.g_kp)
        self.g_kd = QLineEdit(); f.addRow("Taste: Problem festhalten (Diagnose)", self.g_kd)
        self.g_cpu = QSpinBox(); self.g_cpu.setRange(0, 32); self.g_cpu.setSpecialValueText("automatisch"); f.addRow("CPU-Kerne für die Erkennung (Neustart nötig)", self.g_cpu)
        self.g_bonus = QSpinBox(); self.g_bonus.setRange(0, 300); self.g_bonus.setSuffix(" %"); f.addRow("Hehler-Verkaufsbonus (steht im Hehler-Fenster)", self.g_bonus)
        self.g_upd = QCheckBox("Updates automatisch laden (werden beim nächsten Start eingespielt)"); f.addRow(self.g_upd)
        self.g_learned = QLabel(); b = QPushButton("Alle gelernten Vorlagen löschen"); b.clicked.connect(self._clear_learned)
        r = QHBoxLayout(); r.addWidget(self.g_learned); r.addWidget(b); r.addStretch(); f.addRow(r)
        return w

    def _clear_learned(self):
        if QMessageBox.question(self, "Vorlagen löschen", "Alle im Lernmodus gespeicherten Vorlagen löschen?") != QMessageBox.Yes: return
        with self.lock:
            for iid in {e["id"] for e in self.engine.learned.index}: self.engine.learned.remove_item(iid)
            self.engine._leeren()
        self._fill_general()

    def _fill_general(self):
        c = appsettings.load()
        self.g_keys.setText(", ".join(c["tasten_oeffnen"])); self.g_int.setValue(c["scan_intervall_ms"])
        self.g_idle.setChecked(c["leerlauf_pruefen"]); self.g_idle_int.setValue(c["leerlauf_intervall_ms"])
        self.g_vor.setValue(int(c.get("vorrat", 1))); self.g_gmax.setValue(int(c.get("gruen_max", 10)))
        for st, cb in self.g_show.items(): cb.setChecked(c["anzeigen"].get(st, True))
        self.g_lbl.setChecked(c["beschriftung"]); self.g_hud.setChecked(c["hud"]); self.g_mon.setValue(c["monitor"]); self.g_bw.setValue(c["rahmen_breite"])
        self.g_op.setValue(c.get("menue_deckkraft", 88)); self.g_cpu.setValue(c.get("cpu_kerne", 0)); self.g_km.setText(c["taste_menue"]); self.g_kl.setText(c["taste_lernen"]); self.g_kb.setText(c.get("taste_bestand", "F10")); self.g_kp.setText(c.get("taste_pause", "F7")); self.g_kd.setText(c.get("taste_diagnose", "F6")); self.g_dot.setChecked(c.get("statuspunkt", True)); self.g_tp.setChecked(c.get("tisch_panel", True)); self.g_tl.setChecked(c.get("tasten_leiste", True)); self.g_fehlt.setChecked(c.get("fehlt_anzeige", True)); self.g_bwert.setChecked(c.get("beutewert", True)); self.g_bwl.setChecked(c.get("beutewert_lager", False))
        for key, cb in self.g_ff.items(): cb.setChecked(key in c.get("fehlt_farben", ["gruen", "lila", "gold", "rot", "grau"]))
        self.g_bonus.setValue(c["hehler_bonus_prozent"]); self.g_upd.setChecked(c.get("auto_update", True))
        self.g_learned.setText(f"Gelernte Vorlagen: {len(self.engine.learned.index)}")

    def _read_general(self):
        c = appsettings.load()
        c["tasten_oeffnen"] = [k.strip().upper() for k in self.g_keys.text().split(",") if k.strip()]
        c["scan_intervall_ms"] = self.g_int.value(); c["leerlauf_pruefen"] = self.g_idle.isChecked(); c["leerlauf_intervall_ms"] = self.g_idle_int.value()
        c["vorrat"] = self.g_vor.value(); c["gruen_max"] = self.g_gmax.value()
        c["anzeigen"] = {st: cb.isChecked() for st, cb in self.g_show.items()}
        c["beschriftung"] = self.g_lbl.isChecked(); c["hud"] = self.g_hud.isChecked(); c["monitor"] = self.g_mon.value(); c["rahmen_breite"] = self.g_bw.value()
        c["taste_menue"] = self.g_km.text().strip().upper() or "F11"; c["taste_lernen"] = self.g_kl.text().strip().upper() or "F8"
        c["taste_bestand"] = self.g_kb.text().strip().upper() or "F10"; c["taste_pause"] = self.g_kp.text().strip().upper() or "F7"; c["taste_diagnose"] = self.g_kd.text().strip().upper() or "F6"; c["statuspunkt"] = self.g_dot.isChecked(); c["tisch_panel"] = self.g_tp.isChecked(); c["tasten_leiste"] = self.g_tl.isChecked()
        c["fehlt_anzeige"] = self.g_fehlt.isChecked(); c["beutewert"] = self.g_bwert.isChecked(); c["beutewert_lager"] = self.g_bwl.isChecked(); c["fehlt_farben"] = [k for k, cb in self.g_ff.items() if cb.isChecked()]
        c["hehler_bonus_prozent"] = self.g_bonus.value(); c["menue_deckkraft"] = self.g_op.value(); c["cpu_kerne"] = self.g_cpu.value()
        c["auto_update"] = self.g_upd.isChecked()
        appsettings.save(c)

    # ---------------- Grow Room ----------------
    def _tab_grow(self):
        import grow as _g
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
        h = QLabel("Grow Room – Ernte-Timer"); h.setObjectName("h2"); v.addWidget(h)
        hint = QLabel("Ein Zyklus dauert 60 min. Fan −12 %, Wasserpumpe −14 %, UV-Lampe −24 % (addiert, alle drei = 30 min). "
                      "Anzahl der Büsche und ihre Seltenheit ändern die Zeit nicht. Der Timer startet von selbst, sobald neue "
                      "Harvest Packages in deiner Tasche auftauchen (= gerade geerntet) – oder von Hand.")
        hint.setWordWrap(True); hint.setObjectName("hint"); v.addWidget(hint)
        self.gr_tab = QTreeWidget(); self.gr_tab.setHeaderLabels(["Tisch", "Fan", "Wasserpumpe", "UV-Lampe", "Zyklus"])
        self.gr_tab.setColumnWidth(0, 220); self.gr_tab.setRootIsDecorated(False)
        for c_ in (1, 2, 3): self.gr_tab.setColumnWidth(c_, 130)
        self.gr_tab.itemChanged.connect(self._grow_changed); v.addWidget(self.gr_tab, 1)
        r = QHBoxLayout()
        b1 = QPushButton("+ Tisch"); b1.clicked.connect(lambda: self._grow_tisch(+1)); r.addWidget(b1)
        b2 = QPushButton("− Tisch"); b2.clicked.connect(lambda: self._grow_tisch(-1)); r.addWidget(b2)
        r.addStretch()
        b3 = QPushButton("Timer jetzt starten"); b3.clicked.connect(self._grow_start); r.addWidget(b3)
        b4 = QPushButton("Timer stoppen"); b4.clicked.connect(self._grow_stop); r.addWidget(b4)
        v.addLayout(r)
        self.gr_status = QLabel(); self.gr_status.setObjectName("hint"); v.addWidget(self.gr_status)
        f = QFormLayout(); v.addLayout(f)
        self.gr_show = QCheckBox("Countdown unten rechts im Spiel anzeigen"); f.addRow(self.gr_show)
        self.gr_key = QLineEdit(); self.gr_key.setPlaceholderText("leer = keine Taste (z. B. F5)"); f.addRow("Taste: Timer von Hand starten", self.gr_key)
        h = QLabel("Telegram – Nachricht aufs Handy"); h.setObjectName("h2"); v.addWidget(h)
        t = QFormLayout(); v.addLayout(t)
        self.tg_token = QLineEdit(); self.tg_token.setEchoMode(QLineEdit.Password); self.tg_token.setPlaceholderText("Bot-Token von @BotFather (123456:ABC…)")
        t.addRow("Bot-Token", self.tg_token)
        cr = QHBoxLayout(); self.tg_chat = QLineEdit(); self.tg_chat.setPlaceholderText("Chat-ID"); cr.addWidget(self.tg_chat, 1)
        bf = QPushButton("Chat-ID finden"); bf.setToolTip("Schreib deinem Bot vorher eine Nachricht, dann hier klicken"); bf.clicked.connect(self._tg_finden); cr.addWidget(bf)
        bt = QPushButton("Testnachricht"); bt.clicked.connect(self._tg_test); cr.addWidget(bt)
        t.addRow("Chat-ID", cr)
        self.tg_ernte = QCheckBox("Ernte bereit"); self.tg_tisch = QCheckBox("Sammlung am Tisch kann aktualisiert werden"); self.tg_fehler = QCheckBox("Overlay hat einen Fehler")
        ev = QHBoxLayout(); [ev.addWidget(x) for x in (self.tg_ernte, self.tg_tisch, self.tg_fehler)]; ev.addStretch(); t.addRow("Melden bei", ev)
        self.tg_info = QLabel(""); self.tg_info.setObjectName("hint"); t.addRow("", self.tg_info)
        return w

    def _tg_cfg(self):
        c = appsettings.load(); c["telegram_token"] = self.tg_token.text().strip(); c["telegram_chat"] = self.tg_chat.text().strip(); return c

    def _tg_finden(self):
        import tg_nachricht as telegram
        if not self.tg_token.text().strip(): self.tg_info.setText("Erst den Bot-Token eintragen."); return
        cid, nm = telegram.chat_finden(self.tg_token.text().strip())
        if cid: self.tg_chat.setText(cid); self.tg_info.setText(f"✓ Chat gefunden: {nm} – jetzt „Testnachricht“ und dann Speichern.")
        else: self.tg_info.setText("✗ " + nm)

    def _tg_test(self):
        import tg_nachricht as telegram
        self.tg_info.setText("sende …"); res = {}
        telegram.senden(self._tg_cfg(), "✅ RobRun-Overlay: Testnachricht – Telegram funktioniert.", fertig=lambda ok, err: res.update(ok=ok, err=err))
        def warten(n=0):
            if res: self.tg_info.setText("✓ Gesendet – schau aufs Handy. Speichern nicht vergessen." if res["ok"] else "✗ " + res["err"])
            elif n < 40: QTimer.singleShot(250, lambda: warten(n + 1))
            else: self.tg_info.setText("✗ keine Antwort von Telegram")
        warten()

    def _fill_grow(self):
        import grow as _g
        g = self.engine.grow; self.gr_tab.blockSignals(True); self.gr_tab.clear()
        for t in g.d["tische"]:
            it = QTreeWidgetItem([t.get("name", "Tisch"), "", "", "", _g.fmt(_g.zyklus_s(t))])
            it.setFlags(it.flags() | Qt.ItemIsEditable | Qt.ItemIsUserCheckable)
            for col, k in ((1, "fan"), (2, "pumpe"), (3, "uv")): it.setCheckState(col, Qt.Checked if t.get(k) else Qt.Unchecked)
            self.gr_tab.addTopLevelItem(it)
        self.gr_tab.blockSignals(False)
        st = g.status()
        if not st: txt = "Kein Timer aktiv."
        else:
            txt = ("Ernte bereit!" if st["alle_bereit"] else f"Noch {_g.fmt(st['rest_alle'])} bis alles reif ist") \
                  + f" · gestartet {__import__('time').strftime('%H:%M', __import__('time').localtime(g.d['start']))} Uhr"
        hist = g.d.get("verlauf") or []
        if hist: txt += f" · zuletzt: {hist[-1]['zeit']} ({hist[-1]['grund']})"
        self.gr_status.setText(txt)
        c = appsettings.load(); self.gr_show.setChecked(c.get("grow_anzeige", True)); self.gr_key.setText(c.get("taste_grow", ""))
        self.tg_token.setText(c.get("telegram_token", "")); self.tg_chat.setText(str(c.get("telegram_chat", "")))
        self.tg_ernte.setChecked(c.get("telegram_ernte", True)); self.tg_tisch.setChecked(c.get("telegram_tisch", True)); self.tg_fehler.setChecked(c.get("telegram_fehler", False))

    def _grow_changed(self, *_):
        g = self.engine.grow
        with self.lock:
            g.d["tische"] = [{"name": self.gr_tab.topLevelItem(i).text(0) or f"Tisch {i + 1}",
                              "fan": self.gr_tab.topLevelItem(i).checkState(1) == Qt.Checked,
                              "pumpe": self.gr_tab.topLevelItem(i).checkState(2) == Qt.Checked,
                              "uv": self.gr_tab.topLevelItem(i).checkState(3) == Qt.Checked} for i in range(self.gr_tab.topLevelItemCount())]
            g.save()
        self._fill_grow()

    def _grow_tisch(self, d):
        g = self.engine.grow
        with self.lock:
            if d > 0 and len(g.d["tische"]) < 6:
                last = dict(g.d["tische"][-1]) if g.d["tische"] else {"fan": False, "pumpe": False, "uv": False}
                last["name"] = f"Tisch {len(g.d['tische']) + 1}"; g.d["tische"].append(last)
            elif d < 0 and len(g.d["tische"]) > 1: g.d["tische"].pop()
            g.save()
        self._fill_grow()

    def _grow_start(self):
        with self.lock: self.engine.grow.start(grund="von Hand")
        if getattr(self.engine, "sync", None): self.engine.sync.jetzt()
        self._fill_grow()

    def _grow_stop(self):
        with self.lock: self.engine.grow.stop()
        self._fill_grow()

    # ---------------- Team & Clan ----------------
    def _code_reihe(self, art):
        """Eingabefeld + Knoepfe fuer einen Code (Team oder Clan)."""
        f = QLineEdit(); f.setPlaceholderText("Code einfügen – oder rechts einen neuen erstellen"); r = QHBoxLayout(); r.addWidget(f, 1)
        f.textEdited.connect(lambda t: self._code_eingabe(art, t)); f.returnPressed.connect(lambda: self._testen(art))
        b0 = QPushButton("Speichern && testen"); b0.setCursor(Qt.PointingHandCursor); b0.clicked.connect(lambda: self._testen(art)); r.addWidget(b0); setattr(self, f"f_{art}_test", b0)
        b1 = QPushButton("Neuer Code"); b1.clicked.connect(lambda: self._new_code(art)); r.addWidget(b1)
        b2 = QPushButton("Kopieren"); b2.clicked.connect(lambda: self._copy_code(art)); r.addWidget(b2); return f, r

    def _tab_friends(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
        h = QLabel("Team & Clan"); h.setObjectName("h2"); v.addWidget(h)
        f0 = QFormLayout(); f0.setHorizontalSpacing(18); v.addLayout(f0)
        self.f_name = QLineEdit(); self.f_name.setPlaceholderText("leer = Windows-Benutzername"); f0.addRow("Dein Name für die anderen", self.f_name)
        for art, titel, text in (("team", "Team – ihr spielt zusammen in einer Party (2 bis 3 Leute)",
                                  "Lager, Autos, Sammeltisch, Taschen und Grow-Timer sind bei allen gleich. Räumt einer um oder nimmt etwas heraus, seht ihr es sofort – auch ohne das Lager zu öffnen. "
                                  "Gib diesen Code nur Leuten, die auch an deine Lager dürfen."),
                                 ("clan", "Clan – beliebig viele Leute",
                                  "Geteilt wird nur, was jemand für Sammlungen braucht und was er übrig hat. Niemand sieht, was in deinen Lagern liegt oder wo sie stehen.")):
            k = QLabel(titel); k.setStyleSheet("font-weight: bold; font-size: 15px; margin-top: 10px;"); v.addWidget(k)
            t = QLabel(text); t.setWordWrap(True); t.setObjectName("hint"); v.addWidget(t)
            f = QFormLayout(); f.setVerticalSpacing(8); f.setHorizontalSpacing(18); v.addLayout(f)
            an = QCheckBox("eingeschaltet"); feld, reihe = self._code_reihe(art); st = QLabel(); st.setObjectName("hint"); f.addRow(an); f.addRow("Code", reihe); f.addRow("Status", st)
            erg = QLabel(); erg.setWordWrap(True); erg.setTextFormat(Qt.RichText); erg.hide(); f.addRow(erg); setattr(self, f"f_{art}_erg", erg)
            kop = QPushButton("Meldung kopieren"); kop.hide(); kop.clicked.connect(lambda _=0, a=art: self._bericht(a)); zeile = QHBoxLayout(); zeile.addWidget(kop); zeile.addStretch(); f.addRow(zeile); setattr(self, f"f_{art}_kop", kop)
            an.clicked.connect(lambda ja, a=art: self._testen(a) if ja else self._abschalten(a))
            setattr(self, f"f_{art}_on", an); setattr(self, f"f_{art}_code", feld); setattr(self, f"f_{art}_status", st)
        self.f_clanm = QCheckBox("Auch im Inventar anzeigen, was der Clan braucht (bei kleinen Clans praktisch, bei großen zu viel)"); v.addWidget(self.f_clanm)
        self.f_tree = QTreeWidget(); self.f_tree.setHeaderLabels(["Mitspieler / Sammlung", "Stand", "Lager zählen zusammen"]); self.f_tree.setColumnWidth(0, 330); self.f_tree.setColumnWidth(1, 210)
        self.f_tree.setMinimumHeight(170); v.addWidget(self.f_tree, 1)
        d = QLabel(("Die Verbindung läuft verschlüsselt über den Server des Overlays, ersatzweise über ntfy.sh." if __import__("funk").EIGEN else "Die Verbindung läuft verschlüsselt über den kostenlosen Dienst ntfy.sh, ohne Konto.") + " Wer den Code nicht hat, kann nichts lesen."); d.setObjectName("hint"); d.setWordWrap(True); v.addWidget(d)
        self.f_timer = QTimer(self); self.f_timer.timeout.connect(self._friends_live); self.f_timer.start(2000)
        self._tests = {}; self.f_ptimer = QTimer(self); self.f_ptimer.timeout.connect(self._test_zeigen); self._auto = None
        return w

    def _new_code(self, art):
        import sync
        feld = getattr(self, f"f_{art}_code"); wort = {"team": "Team", "clan": "Clan"}[art]
        if feld.text().strip() and QMessageBox.question(self, "Neuer Code", f"Den eingetragenen {wort}-Code ersetzen? Die anderen brauchen dann den neuen.") != QMessageBox.Yes: return
        code = sync.neuer_code(); feld.setText(code); self._testen(art); self._copy_code(art)
        QMessageBox.information(self, "Code erstellt", f"Dein {wort}-Code (schon kopiert):\n\n{code}\n\nDie anderen fügen ihn unter F11 → Team & Clan bei „{wort}“ ein.")

    def _copy_code(self, art):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(getattr(self, f"f_{art}_code").text().strip())

    def _sync_now(self):
        self._save_friends(); s = getattr(self.engine, "sync", None)
        if s: s.jetzt()

    def _code_eingabe(self, art, text):
        """Eingefuegt oder getippt: Ist der Code vollstaendig, wird er sofort gespeichert und getestet."""
        import pruefung
        e = getattr(self, f"f_{art}_erg"); getattr(self, f"f_{art}_kop").hide(); self._tests.pop(art, None); self._knopf(art)
        if pruefung.vollstaendig(text): QTimer.singleShot(150, lambda: self._testen(art) if getattr(self, f"f_{art}_code").text() == text and art not in self._tests else None)
        elif text.strip(): e.setText("<span style='color:#9A9A9A'>Noch nicht gespeichert. Sobald der Code vollständig ist, wird er gespeichert und getestet.</span>"); e.show()
        else: e.hide()

    def _testen(self, art):
        """Speichern, verbinden und Schritt fuer Schritt pruefen."""
        import pruefung
        s = getattr(self.engine, "sync", None); feld = getattr(self, f"f_{art}_code"); text = feld.text().strip(); alt = self._tests.get(art)
        if alt and not alt.fertig: return
        getattr(self, f"f_{art}_on").setChecked(bool(text)); self._sync_now()
        if s is None: return
        if (c := pruefung.funk.code_aus(text)) and c != feld.text(): feld.setText(c)
        import sync
        p = pruefung.Pruefung(s, art, text, (self.f_name.text().strip() or sync.standard_name())[:24], s.log); self._tests[art] = p; p.start(); self._knopf(art); self._test_zeigen(); self.f_ptimer.start(200)

    def _abschalten(self, art): self._tests.pop(art, None); getattr(self, f"f_{art}_erg").hide(); getattr(self, f"f_{art}_kop").hide(); self._knopf(art); self._sync_now(); self.notify("Ausgeschaltet und gespeichert")

    def _knopf(self, art):
        p = self._tests.get(art); b = getattr(self, f"f_{art}_test"); l = bool(p and not p.fertig); b.setEnabled(not l); b.setText("teste …" if l else "Speichern && testen")

    def _test_zeigen(self):
        import html
        art_von = {"ok": ("✓", "#8FD16A"), "fehler": ("✗", "#FF6B5E"), "hinweis": ("!", "#F0A030"), "hilfe": ("→", "#E6E6E6"), "laeuft": ("…", "#9A9A9A")}
        for art, p in list(self._tests.items()):
            e = getattr(self, f"f_{art}_erg"); t = "<br>".join(f"<span style='color:{art_von[z][1]}'><b>{art_von[z][0]}</b>&nbsp; {html.escape(x)}</span>" for z, x in list(p.zeilen))
            if t != e.text(): e.setText(t)
            e.setVisible(bool(t)); getattr(self, f"f_{art}_kop").setVisible(p.fertig and p.gut is False); self._knopf(art)
        if all(p.fertig for p in self._tests.values()): self.f_ptimer.stop(); self._friends_live()

    def _bericht(self, art):
        from PySide6.QtGui import QGuiApplication
        p = self._tests.get(art)
        if p: QGuiApplication.clipboard().setText(p.bericht()); self.notify("Meldung kopiert – ohne deinen Code")

    def _save_friends(self):
        import sync
        c = appsettings.load(); c["sync_name"] = self.f_name.text().strip(); c["clan_marken"] = self.f_clanm.isChecked()
        for art, an, code in (("team", "sync_aktiv", "sync_code"), ("clan", "clan_aktiv", "clan_code")):
            c[an] = getattr(self, f"f_{art}_on").isChecked(); t = getattr(self, f"f_{art}_code").text().strip(); c[code] = sync.code_aus(t) or t
        appsettings.save(c); self.engine.cfg = c

    def _fill_friends(self):
        c = appsettings.load(); self.f_name.setText(c.get("sync_name", "")); self.f_clanm.setChecked(c.get("clan_marken", False))
        for art, an, code in (("team", "sync_aktiv", "sync_code"), ("clan", "clan_aktiv", "clan_code")):
            getattr(self, f"f_{art}_on").setChecked(c.get(an, False)); getattr(self, f"f_{art}_code").setText(c.get(code, ""))
        self._f_sig = None; self._friends_live()

    def _friends_live(self):
        """Status und Mitspieler laufend nachfuehren (Eingaben bleiben unberuehrt)."""
        if not self.isVisible() and getattr(self, "_f_sig", None): return
        s = getattr(self.engine, "sync", None); fr = dict(getattr(self.engine, "friends", {}) or {})
        self.f_team_status.setText(s.status if s else "–"); self.f_clan_status.setText(s.clan_status if s else "–")
        from engine import vor
        stand = {n: "● online" if e.get("online") else "zuletzt " + vor(time.time() - e.get("zeit", 0)) for n, e in fr.items()}
        sig = repr([(n, stand[n], e.get("sets"), e.get("gemeinsam"), e.get("bedarf")) for n, e in fr.items()])
        if sig == getattr(self, "_f_sig", None): return
        self._f_sig = sig; self.f_tree.clear(); wahl = appsettings.load().get("team_gemeinsam") or {}
        for name, e in sorted(fr.items(), key=lambda x: ({"team": 0, "alt": 1}.get(x[1].get("art"), 2), not x[1].get("online"), x[0])):
            art = {"team": "Team", "clan": "Clan", "alt": "Team, alte Version – bitte aktualisieren"}[e.get("art", "alt")]
            top = QTreeWidgetItem([f"{name}  ·  {art}", stand[name], ""]); self.f_tree.addTopLevelItem(top)
            if e.get("online"): top.setForeground(1, QBrush(QColor(120, 220, 60)))
            if e.get("art") == "team":
                cb = QComboBox(); auto = "automatisch: " + ("ja" if e.get("gemeinsam") else "noch nicht"); cb.addItems([auto, "ja, gemeinsam", "nein, getrennt"]); v = wahl.get(e["wer"]); cb.setCurrentIndex(0 if v is None else 1 if v else 2)
                cb.setToolTip("Automatisch: sobald ihr in einer Party seid oder dasselbe Lager geöffnet habt.\nGetrennt: Seine Lager siehst du weiterhin unter F10, sie zählen aber nicht zu deinem Bestand.")
                cb.currentIndexChanged.connect(lambda i, w=e["wer"]: self._gemeinsam(w, i)); self.f_tree.setItemWidget(top, 2, cb)
            for st in e.get("sets") or []: top.addChild(QTreeWidgetItem([st.get("name", "?"), f"{sum(st.get('offen', {}).values())} Teile offen", ""]))
            if e.get("art") == "team" and e.get("gleicher_tisch"): top.addChild(QTreeWidgetItem(["nutzt denselben Sammeltisch wie du", "", ""]))

    def _gemeinsam(self, wer, i):
        c = appsettings.load(); g = dict(c.get("team_gemeinsam") or {})
        if i == 0: g.pop(wer, None)
        else: g[wer] = i == 1
        c["team_gemeinsam"] = g; appsettings.save(c)
        with self.lock: self.engine.cfg = c; self.engine.state_nr += 1
        if getattr(self.engine, "sync", None): self.engine.sync.jetzt()

    # ---------------- gemeinsam ----------------
    def refresh(self):
        with self.lock:
            self._fill_sets(); self._fill_rules(); self._fill_stock(); self._fill_log(); self._fill_general(); self._fill_friends(); self._fill_grow()

    def apply(self):
        with self.lock:
            self._read_sets(); self._read_rules(); self._read_stock()
            self.engine.rules.save(); self.engine.storage.save(); self.engine._leeren()
        self._read_general(); vorher = appsettings.load(); self._save_friends(); nachher = appsettings.load()
        for art, an, code in (("team", "sync_aktiv", "sync_code"), ("clan", "clan_aktiv", "clan_code")):
            if nachher.get(an) and (vorher.get(an), vorher.get(code)) != (True, nachher.get(code)): self._testen(art)
        c = appsettings.load(); c["grow_anzeige"] = self.gr_show.isChecked(); c["taste_grow"] = self.gr_key.text().strip().upper()
        c["telegram_token"] = self.tg_token.text().strip(); c["telegram_chat"] = self.tg_chat.text().strip()
        c["telegram_ernte"] = self.tg_ernte.isChecked(); c["telegram_tisch"] = self.tg_tisch.isChecked(); c["telegram_fehler"] = self.tg_fehler.isChecked()
        appsettings.save(c)
        if getattr(self.engine, "sync", None): self.engine.sync.jetzt()
        if self.on_apply: self.on_apply()
        self.refresh()
        self.set_opacity(appsettings.load().get("menue_deckkraft", 88) / 100); self.notify("✓ Gespeichert")
