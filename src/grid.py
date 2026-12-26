"""Items in einem erkannten Raster finden: leer/belegt, zusammenhaengende Zellen, Seltenheitsfarbe."""
import cv2, numpy as np
from detect import cell_box

def classify(bgr):
    hsv = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0]
    h, s, v = int(hsv[0]), int(hsv[1]), int(hsv[2])
    if s < 45: return "grau", (h, s, v)
    if 15 <= h <= 35: return "gold", (h, s, v)
    if 36 <= h <= 90: return "gruen", (h, s, v)
    if 120 <= h <= 170: return "lila", (h, s, v)
    if h < 10 or h > 170: return "rot", (h, s, v)
    return "?", (h, s, v)

def icon_texture(img, box):
    x0, y0, x1, y1 = box; m = (x1 - x0) // 5
    core = cv2.cvtColor(img[y0+m:y1-m, x0+m:x1-m], cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(core, cv2.CV_64F).var())

def smooth_corners(img, box):
    """Item-Zellen haben einen deckenden, glatten Hintergrund in den linken Ecken; durchscheinende Spielwelt nicht."""
    x0, y0, x1, y1 = box
    tl = img[y0+3:y0+9, x0+3:x0+16].astype(float); bl = img[y1-9:y1-3, x0+3:x0+16].astype(float)
    return min(tl.std(1).max(), bl.std(1).max())   # nur waagerecht; eine glatte Ecke genuegt (Haltbarkeitsleiste/Icon in der anderen)

def bottom_color(img, box):
    """Seltenheitsfarbe: unterer Streifen der Zelle (Verlauf unten am kraeftigsten), Stack-Zahl rechts ausgespart."""
    x0, y0, x1, y1 = box; s = x1 - x0
    return np.median(img[y1-10:y1-3, x0+4:x1-int(s*0.42)].reshape(-1, 3), axis=0)

def _neutral(px):
    """Fugenfarbe: wenig gesaettigt (Hintergrund scheint leicht getoent durch) und kein Lila (G < B und G < R)."""
    b, g, r = px[..., 0], px[..., 1], px[..., 2]
    mx = np.maximum(np.maximum(b, g), r); mn = np.minimum(np.minimum(b, g), r)
    purple = (g < b - 4) & (g < r - 4)
    return (mx - mn <= 30) & ~purple & (mx >= 45) & (mx <= 120)

def gap_share(img, grid, a, b):
    """Anteil der Fugenlaenge zwischen Zelle a und b mit Trennlinie. ~1.0 = zwei Items, klein = ein Item."""
    x0, y0, x1, y1 = cell_box(grid, *a)
    if a[1] == b[1]:
        gx = grid["xlines"][a[0] + 1][0]; P = img[y0+3:y1-3, gx-4:gx+7].astype(int)   # nur kleiner Ausschnitt
        band = P[:, 4:7]; lo = P[:, 0][:, None]; hi = P[:, 10][:, None]
    else:
        gy = grid["ylines"][a[1] + 1][0]; P = img[gy-4:gy+7, x0+3:x1-3].astype(int).transpose(1, 0, 2)
        band = P[:, 4:7]; lo = P[:, 0][:, None]; hi = P[:, 10][:, None]
    dl = np.abs(band - lo).sum(-1); dh = np.abs(band - hi).sum(-1)
    # a) getoente Fuge (Hintergrund scheint durch): hebt sich zu BEIDEN Seiten ab
    tinted = _neutral(band) & (dl >= 15) & (dh >= 15)
    # b) reine graue Fuge: hebt sich zu mindestens EINER Seite ab (z. B. neben grauen Items)
    b_, g_, r_ = band[..., 0], band[..., 1], band[..., 2]
    mx = np.maximum(np.maximum(b_, g_), r_); mn = np.minimum(np.minimum(b_, g_), r_)
    gray = (mx - mn <= 24) & (g_ - b_ >= -1) & (r_ - g_ >= -3) & (mx >= 45) & (mx <= 110) & (np.maximum(dl, dh) >= 20)
    return float((tinted | gray).any(axis=1).mean())

# Hintergrund-Verlauf echter Items (unterer Streifen, OpenCV-HSV) – gemessen an deinen Bildern
SELTENHEIT_HSV = {"lila": (144, 122, 107), "gruen": (55, 121, 74), "gold": (24, 206, 156), "rot": (7, 152, 185)}


def _strip_hsv(img, box, oben=False):
    x0, y0, x1, y1 = box; s = x1 - x0
    ys = slice(y0 + 3, y0 + 10) if oben else slice(y1 - 10, y1 - 3)
    px = img[ys, x0 + 4:x1 - int(s * 0.42)].reshape(-1, 3)
    return cv2.cvtColor(np.uint8([[np.median(px, 0)]]), cv2.COLOR_BGR2HSV)[0, 0].astype(int)


def item_hintergrund(img, box):
    """Hat die Zelle den deckenden Seltenheits-Hintergrund eines Items (grau/gruen/lila/gold/rot mit Verlauf)?
    Leere Felder zeigen die Spielwelt, Mauszeiger oder Tooltips – dort passt keine dieser Farben."""
    b = _strip_hsv(img, box)
    for H, S, V in SELTENHEIT_HSV.values():
        dh = min(abs(b[0] - H), 180 - abs(b[0] - H))
        if dh * 2 + abs(b[1] - S) / 3 + abs(b[2] - V) / 2 < 12: return True
    t = _strip_hsv(img, box, oben=True)                       # grau: entsaettigt, unten heller als oben
    return bool(b[1] < 25 and 48 <= b[2] <= 64 and b[2] - t[2] >= 10)


def analyze(img, grid):
    cells = {}
    for r in range(grid["rows"]):
        for c in range(grid["cols"]):
            box = cell_box(grid, c, r)
            cells[(c, r)] = dict(box=box, leer=icon_texture(img, box) < 100 or smooth_corners(img, box) > 3.0)
    # Scheinbar leere Zellen ohne Trennfuge zu einem belegten Nachbarn gehoeren zum Item (z. B. Schalldaempfer-Spitze einer Waffe)
    changed = True
    while changed:
        changed = False
        for (c, r), v in cells.items():
            if not v["leer"]: continue
            for n in ((c - 1, r), (c + 1, r), (c, r - 1), (c, r + 1)):
                if n in cells and not cells[n]["leer"]:
                    a, b = ((c, r), n) if (c, r) < n else (n, (c, r))
                    if gap_share(img, grid, a, b) < 0.3: v["leer"] = False; changed = True; break
    occ = [k for k, v in cells.items() if not v["leer"]]
    kanten = {}
    for (c, r) in occ:
        for n in ((c + 1, r), (c, r + 1)):
            if n in cells and not cells[n]["leer"]: kanten[((c, r), n)] = gap_share(img, grid, (c, r), n)
    def gruppen(zellen, schwelle):
        """Zellen ohne sichtbare Trennfuge zusammenfassen."""
        parent = {k: k for k in zellen}
        def f(k):
            while parent[k] != k: parent[k] = parent[parent[k]]; k = parent[k]
            return k
        for (a, b), v in kanten.items():
            if a in parent and b in parent and v < schwelle: parent[f(b)] = f(a)
        g = {}
        for k in zellen: g.setdefault(f(k), []).append(k)
        return list(g.values())
    def rechteck(cs):
        x, y = [c for c, _ in cs], [r for _, r in cs]
        return (max(x) - min(x) + 1) * (max(y) - min(y) + 1) == len(cs)
    # Trennfugen: verschiedene Items >= 0.81, innerhalb eines Items <= 0.73 (gemessen). Jedes Item ist ein volles Rechteck –
    # kommt etwas anderes heraus, war eine Fuge schlecht sichtbar -> strenger trennen.
    groups = {}
    for cs in gruppen(occ, 0.77):
        teile = [cs]
        for schwelle in (0.6, 0.45):
            teile = [t for x in teile for t in ([x] if rechteck(x) else gruppen(x, schwelle))]
        for t in teile: groups[t[0]] = t
    items = []
    for cs in groups.values():
        cs = sorted(cs); bottom = max(r for _, r in cs)
        col = np.median([bottom_color(img, cells[k]["box"]) for k in cs if k[1] == bottom], axis=0)
        farbe, hsv = classify(col)
        boxes = [cells[k]["box"] for k in cs]
        bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        hg = any(item_hintergrund(img, cells[k]["box"]) for k in cs if k[1] == bottom)
        items.append(dict(farbe=farbe, cells=cs, bbox=bbox, hintergrund=hg,
                          size=(max(c for c, _ in cs) - min(c for c, _ in cs) + 1, bottom - min(r for _, r in cs) + 1)))
    return sorted(items, key=lambda i: (i["cells"][0][1], i["cells"][0][0]))

COL = {"gold": (0, 200, 255), "lila": (255, 0, 200), "gruen": (0, 220, 0), "grau": (180, 180, 180), "rot": (0, 0, 255), "?": (0, 255, 255)}

def draw(img, items, label=None):
    out = img
    for it in items:
        x0, y0, x1, y1 = it["bbox"]
        cv2.rectangle(out, (x0+2, y0+2), (x1-2, y1-2), COL[it["farbe"]], 4)
        cv2.putText(out, label(it) if label else it["farbe"], (x0+6, y0+22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, COL[it["farbe"]], 2)
    return out


def has_lupe(img, bbox, pitch):
    """Lupe unten links = das Spiel markiert das Item als 'fuer den Sammeltisch gesucht'."""
    x0, y0, x1, y1 = bbox; z = int(0.36 * pitch)
    reg = img[max(0, y1 - z):y1, x0:x0 + z]
    if reg.size == 0: return False
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    w = ((hsv[..., 2] > 200) & (hsv[..., 1] < 50)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(w, 8)
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        if 0.14 * pitch <= ww <= 0.32 * pitch and 0.14 * pitch <= hh <= 0.32 * pitch and 0.12 < a / (ww * hh) < 0.5:
            return True
    return False
