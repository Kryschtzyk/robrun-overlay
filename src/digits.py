"""Stack-Zahlen unten rechts in Item-Zellen lesen. Vorlagen stammen aus den Geldbetraegen der Panel-Koepfe."""
import json, pathlib, cv2, numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
TPL_FILE = ROOT / "data/digits.json"
W, H = 10, 16

def _norm(gray_crop):
    g = cv2.resize(gray_crop.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
    g -= g.mean(); n = np.linalg.norm(g); return g / n if n else g

def components(gray, thr=150, min_h=8):
    n, lab, st, _ = cv2.connectedComponentsWithStats((gray > thr).astype(np.uint8), 8)
    return sorted([tuple(int(v) for v in s[:4]) for s in st[1:] if s[3] >= min_h], key=lambda s: s[0])

def build_templates(samples):
    """samples: [(bgr_crop, 'text')] – Text ohne '$' und '.', Komponenten >= 8 px hoch, '$' wird uebersprungen."""
    tpl = {}
    for crop, text in samples:
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        comps = [c for c in components(g) if c[3] <= 17]           # '$' (20 hoch) und '?'-Kreis fallen raus
        assert len(comps) == len(text), (text, comps)
        for (x, y, w, h), ch in zip(comps, text):
            tpl.setdefault(ch, []).append(dict(v=_norm(g[y:y+h, x:x+w]).tolist(), ar=w / h))
    return tpl

class DigitReader:
    def __init__(self):
        raw = json.load(open(TPL_FILE))
        self.tpl = [(ch, np.array(t["v"], np.float32), t["ar"]) for ch, lst in raw.items() for t in lst]

    def read_glyph(self, g, comp):
        x, y, w, h = comp; v = _norm(g[y:y+h, x:x+w]); ar = w / h
        best = max(((float((v * t).sum()) - 0.8 * abs(ar - tar), ch) for ch, t, tar in self.tpl))
        return best[1], best[0]

    def read_geld(self, img, bbox, pitch):
        """Betrag auf einem Bargeld-Stapel ('$19.979') -> 19979. None, wenn nicht sicher lesbar."""
        x0, y0, x1, y1 = bbox; s = pitch / 102.83
        c = img[int(y1 - 32 * s):int(y1 - 1), int(x0 + 4 * s):int(x1 - 1)]
        if abs(s - 1) > 0.02: c = cv2.resize(c, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_CUBIC)
        g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY); sat = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)[..., 1]
        for thr in (185, 200, 170, 215):          # der Schein dahinter ist hell -> mehrere Schwellen
            n, lab, st, _ = cv2.connectedComponentsWithStats(((g > thr) & (sat < 60)).astype(np.uint8), 8)
            k = sorted([tuple(int(v) for v in q[:4]) for q in st[1:] if 12 <= q[3] <= 24 and 3 <= q[2] <= 14], key=lambda q: q[0])
            if not k or k[-1][0] + k[-1][2] < g.shape[1] - 14: continue
            out = ""; rest = k[-1][0] + k[-1][2]
            for q in reversed(k):
                if rest - (q[0] + q[2]) > 12 or abs(q[1] + q[3] - (k[-1][1] + k[-1][3])) > 4: break
                if q[3] >= 18:                    # '$' ist hoeher als die Ziffern -> Betrag vollstaendig
                    if out: return int(out)
                    break
                ch, w = self.read_glyph(g, q)
                if w < 0.6: break
                out = ch + out; rest = q[0]
        return None

    def menge(self, iid, img, bbox, pitch):
        """Stueckzahl – bei Bargeld der Dollarbetrag (0 = nicht lesbar)."""
        return (self.read_geld(img, bbox, pitch) or 0) if iid == "cash" else (self.read_stack(img, bbox, pitch) or 1)

    def read_stack(self, img, bbox, pitch):
        """Zahl unten rechts im Item lesen. None, wenn keine Zahl (= Menge 1)."""
        x0, y0, x1, y1 = bbox
        rx0 = x1 - int(pitch * 0.62); ry0 = y1 - int(pitch * 0.30)
        region = img[ry0:y1 - 1, rx0:x1 - 1]
        g = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        white = ((g > 175) & (hsv[..., 1] < 50)).astype(np.uint8) * 255
        n, lab, st, _ = cv2.connectedComponentsWithStats(white, 8)
        exp_h = pitch * 0.165                     # Ziffernhoehe ~17 px bei 103 px Zellabstand
        comps = [tuple(int(v) for v in s[:4]) for s in st[1:]
                 if 0.7 * exp_h <= s[3] <= 1.3 * exp_h and s[2] <= 0.8 * exp_h and s[1] + s[3] >= region.shape[0] - pitch * 0.12]
        if not comps: return None
        comps.sort(key=lambda c: c[0])
        # rechtsbuendige Kette zusammenhaengender Ziffern, gleiche Grundlinie
        chain = [comps[-1]]
        for c in reversed(comps[:-1]):
            if chain[0][0] - (c[0] + c[2]) <= exp_h * 0.45 and abs((c[1] + c[3]) - (chain[0][1] + chain[0][3])) <= 3:
                chain.insert(0, c)
            else: break
        if chain[-1][0] + chain[-1][2] < region.shape[1] - pitch * 0.15: return None   # nicht rechtsbuendig -> Icon-Detail
        gw = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        out = ""; scores = []
        for c in chain:
            ch, s = self.read_glyph(gw, c); out += ch; scores.append(s)
        if min(scores) < 0.55: return None
        return int(out)
