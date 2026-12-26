"""Findet automatisch alle Item-Raster auf dem Bildschirm (Tasche, Lager, Kofferraum, Base-Lager ...)."""
import cv2, numpy as np

def line_masks(img, bild_hoehe=None):
    """Senkrechte/waagerechte graue Fugen. Rechnet komplett in uint8 mit OpenCV (~10x schneller als mit int16-Feldern)."""
    b, g, r = cv2.split(img)
    mx = cv2.max(cv2.max(b, g), r); mn = cv2.min(cv2.min(b, g), r)
    neutral = cv2.inRange(mx, 45, 110)                                   # Helligkeit einer Fuge ...
    neutral &= cv2.inRange(cv2.subtract(mx, mn), 0, 24)                  # ... wenig gesaettigt ...
    neutral &= cv2.inRange(cv2.subtract(b, g), 0, 1)                     # ... und nicht blaeulich (g - b >= -1)
    neutral = cv2.min(neutral, 1)
    H_, W_ = mx.shape
    def con(dx, dy):
        """Kontrast zum Pixel im Abstand (dx, dy): Summe der Kanal-Unterschiede >= 15"""
        M = np.zeros((H_, W_), np.uint8)
        a = img[max(0, -dy):H_ - max(0, dy), max(0, -dx):W_ - max(0, dx)]; c = img[max(0, dy):H_ + min(0, dy), max(0, dx):W_ + min(0, dx)]
        d = cv2.transform(cv2.absdiff(a, c), np.float32([[1, 1, 1]]))
        M[max(0, -dy):H_ - max(0, dy), max(0, -dx):W_ - max(0, dx)] = cv2.compare(d, 14, cv2.CMP_GT); return M
    vm = cv2.bitwise_and(neutral, cv2.bitwise_and(con(-4, 0), con(6, 0))); hm = cv2.bitwise_and(neutral, cv2.bitwise_and(con(0, -4), con(0, 6)))
    L = max(20, (bild_hoehe or img.shape[0]) // 40)
    V = cv2.morphologyEx(vm, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, L)))
    H = cv2.morphologyEx(hm, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (L, 1)))
    return V, H, neutral

def edge_frac(I, axis, pos, lo, hi, d=3):
    """Anteil einer Linie mit deutlicher Helligkeitskante quer zur Linie (Aussenrand ohne graue Fuge)."""
    best = 0.0
    for q in range(pos - 3, pos + 4):
        if q - d < 0 or q + d >= I.shape[1 - axis if axis == 1 else 0] and axis == 0: continue
        if axis == 1:
            if q + d >= I.shape[1]: continue
            e = np.abs(I[lo:hi, q + d] - I[lo:hi, q - d]).sum(-1)
        else:
            if q + d >= I.shape[0]: continue
            e = np.abs(I[q + d, lo:hi] - I[q - d, lo:hi]).sum(-1)
        best = max(best, float((e >= 12).mean()))
    return best

def weak_cov(neutral, axis, pos, lo, hi):
    """Anteil neutraler Pixel auf einer Linie (fuer Aussenraender)."""
    return float((neutral[lo:hi, pos] if axis == 1 else neutral[pos, lo:hi]).mean())

def _lines(profile, min_len):
    """Linien aus Spalten-/Zeilenprofil: zusammenhaengende Bereiche, davon nur der starke Kern (>= 50 % des Maximums)."""
    idx = np.where(profile >= min_len)[0]; runs = []
    for i in idx:
        if runs and i - runs[-1][1] <= 1: runs[-1][1] = i
        else: runs.append([i, i])
    out = []
    for a, b in runs:
        seg = profile[a:b+1]; m = int(np.argmax(seg)); thr = seg[m] * 0.5
        lo = m
        while lo > 0 and seg[lo-1] >= thr: lo -= 1
        hi = m
        while hi < len(seg) - 1 and seg[hi+1] >= thr: hi += 1
        if hi - lo <= 5: out.append((a + lo, a + hi))
    return out

def _chains(lines, p, tol=3):
    """Laengste Folgen von Linien mit Abstand ~p (DP), mind. 3 Linien."""
    lines = sorted(lines); n = len(lines); s = [a for a, _ in lines]
    out = []; used = set()
    if n < 3: return out
    while True:
        best = [1] * n; prev = [-1] * n
        for i in range(n):
            if i in used: best[i] = 0; continue
            for j in range(i):
                if j not in used and abs(s[i] - s[j] - p) <= tol and best[j] + 1 > best[i]:
                    best[i] = best[j] + 1; prev[i] = j
        i = int(np.argmax(best))
        if best[i] < 3: break
        ch = []
        while i != -1: ch.append(i); i = prev[i]
        ch = ch[::-1]; used.update(ch); out.append([lines[k] for k in ch])
    return out

def _extend(chain, p, test, limit):
    """Kette nach aussen verlaengern, solange test(neue_linie, letzte_linie) die neue Zellreihe bestaetigt."""
    chain = list(chain)
    for side in (0, -1):
        while True:
            last = chain[side]; a = int(round(last[0] + (p if side == -1 else -p)))
            if a < 3 or a > limit - 4: break
            cand = (a, a + 2)
            if not test(cand, last): break
            if side == 0: chain.insert(0, cand)
            else: chain.append(cand)
    return chain

def estimate_pitch(V, H, guess):
    """Zellabstand aus haeufigstem Abstand der Linien bestimmen (um den Schaetzwert herum)."""
    xs = [a for a, _ in _lines(V.sum(0), guess * 0.4)]
    d = [b - a for i, a in enumerate(xs) for b in xs[i+1:i+3] if 0.7*guess < b - a < 1.3*guess]
    return float(np.median(d)) if d else guess

def find_grids(img, pitch_guess=None, box=None):
    """box=(x0, y0, x1, y1): nur diesen Ausschnitt durchsuchen (Koordinaten im Ergebnis gelten fuers ganze Bild)."""
    if box is not None:
        x0, y0, x1, y1 = box
        if x1 - x0 < 60 or y1 - y0 < 60: return []          # Ausschnitt liegt (fast) ausserhalb des Bildes
        gs = _find(np.ascontiguousarray(img[y0:y1, x0:x1]), pitch_guess, img.shape[0])
        for g in gs:
            g["xlines"] = [(int(a + x0), int(b + x0)) for a, b in g["xlines"]]; g["ylines"] = [(int(a + y0), int(b + y0)) for a, b in g["ylines"]]
        return gs
    return _find(img, pitch_guess, img.shape[0])

def _find(img, pitch_guess, bild_hoehe):
    h, w = img.shape[:2]; V, H, NEU = line_masks(img, bild_hoehe)
    p = estimate_pitch(V, H, pitch_guess or bild_hoehe * 0.07147)
    xch = _chains(_lines(V.sum(0), p * 0.4), p); ych = _chains(_lines(H.sum(1), p * 0.4), p)
    cells = {}; score = {}   # (xline, yline) -> (xline_next, yline_next)
    for xc0 in xch:
        for yc0 in ych:
            def col_ok(new, last, yl=yc0):   # neue Spalte: waagerechte Fugen muessen sich fortsetzen
                lo, hi = sorted((new[0], last[0])); lo += 4; hi -= 2
                cov = [H[l[0]-2:l[1]+3, lo:hi].any(0).mean() for l in yl[1:-1]]
                return np.mean(cov) >= 0.5 or (max(cov) >= 0.8 and len(cov) >= 2)
            xc = _extend(xc0, p, col_ok, w)
            def row_ok(new, last, xl=xc):    # neue Zeile: senkrechte Fugen muessen sich fortsetzen
                lo, hi = sorted((new[0], last[0])); lo += 4; hi -= 2
                cov = [V[lo:hi, l[0]-2:l[1]+3].any(1).mean() for l in xl[1:-1]]
                # grosse Items (z. B. Waffen ueber 3 Spalten) verdecken Fugen -> Durchschnitt ODER eine klare Fuge genuegt
                return np.mean(cov) >= 0.5 or (max(cov) >= 0.8 and sum(c >= 0.8 for c in cov) >= 1 and len(cov) >= 2)
            yc = _extend(yc0, p, row_ok, h)
            ext_x = {xc[0], xc[-1]} - set(xc0); ext_y = {yc[0], yc[-1]} - set(yc0)
            for r in range(len(yc) - 1):
                for c in range(len(xc) - 1):
                    x0, x1 = xc[c][1] + 1, xc[c+1][0]; y0, y1 = yc[r][1] + 1, yc[r+1][0]
                    def vc(l): return 1.0 if l in ext_x else V[y0:y1, l[0]:l[1]+1].any(1).mean()
                    def hc(l): return 1.0 if l in ext_y else H[l[0]:l[1]+1, x0:x1].any(0).mean()
                    if max(vc(xc[c]), vc(xc[c+1])) >= 0.6 and max(hc(yc[r]), hc(yc[r+1])) >= 0.6:
                        real = (V[y0:y1, xc[c][0]:xc[c][1]+1].any(1).mean() + V[y0:y1, xc[c+1][0]:xc[c+1][1]+1].any(1).mean()
                                + H[yc[r][0]:yc[r][1]+1, x0:x1].any(0).mean() + H[yc[r+1][0]:yc[r+1][1]+1, x0:x1].any(0).mean())
                        k_ = (xc[c], yc[r])
                        if real > score.get(k_, -1): cells[k_] = (xc[c+1], yc[r+1]); score[k_] = real
    # Zellen, die sich halb ueberlappen (versetzte Ketten, z. B. 'X'-Markierungen leerer Felder), loesen: die mit echten Fugen gewinnt
    order = sorted(cells, key=lambda k_: -score[k_]); kept = []
    for k_ in order:
        a = (k_[0][0], k_[1][0], cells[k_][0][0], cells[k_][1][0])
        def ov(b):
            w_ = min(a[2], b[2]) - max(a[0], b[0]); h_ = min(a[3], b[3]) - max(a[1], b[1])
            return max(0, w_) * max(0, h_) / max(1, (a[2] - a[0]) * (a[3] - a[1]))
        if all(ov(b) < 0.2 or ov(b) > 0.9 for b in kept): kept.append(a)
        else: del cells[k_]
    # Linien vereinheitlichen (gleiche Linie aus verschiedenen Ketten kann um 1-3 px abweichen)
    def canon(vals):
        vals = sorted(set(vals)); m = {}; grp = []
        for v in vals:
            if grp and v[0] - grp[0][0] <= 4: grp.append(v)
            else:
                grp = [v]
            rep = (grp[0][0], max(g[1] for g in grp))
            for g_ in grp: m[g_] = rep
        return m
    allx = [k[0] for k in cells] + [v[0] for v in cells.values()]; ally = [k[1] for k in cells] + [v[1] for v in cells.values()]
    mx_, my_ = canon(allx), canon(ally)
    cells = {(mx_[k[0]], my_[k[1]]): (mx_[v[0]], my_[v[1]]) for k, v in cells.items()}
    # Zusammenhaengende Zellen -> Raster
    keys = set(cells); grids = []
    while keys:
        start = keys.pop(); comp = {start}; stack = [start]
        while stack:
            k = stack.pop(); nx, ny = cells[k]
            for n in [(nx, k[1]), (k[0], ny)] + [q for q in list(keys) if cells[q][0] == k[0] and q[1] == k[1] or cells[q][1] == k[1] and q[0] == k[0]]:
                if n in keys: keys.discard(n); comp.add(n); stack.append(n)
        def dicht(cp):
            a = {k[0] for k in cp} | {cells[k][0] for k in cp}; b = {k[1] for k in cp} | {cells[k][1] for k in cp}
            return len(cp) >= 0.8 * (len(a) - 1) * (len(b) - 1)
        while len(comp) >= 4 and not dicht(comp):     # nur wenn sonst verworfen: duenne Randzeilen/-spalten (einzelne Fehlzelle ausserhalb) abschneiden
            xs_ = sorted({k[0] for k in comp}); ys_ = sorted({k[1] for k in comp}); cut = None
            for ax, vals, n_other in ((0, xs_, len(ys_)), (1, ys_, len(xs_))):
                for v in (vals[0], vals[-1]):
                    if len(vals) > 2 and sum(1 for k in comp if k[ax] == v) < 0.5 * n_other: cut = (ax, v); break
                if cut: break
            if not cut: break
            comp = {k for k in comp if k[cut[0]] != cut[1]}; dicht._beschnitten = True
        xs = sorted({k[0] for k in comp} | {cells[k][0] for k in comp}); ys = sorted({k[1] for k in comp} | {cells[k][1] for k in comp})
        cols, rows = len(xs) - 1, len(ys) - 1
        if getattr(dicht, "_beschnitten", False) and cols < 5: continue      # beschnitten nur fuer echte Lager/Tische (6 breit)
        if len(comp) >= 4 and len(comp) >= 0.8 * cols * rows:
            grids.append(dict(xlines=xs, ylines=ys, cols=cols, rows=rows, pitch=p))
    # Ueberlappende kleinere Raster und 1-breite Streifen verwerfen
    def bbox(g): return g["xlines"][0][0], g["ylines"][0][0], g["xlines"][-1][1], g["ylines"][-1][1]
    grids = [g for g in grids if g["cols"] >= 2 and g["rows"] >= 2]
    grids.sort(key=lambda g: -g["cols"] * g["rows"]); keep = []
    for g in grids:
        a = bbox(g)
        if all(a[2] < bbox(k)[0] or a[0] > bbox(k)[2] or a[3] < bbox(k)[1] or a[1] > bbox(k)[3] for k in keep): keep.append(g)
    for g in keep: _regularize(g, V, H)
    return sorted(keep, key=lambda g: g["xlines"][0][0])

def _regularize(g, V, H):
    """Exakt regelmaessiges Raster durch die gefundenen Linien legen, dann je Linie +-2 px auf die staerkste Fuge schieben."""
    for key, M, axis in (("xlines", V, 0), ("ylines", H, 1)):
        pos = np.array([l[0] for l in g[key]], float); k = np.arange(len(pos))
        a, b = np.polyfit(k, pos, 1)
        res = pos - (a * k + b); keep = np.abs(res) <= 2.5          # Ausreisser ignorieren und neu fitten
        if keep.sum() >= 2: a, b = np.polyfit(k[keep], pos[keep], 1)
        other = g["ylines" if key == "xlines" else "xlines"]; lo, hi = other[0][0], other[-1][1]
        prof = M[lo:hi, :].sum(0) if axis == 0 else M[:, lo:hi].sum(1)
        new = []
        for i in range(len(pos)):
            e = int(round(a * i + b)); cand = range(max(0, e - 2), min(len(prof) - 3, e + 3))
            best = max(cand, key=lambda q: prof[q:q+3].sum()) if prof[e-2:e+5].sum() > 0 else e
            new.append((best, best + 2))
        g[key] = new; g["pitch"] = float(a)

def cell_box(grid, c, r):
    xl, yl = grid["xlines"], grid["ylines"]
    return xl[c][1] + 1, yl[r][1] + 1, xl[c+1][0], yl[r+1][0]   # x0, y0, x1, y1 (exklusiv)

if __name__ == "__main__":
    import sys
    for f in sys.argv[1:]:
        img = cv2.imread(f); gs = find_grids(img)
        print(f.split("/")[-1], [(g["cols"], g["rows"], int(g["xlines"][0][0]), int(g["ylines"][0][0])) for g in gs])
