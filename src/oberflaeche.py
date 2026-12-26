"""Ist das Inventar WIRKLICH offen – und wo liegt es?

Jedes Inventar-Fenster hat feste Beschriftungen an fester Stelle: 'TASCHE', 'AUSRUESTUNG' und die ESC-Taste unten rechts.
Dieser Anker ersetzt das Raten anhand grauer Linien (die gibt es auch in Regalen, Waenden und auf der Weltkarte):
  offenes Inventar -> Uebereinstimmung ~1.00,   alles andere -> hoechstens ~0.6
Der Test braucht nur einen schmalen Streifen vom Bildschirm und < 1 ms. Aus der Position des Ankers folgt auch die exakte
Lage der Tasche – sie muss nicht mehr gesucht werden.

Alle Masse gelten fuer 1440p, x relativ zur Bildmitte (Ultrawide: das Spiel zentriert die Fenster)."""
import json, pathlib
import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
EIGEN = ROOT / "data" / "ui_anker"            # in anderer Spielsprache selbst gelernte Titel

# Fenster-Anordnungen: Titelpositionen (x zur Mitte, y), Lage der Tasche (linke/obere Fuge), Bereich fuer das linke Fenster
NORMAL = dict(name="normal", titel={"tasche": (206, 196), "ausruestung": (870, 196)}, esc=(1038, 1210), tasche=(208.4, 246.4),
              links=(-560, 236, 176, 1190), fenster=(-570, 185, 1250, 1262))
MARKT = dict(name="markt", titel={"tasche": (144, 315), "ausruestung": (783, 315)}, esc=None, tasche=(121.4, 384.4),
             links=None, fenster=(-1270, 300, 1270, 1330))
LAYOUTS = (NORMAL, MARKT)
PITCH, COLS, ROWS = 102.83, 6, 9
OK = 0.80                                     # echte Treffer liegen bei 0.97+, falsche unter 0.67
STREIFEN = (130, 188, 1060, 356)              # beide Anordnungen: alle Titel liegen in diesem Ausschnitt


GEO = {}                                      # (Breite, Hoehe) -> (Massstab, Mitte x, oben y), falls das Spiel die Fenster anders anordnet
GEO_DATEI = ROOT / "data" / "ui_geo.json"
try: GEO.update({tuple(map(int, k.split("x"))): tuple(map(float, v)) for k, v in json.load(open(GEO_DATEI)).items() if len(v) == 3 and 0.2 < v[0] < 4})
except Exception: pass


def geo(shape):
    """Massstab und Lage der Spiel-Oberflaeche in diesem Bild (Normalfall: Hoehe/1440, waagerecht mittig)."""
    H, W = shape[:2]; return GEO.get((W, H)) or (H / 1440, W / 2, 0.0)

def skala(shape): return geo(shape)[0]

def _px(img_or_shape, x, y):
    s, cx, oy = geo(img_or_shape); return cx + x * s, oy + y * s


class Anker:
    def __init__(self):
        self.tpl = {"tasche": [], "ausruestung": [], "esc": []}
        for n in self.tpl:
            t = cv2.imread(str(ASSETS / f"ui_{n}.png"), cv2.IMREAD_GRAYSCALE)
            if t is not None: self.tpl[n].append(t)
        if EIGEN.exists():
            for n in ("tasche", "ausruestung"):
                for f in sorted(EIGEN.glob(f"{n}_*.png"))[-3:]:
                    t = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
                    if t is not None: self.tpl[n].append(t)
        self._skal = {}

    def _tpl(self, n, s):
        key = (n, round(s, 3))
        if key not in self._skal:
            self._skal[key] = [t if abs(s - 1) < 0.01 else cv2.resize(t, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) for t in self.tpl[n]]
        return self._skal[key]

    def _wert(self, img, n, x, y, ox=0, oy=0, shape=None, rand=6):
        """Beste Uebereinstimmung der Beschriftung n nahe der Soll-Position. ox/oy: Lage von img im ganzen Bild."""
        shape = shape or img.shape; s = skala(shape); best = 0.0
        px, py = _px(shape, x, y); px -= ox; py -= oy; r = max(2, int(round(rand * s)))
        for t in self._tpl(n, s):
            h, w = t.shape; x0, y0 = int(round(px)) - r, int(round(py)) - r
            c = img[max(0, y0):y0 + h + 2 * r, max(0, x0):x0 + w + 2 * r]
            if c.shape[0] < h or c.shape[1] < w: continue
            g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY) if c.ndim == 3 else c
            if float(g.max()) - float(g.min()) < 25: continue           # einfarbig: kein Text
            best = max(best, float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max()))
        return best

    # ---- Pruefungen ------------------------------------------------------------------
    def streifen_box(self, W, H):
        """Kleiner Bildschirm-Ausschnitt mit allen Titeln (fuer die billige Aufnahme) -> (x0, y0, x1, y1)."""
        (x0, y0), (x1, y1) = _px((H, W), *STREIFEN[:2]), _px((H, W), *STREIFEN[2:])
        return max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))

    def fenster_box(self, W, H, lay):
        x0, y0, x1, y1 = lay["fenster"]; (a, b), (c, d) = _px((H, W), x0, y0), _px((H, W), x1, y1)
        return max(0, int(a)), max(0, int(b)), min(W, int(c)), min(H, int(d))

    def streifen(self, crop, W, H):
        """Nur der Streifen: steht da 'TASCHE' UND 'AUSRUESTUNG'? -> Anordnung oder None."""
        ox, oy, _, _ = self.streifen_box(W, H)
        for lay in LAYOUTS:
            if all(self._wert(crop, n, x, y, ox, oy, (H, W)) >= OK for n, (x, y) in lay["titel"].items()): return lay
        return None

    def helligkeit(self, img, W, H, lay, streifen=False):
        """Wie hell steht der Titel 'TASCHE' da? (zum Erkennen, ob das Fenster noch einblendet)"""
        ox, oy = self.streifen_box(W, H)[:2] if streifen else (0, 0); s = skala((H, W))
        x, y = _px((H, W), *lay["titel"]["tasche"]); x = int(x) - ox; y = int(y) - oy
        c = img[max(0, y):int(y + 34 * s), max(0, x):int(x + 90 * s)]
        return float(np.percentile(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), 98)) if c.size else 0.0

    def zaehlen(self, img, lay):
        """Wie viele der Beschriftungen dieser Anordnung sind sichtbar? (0..3) Ein Tooltip verdeckt nie alle."""
        n = sum(self._wert(img, k, x, y) >= OK for k, (x, y) in lay["titel"].items())
        return n + (1 if lay["esc"] and self._wert(img, "esc", *lay["esc"]) >= OK else 0)

    def finde(self, img):
        """Ganzes Bild -> Anordnung, wenn mind. zwei Beschriftungen stimmen, sonst None."""
        for lay in LAYOUTS:
            if self.zaehlen(img, lay) >= 2: return lay
        return None

    def esc_sichtbar(self, img):
        """Sprachunabhaengig: die ESC-Taste im Fuss des Tasche-Fensters (rechtsbuendig: je kuerzer das Wort 'Schliessen', desto weiter rechts)."""
        s = skala(img.shape); (x0, y0), (x1, y1) = _px(img.shape, 900, 1185), _px(img.shape, 1245, 1265)
        c = img[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)]; t = self._tpl("esc", s)
        if not t or c.shape[0] < t[0].shape[0] or c.shape[1] < t[0].shape[1]: return False
        return float(cv2.matchTemplate(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), t[0], cv2.TM_CCOEFF_NORMED).max()) >= 0.75

    def kalibrieren(self, img):
        """Andere Sprache, Aufloesung oder Oberflaechen-Groesse: Inventar an sprachunabhaengigen Merkmalen suchen – die ESC-Taste unten
        rechts und das 6 x 9-Raster der Tasche darueber. Daraus Massstab und Lage bestimmen und die Titel lernen. -> True, wenn gefunden."""
        from detect import find_grids
        H, W = img.shape[:2]; g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); esc = self.tpl["esc"][0]; basis = min(H / 1440, W / 2560)
        y_ab = int(H * 0.5); klein = cv2.resize(g[y_ab:], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA); treffer = []
        for f in np.arange(0.60, 1.42, 0.03):
            s = basis * f; t = cv2.resize(esc, None, fx=s / 2, fy=s / 2, interpolation=cv2.INTER_AREA)
            if min(t.shape) < 6 or t.shape[0] > klein.shape[0] or t.shape[1] > klein.shape[1]: continue
            r = cv2.matchTemplate(klein, t, cv2.TM_CCOEFF_NORMED); _, v, _, (x, y) = cv2.minMaxLoc(r); treffer.append((v, s, x * 2, y * 2 + y_ab))
        for v, s, ex, ey in sorted(treffer, reverse=True)[:4]:
            if v < 0.55: break
            box = (max(0, int(ex - 1010 * s)), max(0, int(ey - 1040 * s)), min(W, int(ex - 60 * s)), min(H, int(ey + 10 * s)))
            for r in find_grids(img, PITCH * s, box):
                if r["cols"] != COLS or r["rows"] < 5: continue
                # gemeinsamer Abstand aus allen inneren Fugen (die aeusseren Linien sind am Fensterrand 2 px verschoben)
                xs = [(k, l[0]) for k, l in enumerate(r["xlines"])][1:-1]; ys = [(k, l[0]) for k, l in enumerate(r["ylines"])]
                M = np.array([[1, 0, k] for k, _ in xs] + [[0, 1, k] for k, _ in ys], float)
                x0, yo, pp = np.linalg.lstsq(M, np.array([v_ for _, v_ in xs + ys], float), rcond=None)[0]; s2 = pp / PITCH
                if abs(s2 / s - 1) > 0.12: continue
                # genaue Lage: ESC-Taste im vollen Bild nachmessen, dann auf die naechste Rasterzeile einrasten
                t = cv2.resize(esc, None, fx=s2, fy=s2, interpolation=cv2.INTER_AREA); rand = int(14 * s2) + 4
                a, b = max(0, ex - rand), max(0, ey - rand); c = g[b:b + t.shape[0] + 2 * rand, a:a + t.shape[1] + 2 * rand]
                if c.shape[0] < t.shape[0] or c.shape[1] < t.shape[1]: continue
                _, v2, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(c, t, cv2.TM_CCOEFF_NORMED))
                if v2 < 0.72: continue
                p = PITCH * s2; cx = x0 - NORMAL["tasche"][0] * s2; oy = b + dy - NORMAL["esc"][1] * s2; rel = (a + dx - cx) / s2
                if not 880 <= rel <= 1230: continue
                soll = oy + NORMAL["tasche"][1] * s2; k = round((soll - yo) / p); oben = yo + k * p
                if abs(oben - soll) > 14 * s2: continue
                oy = oben - NORMAL["tasche"][1] * s2; neu = (s2, cx, oy)
                normal = abs(s2 * 1440 / H - 1) < 0.007 and abs(cx - W / 2) < 5 and abs(oy) < 5
                if normal: GEO.pop((W, H), None)
                else: GEO[(W, H)] = neu
                self._skal.clear()
                if self.finde(img) is None and not (self.titel_lernen(img) and self.finde(img)): GEO.pop((W, H), None); continue
                try: json.dump({f"{a_}x{b_}": list(w_) for (a_, b_), w_ in GEO.items()}, open(GEO_DATEI, "w"))
                except OSError: pass
                self.gefunden = f"Massstab {s2:.3f} (normal {H / 1440:.3f}), Mitte {cx:.0f}/{W // 2}, oben {oy:.0f}, ESC {v2:.2f}"; return True
        return False

    def titel_lernen(self, img):
        """Andere Spielsprache: Titel an den Soll-Positionen als neue Vorlagen merken (nur wenn dort klar Text steht)."""
        s = skala(img.shape); ok = 0
        for n, (x, y) in NORMAL["titel"].items():
            px, py = _px(img.shape, x, y); c = img[int(py):int(py + 34 * s), int(px):int(px + 150 * s)]
            if c.size == 0: continue
            g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY); m = g > 170; cols = np.where(m.any(0))[0]
            if len(cols) < 8 * s or m.mean() > 0.5: continue
            t = g[:, :min(g.shape[1], int(cols.max() + 4))]
            if abs(s - 1) > 0.01: t = cv2.resize(t, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_CUBIC)
            try:
                EIGEN.mkdir(parents=True, exist_ok=True)
                nr = len(list(EIGEN.glob(f"{n}_*.png"))) + 1
                cv2.imwrite(str(EIGEN / f"{n}_{nr}.png"), t)
            except Exception: pass
            self.tpl[n].append(t); ok += 1
        self._skal.clear(); return ok == 2

    # ---- Lage der Raster --------------------------------------------------------------
    @staticmethod
    def tasche(img_shape, lay):
        """Exaktes Raster der Tasche (6 x 9) aus der Anordnung."""
        s = skala(img_shape); x, y = _px(img_shape, *lay["tasche"]); p = PITCH * s
        xl = [(int(round(x + i * p)), int(round(x + i * p)) + 2) for i in range(COLS + 1)]
        yl = [(int(round(y + i * p)), int(round(y + i * p)) + 2) for i in range(ROWS + 1)]
        return dict(xlines=xl, ylines=yl, cols=COLS, rows=ROWS, pitch=p, is_bag=True, fahrzeug=False)

    @staticmethod
    def links_box(img_shape, lay):
        if not lay["links"]: return None
        x0, y0, x1, y1 = lay["links"]; (a, b), (c, d) = _px(img_shape, x0, y0), _px(img_shape, x1, y1)
        return max(0, int(a)), max(0, int(b)), min(img_shape[1], int(c)), min(img_shape[0], int(d))


def _lime(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (26, 141, 160), (46, 255, 255))


def links_raster(img, lay):
    """Raster des linken Fensters (Lager / Kofferraum / Sammeltisch). Das Spiel zeichnet es immer 6 Zellen breit an fast
    fester Stelle -> das bekannte Raster wird eingepasst statt frei gesucht (keine fehlenden/erfundenen Spalten mehr).
    -> dict(xlines, ylines, cols, rows, pitch, reiter) oder None, wenn links kein Fenster offen ist."""
    box = Anker.links_box(img.shape, lay)
    if box is None: return None
    from detect import line_masks
    X0, Y0, X1, Y1 = box; s = skala(img.shape); p = PITCH * s
    crop = np.ascontiguousarray(img[Y0:Y1, X0:X1]); h, w = crop.shape[:2]
    V, Hm, _ = line_masks(crop, img.shape[0])
    soll = _px(img.shape, -478, 0)[0] - X0                                # linke Fuge (1242 bei 3440x1440)
    # 1) waagerechte Lage: die 5 inneren senkrechten Fugen
    vp = V.sum(0).astype(np.int64); bx = (-1, None)
    for x in range(int(soll - 6 * s), int(soll + 14 * s) + 1):
        xs = [int(round(x + k * p)) for k in range(1, COLS)]
        v = sum(int(vp[a:a + 3].max()) for a in xs if 0 <= a < w - 3)
        if v > bx[0]: bx = (v, x)
    if bx[1] is None or bx[0] < 1.5 * p: return None
    # mehrere x mit gleichem Wert (Fuge ist 3 px breit) -> Mitte des Plateaus
    gut = [x for x in range(int(soll - 6 * s), int(soll + 14 * s) + 1)
           if sum(int(vp[int(round(x + k * p)):int(round(x + k * p)) + 3].max()) for k in range(1, COLS)) >= bx[0] * 0.995]
    x0 = gut[len(gut) // 2]
    xin = [int(round(x0 + k * p)) for k in range(1, COLS)]; xe = min(w, int(round(x0 + COLS * p)))
    # 2) senkrechte Lage (Phase)
    hp = Hm[:, max(0, x0):xe].sum(1).astype(np.int64); by = (-1, None)
    for o in range(int(round(p))):
        ys = [int(round(o + k * p)) for k in range(int(h / p) + 1)]
        v = sum(int(hp[a:a + 3].max()) for a in ys if a < h - 3)
        if v > by[0]: by = (v, o)
    if by[1] is None or by[0] < 1.5 * p: return None
    gut = [o for o in range(int(round(p))) if sum(int(hp[int(round(o + k * p)):int(round(o + k * p)) + 3].max())
                                                  for k in range(int(h / p) + 1) if int(round(o + k * p)) < h - 3) >= by[0] * 0.995]
    ph = gut[len(gut) // 2]
    # 3) Welche Zeilen gehoeren dazu? Zeile gilt, wenn dort senkrechte Fugen sichtbar sind
    zeilen = []
    for k in range(-1, int(h / p) + 1):
        a, b = int(round(ph + k * p)) + 4, int(round(ph + (k + 1) * p)) - 4
        if a < 0 or b > h: continue
        cov = [float(V[a:b, max(0, x - 2):x + 4].max(1).mean()) for x in xin]
        zeilen.append((k, sum(c >= 0.6 for c in cov)))
    da = [k for k, n in zeilen if n >= 1]
    if len(da) < 2 or sum(n for _, n in zeilen) < 5: return None
    # oben: Fenster-Reiter (Kofferraum/Sammeltisch) begrenzen, sonst beginnt das Raster immer direkt unter dem Titel
    rx = crop[:int(130 * s), max(0, x0):xe]; zl = np.where((_lime(rx) > 0).mean(1) > 0.10)[0]
    reiter = len(zl) > 0.25 * p
    oben = zl.max() + 2 if reiter else int(_px(img.shape, 0, 244)[1] - Y0) - 4 * s
    k0 = int(np.ceil((oben - 6 * s - ph) / p)); k1 = max(da) + 1
    k0 = max(k0, int(np.ceil(-ph / p))); n = k1 - k0
    if not 2 <= n <= 10: return None
    xl = [(int(round(x0 + X0 + i * p)), int(round(x0 + X0 + i * p)) + 2) for i in range(COLS + 1)]
    yl = [(int(round(ph + Y0 + (k0 + i) * p)), int(round(ph + Y0 + (k0 + i) * p)) + 2) for i in range(n + 1)]
    return dict(xlines=xl, ylines=yl, cols=COLS, rows=n, pitch=p, reiter=bool(reiter), is_bag=False)
