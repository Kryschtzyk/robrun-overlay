"""Beutewert: Gesamtwert der Tasche ablesen, fehlende Preise lernen, Wert je Feld.

Das Spiel zeigt ueber der Tasche den exakten Gesamtwert. Er ist die Summe aus Preis x Anzahl aller Items – aus mehreren
Taschen-Inhalten lassen sich fehlende Preise deshalb genau ausrechnen (lineares Gleichungssystem)."""
import json, pathlib, cv2, numpy as np
from oberflaeche import skala
import digits
from detect import cell_box

ROOT = pathlib.Path(__file__).resolve().parent.parent
UNSICHER = {"Weapons", "Car Upgrades"}                      # Preis haengt vom Zustand ab -> daraus nichts lernen (ebenso Westen)
NIE_WEG = UNSICHER | {"Armor & Bags", "Keys & Tools", "Medicine", "Ammo & Grenades", "Base Building"}   # Ausruestung nie zum Wegwerfen vorschlagen


def kopfbetrag(img, g, leser, rand=24):
    """'$46.642' rechts oben ueber einem 6-spaltigen Raster -> 46642. None, wenn nicht sicher lesbar."""
    s = skala(img.shape); xr = g["xlines"][-1][1] - rand * s; y = g["ylines"][0][0] - 56 * s
    if y < 0 or xr - 230 * s < 0: return None
    c = cv2.cvtColor(img[int(y):int(y + 44 * s), int(xr - 230 * s):int(xr)], cv2.COLOR_BGR2GRAY)
    if abs(s - 1) > 0.02: c = cv2.resize(c, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_CUBIC)
    k = digits.components(c, thr=140)
    if len(k) < 2 or not 18 <= k[0][3] <= 23 or any(not 13 <= z[3] <= 17 for z in k[1:]): return None      # '$' (hoeher), dann nur Ziffern
    if any(b[0] - (a[0] + a[2]) > 12 for a, b in zip(k, k[1:])): return None
    z = [leser.read_glyph(c, x) for x in k[1:]]
    return int("".join(ch for ch, _ in z)) if min(w for _, w in z) >= 0.75 else None


_N = 48
def _kreuz():
    t = np.zeros((_N, _N), np.float32); cv2.line(t, (9, 9), (38, 38), 1, 2, cv2.LINE_AA); cv2.line(t, (38, 9), (9, 38), 1, 2, cv2.LINE_AA)
    t = (t - cv2.GaussianBlur(t, (0, 0), 4))[4:-4, 4:-4]; return t / np.linalg.norm(t)
KREUZ = _kreuz()

def offene_reihen(img, g, belegt):
    """Wie viele Reihen sind freigeschaltet? Gesperrte Felder tragen ein X (gemessen: >= 0.42, freie <= 0.36; Entscheidung je Reihe)."""
    for r in range(g["rows"]):
        if any((c, r) in belegt for c in range(g["cols"])): continue
        w = []
        for c in range(g["cols"]):
            x0, y0, x1, y1 = cell_box(g, c, r); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; h = g["pitch"] * 0.27
            k = cv2.cvtColor(img[int(cy - h):int(cy + h), int(cx - h):int(cx + h)], cv2.COLOR_BGR2GRAY).astype(np.float32)
            k = cv2.resize(k, (_N, _N), interpolation=cv2.INTER_AREA); k -= cv2.GaussianBlur(k, (0, 0), 4); n = np.linalg.norm(k)
            w.append(float(cv2.matchTemplate(k / n, KREUZ, cv2.TM_CCORR).max()) if n > 1 else 0.0)
        if np.median(w) >= 0.45: return r
    return g["rows"]


class Preise:
    """Preis je Item: gelernt > Liste (Metaforge) > Grundstock > Metaforge-Itemseite."""
    def __init__(self, catalog, fundorte=None, datei=ROOT / "data/preise.json"):
        self.catalog, self.fundorte, self.datei = catalog, fundorte, datei
        b = json.load(open(ROOT / "assets/preise_basis.json", encoding="utf-8"))
        self.basis, self.ungefaehr, self.bohrer_fest = b["preis"], b["ungefaehr"], b["bohrer"]
        try: d = json.load(open(datei, encoding="utf-8"))
        except Exception: d = {}
        self.gelernt = d.get("gelernt", {}); self.gelernt.pop("cash", None); self.gl = d.get("beobachtungen", [])     # [[inhalt, betrag], ...]
        self.neu = False; self.falsch = {}

    def _pruefen(self, inhalt, betrag):
        """Alle Preise bekannt: Stimmt die Summe? Gelernte Preise, die zweimal nicht passen, wieder vergessen (Item war verwechselt)."""
        g = [i for i in inhalt if i in self.gelernt]
        if not g: return
        if betrag == sum(self.sicher(i) * n for i, n in inhalt.items()):
            for i in g: self.falsch.pop(i, None)
            return
        k = sorted(inhalt.items())
        for i in g:
            f = self.falsch.setdefault(i, [])
            if k not in f: f.append(k)
        if len(g) == 1 and len(self.falsch[g[0]]) >= 2: del self.gelernt[g[0]]; del self.falsch[g[0]]; self.neu = True

    def _seite(self, iid): return (self.fundorte.d.get(iid) or {}) if self.fundorte else {}

    def sicher(self, iid):
        """Genauer Preis oder None."""
        if iid == "cash": return 1                    # Bargeld: Menge = Dollar
        return self.gelernt.get(iid) or (self.catalog.get(iid) or {}).get("value") or self.basis.get(iid) or self._seite(iid).get("preis")

    def preis(self, iid): return self.sicher(iid) or self.ungefaehr.get(iid)

    def bohrer(self, iid): return self._seite(iid).get("bohrer") or self.bohrer_fest.get(iid)

    def beobachten(self, inhalt, betrag):
        """inhalt {item: anzahl} gehoert zu betrag. Merken, wenn darin noch ein Preis fehlt."""
        if not betrag or not inhalt or any((self.catalog.get(i) or {}).get("gruppe") in UNSICHER or i.endswith("body-armor") for i in inhalt): return []
        if all(self.sicher(i) for i in inhalt): self._pruefen(inhalt, betrag); return []
        e = [dict(sorted(inhalt.items())), int(betrag)]
        if e in self.gl: return []
        self.gl = [x for x in self.gl if x[0] != e[0]][-149:] + [e]; self.neu = True      # gleicher Inhalt, anderer Betrag -> neuester zaehlt
        return self.loesen()

    def loesen(self):
        """Alle eindeutig bestimmten Preise ausrechnen. Nur glatte, positive Ergebnisse zaehlen (Lesefehler fallen so auf)."""
        fund = []
        for _ in range(6):
            zeilen = []
            for inhalt, betrag in self.gl:
                u = {i: n for i, n in inhalt.items() if not self.sicher(i)}
                rest = betrag - sum(self.sicher(i) * n for i, n in inhalt.items() if i not in u)
                if u and rest > 0: zeilen.append((u, rest))
            ids = sorted({i for u, _ in zeilen for i in u})
            if not ids: break
            A = np.array([[u.get(i, 0) for i in ids] for u, _ in zeilen], np.float64); b = np.array([r for _, r in zeilen], np.float64)
            try: U, S, V = np.linalg.svd(A, full_matrices=False)
            except np.linalg.LinAlgError: break
            ok = S > 1e-8 * S[0]; V = V[ok]; x = V.T @ ((U[:, ok].T @ b) / S[ok])
            if np.abs(A @ x - b).max() > 0.5:      # Widerspruch (ein Betrag falsch gelesen / Item verwechselt) -> nur einfache Faelle nehmen
                best = {next(iter(u)): r / next(iter(u.values())) for u, r in zeilen if len(u) == 1}
            else:
                fest = (V ** 2).sum(0) > 1 - 1e-6; best = {i: float(x[k]) for k, i in enumerate(ids) if fest[k]}
            gut = {i: round(p) for i, p in best.items() if p >= 1 and abs(p - round(p)) < 0.01}
            if not gut: break
            self.gelernt.update(gut); fund += list(gut.items())
        self.gl = [e for e in self.gl if any(not self.sicher(i) for i in e[0])]
        return fund

    def sichern(self):
        if not self.neu: return
        self.neu = False; t = self.datei.with_suffix(".tmp")
        t.write_text(json.dumps({"gelernt": self.gelernt, "beobachtungen": self.gl}, ensure_ascii=False), encoding="utf-8"); t.replace(self.datei)


def je_feld(it, preise):
    p = preise.preis(it.get("id")) if it.get("id") else None
    return None if not p else p * (it.get("count") or 1) / max(1, len(it["cells"]))

def entbehrlich(it, preise, catalog):
    """Darf zum Wegwerfen vorgeschlagen werden: Ware ohne Sammlungs-Bedarf mit bekanntem Preis – nie Ausruestung oder Unbekanntes."""
    m = catalog.get(it.get("id")) or {}
    return bool(it.get("id")) and it["id"] != "cash" and it.get("status") in ("weg", "genug", "egal") and not it.get("abgedeckt") and m.get("gruppe") not in NIE_WEG and bool(preise.preis(it["id"]))

def kurz(v):
    """1234 -> '$1,2k'"""
    if v >= 1e6: return f"${v / 1e6:.1f}M".replace(".", ",")
    if v >= 9950: return f"${v / 1e3:.0f}k"
    if v >= 1000: return f"${v / 1e3:.1f}k".replace(".", ",").replace(",0k", "k")
    return f"${v:.0f}" if v >= 1 else "<$1"
