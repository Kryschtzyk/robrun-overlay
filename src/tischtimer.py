"""Countdown 'Sammlung aktualisieren' am Sammeltisch lesen (rote Ziffern MM:SS rechts unter dem Tisch-Raster).
- jeder Tab hat seinen eigenen Countdown (10 min)
- fehlende Ziffern-Vorlagen (z. B. 1, 4, 6, 7) lernen sich selbst aus dem weiterlaufenden Countdown
- eine Zeit gilt erst, wenn zwei Lesungen im Abstand >= 1 s zusammenpassen."""
import json, pathlib, time
import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEED = ROOT / "assets" / "tisch_ziffern.json"
LERN = ROOT / "data" / "tisch_ziffern.json"
GW, GH = 12, 24


def region(img, g):
    p = g["pitch"]; x0 = g["xlines"][0][0]; xe = g["xlines"][-1][0]; yb = g["ylines"][-1][1]
    ya, yz = int(yb + 0.1 * p), int(yb + 0.75 * p); xa, xz = int(x0 + 3.9 * p), int(xe - 0.35 * p)
    if yz > img.shape[0] or xa >= xz: return None
    return img[ya:yz, xa:xz]


def glyphen(img, g):
    """-> (liste 12x24-Rotkarten der 4 Ziffern | None, anzahl roter Pixel)."""
    r = region(img, g)
    if r is None: return None, 0
    hsv = cv2.cvtColor(r, cv2.COLOR_BGR2HSV)
    hue = (hsv[..., 0] <= 10) | (hsv[..., 0] >= 165)
    m = (hue & (hsv[..., 1] > 90) & (hsv[..., 2] > 110)).astype(np.uint8); n = int(m.sum())
    if n < 40: return None, n
    red = hsv[..., 2].astype(np.float32) / 255 * (hsv[..., 1] / 255.0) * hue
    ys = np.where(m.sum(1) > 0)[0]; y0, y1 = ys.min(), ys.max() + 1; hgt = y1 - y0
    if hgt < 0.12 * g["pitch"]: return None, n
    cols = m[y0:y1].sum(0) > 0; segs = []; i = 0
    while i < len(cols):
        if cols[i]:
            j = i
            while j + 1 < len(cols) and cols[j + 1]: j += 1
            segs.append((i, j + 1)); i = j + 1
        else: i += 1
    out = []
    for a, b in segs:
        if (b - a) < 0.3 * hgt: continue                     # Doppelpunkt
        if (b - a) > 0.75 * hgt: return None, n              # Ziffern kleben zusammen
        out.append(cv2.resize(red[y0:y1, a:b], (GW, GH), interpolation=cv2.INTER_AREA))
    return (out if len(out) == 4 else None), n


def _ncc(a, b):
    a = a - a.mean(); b = b - b.mean(); d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


class TischTimer:
    def __init__(self):
        self.vorl = {}
        for f in (SEED, LERN):
            try:
                for d, lst in json.load(open(f)).items():
                    self.vorl.setdefault(d, []).extend(np.array(v, np.float32).reshape(GH, GW) for v in lst)
            except Exception: pass
        self.ref = {}           # tab -> (zeit, sekunden) letzte bestaetigte Lesung
        self.roh = {}           # tab -> (zeit, sekunden) letzte unbestaetigte Lesung

    def _speichern(self):
        try:
            seed = set(json.load(open(SEED)).keys()) if SEED.exists() else set()
            d = {k: [np.round(v, 3).ravel().tolist() for v in lst[-4:]] for k, lst in self.vorl.items() if k not in seed}
            LERN.parent.mkdir(exist_ok=True); json.dump(d, open(LERN, "w"))
        except Exception: pass

    def klasse(self, gl):
        sc = sorted(((max(_ncc(gl, t) for t in lst), d) for d, lst in self.vorl.items()), reverse=True)
        if not sc: return 0.0, None
        s, d = sc[0]
        top = {x for v, x in sc if v >= s - 0.06}
        if d in ("0", "8", "9") and top & {"0", "8", "9"} == top and len(top) > 1:   # 0/8/9 unterscheiden sich nur am Mittelsteg
            mid = float(gl[10:14, 4:8].mean())
            d = "0" if mid < 0.40 else ("8" if mid > 0.59 else "9")
            if d not in top: return 0.0, None
        return s, d

    def lesen(self, img, g, tab, now=None):
        """-> ('laeuft', rest_s) | ('bereit', 0) | (None, None) solange unsicher."""
        now = now or time.time()
        gl, n = glyphen(img, g)
        if gl is None:
            return ("bereit", 0) if n == 0 else (None, None)
        res = [self.klasse(x) for x in gl]
        ok = all(s >= 0.85 and d for s, d in res)
        ref = self.ref.get(tab)
        if ref and 0 <= now - ref[0] < 600:
            erw = max(0, int(round(ref[1] - (now - ref[0])))); ez = f"{erw // 60:02d}{erw % 60:02d}"
            if not ok:     # unbekannte Ziffern: aus der Erwartung lernen, wenn die sicheren Stellen passen
                sicher = [d == z for (s, d), z in zip(res, ez) if s >= 0.85 and d]
                if len(sicher) >= 2 and all(sicher):
                    for x, (s, d), z in zip(gl, res, ez):
                        if not (s >= 0.85 and d == z): self.vorl.setdefault(z, []).append(x)
                    self._speichern(); self.ref[tab] = (now, erw); return ("laeuft", erw)
                return (None, None)
        if not ok: return (None, None)
        z = "".join(d for _, d in res)
        if int(z[2:]) > 59: return (None, None)
        sek = int(z[:2]) * 60 + int(z[2:])
        if sek > 600: return (None, None)
        if ref and 0 <= now - ref[0] < 600 and abs(sek - (ref[1] - (now - ref[0]))) <= 1.5:
            self.ref[tab] = (now, sek); return ("laeuft", sek)
        r0 = self.roh.get(tab); self.roh[tab] = (now, sek)
        if r0 and 0.8 <= now - r0[0] <= 30 and abs(sek - (r0[1] - (now - r0[0]))) <= 1.2:   # zwei Lesungen passen zusammen
            self.ref[tab] = (now, sek); return ("laeuft", sek)
        return (None, None)
