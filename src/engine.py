"""Verarbeitet ein Bildschirmbild: Raster -> Items -> Name/Menge -> Behaelter -> Regeln."""
import hashlib, time, cv2, numpy as np
import place, werte
from detect import find_grids, cell_box
from grid import analyze, has_lupe, gap_share
from oberflaeche import geo, _lime, Anker, NORMAL, PITCH, links_raster
from gedaechtnis import Gedaechtnis, aussehen
from match import IconDB
from digits import DigitReader
from rules import Rules
from storage import Storage, title_signature, hud_name, hud_names, name_text, text_name, footer_name, same_name
from collections_reader import counters_in_grid, read_table_grid
from session import SessionTracker
from learn import LearnStore, load_custom, mitgeliefert
import appsettings


def _fuge(img, xl, y0, y1):
    """Anteil einer senkrechten Linie bei x=xl, der wie eine graue Inventar-Fuge aussieht."""
    if xl < 5 or xl + 8 > img.shape[1]: return 0.0
    P = img[y0:y1, xl - 4:xl + 7].astype(int); band = P[:, 4:7]; lo = P[:, 0][:, None]; hi = P[:, 10][:, None]
    b, gg, r = band[..., 0], band[..., 1], band[..., 2]
    mx = np.maximum(np.maximum(b, gg), r); mn = np.minimum(np.minimum(b, gg), r)
    purple = (gg < b - 4) & (gg < r - 4)
    line = np.maximum(np.abs(band - lo).sum(-1), np.abs(band - hi).sum(-1)) >= 20     # hebt sich ab = echte Linie
    return ((mx - mn <= 30) & ~purple & (mx >= 45) & (mx <= 120) & line).any(1).mean()

def scroll_info(img, g):
    """Scrollbares Lager: heller, schmaler Rollbalken rechts neben dem Raster -> (erste sichtbare Zeile, Zeilen gesamt) oder None."""
    xe = g["xlines"][-1][1]; y0 = g["ylines"][0][0]; y1 = g["ylines"][-1][1]; H = y1 - y0
    reg = img[y0:y1, xe + 2:xe + 16]
    if reg.size == 0 or H < 50: return None
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV); m = (hsv[..., 2] > 140) & (hsv[..., 1] < 50)
    cols = np.where(m.sum(0) > 0.08 * H)[0]
    if len(cols) == 0 or cols.max() - cols.min() > 7: return None
    ys = np.where(m[:, cols.min():cols.max() + 1].any(1))[0]
    if len(ys) == 0: return None
    t0, t1 = ys.min(), ys.max() + 1; laenge = (t1 - t0) / H
    if not 0.08 <= laenge <= 0.97: return None
    gesamt = max(g["rows"], int(round(g["rows"] / laenge)))
    erste = int(round(max(0, t0 - 8) / max(1, H - 16) * gesamt))
    return min(erste, gesamt - g["rows"]), gesamt


def vehicle_tabs(img, g, both=False):
    """Fahrzeug-Fenster: lindgruener Reiter ('KOFFERRAUM') ueber dem Raster. -> Unterkante (both: (Oberkante, Unterkante)) oder None."""
    p = g["pitch"]; x0 = g["xlines"][0][0]; gy0 = g["ylines"][0][0]
    ya = max(0, int(gy0 - 3.2 * p)); reg = img[ya:gy0, x0:int(x0 + 2.6 * p)]
    if reg.size == 0: return None
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    lime = (hsv[..., 0] >= 28) & (hsv[..., 0] <= 45) & (hsv[..., 1] > 150) & (hsv[..., 2] > 180)
    rows = np.where(lime.mean(1) > 0.45)[0]
    if len(rows) < 0.25 * p: return None
    # nur der unterste zusammenhaengende Reiter-Block
    bot = rows.max(); top = bot
    while top - 1 in set(rows.tolist()) or (top - 2 in set(rows.tolist())): top -= 1
    return (ya + int(top), ya + int(bot)) if both else ya + int(bot)

RAR_F = {"Common": "grau", "Uncommon": "gruen", "Epic": "lila", "Legendary": "gold", "Exotic": "rot"}

import pathlib
import learn as _learn, marken
from marken import MARKEN
ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent

def vor(sek):
    """'gerade eben', 'vor 4 min', 'vor 2 h', 'vor 3 Tagen'"""
    m = int(max(0, sek) // 60)
    return "gerade eben" if m < 1 else f"vor {m} min" if m < 60 else f"vor {m // 60} h" if m < 48 * 60 else f"vor {m // 1440} Tagen"

class Engine:
    def __init__(self):
        self.team = self.clan = self.sync = None; self.sichtbar = lambda: False          # setzen Sync und App
        self.events = []; self.friends = {}; self.vorschlag = {}; self.sticky = {}
        from grow import Grow
        self.grow = Grow()
        from tischtimer import TischTimer
        self.ttimer = TischTimer()
        from fundorte import Fundorte
        self.fundorte = Fundorte({}, log=lambda m: self.events.append(m))     # Katalog wird unten nachgereicht
        self.db = IconDB(); self.digits = DigitReader(); self.rules = Rules(); self.storage = Storage()
        self.catalog = {k: dict(v["item"], farbe=v["farbe"]) for k, v in self.db.icons.items()}
        for c in mitgeliefert()["items"] + load_custom(): self.catalog[c["id"]] = c
        self.learned = LearnStore()
        self.grids = []; self.cell_cache = {}; self.dirty = False; self.me = None
        self.fracht = False; self.gruppe = []; self.anker = Anker(); self.offen = None              # Fenster-Anordnung, solange ein Inventar offen ist
        self.gedaechtnis = Gedaechtnis(f"3|{len(self.db.icons)}|{len(self.learned.index)}")
        self._geprueft = {}; self._vorher = {}; self._stand = None; self._unbestaetigt = None; self._tisch_alt = None; self._sprachsuche = 0.0; self.state_nr = 0; self._panel = {}
        self.storage.state.pop("layouts", None)              # frueher gemerkte Raster-Positionen (Ursache versetzter Raster)
        self.values = {k: (v.get("value") or 0) for k, v in self.catalog.items()}
        self.last_frame = None; self.fundorte.catalog = self.catalog; self.preise = werte.Preise(self.catalog, self.fundorte)
        for i in {*self.preise.basis, *self.preise.ungefaehr, *self.preise.gelernt}:
            if not self.values.get(i): self.values[i] = self.preise.preis(i)
        st = self.storage.state
        if not st.get("bargeld_in_dollar"):       # frueher wurde Bargeld als Stueckzahl gezaehlt -> diese Zahlen verwerfen
            for c in st.get("container", {}).values(): c.get("items", {}).pop("cash", None)
            if st.get("session"):
                st["session"]["last_tasche"] = None
            st["bargeld_in_dollar"] = True; self.dirty = True
        if not st.get("session_repariert"):      # einmalig: falsche Millionen-Betraege (Bargeld als Stueckzahl) aus der Statistik nehmen
            for e in (st.get("session") or {}).get("events", []):
                n = (e.get("items") or {}).get("cash", 0); rest = sum((self.values.get(k) or 0) * v for k, v in (e.get("items") or {}).items() if k != "cash")
                if n and e.get("wert", 0) - rest > 1.5 * n + 500: e["items"].pop("cash"); e["wert"] = rest
            st["session_repariert"] = True; self.dirty = True
        self.session = SessionTracker(self.storage, self.catalog, self.values)
        self.cfg = appsettings.load(); self.last_frame = None; self.last_result = None
        import os
        from concurrent.futures import ThreadPoolExecutor
        n = self.cfg.get("cpu_kerne", 0) or max(2, min(4, (os.cpu_count() or 4) // 3))        # wenige Kerne reichen – das Spiel hat Vorrang
        self.workers = n; self.pool = ThreadPoolExecutor(max_workers=n)
        cv2.setNumThreads(1)          # je Thread 1 OpenCV-Kern -> insgesamt n Kerne

    def vorwaermen(self, H=1440, W=0):
        """Beim Start im Hintergrund: Icon-Vergleichstabellen anlegen, damit das erste Oeffnen schon schnell ist."""
        try: self.db.vorwaermen(PITCH * geo((H, W))[0])
        except Exception as e: self.events.append(f"Vorwaermen: {e}")

    # ---- Raster ---------------------------------------------------------------
    @staticmethod
    def grid_valid(img, g):
        """Liegen die senkrechten Fugen noch an derselben Stelle? (beste von drei – einzelne koennen verdeckt sein)"""
        if g["xlines"][-1][1] + 3 > img.shape[1] or g["ylines"][-1][1] > img.shape[0]: return False
        xs = [g["xlines"][i][0] for i in sorted({1, len(g["xlines"]) // 2, len(g["xlines"]) - 2}) if 0 < i < len(g["xlines"]) - 1]
        return max(_fuge(img, x, g["ylines"][0][1], g["ylines"][-1][0]) for x in xs) >= 0.35

    def noch_offen(self, img):
        """Ist das Inventar noch offen? (feste Beschriftungen, < 0.5 ms)"""
        return self.offen is not None and self.anker.zaehlen(img, self.offen) >= 1

    def fingerprint(self, img):
        """Mini-Vorschaubild aller Raster (8 px je Zelle) – zum Erkennen, ob sich etwas geaendert hat."""
        out = []
        for g in self.grids:
            x0, y0, x1, y1 = g["xlines"][0][0], g["ylines"][0][0], g["xlines"][-1][1], g["ylines"][-1][1]
            out.append(cv2.resize(img[y0:y1, x0:x1], (g["cols"] * 8, g["rows"] * 8), interpolation=cv2.INTER_AREA).astype(np.int16))
        box = Anker.links_box(img.shape, self.offen) if self.offen else None
        if box and not any(not g.get("is_bag") for g in self.grids):      # links noch nichts: geht dort ein Fenster auf?
            x0, y0, x1, y1 = box; out.append(cv2.resize(img[y0:y1, x0:x1], (24, 32), interpolation=cv2.INTER_AREA).astype(np.int16))
        return out

    @staticmethod
    def same_fingerprint(a, b, zelle=4.0, punkt=16):
        """Gleich? Entscheidend ist die am staerksten veraenderte ZELLE, nicht der Durchschnitt ueber das ganze Raster –
        sonst geht ein einzelnes verschobenes Item (1/54 der Flaeche) unter."""
        if a is None or b is None or len(a) != len(b): return False
        for x, y in zip(a, b):
            if x.shape != y.shape: return False
            d = np.abs(x - y).max(2)
            if d.max() >= punkt: return False
            h, w = d.shape
            if h % 8 == 0 and w % 8 == 0 and d.reshape(h // 8, 8, w // 8, 8).mean((1, 3)).max() >= zelle: return False
        return True

    def _andere_sprache(self, img, pruefen=True):
        """Titel nicht erkannt, aber ein Inventar koennte offen sein (andere Sprache/Aufloesung/Oberflaechen-Groesse) -> einmessen und Titel lernen."""
        if time.time() - self._sprachsuche < 0.8 or pruefen and not self.anker.esc_sichtbar(img): return None
        self._sprachsuche = time.time()
        if not self.anker.kalibrieren(img): return None
        self.events.append("Inventar eingemessen: " + self.anker.gefunden); return self.anker.finde(img)

    def refresh_grids(self, img, force=False, fast=False):
        """Offenes Inventar lesen: Tasche liegt fest, das linke Fenster (Lager/Kofferraum/Tisch) wird eingepasst.
        Kein Inventar offen -> leere Liste (niemals etwas in der Spielwelt)."""
        lay = self.anker.finde(img) or self._andere_sprache(img); self.offen = lay
        if lay is None: self.grids = []; self._vorher = {}; return self.grids
        if force or self.me is None:
            n = hud_names(img)
            if n: self.me = n[-1]; self.gruppe = n[:-1]          # eigener Name steht unten, darueber die Mitspieler der Gruppe
        alt = {("bag" if g.get("is_bag") else "links"): g for g in self.grids}
        bag = Anker.tasche(img.shape, lay); o = alt.get("bag")
        if o and o["xlines"][0] == bag["xlines"][0]: bag = o
        bag.setdefault("is_pouch", False); bag.setdefault("is_table", False)
        neu = links_raster(img, lay); o = alt.get("links")
        # Reiter FRACHT im Fahrzeug: dort liegen verpackte Kisten, keine Items -> nichts erkennen, nichts buchen, Kofferraum-Inhalt behalten
        self.fracht = neu is not None and self._ist_fracht(img, neu)
        if self.fracht: links = None
        elif neu is None:
            links = o if o is not None and self.grid_valid(img, o) else None       # z. B. kurz vom Info-Fenster verdeckt
        elif o and self._gleich(o, neu):
            links = o
            if o.get("owner") is None and not o.get("is_table"):
                fn = footer_name(img, o)
                if fn: o["owner"], o["owner_pos"], o["besitzer"] = self._besitzer(fn), fn.get("pos"), name_text(fn); o.pop("cid", None)
        else:
            links = self._einordnen(img, neu)
            # gleiches Fenster, nur Zeilen anders erkannt/gescrollt -> Zuordnung behalten
            if o and o.get("cid") and all(o.get(k) == links.get(k) for k in ("fahrzeug", "is_table")) and abs(o["xlines"][0][0] - links["xlines"][0][0]) <= 3: links["cid"] = o["cid"]
        self.grids = ([links] if links else []) + [bag]
        return self.grids

    @staticmethod
    def _gleich(a, b):
        return a["rows"] == b["rows"] and abs(a["xlines"][0][0] - b["xlines"][0][0]) <= 3 and abs(a["ylines"][0][0] - b["ylines"][0][0]) <= 3 \
            and bool(a.get("reiter")) == bool(b.get("reiter"))

    @staticmethod
    def _ist_fracht(img, g):
        """Ist im Fahrzeugfenster der zweite Reiter (FRACHT) aktiv? Der aktive Reiter ist leuchtend gruen."""
        s, mitte, _ = geo(img.shape); x0, y0, p = g["xlines"][0][0], g["ylines"][0][0], g["pitch"]
        if not g.get("reiter") or (x0 - (mitte - 478 * s)) / s >= 5.4: return False      # kein Fahrzeug bzw. Sammeltisch
        l = _lime(img[max(0, int(y0 - 1.1 * p)):y0, x0:g["xlines"][-1][1]]).sum(0).astype(np.float64)
        return bool(l.sum() > 0 and (l * np.arange(len(l))).sum() / l.sum() > 2.1 * p)

    def _besitzer(self, fn):
        """True = meins oder das eines Mitspielers meiner Gruppe (gemeinsame Base), False = fremd, None = kein Name lesbar.
        Mitspieler werden gemerkt, damit ihre Lager auch dazugehoeren, wenn sie gerade offline sind."""
        if fn is None: return None
        if same_name(self.me, fn): self._ich_merken(); return True
        if same_name(text_name(self.storage.state["ich"]) if self.storage.state.get("ich") else None, fn): return True      # Name am Lebensbalken gerade nicht lesbar
        team = self.storage.state.setdefault("team", [])
        if any(same_name(text_name(t), fn) for t in team): return True
        if any(same_name(n, fn) for n in self.gruppe):
            team.append(name_text(fn)); self.dirty = True; self.events.append("Mitspieler erkannt: seine Lager zählen ab jetzt zu eurer Base"); return True
        return False

    def _ich_merken(self):
        """Eigenes Namensbild dauerhaft merken (sicher, weil es am Lebensbalken UND unter einem eigenen Behaelter steht)."""
        if not self.storage.state.get("ich"): self.storage.state["ich"] = name_text(self.me); self.dirty = True

    def _einordnen(self, img, g):
        """Was ist das linke Fenster? Sammeltisch / Kofferraum / Lager – und wem gehoert es?"""
        s, mitte, _ = geo(img.shape); x0, y0, p = g["xlines"][0][0], g["ylines"][0][0], g["pitch"]
        dx = (x0 - (mitte - 478 * s)) / s
        g.update(is_pouch=False, fahrzeug=False, is_table=False)
        if g.get("reiter"):
            if dx >= 5.4: g["is_table"] = True
            else:
                g["fahrzeug"] = True
        fn = footer_name(img, g); g["besitzer"] = name_text(fn) if fn else None
        if not g["is_table"]: g["owner"] = self._besitzer(fn); g["owner_pos"] = fn.get("pos") if fn else None
        return g

    # ---- Items ----------------------------------------------------------------
    def _cell_key(self, img, it):
        x0, y0, x1, y1 = it["bbox"]
        small = cv2.resize(img[y0:y1, x0:x1], (12 * it["size"][0], 12 * it["size"][1]), interpolation=cv2.INTER_AREA)
        return hashlib.md5(small.tobytes() + bytes(it["size"])).hexdigest()

    def _hide_cursor(self, img, grids):
        """Mauszeiger ueber dem Inventar herausrechnen (sonst: leere Zelle mit Pfeil = 'Item', Items schlechter erkannt).
        Liefert (Bild, Tooltip-Zone) – in der Zone neben dem Zeiger koennen Items vom Info-Fenster verdeckt sein."""
        cur = getattr(self, "cursor", None)
        if not cur or not grids: return img, None
        x, y = cur; H, W = img.shape[:2]
        p = grids[0]["pitch"]
        inside = any(g["xlines"][0][0] - p <= x <= g["xlines"][-1][1] + p and g["ylines"][0][0] - p <= y <= g["ylines"][-1][1] + p for g in grids)
        if not inside or not (0 <= x < W and 0 <= y < H): return img, None
        x0, y0 = max(0, x - 4), max(0, y - 4); x1, y1 = min(W, x + int(0.024 * H)), min(H, y + int(0.032 * H))
        reg = img[y0:y1, x0:x1]
        hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
        m = ((hsv[..., 2] > 200) & (hsv[..., 1] < 50)).astype(np.uint8)
        if m.sum() >= 15:
            m = cv2.dilate(m, np.ones((5, 5), np.uint8)); neu = cv2.inpaint(reg, m, 3, cv2.INPAINT_TELEA)
            img = img.copy(); img[y0:y1, x0:x1] = neu          # Kopie: das Aufnahme-Bild bleibt unveraendert
        return img, (x - 1.0 * p, y - 4.5 * p, x + 5.5 * p, y + 4.5 * p)

    @staticmethod
    def _spot(g, it):
        return (round(g["xlines"][0][0] / 6), round(g["ylines"][-1][1] / 6), tuple(it["bbox"]))

    @staticmethod
    def _raster_nr(g): return round(g["xlines"][0][0] / 6), round(g["ylines"][-1][1] / 6)

    def _stabil(self, img, g, items):
        """Was schon erkannt wurde und noch genauso aussieht, bleibt stehen – auch wenn die durchscheinende Spielwelt nebenan die
        Zellen-Einteilung kurz durcheinanderbringt. So springt nichts an und aus."""
        alt = self._vorher.get(self._raster_nr(g))
        if not alt: return items
        da = {tuple(i["cells"]): i for i in items}; fest = []; felder = ("farbe", "cells", "bbox", "hintergrund", "size")
        for o in alt:
            neu = da.get(tuple(o["cells"]))
            x0, y0, x1, y1 = o["bbox"]; v = aussehen(img[y0:y1, x0:x1], o["size"])
            if v is not None and v.shape == o["v"].shape and float(v @ o["v"]) >= 0.96:
                if neu is None: fest.append({k: o[k] for k in felder})
            elif self._verdeckt(img, g, o) and time.time() - o.setdefault("seit", time.time()) < 20 \
                    and not any(n["hintergrund"] and set(n["cells"]) & set(o["cells"]) and not self._verdeckt(img, g, n) for n in items):     # nicht: anderes Item liegt jetzt dort
                fest.append(dict({k: o[k] for k in felder}, abgedeckt=o))
        if not fest: return items
        belegt = {c for o in fest for c in o["cells"]}
        return sorted([i for i in items if not belegt & set(i["cells"])] + fest, key=lambda i: (i["cells"][0][1], i["cells"][0][0]))

    @staticmethod
    def _verdeckt(img, g, o):
        """Item nicht mehr zu sehen: wirklich weg – oder liegt ein Info-Fenster (auch nur teilweise) darueber?
        Leere Felder und Items zeigen ringsum ihre Trennfugen (~1.0), unter einem Info-Fenster fehlen sie (hoechstens 0.13)."""
        cs = set(map(tuple, o["cells"])); seiten = {}
        for c, r in cs:
            for k, n in enumerate(((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1))):
                if n not in cs and 0 <= n[0] < g["cols"] and 0 <= n[1] < g["rows"]: seiten.setdefault(k, []).append(gap_share(img, g, *sorted([(c, r), n])))
        schlecht = sum(float(np.mean(w)) < 0.7 for w in seiten.values())
        return schlecht >= 2 or (len(seiten) == 2 and schlecht == 1)

    def _uebernehmen(self, img, g, it, hit, cands, vs, verdeckt=False):
        """Ergebnis einer Erkennung ins Item schreiben und merken."""
        it["id"], it["score"], it["count"] = hit; k = it["_key"]
        if vs: it["vorschlag"] = vs
        if verdeckt: it["verdeckt"] = True; return
        self.vorschlag[k] = vs; ort = self._spot(g, it); old = self.sticky.get(ort)
        if hit[0] is None:
            gleich = old and old["hit"][0] is None and old["v"] is not None and it["_v"] is not None and old["v"].shape == it["_v"].shape and float(old["v"] @ it["_v"]) >= 0.96
            n = old["versuche"] + 1 if gleich else 1
            if n == 3: self._save_unknown(img, it, cands)      # erst wenn es mehrfach nicht klappt
        else: n = 0
        self.cell_cache[k] = hit; self.sticky[ort] = dict(v=it["_v"], hit=hit, vs=vs, versuche=n)

    @staticmethod
    def _near(b, z):
        return not (b[2] < z[0] or b[0] > z[2] or b[3] < z[1] or b[1] > z[3])

    def _save_unknown(self, img, it, cands):
        """Unbekannte Items als Bild ablegen (Diagnose / Lernmodus), max. 60 Dateien."""
        try:
            import pathlib
            d = pathlib.Path(__file__).resolve().parent.parent / "data" / "unbekannt"; d.mkdir(exist_ok=True)
            files = sorted(d.glob("*.png"))
            for f in files[:-59]: f.unlink()
            x0, y0, x1, y1 = it["bbox"]; best = cands[0][1] if cands else "x"
            cv2.imwrite(str(d / f"{time.strftime('%H%M%S')}_{it['farbe']}_{it['size'][0]}x{it['size'][1]}_{best}_{cands[0][0] if cands else 0:.2f}.png"),
                        img[max(0, y0 - 6):y1 + 6, max(0, x0 - 6):x1 + 6])
        except Exception: pass

    def reload(self):
        self.rules.load(); self.cfg = appsettings.load()
        for c in load_custom(): self.catalog[c["id"]] = c; self.values[c["id"]] = c.get("value") or 0
        self._leeren()

    def _leeren(self, gedaechtnis=False):
        """Zwischenspeicher verwerfen (neue Regeln/Icons/Vorlagen)."""
        self.cell_cache.clear(); self.vorschlag.clear(); self.sticky.clear(); self._panel.clear(); self._vorher.clear(); self._tisch_alt = None; self.state_nr += 1
        if gedaechtnis: self.gedaechtnis.stand = f"3|{len(self.db.icons)}|{len(self.learned.index)}"; self.gedaechtnis.leeren()

    def learn(self, item, item_id, frame=None):
        """Ein Item (aus dem Bild, in dem es erkannt wurde) als Vorlage fuer item_id speichern."""
        frame = self.last_frame if frame is None else frame
        x0, y0, x1, y1 = item["bbox"]; self.learned.add(frame[y0:y1, x0:x1].copy(), item["size"], item_id)
        if self.sync: self.sync.gelernt(frame[y0:y1, x0:x1].copy(), item["size"], item_id)
        meta = self.catalog.get(item_id)
        if meta is not None and not meta.get("icon"):          # eigenes Item: gelernten Ausschnitt als Icon nehmen
            from learn import set_custom_icon
            meta["icon"] = "../learned/" + self.learned.index[-1]["file"]; set_custom_icon(item_id, meta["icon"])
        self._leeren(gedaechtnis=True)

    def _hehler(self, result, types):
        """Hehler-Modus: Items im Hehler-Fenster pruefen, Deal schaetzen."""
        hg = [r for r in result["grids"] if types.get(r["container"]) == "hehler"]
        if not hg: return
        bonus = self.cfg.get("hehler_bonus_prozent", 50) / 100
        im_fenster, warn = 0, 0; hoch = self.rules.hoechstbedarf(); bedarf = self.rules.need()
        rest = {i: sum(t[0] for t in o) for i, o in self.wo_liegt().items()}
        for r in hg:
            for it in r["items"]:
                meta = self.catalog.get(it["id"]) if it["id"] else None
                im_fenster += (self.values.get(it["id"], 0) if it["id"] else 0) * it["count"]
                needed = it["id"] and max(hoch.get(it["id"], 0), bedarf.get(it["id"], 0)) > rest.get(it["id"], 0)      # danach haettest du zu wenig fuer eine Sammlung
                keep_rule = meta and self.rules.default_status(meta) == "behalten"
                if meta and not needed and self.rules.ohne_sammlung(meta) == "egal": it["status"] = "egal"; continue      # Ausruestung: kein Rat
                if needed or keep_rule:
                    it["status"], it["info"] = "warnung", "nicht verkaufen!"; warn += 1
                else:
                    it["status"], it["info"], it["teuer"] = "weg", "verkaufen", True
        s = result["summary"]
        s["hehler"] = {"bonus": bonus, "im_fenster": im_fenster, "im_fenster_bonus": int(im_fenster * (1 + bonus)),
                       "vorschlag": s["weg_wert"], "vorschlag_bonus": int(s["weg_wert"] * (1 + bonus)), "warnungen": warn}

    def _table(self, img, g, known):
        try: return self._table_lesen(img, g, known)
        finally: self._tisch_offen = time.time()

    def _table_lesen(self, img, g, known):
        """Sammlungstisch lesen und mit sets.json abgleichen – neu gerechnet nur, wenn sich am Tisch etwas geaendert hat."""
        x0, y0, x1, y1 = g["xlines"][0][0], max(0, int(g["ylines"][0][0] - 1.1 * g["pitch"])), g["xlines"][-1][1], g["ylines"][-1][1]
        bild = cv2.resize(img[y0:y1, x0:x1], None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        alt = self._tisch_alt
        if alt is not None and alt[0].shape == bild.shape and alt[2] == self.state_nr and int(cv2.absdiff(alt[0], bild).max()) < 14:
            return dict(alt[1], items=[dict(i) for i in alt[1]["items"]], grid=g)
        r = self._table_neu(img, g, known); self._tisch_alt = (bild, dict(r, items=[dict(i) for i in r["items"]]), self.state_nr)
        return r

    def _table_neu(self, img, g, known):
        items = analyze(img, g); cs = counters_in_grid(img, g, self.digits)
        coll = read_table_grid(img, g, items, cs, self.db, known, self.learned)
        if coll is None: return dict(grid=g, container=None, items=[], tisch=True)
        key = (coll["tab"], tuple((i["id"], i["have"], i["need"]) for i in coll["items"]))
        if key != getattr(self, "_last_table", None):
            alt = {sid_: dict(pr) for sid_, pr in self.rules.cfg.get("fortschritt", {}).items()}
            gleich = lambda a, b: same_name(text_name(a), text_name(b)); ich = self.storage.state.get("ich")
            fremd = self.rules.tisch_von(g.get("besitzer"), ich or (name_text(self.me) if self.me else None), gleich)
            jetzt = time.time(); live = jetzt - getattr(self, "_tisch_offen", 0) < 6
            self._last_table = key; self._table_res = self.rules.sync_table(coll, fremd)
            if not fremd and coll["tab"] is not None: self.rules.cfg.setdefault("tisch_zeit", {})[str(coll["tab"])] = round(self.storage.uhr(), 1); self.rules.save()
            sid_ = self._table_res[0]
            if sid_ and sid_ in alt and not fremd and (live or not self.storage.wer):      # am Tisch abgegeben (im Team nur, was man selbst live sieht – sonst zoege es jeder ab) -> aus dem Bestand austragen (sonst "hast du noch")
                for iid, n in self.rules.cfg["fortschritt"].get(sid_, {}).items():
                    d = n - alt[sid_].get(iid, 0)
                    if d > 0 and not iid.startswith("unbekannt:"):
                        weg = self.storage.verbraucht(iid, d); self.dirty = True
                        if weg: self.events.append(f"Am Sammeltisch abgegeben: {d}× {iid} – ausgetragen aus " + ", ".join(f"{nm} ({k})" for nm, k in weg))
        sid, st = self._table_res
        for it in coll["items"]:
            meta = self.catalog.get(it["id"]) if it["id"] else None
            it["name"] = (meta.get("name_de") or meta["name"]) if meta else "?"; it["count"] = it["have"]
        return dict(grid=g, container=None, items=coll["items"], tisch=True, set_id=sid, set_status=st, tab=coll["tab"])

    def scroll_bewegung(self, img, ruhe=0.3):
        """Scrollt gerade ein Lager? (Rollbalken bewegt sich oder hat sich vor < ruhe s bewegt) -> Liste der Raster."""
        now = time.time(); st = self.__dict__.setdefault("_scroll", {}); out = []
        for g in self.grids:
            if g.get("is_bag") or g.get("is_table"): continue
            si = scroll_info(img, g)
            if si is None: continue
            key = g["xlines"][0][0]; xe = g["xlines"][-1][1]; y0 = g["ylines"][0][0]; y1 = g["ylines"][-1][1]
            hsv = cv2.cvtColor(img[y0:y1, xe + 2:xe + 16], cv2.COLOR_BGR2HSV); ys = np.where(((hsv[..., 2] > 140) & (hsv[..., 1] < 50)).any(1))[0]
            t0 = int(ys.min()) if len(ys) else -1
            alt = st.get(key)
            if alt is None: st[key] = (t0, 0.0)
            elif abs(alt[0] - t0) > 1: st[key] = (t0, now); out.append(g)
            elif now - alt[1] < ruhe: out.append(g)
        return out

    def vergessen(self):
        """Nach dem Loeschen von Behaeltern: aktuelle Zuordnungen verwerfen, damit neu erkannt wird."""
        for g in self.grids: g.pop("cid", None)
        self._leeren()

    def karten_info(self):
        """Zusammenfassung fuer die Kartenansicht: Wert in der Base, Lager, Sammeltisch, Grow."""
        C = self.storage.state["container"]; nm = lambda k: (self.catalog.get(k, {}).get("name_de") or self.catalog.get(k, {}).get("name") or k)
        lager = [c for k, c in C.items() if k != "tasche" and (c.get("typ") == "lager" or (c.get("eigen") is True and c.get("typ") not in ("fahrzeug", "hehler")))]
        autos = [c for k, c in C.items() if c.get("typ") == "fahrzeug" and c.get("eigen") is not False]
        def wert(cs):
            tot = {}
            for c in cs:
                for k, v in c.get("items", {}).items(): tot[k] = tot.get(k, 0) + v
            return sum(self.values.get(k, 0) * v for k, v in tot.items()), tot
        w_lager, tot = wert(lager); w_auto, _ = wert(autos); w_tasche, _ = wert([C.get("tasche", {})])
        top = sorted(((self.values.get(k, 0) * v, nm(k), v) for k, v in tot.items() if self.values.get(k)), reverse=True)[:4]
        alt = min((c.get("zuletzt") for c in lager if c.get("zuletzt")), default=None)
        tisch = []
        for st, rows in self.rules.tisch_bedarf():
            fehlt = sum(r for _, r, _ in rows); ges = sum(n for _, _, n in rows)
            tisch.append(dict(name=st.get("name", st.get("id")), tab=st.get("tab"), fertig=ges - fehlt, gesamt=ges))
        fehlt_liste = []
        wo = self.wo_liegt()
        for st, rows in self.rules.tisch_bedarf():
            for iid, rest, _ in rows:
                if iid.startswith("unbekannt:") or rest <= 0: continue
                hat = sum(t[0] for t in wo.get(iid, []))
                if hat >= rest: continue
                if any(f[0] == iid for f in fehlt_liste): continue
                fehlt_liste.append((iid, nm(iid), rest - hat, self.fundorte.text(iid)))
        return dict(wert_lager=w_lager, wert_auto=w_auto, wert_tasche=w_tasche, n_lager=len(lager), n_autos=len(autos),
                    n_items=sum(tot.values()), top=top, stand=alt, tisch=tisch, packtisch=self.packtisch_info(),
                    fehlt=fehlt_liste[:5])

    TAB_NAMEN = ("Grün 1", "Grün 2", "Tab 3", "Tab 4")

    def packtisch_info(self):
        """Gespeicherte Zielzeiten fuer 'Sammlung aktualisieren' je Tab -> [dict(tab, name, bereit_um, rest)]."""
        now = time.time(); out = []
        for tab, z in sorted(self.storage.state.get("packtisch", {}).items()):
            if not str(tab).isdigit() or z is None: continue
            out.append(dict(tab=int(tab), name=self.TAB_NAMEN[int(tab)] if int(tab) < 4 else f"Tab {int(tab) + 1}",
                            bereit_um=z, rest=max(0, (z or 0) - now)))
        return out

    def tisch_timer(self, img):
        """Countdown am offenen Sammeltisch lesen und Zielzeit je Tab speichern. -> (tab, rest) bei Aenderung, sonst None."""
        g = next((g for g in self.grids if g.get("is_table")), None)
        if g is None: return None
        from collections_reader import active_tab
        tab = active_tab(img, g)
        if tab is None: return None                      # Reiter nicht sicher erkannt
        st, sek = self.ttimer.lesen(img, g, tab)
        if st is None: return None
        z = 0 if st == "bereit" else time.time() + sek
        pt = self.storage.state.setdefault("packtisch", {}); alt = pt.get(str(tab))
        if alt is None or abs(alt - z) > 3:
            pt[str(tab)] = z; self.dirty = True; return (tab, sek)
        return None

    def wo_liegt(self):
        """item -> [(anzahl, kurz '#5'/'Tasche', name, spieler, platz), ...] ueber Tasche, eigene und gemeinsame Lager.
        spieler = '' bei mir, sonst Name des Mitspielers; platz = Ort ohne Spielername. Reihenfolge: meine Tasche, meine Lager, dann Mitspieler."""
        wo = {}; nr = self.storage.nummern()
        for cid, c in self.storage.state["container"].items():
            if cid != "tasche" and not c.get("bestand") and c.get("eigen") is not True: continue
            kurz = "Tasche" if cid == "tasche" else f"#{nr.get(cid, '?')}"
            name = self.storage.anzeige(cid)
            wem = "" if cid == "tasche" else self.storage.besitzer_name(c); platz = name[:-len(wem) - 3] if wem and name.endswith(f" ({wem})") else name
            for k, v in c.get("items", {}).items(): wo.setdefault(k, []).append((v, kurz, name, wem, platz))
        for name, t in self.storage.team_taschen.items():        # traegt ein Mitspieler gerade bei sich
            for k, v in t.items(): wo.setdefault(k, []).append((v, name[:10], f"Tasche von {name}", name, "Tasche"))
        for k in wo: wo[k].sort(key=lambda t: (t[3] != "", t[1] != "Tasche", t[3], -t[0]))
        return wo

    @staticmethod
    def bei_wem(orte, plaetze=2):
        """[(spieler, 'Lager 2 ×3, Tasche ×1'), ...] – zuerst ich (spieler ''), dann die Mitspieler."""
        g = {}
        for t in orte: g.setdefault(t[3], []).append(t)
        return [(w, ", ".join(f"{t[4]} ×{t[0]}" for t in o[:plaetze]) + (f" +{len(o) - plaetze}" if len(o) > plaetze else "")) for w, o in g.items()]

    def nur_ansehen(self):
        """item -> [Spieler]: liegt in Lagern von Mitspielern, die nicht zum gemeinsamen Bestand zaehlen."""
        out = {}
        for c in self.storage.state["container"].values():
            if c.get("typ") != "team": continue
            w = self.storage.besitzer_name(c)
            for k in c.get("items", {}) if w else ():
                if w not in out.setdefault(k, []): out[k].append(w)
        return out

    FARB_RANG = {"rot": 0, "gold": 1, "lila": 2, "blau": 3, "gruen": 4, "grau": 5}

    def fehlt_in_sammlungen(self):
        """Items aus den Sammlungen, von denen du gar nichts hast (Tasche + eigene Lager + eigenes Auto), noch nicht abgegeben."""
        wo = self.wo_liegt(); out = {}; total = 0
        for st in self.rules.alle_sets():
            done = self.rules.cfg["fortschritt"].get(st["id"], {})
            for e in st["items"]:
                iid = e["item"]
                if iid.startswith("unbekannt:") or done.get(iid, 0) >= e["need"] or sum(t[0] for t in wo.get(iid, [])) > 0: continue
                meta = self.catalog.get(iid) or {}
                r = out.setdefault(iid, {"id": iid, "name": meta.get("name_de") or meta.get("name") or iid, "farbe": meta.get("farbe") or st.get("farbe"),
                                         "sets": 0, "reward": 0, "bild": self.bild(iid)})
                r["sets"] += 1; r["reward"] = max(r["reward"], st.get("reward") or 0)
        farben = self.cfg.get("fehlt_farben")
        if farben is not None: out = {k: r for k, r in out.items() if r["farbe"] in farben or r["farbe"] not in self.FARB_RANG}
        for iid, namen in self.nur_ansehen().items():          # liegt bei einem Mitspieler, dessen Lager nicht mitzaehlen
            if iid in out: out[iid]["liegt"] = namen
        for name, e in self.friends.items():          # hat es ein Clan-Mitglied uebrig?
            for iid in out.keys() & (e.get("uebrig") or {}).keys(): out[iid].setdefault("bei", []).append(name)
        liste = sorted(out.values(), key=lambda r: (-r["reward"], self.FARB_RANG.get(r["farbe"], 9), r["name"]))
        return liste

    def bild(self, iid):
        """Bild fuer die Anzeige: lieber das im Spiel gelernte (so sieht es der Spieler), sonst das Metaforge-Icon."""
        if iid not in self._panel: self._panel[iid] = self._bild_suchen(iid)
        return self._panel[iid]

    def _bild_suchen(self, iid):
        for e in reversed(self.learned.index):
            if e["id"] == iid: return str(_learn.DIR / e["file"])
        ic = (self.catalog.get(iid) or {}).get("icon")
        return str((ROOT_DIR / "data/icons" / ic).resolve()) if ic else None

    def tisch_panel(self):
        """Fuer die Seitenleiste: was die Sammlungen am Tisch gerade noch brauchen – und wo es liegt."""
        wo = self.wo_liegt(); sets = []
        for st, rows in self.rules.tisch_bedarf():
            out = []
            for iid, rest, need in rows:
                meta = self.catalog.get(iid) or {}
                unk = iid.startswith("unbekannt:")
                hat = sum(t[0] for t in wo.get(iid, [])) if not unk else 0
                out.append({"id": iid, "name": "Unbekanntes Item" if unk else (meta.get("name_de") or meta.get("name") or iid),
                            "rest": rest, "need": need, "hat": hat, "wo": wo.get(iid, [])[:4], "bei": self.bei_wem(wo.get(iid, [])), "bild": None if unk else self.bild(iid),
                            "fundort": self.fundorte.text(iid) if (not unk and hat < rest) else None})
            out.sort(key=lambda r: (r["rest"] == 0, r["hat"] < r["rest"]))
            kurz = {"Sammlungskiste": "Sammlung", "Kiste mit seltener Sammlung": "Seltene Sammlung",
                    "Kiste mit einzigartiger Sammlung": "Einzigartige Sammlung"}.get(st.get("stufe"), st.get("stufe") or "Sammlung")
            sets.append({"titel": kurz + (f" · ${st['reward'] // 1000}k" if st.get("reward") else ""),
                         "farbe": st.get("farbe"), "rows": out})
        return {"sets": sets}

    def _table_status(self, r, result):
        """Am Tisch: was fehlt noch – und WO liegt es (Tasche / welches Lager)?"""
        wo = self.wo_liegt()                        # item -> [(anzahl, kurzname, name), ...]
        hints = []
        for it in r["items"]:
            if it["id"] is None: it["status"], it["label"] = "unbekannt", "F8"; continue
            rest = it["need"] - it["have"]
            if rest <= 0: it["status"], it["label"] = "egal", "DRIN"; continue
            orte = wo.get(it["id"], []); mein = sum(t[0] for t in orte if not t[3])
            hat = sum(t[0] for t in orte)
            if orte and orte[0][1] == "Tasche" and orte[0][0] >= rest:
                it["status"], it["grund"], it["label"] = "behalten", "tisch", "TASCHE"; continue
            if hat >= rest and mein >= rest:
                it["status"], it["grund"], it["label"] = "behalten", "tisch", "LAGER " + " ".join(t[1] for t in orte if t[1] != "Tasche" and not t[3])[:7].strip()
            elif hat >= rest:            # ganz oder teilweise bei einem Mitspieler
                wer = next(t[3] for t in orte if t[3]); it["status"], it["grund"], it["label"] = "behalten", "tisch", ("DU + " if mein else "BEI ") + wer[:9].upper()
            elif hat:
                it["status"], it["label"] = "fehlt", f"FEHLT {rest - hat}"
            else:
                it["status"], it["label"] = "fehlt", f"FEHLT {rest}"
            if hat:
                nm = it.get("name") or it["id"]
                hints.append(f"{nm}: " + " · ".join((f"bei {w}: " if w else "") + o for w, o in self.bei_wem(orte)))
        st = [it["status"] for it in r["items"]]
        drin = sum(1 for it in r["items"] if it.get("label") == "DRIN"); bereit = st.count("behalten"); fehlt = st.count("fehlt")
        kopf = f"Sammlungstisch · {drin}/{len(st)} abgegeben · {bereit} liegen bereit · {fehlt} fehlen"
        if st.count("unbekannt"): kopf += f" · {st.count('unbekannt')} unbekannt ({self.cfg.get('taste_lernen', 'F8')} über dem Item)"
        result["summary"]["tisch"] = kopf
        if hints: result["summary"]["tisch_wo"] = ["Liegt bereit:"] + hints[:6]

    def _szene(self, img):
        """Hintergrund-Merkmale (~40 ms) erst berechnen, wenn sie wirklich gebraucht werden. -> Funktion"""
        merk = {}; grids = [dict(g) for g in self.grids]; bild = img.copy()
        def f():
            if "fp" not in merk:
                try: merk["fp"] = place.fingerprint(bild, grids)
                except Exception: merk["fp"] = None
            return merk["fp"]
        return f

    TEUER = 2000        # ab diesem Wert pro Feld: nicht wegwerfen, sondern verkaufen
    def _teuer(self, result, types):
        """Verkaufen oder wegwerfen? Ab TEUER pro Feld (oder solange der Hehler offen ist) lohnt sich das Verkaufen."""
        hehler = any(t == "hehler" for t in types.values())
        for r in result["grids"]:
            if r.get("tisch"): continue
            for it in r["items"]:
                if it.get("status") != "weg": continue
                p = self.preise.preis(it["id"]) or self.values.get(it["id"]) or 0
                it["teuer"] = hehler or p * it["count"] / max(1, len(it["cells"])) >= self.TEUER

    def _legende(self, result):
        """{Kennzeichnung: [Anzahl Felder, Wert]} von allem, was gerade markiert ist – daraus baut die Uebersicht ihre Legende."""
        out = {}
        for r in result["grids"]:
            if r.get("tisch"): continue
            for it in r["items"]:
                a = marken.art(it)
                if not a or a == "egal": continue
                if a == "lupe": a = "tisch"            # gleiche Bedeutung, nur vom Spiel markiert (pulsiert)
                p = (self.preise.preis(it["id"]) or self.values.get(it["id"]) or 0) if it.get("id") else 0
                e = out.setdefault(a, [0, 0]); e[0] += 1; e[1] += p * (it.get("zuviel") or it["count"])
        return out

    def _team_zeilen(self, result):
        """Fuer Schild und Uebersicht: wer zuletzt an diesem Lager war, was sich seit deinem letzten Besuch geaendert hat, wer online ist."""
        if not self.team: return
        jetzt = self.storage.uhr(); leute = [(n, e) for n, e in self.friends.items() if e.get("art") == "team"]
        result["team"] = [(n, bool(e.get("online"))) for n, e in sorted(leute, key=lambda x: (not x[1].get("online"), x[0]))]
        for r in result["grids"]:
            cid = r.get("container"); c = self.storage.state["container"].get(cid) if cid not in (None, "tasche", self.storage.FREMD) else None
            if not c or r.get("tisch"): continue
            if c.get("von") and c["von"] not in (self.storage.wer, "?", "-") and c.get("zeit") and r.get("schild"): r["schild"]["text"] += f" · {self.team.name(c['von'])} {vor(jetzt - c['zeit'])}"
            n = r["grid"].get("neu")
            if n:
                liste = lambda m, z: [f"{z}{k} {self._name(i)}" for i, k in sorted(m.items(), key=lambda e: -(self.values.get(e[0]) or 0) * e[1])]
                teile = liste(n.get("p") or {}, "+") + liste(n.get("m") or {}, "−")
                if teile: wer = self.team.name(n.get("von")); result["neu"] = (f"{wer[:1].upper()}{wer[1:]} war hier ({vor(jetzt - n['z'])})", teile)

    def _name(self, iid):
        m = self.catalog.get(iid) or {}; return m.get("name_de") or m.get("name") or iid

    def _felder(self, iid):
        g = (self.db.icons.get(iid) or {}).get("size") or (1, 1); return max(1, g[0] * g[1])

    def kann_weg(self):
        """Ganzer Bestand (Tasche, Lager, Autos): {item: (stueck, grund, art)} von allem, was keine Sammlung (mehr) braucht."""
        self.rules.vorrat, self.rules.gruen_max, self.rules.catalog = self.cfg.get("vorrat", 1), self.cfg.get("gruen_max", 10), self.catalog; bedarf = self.rules.need(); hoch = self.rules.hoechstbedarf(); out = {}
        for iid, orte in self.wo_liegt().items():
            m = self.catalog.get(iid); n = sum(t[0] for t in orte)
            if not m or iid == "cash" or n <= 0 or self.rules.cfg["regeln"]["item_overrides"].get(iid) == "behalten": continue
            grenze = max(hoch.get(iid, 0), bedarf.get(iid, 0))
            if grenze:
                if n > grenze: out[iid] = (n - grenze, f"zu viel – {grenze} Stück reichen", "zu")
            elif self.rules.ohne_sammlung(m) == "weg": out[iid] = (n, "keine Sammlung braucht das", "verkaufen" if (self.values.get(iid) or 0) * n / self._felder(iid) >= self.TEUER else "wegwerfen")
        return out

    def short_label(self, it):
        """Text auf dem Schild (Farbe und Symbol: marken.py). None = Schild ohne Text bzw. kein Schild."""
        a = marken.art(it); n = it["count"]; k = it.get("keep")
        if a in ("tisch", "nehmen"): return MARKEN[a][4] + (f" {k}" + (f"/{n}" if a == "tisch" else "") if k and k < n else "")
        if a == "behalten": return "SAMMLUNG" if it.get("fremd") else "BEHALTEN"
        if a == "zuviel": return f"{it['zuviel']} ZU VIEL" if it.get("zuviel") else "ZU VIEL"
        if a == "kumpel": f = it.get("fuer") or ["?"]; return "FÜR " + f[0][:10].upper() + (f" +{len(f) - 1}" if len(f) > 1 else "")
        if a == "unbekannt" and it.get("vorschlag"): return self._name(it["vorschlag"])[:14]
        return MARKEN[a][4] if a else ""

    @staticmethod
    def _inhalt(r):
        """Inhalt eines Fensters {item: anzahl} – inklusive der Items unter einem Info-Fenster."""
        agg = {}
        for it in r["items"] + r.get("abgedeckt", []):
            if it["id"]: agg[it["id"]] = agg.get(it["id"], 0) + it["count"]
        return agg

    def abschliessen(self):
        """Inventar per Taste geschlossen: die letzte, noch nicht bestaetigte Aenderung (z. B. schnell eingelagert) mitnehmen."""
        if self._unbestaetigt: self._buchen(*self._unbestaetigt); self._unbestaetigt = None

    def _buchen(self, stand, types):
        """Bestaetigten Stand uebernehmen: Session-Statistik, Lagerinhalte, Grow-Timer."""
        C = self.storage.state["container"]
        self.session.frame(next((dict(a) for c, a, *_ in stand if c == "tasche"), None), {c: a for c, a, *_ in stand if c != "tasche"}, types)
        sichtbar = {}; self._offen_seit = {c: t for c, t in getattr(self, "_offen_seit", {}).items() if any(c == s[0] for s in stand)}
        tasche_alt = dict((C.get("tasche") or {}).get("items") or {}); tasche_neu = next((s[1] for s in stand if s[0] == "tasche"), tasche_alt)
        for cid, agg, si, n, einzeln in sorted(stand, key=lambda s: s[0] == "tasche"):
            c = C.get(cid); von = None
            if cid != "tasche" and self.team and c is not None and cid not in self._offen_seit and c.get("zeit") and c.get("items") != agg and not si: von = self.storage.VORGEFUNDEN      # schon beim Oeffnen anders als zuletzt gesehen
            elif cid != "tasche" and self.team and c is not None and cid not in self._offen_seit and c.get("zeit"): von = c.get("von")          # beim Oeffnen nur anders angeordnet: kein neuer Verursacher
            elif cid != "tasche" and self.team and cid in self._offen_seit and c is not None:       # lag schon offen und aendert sich: war ich das?
                d = {k: agg.get(k, 0) - c.get("items", {}).get(k, 0) for k in {*agg, *c.get("items", {})}}; d = {k: v for k, v in d.items() if v}
                if d and not si and not any((tasche_neu.get(k, 0) - tasche_alt.get(k, 0)) * v < 0 for k, v in d.items()): von = self.storage.ANDERER
            self._offen_seit.setdefault(cid, time.time())
            if si and c is not None:      # scrollbares Lager: sichtbare Zeilen ersetzen, den Rest behalten -> Inhalt = alle je gesehenen Zeilen
                erste, gesamt = si; z = c.setdefault("zellen", {}); vorher = dict(z)
                for k in [k for k in z if erste <= int(k.split(",")[0]) < erste + n]: del z[k]
                for iid, anz, (c0, r0) in einzeln: z[f"{erste + r0},{c0}"] = [iid, anz]
                c["zeilen_gesamt"] = gesamt; agg = {}
                for iid, anz in z.values(): agg[iid] = agg.get(iid, 0) + anz
            plan = {f"{r0},{c0}": [iid, anz] for iid, anz, (c0, r0) in einzeln} if cid != "tasche" and not si else None
            if si and c is not None and z != vorher and agg == c.get("items"): self.storage._vermerken(cid, agg, agg); self.dirty = True      # nur umgeraeumt
            if self.storage.update(cid, agg, self.values, plan, von): self.dirty = True
            sichtbar[cid] = agg
        if sichtbar:      # neue Harvest Packages in der Tasche, die nicht aus einem offenen Lager kamen = geerntet -> Grow-Timer
            def in_base():          # Haus-Symbol auf der Minimap (jetzt im Bild oder in den letzten 2 min gesehen)
                import karte
                if time.time() < getattr(self, "in_base_until", 0): return True
                H, W = self.last_raw.shape[:2]
                a0, b0, a1, b1 = karte.bereich("hud", W, H); hue = karte.spielerfarbe(self.last_raw[b0:b1, a0:a1])
                if hue is not None: self.spieler_hue = hue
                x0, y0, x1, y1 = karte.bereich("minimap", W, H)
                ok = karte.base_haus(self.last_raw[y0:y1, x0:x1], H / 1440, getattr(self, "spieler_hue", None))
                if not ok: self.events.append("Grow: neue Erntetaschen gesehen, aber kein Haus auf der Minimap – Timer nicht gestartet")
                return ok
            msg = self.grow.inventar_gesehen(sichtbar, in_base)
            if msg: self.events.append(msg)

    def _beute(self, img, result, types):
        """Wert je Feld und freie Felder. Liest den Gesamtwert, den das Spiel ueber der Tasche zeigt."""
        r = next((r for r in result["grids"] if r["container"] == "tasche"), None)
        if r is None or not self.cfg.get("beutewert", True) or (self.offen or {}).get("name") != "normal": return
        g = r["grid"]; alle = r["items"] + r["abgedeckt"]; belegt = {tuple(c) for i in alle for c in i["cells"]}
        reihen = werte.offene_reihen(img, g, belegt); bohrer = sum(i["count"] for i in alle if i["id"] == "mini-drill"); fehlt = set()
        for x in result["grids"]:
            if x.get("tisch"): continue
            eigen = types.get(x["container"]) in ("lager", "hehler") or (not x["container"] and x["grid"].get("owner") is True) or (types.get(x["container"]) == "fahrzeug" and x["grid"].get("owner") is not False)
            for it in x["items"]:
                iid = it.get("id")
                if not iid: continue
                p = self.preise.preis(iid); gr = (self.catalog.get(iid) or {}).get("gruppe")
                if p and self.values.get(iid) != p: self.values[iid] = p
                n = self.preise.bohrer(iid)
                if not self.preise.sicher(iid) and gr not in werte.UNSICHER or gr == "Keys & Tools" and ("key" in iid) and n is None: fehlt.add(iid)
                if n: it["bohrer"] = (n, bohrer >= n)          # immer zeigen, auch im eigenen Lager oder Auto
                if eigen and not self.cfg.get("beutewert_lager", False): continue
                if iid != "cash": it["je_feld"] = werte.je_feld(it, self.preise)
        if fehlt: self.fundorte.details_holen(sorted(fehlt))
        frei = reihen * g["cols"] - len({c for c in belegt if c[1] < reihen})
        # NEHMEN steht nur an dem, was der Sammeltisch gerade braucht – und nur beim Pluendern, nicht in Lagern der eigenen Gruppe
        l = next((x for x in result["grids"] if x["container"] not in ("tasche", None) and not x.get("tisch")), None)
        if l and types.get(l["container"]) not in ("lager", "hehler", "fahrzeug"):
            for i in l["items"]:
                if i.get("status") == "behalten" and i.get("grund") == "tisch": i["tipp"] = "nehmen"
        ware = sorted((i for i in r["items"] if werte.entbehrlich(i, self.preise, self.catalog)), key=lambda i: werte.je_feld(i, self.preise))
        schwach = None
        if ware: m = self.catalog[ware[0]["id"]]; schwach = (m.get("name_de") or m["name"], int(werte.je_feld(ware[0], self.preise)))
        result["beute"] = dict(wert=werte.kopfbetrag(img, g, self.digits), frei=frei, felder=reihen * g["cols"], schwach=schwach)

    def _preise_lernen(self, result):
        """Bestaetigter Inhalt + vom Spiel angezeigter Gesamtwert (Tasche und Lager) -> fehlende Preise ausrechnen, Erkennung pruefen."""
        b = result.get("beute"); img = self.last_frame
        if not b: return
        for r in result["grids"]:
            g = r["grid"]; tasche = r["container"] == "tasche"
            if r.get("tisch") or g.get("fahrzeug") or r.get("scroll") or r["abgedeckt"] or any(not i["id"] or not i["count"] for i in r["items"]): continue
            wert = b["wert"] if tasche else werte.kopfbetrag(img, g, self.digits, rand=0)
            if not wert: continue
            inhalt = self._inhalt(r); key = (r["container"], wert, tuple(sorted(inhalt.items())))
            if self._geprueft.get(tasche) == key: continue
            belegt = {tuple(c) for i in r["items"] for c in i["cells"]}; reihen = b["felder"] // g["cols"] if tasche else werte.offene_reihen(img, g, belegt)
            # Liegt irgendwo ein Info-Fenster darueber, koennte darunter ein Item stecken -> aus diesem Bild nichts lernen
            if any((c, z) not in belegt and self._verdeckt(img, g, dict(cells=[(c, z)])) for z in range(reihen) for c in range(g["cols"])): continue
            if any(self._verdeckt(img, g, i) for i in r["items"]): continue
            self._geprueft[tasche] = key
            if all(self.preise.sicher(i) for i in inhalt):
                d = wert - sum(self.preise.sicher(i) * n for i, n in inhalt.items())
                if d: self.events.append(f"Summenprobe {r['container']}: Spiel ${wert:,}, erkannt {d:+,} daneben".replace(",", "."))
            for iid, p in self.preise.beobachten(inhalt, wert):
                self.values[iid] = p; m = self.catalog.get(iid) or {}; self.events.append(f"Preis gelernt: {m.get('name_de') or m.get('name') or iid} = ${p:,}".replace(",", "."))

    def process(self, img, budget_ms=None, ruhig=True, weiter=False):
        """budget_ms: max. Zeit fuer neue Icon-Erkennungen in diesem Durchgang (Rest folgt im naechsten).
        ruhig=False: Fenster blendet evtl. noch ein -> Behaelter erst beim naechsten Durchgang zuordnen.
        weiter=True: Bild ist unveraendert, nur der Rest vom letzten Durchgang fehlt."""
        t0 = time.time(); self.pending = 0; self.warten = False; self.nochmal = False
        grids = self.grids if weiter and self.grids and self.offen else self.refresh_grids(img); self.last_raw = img
        img, tip = self._hide_cursor(img, grids)
        result = {"grids": [], "zeit_ms": 0, "markt": (self.offen or {}).get("name") == "markt"}
        visible = []
        known = {e["item"] for st in self.rules.cfg["sets"] for e in st["items"]}
        # 1) Raster analysieren, Zwischenspeicher pruefen, fehlende Items sammeln
        per_grid = []; misses = []
        for g in grids:
            if g.get("is_pouch"): continue
            if g.get("is_table"):
                result["grids"].append(self._table(img, g, known)); continue
            items = self._stabil(img, g, analyze(img, g))
            for it in items:
                if it.get("abgedeckt"): o = it["abgedeckt"]; it["id"], it["score"], it["count"], it["_v"] = o["id"], 1.0, o["count"], o["v"]; continue
                it["_key"] = k = self._cell_key(img, it); x0, y0, x1, y1 = it["bbox"]
                it["_v"] = aussehen(img[y0:y1, x0:x1], it["size"]); hit = self.cell_cache.get(k)
                if hit is None:   # gleiche Stelle, gleiches Aussehen (Hintergrund/Maus flackern) -> Item behalten, nur die Stapelzahl neu lesen
                    old = self.sticky.get(self._spot(g, it))
                    if old and old["v"] is not None and it["_v"] is not None and old["v"].shape == it["_v"].shape and float(old["v"] @ it["_v"]) >= 0.96 \
                            and (old["hit"][0] is not None or old["versuche"] >= 3):
                        hit = (*old["hit"][:2], self.digits.menge(old["hit"][0], img, it["bbox"], g["pitch"])); self.cell_cache[k] = hit
                        if old["vs"]: self.vorschlag[k] = old["vs"]
                if hit is None: misses.append((g, it))
                else:
                    it["id"], it["score"], it["count"] = hit
                    if hit[0] is None and self._spot(g, it) in self.sticky: self.sticky[self._spot(g, it)]["versuche"] += 1
                if hit is not None and hit[0] is None and self.vorschlag.get(k): it["vorschlag"] = self.vorschlag[k]
            per_grid.append((g, items))
        # 2) Fehlende Items erkennen: gelernt -> Bildgedaechtnis (sofort) -> alle Icons (parallel, OpenCV rechnet ohne Python-Sperre)
        if misses:
            def schnell(g, it):
                x0, y0, x1, y1 = it["bbox"]
                iid, ls, lbest = self.learned.match_ex(img[y0:y1, x0:x1], it["size"]); it["_l"] = (iid, ls, lbest)
                if iid: return iid, ls
                return self.gedaechtnis.suchen(it["_v"], it["size"], it["farbe"])
            offen = []
            for g, it in misses:
                iid, w = schnell(g, it)
                if iid and iid in self.catalog: self._uebernehmen(img, g, it, (iid, w, self.digits.menge(iid, img, it["bbox"], g["pitch"])), None, None)
                else: offen.append((g, it))
            def work(gi):
                g, it = gi; _, ls, lbest = it["_l"]
                iid, cands = self.db.identify(img, it, g["pitch"]); dbs = cands[0][0] if cands else 0.0
                # gelernte Vorlage aehnlich, aber nicht eindeutig (z. B. Paracetamol/Ibuprofen): nur nehmen, wenn kein Icon besser passt
                if lbest and lbest in self.catalog and iid != lbest and RAR_F.get(self.catalog[lbest].get("rarity")) in (it["farbe"], None) \
                        and (ls >= 0.85 and dbs < ls or ls >= 0.80 and dbs < 0.6):
                    iid = lbest; cands = [(ls, lbest)] + list(cands)
                if iid is None and it["size"] == (1, 1):          # '$25.000' unten rechts steht nur auf Bargeld (3 verschiedene Bilder je nach Betrag)
                    geld = self.digits.read_geld(img, it["bbox"], g["pitch"])
                    if geld: return gi, ("cash", 0.9, geld), [(0.9, "cash")], None
                cnt = self.digits.menge(iid, img, it["bbox"], g["pitch"])
                # Unbekannt, aber einer gelernten Variante aehnlich (gleiche Seltenheit) -> als Vorschlag merken
                vs = None
                if iid is None and lbest and ls >= 0.42 and RAR_F.get(self.catalog.get(lbest, {}).get("rarity")) in (it["farbe"], None):
                    vs = lbest
                elif iid is None and cands and cands[0][0] >= 0.55:
                    vs = cands[0][1]
                return gi, (iid, cands[0][0] if cands else 0, cnt), cands, vs
            ende = None if budget_ms is None else t0 + budget_ms / 1000; i = 0; n = max(2, self.workers * 2)
            while i < len(offen) and (i == 0 or ende is None or time.time() < ende):
                for (g, it), hit, cands, vs in self.pool.map(work, offen[i:i + n]):
                    verdeckt = hit[0] is None and tip and self._near(it["bbox"], tip)      # vom Info-Fenster/Zeiger verdeckt -> nicht merken
                    self._uebernehmen(img, g, it, hit, cands, vs, verdeckt)
                    if hit[0] and hit[1] >= 0.80 and it.get("farbe"): self.gedaechtnis.merken(it["_v"], it["size"], it["farbe"], hit[0])
                i += n
            for g, it in offen[i:]:
                it["pending"] = True; it["id"], it["score"], it["count"] = None, 0, 1; self.pending += 1
            if len(self.cell_cache) > 4000: self.cell_cache.clear(); self.vorschlag.clear()
            if len(self.sticky) > 1500: self.sticky.clear()
        # 3) Behaelter zuordnen
        for g, items in per_grid:
            # Unbekannt UND kein Item-Hintergrund (grau/gruen/lila/gold/rot) -> leeres Feld mit Mauszeiger/Tooltip/flackernder Welt
            items[:] = [i for i in items if not i.get("verdeckt") and not (i.get("id") is None and i.get("hintergrund") is False)]
            self._vorher[self._raster_nr(g)] = [dict(cells=i["cells"], bbox=i["bbox"], size=i["size"], farbe=i["farbe"], hintergrund=i["hintergrund"], v=i["_v"], id=i["id"], count=i["count"],
                                                     **({"seit": i["abgedeckt"]["seit"]} if i.get("abgedeckt") else {}))
                                                for i in items if i.get("id") and i.get("_v") is not None]
            # Groesser als jedes Item im Spiel: ein Info-Fenster liegt darueber -> kein '?', und den Lagerinhalt solange nicht neu buchen
            g["infofenster"] = any(i.get("id") is None and not i.get("pending") and min(i["size"]) >= 3 for i in items)
            if g["infofenster"]: items[:] = [i for i in items if not (i.get("id") is None and min(i["size"]) >= 3)]
            # ein '?' erst zeigen, wenn es auch beim zweiten Hinsehen noch da ist (Spielwelt flackert durch leere Felder)
            neu_unb = [i for i in items if i.get("id") is None and not i.get("pending") and self.sticky.get(self._spot(g, i), {}).get("versuche", 9) < 2]
            if neu_unb: self.warten = True; items[:] = [i for i in items if not any(i is n for n in neu_unb)]
            if not g.get("is_table"):
                for it in items: it["lupe"] = not it.get("abgedeckt") and has_lupe(img, it["bbox"], g["pitch"])
            if g.get("is_bag"): cid = "tasche"
            elif g.get("cid"): cid = g["cid"]                       # schon zugeordnet (gleiche Oeffnung)
            elif not ruhig or g["infofenster"] or any(i.get("pending") for i in items): cid = None; self.warten = True   # erst zuordnen, wenn alle Items erkannt sind
            else:
                agg = {}
                for i in items:
                    if i["id"]: agg[i["id"]] = agg.get(i["id"], 0) + i["count"]
                fp = self._szene(img)
                try: mp = place.map_fingerprint(img)
                except Exception: mp = None
                if g.get("fahrzeug") and not g.get("is_table"):
                    from storage import vehicle_title
                    cid = self.storage.identify_vehicle(title_signature(img, g), g.get("owner"), agg, vehicle_title(img, g), g.get("besitzer"))
                else:
                    sig = title_signature(img, g); base = time.time() < getattr(self, "in_base_until", 0)
                    if g.get("owner") is True or (base and g.get("owner") is None): cid = self.storage.identify_by_content(sig, g.get("owner"), agg, fp, mp)
                    else: cid = self.storage.bekannter_fremder(sig, g.get("owner")) or self.storage.fremder()
                g["cid"] = cid; c = self.storage.state["container"].get(cid, {})
                if g.get("besitzer") and cid != self.storage.FREMD: c["besitzer"] = g["besitzer"]
                self.__dict__.setdefault("_offen_seit", {}).pop(cid, None)            # beginnt eine neue Oeffnung
                g["neu"] = c.pop("neu", None); c.pop("fern", None)          # was Mitspieler seit deinem letzten Besuch geaendert haben
                wie, w = getattr(self.storage, "last_match", None) or ("?", {})
                c = self.storage.state["container"].get(cid, {})
                det = f"Karte {w.get('karte')}, Hintergrund {w.get('szene')}, Inhalt {w.get('inhalt')}"
                self.events.append(f"Behälter zugeordnet: {self.storage.anzeige(cid)} ({cid}) per "
                                   + {"ort": "Ort", "inhalt": "Inhalt", "neu": "– neu angelegt", "fahrzeug": "Fahrzeugname", "titel": "Titel", "fremd": "– nur zum Plündern"}.get(wie, wie) + f"  [{det}]"
                                   + (f"  | Besitzer: {'ich' if g.get('owner') else 'fremd' if g.get('owner') is False else 'unbekannt'}"))
            for it in items:
                it["container"] = "tasche" if g.get("is_bag") else cid
                meta = self.catalog.get(it["id"]) if it["id"] else None
                it["name"] = (meta.get("name_de") or meta["name"]) if meta else "?"
            visible += items
            result["grids"].append(dict(grid=g, container=cid, items=items))
        # Bestand: Lager, die gerade nicht sichtbar sind
        shown = {r["container"] for r in result["grids"] if not r.get("tisch")}
        types = {r["container"]: self.storage.typ(r["container"]) for r in result["grids"]}
        own_visible = {c for c in shown if types.get(c) in ("lager", "fahrzeug")}
        visible = [v for v in visible if not v.get("pending")]
        for r in result["grids"]:      # abgedeckt = liegt unter einem Info-Fenster: zaehlt zum Bestand, wird aber nicht markiert
            r["abgedeckt"] = [i for i in r["items"] if i.get("abgedeckt")]; r["items"] = [i for i in r["items"] if not i.get("pending") and not i.get("abgedeckt")]
        result["pending"] = self.pending or self.warten
        fneed = {}
        for fname, e in (self.friends or {}).items():
            if e.get("gleicher_tisch") or e.get("art") == "clan" and not self.cfg.get("clan_marken", False): continue      # gleicher Sammeltisch = steckt schon im eigenen Bedarf
            for iid, n in (e.get("bedarf") or {}).items():
                f = fneed.setdefault(iid, [0, []]); f[0] += n; f[1].append(fname)
        self.rules.vorrat, self.rules.gruen_max, self.rules.catalog = self.cfg.get("vorrat", 1), self.cfg.get("gruen_max", 10), self.catalog
        for r in result["grids"]:
            c = r["container"]
            if c and c != "tasche" and not r.get("tisch") and types.get(c) not in ("lager", "fahrzeug", "hehler") and r["grid"].get("owner") is not True:
                for it in r["items"]: it["fremd"] = True
        result["summary"] = self.rules.evaluate([v for v in visible if types.get(v["container"]) != "hehler"],
                                                self.catalog, self.storage.stock(exclude=own_visible), fneed)
        self._teuer(result, types)
        n_lupe = 0
        for r in result["grids"]:
            if r.get("tisch"): continue
            for it in r["items"]:
                if it.get("lupe") and it.get("status") != "warnung":
                    it["status"], it["label"] = "tisch", "TISCH"; n_lupe += 1
        result["summary"]["tisch_gesucht"] = n_lupe; result["summary"]["tisch_ungelesen"] = self.rules.tisch_ungelesen()
        self._hehler(result, types)
        self._beute(img, result, types)
        result["summary"]["neue_behaelter"] = [c for c in shown if c and types.get(c) == "neu"]
        result["summary"]["neues_lager"] = [self.storage.anzeige(c) for c in shown
                                            if not self.storage.besitzer_name(self.storage.state["container"].get(c) or {}) and c in getattr(self.storage, "new_ids", set()) and types.get(c) == "lager"]
        # Bestand buchen – im Live-Betrieb erst, wenn zwei Durchgaenge dasselbe zeigen (nichts Halbes: Einblenden, Ziehen, Flackern)
        self.last_frame = img
        geld_da = all(i["count"] for r in result["grids"] for i in r["items"] if i.get("id") == "cash")      # Betrag verdeckt -> spaeter buchen
        if geld_da and not (self.pending or self.warten) and not any(r["grid"].get("infofenster") for r in result["grids"]):
            stand = [(r["container"], self._inhalt(r), scroll_info(img, r["grid"]) if r["container"] != "tasche" else None, r["grid"]["rows"],
                      [(it["id"], it["count"], min(it["cells"], key=lambda t: (t[1], t[0]))) for it in r["items"] + r["abgedeckt"] if it["id"]])
                     for r in result["grids"] if r["container"] and not r.get("tisch")]
            for r, z in zip([r for r in result["grids"] if r["container"] and not r.get("tisch")], stand):
                if z[2]: r["scroll"] = z[2]
            if budget_ms is None or stand == self._stand:
                self._buchen(stand, types); self._unbestaetigt = None; self._preise_lernen(result)
            else: self.nochmal = True; self._unbestaetigt = (stand, types)
            self._stand = stand
        if self.cfg.get("tisch_panel", True): result["tisch_panel"] = self.tisch_panel()
        if self.cfg.get("fehlt_anzeige", True): result["fehlt_sammlung"] = self.fehlt_in_sammlungen()
        self.last_frame = img; self.last_result = result
        self.open_containers = {r["container"] for r in result["grids"] if r.get("container")}
        st = self.session.stats(); sm = st["summen"]; f = lambda v: f"${v:,}".replace(",", ".")
        result["session"] = (f"Session: Beute {f(sm.get('beute', 0))} · verkauft {f(sm.get('verkauft', 0))}"
                             + (f" · verloren {f(sm['verloren'])}" if sm.get("verloren") else ""))
        for r in result["grids"]:
            cid = r.get("container")
            if cid and cid != "tasche" and not r.get("tisch"):
                c = self.storage.state["container"].get(cid, {})
                r["schild"] = {"text": self.storage.anzeige(cid) if cid == "fremd" else f"#{self.storage.nummer(cid)} · {self.storage.anzeige(cid, True)}", "pos": r["grid"].get("owner_pos"), "typ": c.get("typ")}
            if r.get("tisch"): self._table_status(r, result)
            for it in r["items"]: it.setdefault("label", self.short_label(it))
        self._team_zeilen(result); result["legende"] = self._legende(result)
        result["zeit_ms"] = int((time.time() - t0) * 1000)
        return result
