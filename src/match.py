"""Phase 2: Item-Ausschnitt gegen Metaforge-Icons abgleichen (gleiche Seltenheit, passende Groesse)."""
import json, pathlib, cv2, numpy as np
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAR = {"Common": "grau", "Uncommon": "gruen", "Epic": "lila", "Legendary": "gold", "Exotic": "rot"}

def _cells(n): return 1 if n <= 135 else 2 if n <= 250 else 3

class IconDB:
    def __init__(self):
        self.items = json.load(open(ROOT / "data/items.json", encoding="utf-8"))["items"]
        self.icons = {}
        for it in self.items:
            p = ROOT / "data/icons" / it["icon"]
            if not p.exists(): continue
            rgba = np.array(Image.open(p).convert("RGBA"))
            bgr = cv2.cvtColor(rgba[..., :3], cv2.COLOR_RGB2BGR); a = rgba[..., 3]
            h, w = a.shape
            self.icons[it["id"]] = dict(item=it, bgr=bgr, alpha=a, size=(_cells(w), _cells(h)), farbe=RAR.get(it["rarity"], "?"))

    def candidates(self, farbe, size):
        c = [k for k, v in self.icons.items() if v["farbe"] == farbe and v["size"] == size]
        return c or [k for k, v in self.icons.items() if v["farbe"] == farbe] or list(self.icons)

    DOWN = 0.5            # Abgleich in halber Aufloesung (4x schneller, Genauigkeit reicht)
    SCALE = 0.82          # Spiel-Icon = Metaforge-Icon * (Zellabstand / 124) * 0.82  (aus Testbildern bestimmt)

    def templates(self, pitch, down=None):
        """Vorlagen fuer eine Bildschirmaufloesung einmal vorberechnen (fein: halbe, grob: Viertel-Aufloesung)."""
        down = down or self.DOWN; key = (round(pitch), down)
        cache = self.__dict__.setdefault("_tplc", {})
        if key in cache: return cache[key]
        tpl = {}
        for k, ic in self.icons.items():
            ih, iw = ic["alpha"].shape
            s = pitch / 124 * self.SCALE * down; tw, th = max(6, int(round(iw * s))), max(6, int(round(ih * s)))
            t = cv2.resize(ic["bgr"], (tw, th), interpolation=cv2.INTER_AREA)
            m = ((cv2.resize(ic["alpha"], (tw, th), interpolation=cv2.INTER_AREA) > 128) * 255).astype(np.uint8)
            tpl[k] = [(t, m)]
        cache[key] = tpl; return tpl

    # ---- Abgleich: alle Icons einer Seltenheit auf einmal (Matrix statt Schleife) ----
    SCHUB = 2                          # Icons sitzen mittig in der Zelle (+-5 px) -> +-2 px in Viertel-Aufloesung genuegen
    WAFFE = (0.58, 0.62, 0.66, 0.70, 0.74, 0.82, 0.9)   # Waffen liefert Metaforge verkleinert -> auf die Zellflaeche einpassen (gemessen: 0.62-0.72)

    def _vorlage(self, k, var, pitch, down, voll):
        """Icon k als (bgr, maske) in der Aufloesung down. var 0 = normaler Massstab, sonst eingepasst (nur Waffen).
        voll: Groesse der Item-Flaeche in halber Aufloesung (h, w)."""
        if var == 0: return self.templates(pitch, down)[k][0]
        c = self.__dict__.setdefault("_wfc", {}); key = (k, var, down, voll)
        if key not in c:
            ic = self.icons[k]; ih, iw = ic["alpha"].shape; f = self.WAFFE[var - 1] * down / self.DOWN
            z = min(voll[1] / iw, voll[0] / ih) * f; tw, th = max(6, int(iw * z)), max(6, int(ih * z))
            c[key] = (cv2.resize(ic["bgr"], (tw, th), interpolation=cv2.INTER_AREA),
                      ((cv2.resize(ic["alpha"], (tw, th), interpolation=cv2.INTER_AREA) > 128) * 255).astype(np.uint8))
        return c[key]

    def _matrix(self, pitch, farbe, shape, voll, waffen):
        """(ids, T, M, n): mittelwertfreie Icon-Vektoren und Masken, mittig auf eine Flaeche der Groesse shape gelegt."""
        key = (round(pitch), farbe, shape, waffen); cache = self.__dict__.setdefault("_mats", {})
        if key in cache: return cache[key]
        H, W = shape; ids, Ts, Ms = [], [], []
        for k in ([k for k, v in self.icons.items() if v["farbe"] == farbe] or list(self.icons)):
            for var in (range(len(self.WAFFE) + 1) if waffen and self.icons[k]["item"].get("gruppe") == "Weapons" else (0,)):
                t, m = self._vorlage(k, var, pitch, 0.25, voll); h, w = m.shape
                if h > H or w > W: continue
                y, x = (H - h) // 2, (W - w) // 2; mk = (m > 0).astype(np.float32); n = float(mk.sum())
                if n < 8: continue
                tz = t.astype(np.float32); tz = (tz - (tz * mk[..., None]).sum((0, 1)) / n) * mk[..., None]
                nt = float(np.sqrt((tz * tz).sum()))
                if nt <= 0: continue
                T = np.zeros((H, W, 3), np.float32); T[y:y + h, x:x + w] = tz / nt
                M = np.zeros((H, W), np.float32); M[y:y + h, x:x + w] = mk
                ids.append((k, var)); Ts.append(T.reshape(-1)); Ms.append(M.reshape(-1))
        r = (ids, np.stack(Ts), np.stack(Ms), np.array([m.sum() for m in Ms], np.float32)) if ids else ([], None, None, None)
        cache[key] = r; return r

    def _grob(self, q, farbe, pitch, voll, waffen, n):
        """Die n aehnlichsten Icons zum Ausschnitt q (Viertel-Aufloesung) -> [(k, var, dy, dx)].
        Gleiche Formel wie TM_CCOEFF_NORMED mit Maske, aber fuer alle Icons und Verschiebungen in einem Matrixprodukt."""
        H, W = q.shape[:2]; ids, T, M, cnt = self._matrix(pitch, farbe, (H, W), voll, waffen)
        if not ids: return []
        r = self.SCHUB + (1 if waffen else 0); P = cv2.copyMakeBorder(q, r, r, r, r, cv2.BORDER_REPLICATE).astype(np.float32); D = 2 * r + 1
        X = np.stack([P[y:y + H, x:x + W].reshape(-1) for y in range(D) for x in range(D)], 1)
        C = X.reshape(H * W, 3, -1); sq = M @ (C * C).sum(1)
        var = sq - sum((M @ C[:, c]) ** 2 for c in range(3)) / cnt[:, None]
        sc = (T @ X) / np.sqrt(np.maximum(var, 1.0)); b = sc.argmax(1)
        return [(*ids[i], int(b[i]) // D - r, int(b[i]) % D - r) for i in np.argsort(-sc[np.arange(len(ids)), b])[:n]]

    def _fein(self, crop, k, var, dy, dx, pitch):
        """Genauer Wert in halber Aufloesung rund um die grob gefundene Lage."""
        t, m = self._vorlage(k, var, pitch, self.DOWN, crop.shape[:2]); h, w = m.shape; H, W = crop.shape[:2]
        if h > H or w > W: return -1.0
        c = self.__dict__.setdefault("_fc", {}); key = (id(t), h, w)
        if key not in c:
            on = np.flatnonzero(m.reshape(-1) > 0); v = t.reshape(-1, 3)[on].astype(np.float32); v -= v.mean(0)
            yy, xx = np.unravel_index(on, (h, w)); c[key] = (yy, xx, v / max(1e-6, float(np.sqrt((v * v).sum()))), t)
        yy, xx, v, _ = c[key]; y0, x0 = (H - h) // 2 + 2 * dy, (W - w) // 2 + 2 * dx
        ys = sorted({min(max(0, y0 + d), H - h) for d in range(-2, 3)}); xs = sorted({min(max(0, x0 + d), W - w) for d in range(-2, 3)})
        base = (yy * W + xx)[None, :] + np.array([y * W + x for y in ys for x in xs])[:, None]
        I = crop.reshape(-1, 3)[base].astype(np.float32); I -= I.mean(1, keepdims=True)
        d = np.sqrt((I * I).sum((1, 2))); sc = np.einsum("sij,ij->s", I, v) / np.maximum(d, 1.0)
        return float(sc.max())

    def vorwaermen(self, pitch):
        """Vorlagen im Hintergrund vorbereiten, damit schon das erste Oeffnen schnell ist."""
        for f in ("gruen", "lila", "gold", "grau", "rot"):
            for a, b in ((1, 1), (1, 2), (2, 1), (2, 2), (3, 1), (3, 2)):
                self.match(np.zeros((int(b * pitch) - 2, int(a * pitch) - 2, 3), np.uint8), (0, 0, int(a * pitch) - 2, int(b * pitch) - 2), f, (a, b), pitch)

    @staticmethod
    def clean(src, pitch):
        """Spiel-Einblendungen aus dem Item-Ausschnitt entfernen: Stapelzahl (unten rechts),
        Lupe 'fuer Sammlung gesucht' (unten links). Nur weisse Pixel in den Ecken werden aufgefuellt."""
        h, w = src.shape[:2]; p = int(pitch)
        hsv = cv2.cvtColor(src, cv2.COLOR_BGR2HSV)
        white = ((hsv[..., 2] > 190) & (hsv[..., 1] < 45)).astype(np.uint8)
        zone = np.zeros((h, w), np.uint8)
        zone[max(0, h - int(0.34 * p)):, :int(0.34 * p)] = 1               # Lupe
        zone[max(0, h - int(0.32 * p)):, max(0, w - int(0.62 * p)):] = 1   # Stapelzahl
        m = cv2.dilate(white & zone, np.ones((3, 3), np.uint8))
        if m.sum() < 8: return src
        return cv2.inpaint(src, m, 3, cv2.INPAINT_TELEA)

    def match(self, img, bbox, farbe, size, pitch, top=3):
        """Liefert [(score, item_id), ...] absteigend."""
        x0, y0, x1, y1 = bbox; src = self.clean(img[y0:y1, x0:x1], pitch)
        crop = cv2.resize(src, None, fx=self.DOWN, fy=self.DOWN, interpolation=cv2.INTER_AREA)
        q = cv2.resize(src, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        res = {}
        for k, var, dy, dx in self._grob(q, farbe, pitch, crop.shape[:2], size[0] >= 2, 7 if size[0] < 2 else 12):
            v = self._fein(crop, k, var, dy, dx, pitch)
            if v > res.get(k, -1.0): res[k] = v
        return sorted(((v, k) for k, v in res.items()), reverse=True)[:top]

    @staticmethod
    def stem(name):
        """'Action Camera (Lv1 Filling)' -> 'Action Camera'; Varianten mit gleichem Icon zaehlen als ein Item."""
        return name.split(" (")[0].strip().lower()

    def identify(self, img, item, pitch, min_score=0.70, min_margin=0.12):
        r = self.match(img, item["bbox"], item["farbe"], item["size"], pitch, top=12)
        if r and self.icons[r[0][1]]["item"].get("gruppe") == "Weapons":
            fam = lambda k: self.icons[k]["item"]["name"].rsplit(" Mk", 1)[0].lower()
            other = [s for s, k in r[1:] if fam(k) != fam(r[0][1])]
            if r[0][0] >= 0.48 and (not other or r[0][0] - other[0] >= 0.1): return r[0][1], r[:3]
        if not r or r[0][0] < min_score: return None, r[:3]
        best_stem = self.stem(self.icons[r[0][1]]["item"]["name"])
        other = [s for s, k in r[1:] if self.stem(self.icons[k]["item"]["name"]) != best_stem]
        if r[0][0] >= 0.88: min_margin = min(min_margin, 0.06)     # sehr sicherer Treffer: knapper Abstand reicht
        ok = not other or r[0][0] - other[0] >= min_margin
        return (r[0][1] if ok else None), r[:3]
