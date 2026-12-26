"""Bestands-Uebersicht fuer den Zweitbildschirm: welche Items liegen in welchem Lager (live)."""
import time
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QColor, QBrush, QFont
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QComboBox, QCheckBox, QListView, QSplitter)
import appsettings
from theme import GameWindow
from settings_ui import item_icon, FARB_QT

TYP_NAME = {"lager": "Lager", "fahrzeug": "Fahrzeug", "hehler": "Hehler", "fremd": "Fremd", "neu": "neu", "tasche": "Tasche"}
ALLE = "__alle__"


def money(v): return f"${v:,}".replace(",", ".")


class Dashboard(GameWindow):
    def __init__(self, engine, lock):
        super().__init__("Bestand", opacity=1.0)
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.engine, self.lock = engine, lock; self.cat = engine.catalog; self._sig = None
        self.setWindowTitle("RobRun – Bestand"); self.resize(1200, 800)
        g = appsettings.load().get("bestand_fenster")
        if g: self.setGeometry(*g)

        # Grow Room: grosser Timer oben
        self.grow_lbl = QLabel(); self.grow_lbl.setTextFormat(Qt.RichText)
        self.grow_lbl.setStyleSheet("QLabel { background: rgba(0,0,0,0.30); border: 1px solid rgba(255,255,255,0.07); border-radius: 10px; padding: 8px 14px; }")
        self.grow_lbl.setMinimumHeight(58); self.body.addWidget(self.grow_lbl)
        split = QSplitter(Qt.Horizontal); self.body.addWidget(split, 1)
        # links: Lagerliste
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0)
        h = QLabel("Lager"); h.setObjectName("h2"); lv.addWidget(h)
        self.only_own = QCheckBox("nur eigene (Lager, Fahrzeug, Tasche)"); self.only_own.setChecked(True); self.only_own.toggled.connect(self.refresh)
        lv.addWidget(self.only_own)
        self.clist = QListWidget(); self.clist.setIconSize(QSize(18, 18)); self.clist.currentItemChanged.connect(lambda *_: self.fill_items())
        self.clist.setStyleSheet("QListWidget::item { padding: 8px 6px; border-radius: 6px; } "
                                 "QListWidget::item:selected { background: rgba(200,240,60,0.85); color: #111; }")
        lv.addWidget(self.clist, 1); split.addWidget(left)
        # rechts: Inhalt
        right = QWidget(); rv = QVBoxLayout(right); rv.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout(); self.head = QLabel(); self.head.setObjectName("h2"); top.addWidget(self.head, 1)
        self.sort = QComboBox(); self.sort.addItems(["Sortierung: Wert", "Sortierung: Name", "Sortierung: Anzahl", "Sortierung: Seltenheit"])
        self.sort.currentIndexChanged.connect(self.fill_items); top.addWidget(self.sort)
        self.search = QLineEdit(); self.search.setPlaceholderText("Item suchen …"); self.search.textChanged.connect(self.fill_items)
        self.search.setMaximumWidth(260); top.addWidget(self.search); rv.addLayout(top)
        self.info = QLabel(); self.info.setObjectName("hint"); rv.addWidget(self.info)
        self.tiles = QListWidget(); self.tiles.setViewMode(QListView.IconMode); self.tiles.setResizeMode(QListView.Adjust)
        self.tiles.setIconSize(QSize(64, 64)); self.tiles.setGridSize(QSize(150, 128)); self.tiles.setMovement(QListView.Static)
        self.tiles.setWordWrap(True); self.tiles.setSpacing(4); self.tiles.setSelectionMode(QListWidget.NoSelection)
        self.tiles.setStyleSheet("QListWidget { background: rgba(0,0,0,0.25); } QListWidget::item { border-radius: 8px; padding: 4px; }")
        rv.addWidget(self.tiles, 1)
        legend = QLabel("<span style='color:#3EDE5C'>■</span> braucht der Sammeltisch &nbsp; "
                        "<span style='color:#78B9FF'>■</span> behalten (Sammlung) &nbsp; <span style='color:#AC80FF'>■</span> ein Freund braucht es &nbsp; "
                        "<span style='color:#FFA81E'>■</span> zu viel &nbsp; <span style='color:#FF5A6E'>■</span> verkaufen &nbsp; <span style='color:#8A9098'>■</span> wegwerfen &nbsp; <span style='color:#D8D8D8'>■</span> sonstige")
        legend.setObjectName("hint"); rv.addWidget(legend)
        split.addWidget(right); split.setSizes([300, 900])

        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(1000)
        self.refresh()

    # ---------------------------------------------------------------------------------------
    def name(self, k):
        m = self.cat.get(k); return (m.get("name_de") or m["name"]) if m else k

    def grow_text(self):
        import grow as _g
        g = self.engine.grow; st = g.status(); parts = []
        if not st:
            parts.append("<span style='color:#9a9a9a;font-size:15px'>🌿 Grow Room – kein Timer aktiv. Startet automatisch, sobald du erntest "
                         "(Harvest Packages in der Tasche).</span>")
        elif st["alle_bereit"]:
            parts.append("<span style='color:#C8F03C;font-size:22px;font-weight:bold'>🌿 ERNTE BEREIT</span>")
        else:
            col = "#C8F03C" if st["bereit"] else "#f0f0f0"
            t = _g.fmt(st["rest_erster"] if not st["bereit"] else st["rest_alle"])
            sub = "bis alle Tische reif sind" if st["bereit"] else ("bis zur Ernte" if st["zyklus_min"] == st["zyklus_max"] else "bis der erste Tisch reif ist")
            fertig = time.strftime("%H:%M", time.localtime(st["bereit_um"]))
            parts.append(f"<span style='color:{col};font-size:22px;font-weight:bold'>🌿 {t}</span> "
                         f"<span style='color:#9a9a9a;font-size:14px'>&nbsp;{sub} · fertig um {fertig} Uhr</span>")
        for n, e in sorted((self.engine.friends or {}).items()):
            gi = e.get("grow")
            if gi:
                rest = gi["bereit_um"] - time.time()
                parts.append(f"<span style='color:#00C8FF;font-size:14px'>&nbsp;&nbsp;·&nbsp;&nbsp;{n}: "
                             + ("Ernte bereit" if rest <= 0 else _g.fmt(rest)) + "</span>")
        return "".join(parts)

    def refresh(self):
        """Live: alle 1 s pruefen, ob sich am Bestand etwas geaendert hat (nur dann neu zeichnen)."""
        if not self.isVisible(): return
        try: self._refresh()
        except Exception:
            import traceback, pathlib
            try: open(pathlib.Path(__file__).resolve().parent.parent / "data" / "fehler.log", "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S Bestand: ") + traceback.format_exc() + "\n")
            except Exception: pass

    def showEvent(self, e):
        super().showEvent(e); self._sig = None; QTimer.singleShot(0, self.refresh)

    def _refresh(self):
        try: self.grow_lbl.setText(self.grow_text())
        except Exception: pass
        with self.lock:
            st = {k: dict(v) for k, v in self.engine.storage.state["container"].items()}
            opened = set(getattr(self.engine, "open_containers", set()) or set())
            need = self.engine.rules.need()
            fehlt = self.engine.fehlt_in_sammlungen(); weg = self.engine.kann_weg(); self.hoch = self.engine.rules.hoechstbedarf()
            friends = dict(getattr(self.engine, "friends", {}) or {})
        sig = (repr(sorted((n, e.get("zeit")) for n, e in friends.items())), repr(sorted((k, v.get("name"), v.get("typ"), tuple(sorted(v.get("items", {}).items()))) for k, v in st.items())),
               tuple(sorted(opened)), self.only_own.isChecked())
        if sig == self._sig: return
        self._sig = sig; self.state, self.opened, self.need, self.friends = st, opened, need, friends
        self.fehlt = fehlt; self.weg = weg
        self.fneed = {}
        for n, e in friends.items():
            for i, c in (e.get("bedarf") or {}).items(): self.fneed.setdefault(i, []).append((n, c))
        cur = self.clist.currentItem().data(Qt.UserRole) if self.clist.currentItem() else ALLE
        self.clist.blockSignals(True); self.clist.clear()
        rows = [(ALLE, None), ("fehlt", {"text": f"❗  Fehlt in Sammlungen\n{len(fehlt)} Items, von denen du noch keins hast"}),
                ("weg", {"text": f"Verkaufen & Wegwerfen\n{sum(e[0] for e in weg.values())} Items ohne Nutzen für Sammlungen"})] + sorted(((k, v) for k, v in st.items()
                                        if not self.only_own.isChecked() or k == "tasche" or v.get("typ") in ("lager", "fahrzeug")),
                                       key=lambda kv: (kv[0] != "tasche", kv[1].get("name", "")))
        for n, e in sorted(friends.items()):
            rows.append((f"fb:{n}", {"text": f"👥  {n} braucht\n{len(e.get('bedarf') or {})} Sorten offen · Stand {time.strftime('%H:%M', time.localtime(e.get('zeit', 0)))}"}))
            rows.append((f"fh:{n}", {"text": f"👥  {n} hat\n{sum((e.get('bestand') or {}).values())} Items in Lagern & Tasche"}))
        sel = 0
        for i, (k, v) in enumerate(rows):
            if k in ("fehlt", "weg") or k.startswith(("fb:", "fh:")):
                it = QListWidgetItem(v["text"]); it.setData(Qt.UserRole, k); it.setForeground(QBrush(QColor(120, 190, 255) if k == "fehlt" else QColor(255, 120, 100) if k == "weg" else QColor(0, 200, 255)))
                self.clist.addItem(it)
                if k == cur: sel = i
                continue
            if k == ALLE:
                tot = sum(sum(c.get("items", {}).values()) for kk, c in st.items() if kk == "tasche" or c.get("typ") in ("lager", "fahrzeug"))
                text = f"Alle eigenen Lager  ·  {tot} Items"
            else:
                num = k.split("-")[-1] if k.startswith("behaelter-") else ""
                val = sum((self.cat.get(i, {}).get("value") or 0) * n for i, n in v.get("items", {}).items())
                text = (f"{'#' + num + '  ' if num else ''}{v.get('name', k)}\n{TYP_NAME.get(v.get('typ') or ('tasche' if k == 'tasche' else 'neu'))}"
                        f" · {sum(v.get('items', {}).values())} Items · {money(val)}" + (f" · {v['zuletzt'][11:]}" if v.get("zuletzt") else ""))
            it = QListWidgetItem(("●  " if k in opened else "") + text); it.setData(Qt.UserRole, k)
            if k in opened: it.setForeground(QBrush(QColor(200, 240, 60)))
            self.clist.addItem(it)
            if k == cur: sel = i
        # gerade geoeffnetes Lager automatisch zeigen
        auto = next((i for i, (k, _) in enumerate(rows) if k in opened and k != "tasche"), None)
        self.clist.setCurrentRow(auto if auto is not None else sel); self.clist.blockSignals(False)
        self.fill_items()

    def fill_items(self):
        if not hasattr(self, "state"): return
        cur = self.clist.currentItem().data(Qt.UserRole) if self.clist.currentItem() else ALLE
        where = {}
        if cur == ALLE:
            items = {}
            for k, c in self.state.items():
                if k == "tasche" or c.get("typ") in ("lager", "fahrzeug"):
                    for i, n in c.get("items", {}).items():
                        items[i] = items.get(i, 0) + n; where.setdefault(i, []).append(f"{c.get('name', k)}: {n}")
            title = "Alle eigenen Lager"
        elif cur == "fehlt":
            items = {r["id"]: 0 for r in self.fehlt}; title = "Fehlt in Sammlungen – davon hast du noch keins"
            with self.lock:
                for r in self.fehlt:
                    fo = self.engine.fundorte.text(r["id"])
                    if fo: where.setdefault(r["id"], []).append(fo.replace("📍 ", ""))
        elif cur == "weg":
            items = {i: e[0] for i, e in self.weg.items()}; title = "Verkaufen & Wegwerfen"
            for k, c in self.state.items():
                if k == "tasche" or c.get("typ") in ("lager", "fahrzeug"):
                    for i, n in c.get("items", {}).items():
                        if i in items: where.setdefault(i, []).append(f"{c.get('name', k)}: {n}")
        elif cur.startswith(("fb:", "fh:")):
            e = self.friends.get(cur[3:], {})
            items = dict(e.get("bedarf" if cur.startswith("fb:") else "bestand") or {})
            title = cur[3:] + (" braucht für Sammlungen" if cur.startswith("fb:") else " hat")
            for s_ in e.get("sets") or []:
                for i in s_.get("offen", {}): where.setdefault(i, []).append(s_.get("name", "?"))
        else:
            c = self.state.get(cur, {}); items = dict(c.get("items", {})); title = c.get("name", cur)
        q = self.search.text().lower()
        if q: items = {k: v for k, v in items.items() if q in self.name(k).lower() or q in self.cat.get(k, {}).get("name", "").lower()}
        rar = {"rot": 0, "gold": 1, "lila": 2, "gruen": 3, "grau": 4}
        keyf = [lambda kv: -(self.cat.get(kv[0], {}).get("value") or 0) * kv[1], lambda kv: self.name(kv[0]).lower(),
                lambda kv: -kv[1], lambda kv: (rar.get(self.cat.get(kv[0], {}).get("farbe"), 9), self.name(kv[0]).lower())][self.sort.currentIndex()]
        self.tiles.clear(); total = 0; needed = 0
        if cur.startswith("fb:"):   # was ich habe, zuerst
            own = {}
            for kk, c in self.state.items():
                if kk == "tasche" or c.get("typ") in ("lager", "fahrzeug"):
                    for i, n in c.get("items", {}).items(): own[i] = own.get(i, 0) + n
            base = keyf; keyf = lambda kv: (not own.get(kv[0]), base(kv))
        for k, n in sorted(items.items(), key=keyf):
            m = self.cat.get(k, {}); total += (m.get("value") or 0) * n
            it = QListWidgetItem(item_icon(m.get("icon", ""), 64), self.name(k) if cur == "fehlt" else f"{n}×  {self.name(k)}")
            nd = self.need.get(k, 0); fr = self.fneed.get(k)
            mine = sum(c.get("items", {}).get(k, 0) for kk, c in self.state.items() if kk == "tasche" or c.get("typ") in ("lager", "fahrzeug"))
            if cur == "fehlt":
                nd = 0; it.setForeground(QBrush(FARB_QT.get(m.get("farbe"), QColor(200, 200, 200)).lighter(110)))
            elif cur.startswith("fb:"):
                nd = 0
                if mine:
                    needed += 1; it.setForeground(QBrush(QColor(0, 200, 255))); it.setBackground(QBrush(QColor(0, 200, 255, 30)))
                else: it.setForeground(QBrush(QColor(170, 170, 170)))
            elif nd:
                needed += 1
                it.setForeground(QBrush(QColor(62, 222, 92))); it.setBackground(QBrush(QColor(62, 222, 92, 28)))
            elif fr and not cur.startswith("fh:"):
                it.setForeground(QBrush(QColor(172, 128, 255)))
            elif k in self.weg:         # gleiche Farben wie die Schilder im Spiel
                it.setForeground(QBrush({"zu": QColor(255, 168, 30), "verkaufen": QColor(255, 90, 110)}.get(self.weg[k][2], QColor(138, 144, 152))))
            elif k in self.hoch: it.setForeground(QBrush(QColor(120, 185, 255)))
            else: it.setForeground(QBrush(QColor(216, 216, 216)))
            tip = [self.name(k), f"Wert: {money(m.get('value') or 0)}"] if cur == "fehlt" else [self.name(k), f"Anzahl: {n}", f"Wert: {money((m.get('value') or 0) * n)}"]
            if cur == "weg": tip.append("Warum: " + self.weg[k][1])
            if nd: tip.append(f"Noch für Sammlungen gebraucht: {nd}")
            if fr: tip.append("Freunde brauchen: " + ", ".join(f"{n} {c}" for n, c in fr))
            if cur.startswith(("fb:", "fh:")): tip.append(f"Du hast: {mine}")
            if where.get(k): tip.append(("Fundort: " if cur == "fehlt" else "Für Sammlung: " if cur.startswith("fb:") else "Wo: ") + ", ".join(where[k]))
            it.setToolTip("\n".join(tip)); it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.tiles.addItem(it)
        self.head.setText(title)
        if cur == "fehlt":
            self.info.setText(f"{len(items)} Sammlungs-Items fehlen dir komplett · Maus drauf = Fundort (lädt im Hintergrund)")
        elif cur == "weg":
            self.info.setText(f"{len(items)} Sorten · {sum(items.values())} Items · Wert {money(total)} · braucht keine Sammlung (Teures lieber verkaufen) · Maus drauf = wo es liegt")
        elif cur.startswith("fb:"):
            self.info.setText(f"{len(items)} Sorten offen · {needed} davon hast du in deinen Lagern (blau)")
        else:
            self.info.setText(f"{len(items)} Sorten · {sum(items.values())} Items · Wert {money(total)} · {needed} Sorten werden für Sammlungen gebraucht")

    def closeEvent(self, e):
        c = appsettings.load(); g = self.geometry(); c["bestand_fenster"] = [g.x(), g.y(), g.width(), g.height()]; appsettings.save(c)
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape: self.close()
        else: super().keyPressEvent(e)
