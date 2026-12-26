"""Bestands-Uebersicht fuer den Zweitbildschirm: welche Items liegen in welchem Lager (live)."""
import time
from PySide6.QtCore import Qt, QSize, QTimer, QRectF, QPointF
from PySide6.QtGui import QColor, QBrush, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QComboBox, QCheckBox, QListView, QSplitter, QPushButton, QScrollArea, QStackedWidget)
import appsettings, marken
from engine import vor
from theme import GameWindow
from settings_ui import item_icon, FARB_QT

VIOLETT = marken.MARKEN["kumpel"][0]
TYP_NAME = {"team": "nur Ansicht", "lager": "Lager", "fahrzeug": "Fahrzeug", "hehler": "Hehler", "fremd": "Fremd", "neu": "neu", "tasche": "Tasche"}
ALLE = "__alle__"


def stueck(items): return sum(n for i, n in items.items() if i != "cash")          # Bargeld zaehlt nicht als Stueckzahl
def money(v): return f"${v:,}".replace(",", ".")


class Plan(QWidget):
    """Lagerplan: so liegt es im Spiel – auch wenn du das Lager selbst noch nie geoeffnet hast."""
    GRUND = {"gruen": (38, 78, 34), "lila": (84, 44, 104), "gold": (128, 100, 20), "rot": (120, 34, 30), "grau": (58, 58, 58)}

    def __init__(self, groesse):
        super().__init__(); self.groesse = groesse; self.z = {}; self.neu = {}; self.cat = {}; self.marke = {}; self.spalten, self.reihen = 6, 9; self._pm = {}; self.setMouseTracking(True); self.tip = None

    def zeigen(self, z, cat, marke, neu=None, tip=None):
        self.z = {tuple(map(int, k.split(","))): v for k, v in z.items()}; self.cat, self.marke, self.neu, self.tip = cat, marke, neu or {}, tip
        self.spalten = max([6] + [c + self.groesse(v[0])[0] for (r, c), v in self.z.items()]); self.reihen = max([9] + [r + self.groesse(v[0])[1] for (r, c), v in self.z.items()])
        self.updateGeometry(); self.setMinimumHeight(int(self.reihen * 44)); self.update()

    def _mass(self):
        s = max(28, min(92, self.width() / (self.spalten + 0.2), (self.parent().height() if self.parent() else 700) / 9.2)); return s, max(4, (self.width() - s * self.spalten) / 2)

    def resizeEvent(self, e): s, _ = self._mass(); self.setMinimumHeight(int(s * self.reihen + 8)); super().resizeEvent(e)

    def _bild(self, iid, s):
        k = (iid, int(s))
        if k not in self._pm:
            ic = item_icon((self.cat.get(iid) or {}).get("icon", ""), 128); g = self.groesse(iid); pm = ic.pixmap(QSize(256, 256))
            self._pm[k] = pm.scaled(int(g[0] * s * .84), int(g[1] * s * .84), Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
            if len(self._pm) > 600: self._pm = {k: self._pm[k]}
        return self._pm[k]

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform); s, x0 = self._mass(); g = max(2, s * .03)
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 255, 255, 10))
        for r in range(self.reihen):
            for c in range(self.spalten): p.drawRoundedRect(QRectF(x0 + c * s + g / 2, 4 + r * s + g / 2, s - g, s - g), 4, 4)
        for (r, c), (iid, n) in self.z.items():
            w, h = self.groesse(iid)
            while w > 1 and any((r + a, c + w - 1) in self.z for a in range(h)): w -= 1             # manche Items sind im Spiel schmaler als ihr Symbol
            b = QRectF(x0 + c * s + g / 2, 4 + r * s + g / 2, w * s - g, h * s - g); f = QColor(*self.GRUND.get((self.cat.get(iid) or {}).get("farbe"), (58, 58, 58)))
            v = QLinearGradient(b.topLeft(), b.bottomLeft()); v.setColorAt(0, f.darker(160)); v.setColorAt(1, f.lighter(118)); p.setPen(Qt.NoPen); p.setBrush(v); p.drawRoundedRect(b, 4, 4)
            pm = self._bild(iid, s)
            if not pm.isNull(): p.drawPixmap(QPointF(b.center().x() - pm.width() / 2, b.center().y() - pm.height() / 2), pm)
            m = self.marke.get(iid)
            if m: p.setPen(QPen(m, 2)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(b.adjusted(1, 1, -1, -1), 4, 4)
            if n > 1:
                t = money(n) if iid == "cash" else str(n); q = QFont("Bahnschrift"); q.setPixelSize(max(10, int(s * .19))); q.setBold(True); p.setFont(q)
                p.setPen(QColor(0, 0, 0, 200)); p.drawText(b.adjusted(0, 0, -s * .05 + 1, -s * .03 + 1), Qt.AlignRight | Qt.AlignBottom, t); p.setPen(QColor(250, 250, 250)); p.drawText(b.adjusted(0, 0, -s * .05, -s * .03), Qt.AlignRight | Qt.AlignBottom, t)
            if iid in self.neu:          # seit deinem letzten Besuch dazugekommen
                d = s * .2; p.setPen(Qt.NoPen); p.setBrush(VIOLETT); p.drawEllipse(QRectF(b.left() + s * .06, b.top() + s * .06, d, d))
        p.end()

    def mouseMoveEvent(self, e):
        s, x0 = self._mass(); c, r = int((e.position().x() - x0) // s), int((e.position().y() - 4) // s); t = ""
        for (r0, c0), (iid, n) in self.z.items():
            w, h = self.groesse(iid)
            if r0 <= r < r0 + h and c0 <= c < c0 + w: t = self.tip(iid, n) if self.tip else iid
        self.setToolTip(t)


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
        self.only_own = QCheckBox("nur eigene und Team (keine fremden)"); self.only_own.setChecked(True); self.only_own.toggled.connect(self.refresh)
        lv.addWidget(self.only_own)
        self.clist = QListWidget(); self.clist.setIconSize(QSize(18, 18)); self.clist.currentItemChanged.connect(lambda *_: self.fill_items())
        self.clist.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.clist.setTextElideMode(Qt.ElideRight)
        self.clist.setStyleSheet("QListWidget::item { padding: 8px 6px; border-radius: 6px; } "
                                 "QListWidget::item:selected { background: rgba(200,240,60,0.85); color: #111; }")
        lv.addWidget(self.clist, 1); split.addWidget(left)
        # rechts: Inhalt
        right = QWidget(); rv = QVBoxLayout(right); rv.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout(); self.head = QLabel(); self.head.setObjectName("h2"); top.addWidget(self.head, 1)
        self.sort = QComboBox(); self.sort.addItems(["Sortierung: Wert", "Sortierung: Name", "Sortierung: Anzahl", "Sortierung: Seltenheit"])
        self.sort.currentIndexChanged.connect(self.fill_items); top.addWidget(self.sort)
        self.b_plan = QPushButton("Lagerplan"); self.b_plan.setCheckable(True); self.b_plan.setChecked(True); self.b_plan.setToolTip("Zeigt, wo im Lager jedes Item liegt"); self.b_plan.toggled.connect(self.fill_items); top.addWidget(self.b_plan)
        self.search = QLineEdit(); self.search.setPlaceholderText("Item suchen …"); self.search.textChanged.connect(self.fill_items)
        self.search.setMaximumWidth(260); top.addWidget(self.search); rv.addLayout(top)
        self.info = QLabel(); self.info.setObjectName("hint"); rv.addWidget(self.info)
        self.tiles = QListWidget(); self.tiles.setViewMode(QListView.IconMode); self.tiles.setResizeMode(QListView.Adjust)
        self.tiles.setIconSize(QSize(64, 64)); self.tiles.setGridSize(QSize(150, 128)); self.tiles.setMovement(QListView.Static)
        self.tiles.setWordWrap(True); self.tiles.setSpacing(4); self.tiles.setSelectionMode(QListWidget.NoSelection)
        self.tiles.setStyleSheet("QListWidget { background: rgba(0,0,0,0.25); } QListWidget::item { border-radius: 8px; padding: 4px; }")
        self.plan = Plan(lambda iid: (engine.db.icons.get(iid) or {}).get("size") or (1, 1)); self.planrolle = QScrollArea(); self.planrolle.setWidget(self.plan); self.planrolle.setWidgetResizable(True)
        self.planrolle.setStyleSheet("QScrollArea { background: rgba(0,0,0,0.25); border: none; border-radius: 8px; } QScrollArea > QWidget > QWidget { background: transparent; }")
        self.verlauf = QListWidget(); self.verlauf.setSelectionMode(QListWidget.NoSelection); self.verlauf.setWordWrap(True)
        self.verlauf.setStyleSheet("QListWidget { background: rgba(0,0,0,0.25); } QListWidget::item { padding: 9px 10px; border-bottom: 1px solid rgba(255,255,255,0.06); }")
        self.stapel = QStackedWidget(); [self.stapel.addWidget(w_) for w_ in (self.tiles, self.planrolle, self.verlauf)]; rv.addWidget(self.stapel, 1)
        legend = QLabel("<span style='color:#3EDE5C'>■</span> braucht der Sammeltisch &nbsp; "
                        "<span style='color:#78B9FF'>■</span> behalten (Sammlung) &nbsp; <span style='color:#AC80FF'>■</span> ein Mitspieler braucht es &nbsp; "
                        "<span style='color:#FFA81E'>■</span> zu viel &nbsp; <span style='color:#FF5A6E'>■</span> verkaufen &nbsp; <span style='color:#8A9098'>■</span> wegwerfen &nbsp; <span style='color:#D8D8D8'>■</span> sonstige")
        legend.setObjectName("hint"); rv.addWidget(legend)
        split.addWidget(right); split.setSizes([330, 900])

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
            friends = dict(getattr(self.engine, "friends", {}) or {}); team = self.engine.team; S = self.engine.storage
            self.verlauf_daten = [dict(e) for e in team.verlauf] if team else []; self.uhr = S.uhr(); self.ich = S.wer
            nr = S.nummern(); self.anz = {k: S.anzeige(k) for k in st}; self.nr = nr
            self.zuletzt = {k: (team.name(c["von"]) if team and c.get("von") else "", c.get("zeit") or 0) for k, c in st.items()}
        self.mit = [n for n, e in friends.items() if e.get("uebrig") is not None]
        sig = (repr(sorted((n, e.get("online"), repr(e.get("bedarf")), repr(e.get("uebrig")), repr(e.get("bestand"))) for n, e in friends.items())), repr(self.anz), len(self.verlauf_daten), repr(self.verlauf_daten[-1:]), int(self.uhr // 60),
               repr([v.get("zellen") for v in st.values()]), repr(sorted((k, v.get("name"), v.get("typ"), tuple(sorted(v.get("items", {}).items()))) for k, v in st.items())),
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
                                        if not self.only_own.isChecked() or k == "tasche" or v.get("typ") in ("lager", "fahrzeug", "team")),
                                       key=lambda kv: (kv[0] != "tasche", kv[1].get("typ") == "team", kv[1].get("typ") == "fahrzeug", self.nr.get(kv[0], 0)))
        kopf = []
        if self.engine.team: kopf.append(("verlauf", {"text": f"Team-Verlauf\n{self._letzter()}"}))
        if self.mit: kopf.append(("tausch", {"text": f"Clan-Tausch\n{len(self.tausch()[0])} kannst du geben · {len(self.tausch()[1])} bekommen"}))
        rows[3:3] = kopf
        for n, e in sorted(friends.items(), key=lambda x: (x[1].get("art") == "clan", not x[1].get("online"), x[0])):
            if e.get("art") == "clan": continue                                  # der Clan steht gesammelt unter Clan-Tausch
            an = "● online" if e.get("online") else "zuletzt " + vor(time.time() - e.get("zeit", 0)); was = "gleicher Sammeltisch wie du" if e.get("gleicher_tisch") else f"{len(e.get('bedarf') or {})} Sorten offen"
            rows.append((f"fb:{n}", {"text": f"{n} braucht\n{was} · {an}"}))
            if e.get("bestand"): rows.append((f"fh:{n}", {"text": f"{n} hat\n{sum(e['bestand'].values())} Items in Lagern & Tasche"}))
            elif e.get("tasche"): rows.append((f"ft:{n}", {"text": f"{n} trägt bei sich\n{sum(e['tasche'].values())} Items für Sammlungen"}))
        sel = 0
        for i, (k, v) in enumerate(rows):
            if k in ("fehlt", "weg", "verlauf", "tausch") or k.startswith(("fb:", "fh:", "ft:")):
                it = QListWidgetItem(v["text"]); it.setData(Qt.UserRole, k); it.setForeground(QBrush(QColor(120, 190, 255) if k == "fehlt" else QColor(255, 120, 100) if k == "weg" else VIOLETT.lighter(115)))
                self.clist.addItem(it)
                if k == cur: sel = i
                continue
            if k == ALLE:
                tot = sum(stueck(c.get("items", {})) for kk, c in st.items() if kk == "tasche" or c.get("typ") in ("lager", "fahrzeug"))
                text = f"Alle Lager zusammen  ·  {tot} Items"
            else:
                val = sum((self.cat.get(i, {}).get("value") or 0) * n for i, n in v.get("items", {}).items())
                wer, z = self.zuletzt.get(k, ("", 0)); name = self.anz.get(k, k); num = f"#{self.nr[k]}  " if k in self.nr and not name.endswith(str(self.nr[k])) and f" {self.nr[k]} (" not in name else ""
                stand = f" · {wer} {vor(self.uhr - z)}" if wer not in ("", "Du") and z else f" · {v['zuletzt'][11:]}" if v.get("zuletzt") else ""
                text = f"{num}{name}\n" + (f"{TYP_NAME['team']} · " if v.get("typ") == "team" else "") + f"{stueck(v.get('items', {}))} Items · {money(val)}{stand}"
            it = QListWidgetItem(("●  " if k in opened else "") + text); it.setData(Qt.UserRole, k)
            if k in opened: it.setForeground(QBrush(QColor(200, 240, 60)))
            elif v and v.get("neu"): it.setText("●  " + it.text()); it.setForeground(QBrush(VIOLETT.lighter(115))); it.setToolTip("Seit deinem letzten Besuch hat ein Mitspieler hier etwas geändert")
            self.clist.addItem(it)
            if k == cur: sel = i
        # gerade geoeffnetes Lager automatisch zeigen
        auto = next((i for i, (k, _) in enumerate(rows) if k in opened and k != "tasche"), None)
        self.clist.setCurrentRow(auto if auto is not None else sel); self.clist.blockSignals(False)
        self.fill_items()

    def fill_items(self):
        if not hasattr(self, "state"): return
        cur = self.clist.currentItem().data(Qt.UserRole) if self.clist.currentItem() else ALLE
        where = {}; self.stapel.setCurrentIndex(0); einzel = cur in self.state and cur != "tasche"; self.b_plan.setVisible(einzel); self.sort.setVisible(cur != "verlauf")
        if cur == "verlauf": self._verlauf(); return
        if cur == "tausch": self._tausch(); return
        if cur == ALLE:
            items = {}
            for k, c in self.state.items():
                if k == "tasche" or c.get("typ") in ("lager", "fahrzeug"):
                    for i, n in c.get("items", {}).items():
                        items[i] = items.get(i, 0) + n; where.setdefault(i, []).append(f"{self.anz.get(k, k)}: {n}")
            title = "Alle Lager zusammen"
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
                        if i in items: where.setdefault(i, []).append(f"{self.anz.get(k, k)}: {n}")
        elif cur.startswith(("fb:", "fh:", "ft:")):
            e = self.friends.get(cur[3:], {})
            items = dict(e.get({"fb:": "bedarf", "fh:": "bestand", "ft:": "tasche"}[cur[:3]]) or {})
            title = cur[3:] + {"fb:": " braucht für Sammlungen", "fh:": " hat", "ft:": " trägt bei sich"}[cur[:3]]
            for s_ in e.get("sets") or []:
                for i in s_.get("offen", {}): where.setdefault(i, []).append(s_.get("name", "?"))
        else:
            c = self.state.get(cur, {}); items = dict(c.get("items", {})); title = self.anz.get(cur, cur)
        q = self.search.text().lower()
        if einzel and self.b_plan.isChecked() and not q and self.state[cur].get("zellen"): self._plan(cur, title); return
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
            if fr: tip.append("Mitspieler brauchen: " + ", ".join(f"{n} {c}" for n, c in fr))
            if cur.startswith(("fb:", "fh:", "ft:")): tip.append(f"Du hast: {mine}")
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

    # ---------- Team & Clan ----------
    def _farbe(self, iid):
        """Rahmenfarbe wie im Spiel-Overlay: gruen Sammeltisch, violett Mitspieler, orange/rot kann weg, blau Sammlung."""
        w = self.weg.get(iid)
        return marken.MARKEN["tisch"][0] if self.need.get(iid) else VIOLETT if self.fneed.get(iid) else marken.MARKEN["zuviel" if w[2] == "zu" else w[2]][0] if w else marken.MARKEN["behalten"][0] if iid in self.hoch else None

    def _plan(self, cid, title):
        c = self.state[cid]; neu = c.get("neu") or {}; wer, z = self.zuletzt.get(cid, ("", 0))
        def tip(iid, n):
            t = [self.name(iid), f"Anzahl: {money(n) if iid == 'cash' else n}", f"Wert: {money((self.cat.get(iid, {}).get('value') or 0) * n)}"]
            if self.need.get(iid): t.append(f"Der Sammeltisch braucht {self.need[iid]}")
            if self.fneed.get(iid): t.append("Mitspieler brauchen: " + ", ".join(f"{a} {b}" for a, b in self.fneed[iid]))
            if iid in self.weg: t.append(self.weg[iid][1])
            return "\n".join(t)
        self.stapel.setCurrentIndex(1); self.plan.zeigen(c["zellen"], self.cat, {i: f for i in c.get("items", {}) for f in [self._farbe(i)] if f}, neu.get("p"), tip); self.head.setText(title)
        info = f"{len(c.get('items', {}))} Sorten · {stueck(c.get('items', {}))} Items" + (f" · zuletzt {'von dir' if wer == 'Du' else wer} ({vor(self.uhr - z)})" if wer and z else "")
        if neu: info += " · seit deinem Besuch: " + ", ".join([f"+{n} {self.name(i)}" for i, n in list(neu.get("p", {}).items())[:4]] + [f"−{n} {self.name(i)}" for i, n in list(neu.get("m", {}).items())[:4]])
        self.info.setText(info)

    def _letzter(self):
        if not self.verlauf_daten: return "noch keine Änderungen"
        e = self.verlauf_daten[-1]; return f"{'Du' if e['w'] == self.ich else e['n']} · {e['o']} · {vor(self.uhr - e['z'])}"

    def _verlauf(self):
        self.stapel.setCurrentIndex(2); self.verlauf.clear(); q = self.search.text().lower(); self.head.setText("Team-Verlauf"); n = 0
        for e in sorted(self.verlauf_daten, key=lambda e: -e["z"]):
            plus, minus = [", ".join(f"{k}× {self.name(i)}" for i, k in sorted(m.items(), key=lambda x: -(self.cat.get(x[0], {}).get("value") or 0) * x[1])) for m in (e["p"], e["m"])]
            text = f"{'Du' if e['w'] == self.ich else e['n']}  ·  {e['o']}  ·  {vor(self.uhr - e['z'])}" + (f"\nhineingelegt: {plus}" if plus else "") + (f"\nherausgenommen: {minus}" if minus else "")
            if q and q not in text.lower(): continue
            it = QListWidgetItem(text); it.setForeground(QBrush(QColor(170, 170, 170) if e["w"] == self.ich else QColor(232, 226, 245))); self.verlauf.addItem(it); n += 1
        self.info.setText(f"Wer hat was hineingelegt oder herausgenommen? {n} Einträge, neueste oben." if n else "Sobald jemand im Team ein gemeinsames Lager ändert, steht es hier.")

    def tausch(self):
        """-> (geben, bekommen): geben = [(item, Stueck, wer, wie viele Teile ihm dann noch fehlen)], bekommen = [(item, wer, Stueck)]"""
        geben, bekommen = [], []; fehlt = {r["id"] for r in self.fehlt} | {k for k, n in self.need.items()}
        for n, e in self.friends.items():
            if e.get("art") == "team" and e.get("gleicher_tisch"): continue
            for i, k in (e.get("bedarf") or {}).items():
                w = self.weg.get(i)
                if w: geben.append((i, min(k, w[0]), n, (e.get("rest") or {}).get(i, 9), bool(e.get("online"))))
            for i, k in (e.get("uebrig") or {}).items():
                if i in fehlt: bekommen.append((i, n, k, bool(e.get("online"))))
        geben.sort(key=lambda x: (not x[4], x[3], -(self.cat.get(x[0], {}).get("value") or 0))); bekommen.sort(key=lambda x: (not x[3], not self.need.get(x[0]), self.name(x[0]))); return geben, bekommen

    def _tausch(self):
        geben, bekommen = self.tausch(); self.tiles.clear(); self.head.setText("Clan-Tausch"); q = self.search.text().lower(); self.stapel.setCurrentIndex(0)
        for i, n, wer, rest, on in geben:
            if q and q not in f"{self.name(i)} {wer}".lower(): continue
            it = QListWidgetItem(item_icon(self.cat.get(i, {}).get("icon", ""), 64), f"GEBEN  {n}× {self.name(i)}\nan {wer}"); it.setForeground(QBrush(VIOLETT.lighter(115))); it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            it.setToolTip(f"{wer} ({'online' if on else 'offline'}) braucht {self.name(i)}." + (" Damit ist seine Sammlung komplett!" if rest == 1 else f" Seiner Sammlung fehlen noch {rest} Teile.") + "\nDu hast mehr davon, als deine Sammlungen brauchen."); self.tiles.addItem(it)
        for i, wer, n, on in bekommen:
            if q and q not in f"{self.name(i)} {wer}".lower(): continue
            it = QListWidgetItem(item_icon(self.cat.get(i, {}).get("icon", ""), 64), f"FRAGEN  {self.name(i)}\nbei {wer}"); it.setForeground(QBrush(marken.MARKEN["tisch"][0] if self.need.get(i) else QColor(120, 190, 255))); it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            it.setToolTip(f"{wer} ({'online' if on else 'offline'}) hat {'mindestens ' if n >= 10 else ''}{n} übrig." + ("\nDein Sammeltisch braucht es gerade." if self.need.get(i) else "\nFehlt dir für eine Sammlung.")); self.tiles.addItem(it)
        self.info.setText(f"{len(geben)} Items kannst du abgeben (violett) · {len(bekommen)} fehlende Items hat jemand übrig (grün = braucht dein Tisch jetzt) · Maus drauf für Details" if geben or bekommen else "Gerade passt nichts zusammen. Sobald jemand etwas übrig hat, das dir fehlt (oder umgekehrt), steht es hier.")

    def closeEvent(self, e):
        c = appsettings.load(); g = self.geometry(); c["bestand_fenster"] = [g.x(), g.y(), g.width(), g.height()]; appsettings.save(c)
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape: self.close()
        else: super().keyPressEvent(e)
