"""Ort-Fingerabdruck eines geoeffneten Behaelters: Minikarte + Szene um das Inventar (ORB-Merkmale).
Damit wird ein Lager am ORT wiedererkannt – auch wenn sich sein Inhalt komplett geaendert hat oder es leer ist."""
import cv2, numpy as np

def safe_area(W, H):
    """HUD ist an einem 16:9-Bereich ausgerichtet (Ultrawide: Raender links/rechts)."""
    sw = min(W, int(H * 16 / 9)); return (W - sw) // 2, sw

def minimap(img):
    H, W = img.shape[:2]; sx, sw = safe_area(W, H)
    x0, x1, y0, y1 = int(sx + 0.022 * sw), int(sx + 0.132 * sw), int(0.037 * H), int(0.204 * H)
    g = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (64, 64), interpolation=cv2.INTER_AREA)

def scene_mask(img, grids):
    """Alles ausser UI: Panels, Minikarte, Kompass, Chat, Lebensbalken/Schnellleiste."""
    H, W = img.shape[:2]; sx, sw = safe_area(W, H); m = np.full((H, W), 255, np.uint8)
    m[:int(0.09 * H), :] = 0                                    # Kompass, FPS, Hinweistext oben
    m[int(0.80 * H):, :] = 0                                    # Chat, Lebensbalken, Schnellleiste
    m[:int(0.22 * H), :int(sx + 0.15 * sw)] = 0                 # Minikarte
    if grids:
        p = grids[0]["pitch"]
        x0 = min(g["xlines"][0][0] for g in grids) - int(0.35 * p); x1 = max(g["xlines"][-1][1] for g in grids) + int(4.8 * p)
        y0 = min(g["ylines"][0][0] for g in grids) - int(1.7 * p); y1 = max(g["ylines"][-1][1] for g in grids) + int(1.4 * p)
        m[max(0, y0):y1, max(0, x0):x1] = 0                     # Panels inkl. Ausruestung
    return m

_orb = None
def fingerprint(img, grids):
    global _orb
    _orb = _orb or cv2.ORB_create(nfeatures=1000, fastThreshold=10)
    small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    mask = cv2.resize(scene_mask(img, grids), (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    kp, des = _orb.detectAndCompute(g, mask)
    pts = np.float32([k.pt for k in kp]) if kp else np.zeros((0, 2), np.float32)
    return {"pts": pts, "des": des if des is not None else np.zeros((0, 32), np.uint8)}

def compare(a, b):
    """Anzahl geometrisch konsistenter Merkmals-Paare (Fundamentalmatrix, verkraftet andere Blickwinkel).
    Gleiche Stelle (auch aus anderem Winkel): ca. 25+, andere Stelle: praktisch 0."""
    if a is None or b is None or len(a["des"]) < 10 or len(b["des"]) < 10: return 0
    good = [m for m, n in (x for x in _bf().knnMatch(a["des"], b["des"], k=2) if len(x) == 2) if m.distance < 0.75 * n.distance]
    uniq = {}
    for m in good:                                   # jedes Ziel-Merkmal nur einmal (sonst "passt" alles auf einen Punkt)
        if m.trainIdx not in uniq or m.distance < uniq[m.trainIdx].distance: uniq[m.trainIdx] = m
    good = list(uniq.values())
    if len(good) < 8: return 0
    src = a["pts"][[m.queryIdx for m in good]]; dst = b["pts"][[m.trainIdx for m in good]]
    try: F, inl = cv2.findFundamentalMat(src, dst, cv2.FM_RANSAC, 3.0, 0.99)
    except cv2.error: return 0
    if inl is None or F is None or F.shape != (3, 3): return 0
    keep = inl.ravel() > 0
    # raeumlich verteilt? (viele Treffer auf winziger Flaeche = Zufall)
    d = dst[keep]
    if len(d) < 8 or np.ptp(d[:, 0]) * np.ptp(d[:, 1]) < 400: return 0
    return int(np.count_nonzero(keep))

_bfm = None
def _bf():
    global _bfm
    _bfm = _bfm or cv2.BFMatcher(cv2.NORM_HAMMING); return _bfm

def best(fp, fps): return max([compare(fp, f) for f in fps] or [0])

def save(path, fps, maps=()):
    d = {}
    for i, f in enumerate(fps): d[f"pts{i}"], d[f"des{i}"] = f["pts"], f["des"]
    for i, m in enumerate(maps): d[f"map{i}"], d[f"mok{i}"] = m["m"], m["ok"]
    np.savez_compressed(path, **d)

def load(path):
    """-> (Szene-Fingerabdruecke, Minikarten)"""
    try:
        d = np.load(path); n = len([k for k in d.files if k.startswith("pts")]); k = len([x for x in d.files if x.startswith("map")])
        return ([{"pts": d[f"pts{i}"], "des": d[f"des{i}"]} for i in range(n)],
                [{"m": d[f"map{i}"], "ok": d[f"mok{i}"]} for i in range(k)])
    except Exception: return [], []


# ---------- Minikarte: Position im Gebaeude/auf der Karte ----------
# Die Minikarte dreht sich mit der Blickrichtung, der Spieler ist immer in der Mitte.
# Gleiche Stelle  -> Karten sind bis auf eine Drehung gleich (Korrelation ~0.95+).
# 1 m daneben     -> Hauswand/Strassen liegen woanders relativ zur Mitte (~0.85 und weniger).
MAP_N = 121

def map_fingerprint(img):
    H, W = img.shape[:2]; sx, sw = safe_area(W, H)
    x0, x1, y0, y1 = int(sx + 0.0156 * sw), int(sx + 0.1258 * sw), int(0.0375 * H), int(0.2056 * H)
    c = img[y0:y1, x0:x1]
    if c.size == 0: return None
    h, w = c.shape[:2]; cx, cy = w / 2, h / 2; r = 0.47 * min(w, h); N = MAP_N
    s = N / (2 * r); M = np.float32([[s, 0, N / 2 - s * cx], [0, s, N / 2 - s * cy]])
    c = cv2.warpAffine(c, M, (N, N), flags=cv2.INTER_AREA)
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV); g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # Spielerpfeil + Haus-Symbole (kraeftig gelbgruen/orange, drehen nicht mit) ausblenden
    icon = ((hsv[..., 1] > 140) & (hsv[..., 2] > 150) & ((hsv[..., 0] < 50) | (hsv[..., 0] > 125))).astype(np.uint8)      # auch Lila/Pink der Mitspieler
    icon = cv2.dilate(icon, np.ones((7, 7), np.uint8))
    m = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    m[icon > 0] = 0; m = cv2.GaussianBlur(m, (0, 0), 1.0)
    yy, xx = np.mgrid[:N, :N]; d = np.hypot(xx - N / 2, yy - N / 2)
    ok = ((d < N / 2 - 1) & (d > 10) & (icon == 0)).astype(np.uint8)
    if float(m[ok > 0].std()) < 1.0: return None            # leere/verdeckte Karte
    return {"m": m.astype(np.float32), "ok": ok}

def _ncc(A, okA, B, okB):
    k = (okA > 0) & (okB > 0)
    if k.sum() < 200: return -1.0
    x = A[k] - A[k].mean(); y = B[k] - B[k].mean(); d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 0 else -1.0

_G = MAP_N // 2 + 1                      # grobe Stufe: halbe Groesse
_WINKEL = list(range(0, 360, 6))

def _klein(a):
    return (cv2.resize(a["m"], (_G, _G), interpolation=cv2.INTER_AREA), cv2.resize(a["ok"], (_G, _G), interpolation=cv2.INTER_NEAREST))

class _Gedreht:
    """Eine Minikarte in allen Drehungen – einmal berechnen, dann gegen beliebig viele gespeicherte Karten in einem Rutsch."""
    def __init__(self, a):
        M, K = _klein(a); A, O = [], []
        for w in _WINKEL:
            R = cv2.getRotationMatrix2D((_G / 2, _G / 2), w, 1)
            A.append(cv2.warpAffine(M, R, (_G, _G)).reshape(-1)); O.append((cv2.warpAffine(K, R, (_G, _G), flags=cv2.INTER_NEAREST) > 0).reshape(-1))
        self.O = np.stack(O).astype(np.float32); self.A = np.stack(A).astype(np.float32) * self.O; self.A2 = self.A * self.A

    def grob(self, B, OB):
        """B, OB: (n, pixel) gespeicherte Karten -> (beste Korrelation, Winkel) je Karte"""
        n = self.O @ OB.T; sa = self.A @ OB.T; sb = self.O @ B.T; sab = self.A @ B.T; saa = self.A2 @ OB.T; sbb = self.O @ (B * B).T
        m = np.maximum(n, 1); va = np.maximum(saa - sa * sa / m, 0); vb = np.maximum(sbb - sb * sb / m, 0)
        r = (sab - sa * sb / m) / np.sqrt(np.maximum(va * vb, 1e-6)); r[n < 200] = -1
        i = r.argmax(0); return r[i, np.arange(r.shape[1])], [_WINKEL[j] for j in i]

def _fein_w(a, b, w):
    """wie _fein, liefert zusaetzlich den besten Winkel"""
    N = MAP_N; best = (-1.0, w)
    for ang in range(w - 5, w + 6):
        R = cv2.getRotationMatrix2D((N / 2, N / 2), ang, 1)
        best = max(best, (_ncc(cv2.warpAffine(a["m"], R, (N, N)), cv2.warpAffine(a["ok"], R, (N, N), flags=cv2.INTER_NEAREST), b["m"], b["ok"]), ang))
    return best

def drehung(mp, karten, ab=0.92):
    """Wie weit ist die Blickrichtung (Grad) von den gespeicherten Ansichten derselben Stelle entfernt? None, wenn keine passt.
    Zwei Schraenke nebeneinander: gleiche Stelle auf der Karte, aber andere Blickrichtung."""
    if mp is None or not karten: return None
    B, OB = zip(*[(m.reshape(-1).astype(np.float32) * (o > 0).reshape(-1), (o > 0).reshape(-1).astype(np.float32)) for m, o in map(_klein, karten)])
    _, ws = _Gedreht(mp).grob(np.stack(B), np.stack(OB)); out = None
    for k, w in zip(karten, ws):
        v, a = _fein_w(mp, k, w)
        if v >= ab: d = abs((a + 180) % 360 - 180); out = d if out is None else min(out, d)
    return out

def _fein(a, b, w):
    """Genauer Vergleich in voller Groesse; w = Drehung von a gegenueber b (+-5 Grad)."""
    N = MAP_N; best = -1.0
    for ang in range(w - 5, w + 6):
        R = cv2.getRotationMatrix2D((N / 2, N / 2), ang, 1)
        best = max(best, _ncc(cv2.warpAffine(a["m"], R, (N, N)), cv2.warpAffine(a["ok"], R, (N, N), flags=cv2.INTER_NEAREST), b["m"], b["ok"]))
    return best

def map_viele(mp, karten):
    """karten: {cid: [karte, ...]} -> {cid: beste Korrelation}. Genau gerechnet wird nur, was grob ueberhaupt in Frage kommt."""
    if mp is None: return {}
    liste = [(cid, k) for cid, ks in karten.items() for k in ks]
    if not liste: return {}
    B, OB = [], []
    for _, k in liste:
        if "_kl" not in k:
            m, o = _klein(k); o = (o > 0).reshape(-1).astype(np.float32); k["_kl"] = (m.reshape(-1).astype(np.float32) * o, o)
        B.append(k["_kl"][0]); OB.append(k["_kl"][1])
    r, w = _Gedreht(mp).grob(np.stack(B), np.stack(OB)); out = {}
    for i in np.argsort(-r):
        cid, k = liste[i]; v = float(r[i])
        if v >= 0.55 and out.get(cid, -1) < 0.97: v = max(v if v < 0.8 else 0.0, _fein(mp, k, w[i]))
        out[cid] = max(out.get(cid, -1.0), v)
    return out

def map_compare(a, b):
    """Beste Korrelation ueber alle Drehungen."""
    if a is None or b is None: return None
    return map_viele(a, {0: [b]}).get(0)

def map_best(mp, maps): return map_viele(mp, {0: list(maps)}).get(0) if (mp is not None and maps) else None
