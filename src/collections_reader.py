"""Sammlungstisch lesen: Zaehler 'x/y' finden -> Zellen -> Sammlungs-Boxen -> Items erkennen.

Unabhaengig vom Hintergrund: Jede Sammlungs-Zelle hat unten rechts einen weissen Zaehler 'vorhanden/benoetigt'.
"""
import cv2, numpy as np
from grid import classify

def _is_slash(mask):
    ys, xs = np.nonzero(mask)
    if len(xs) < 8 or xs.std() < 1 or ys.std() < 1: return False
    return np.corrcoef(xs, ys)[0, 1] < -0.75          # '/' : x waechst, wenn y kleiner wird

def find_counters(img, digits):
    """Alle 'x/y'-Zaehler -> [dict(box=(x0,y0,x1,y1), have, need, h)]"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = ((g > 185) & (hsv[..., 1] < 50)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    comps = [(int(x), int(y), int(w), int(h), i) for i, (x, y, w, h, a) in enumerate(st) if i and 10 <= h <= 40 and w <= h and a >= 15]
    comps.sort(key=lambda c: (c[1] + c[3], c[0]))
    used = set(); out = []
    by_base = {}
    for c in comps: by_base.setdefault((c[1] + c[3]) // 4, []).append(c)
    for c in comps:
        if c[4] in used: continue
        base = c[1] + c[3]
        row = [d for k in ((base // 4) - 1, base // 4, (base // 4) + 1) for d in by_base.get(k, [])
               if abs((d[1] + d[3]) - base) <= 3 and d[4] not in used]
        row.sort(key=lambda d: d[0])
        # zusammenhaengende Gruppe um c
        i = row.index(c); grp = [c]
        for d in row[i + 1:]:
            if d[0] - (grp[-1][0] + grp[-1][2]) <= c[3] * 0.45: grp.append(d)
            else: break
        for d in reversed(row[:i]):
            if grp[0][0] - (d[0] + d[2]) <= c[3] * 0.45: grp.insert(0, d)
            else: break
        slashes = [j for j, d in enumerate(grp) if _is_slash(lab[d[1]:d[1] + d[3], d[0]:d[0] + d[2]] == d[4])]
        if len(slashes) != 1 or slashes[0] == 0 or slashes[0] == len(grp) - 1: continue
        s = slashes[0]; txt = ["", ""]
        ok = True
        for j, d in enumerate(grp):
            if j == s: continue
            ch, sc = digits.read_glyph(g, d[:4])
            if sc < 0.5: ok = False; break
            txt[0 if j < s else 1] += ch
        for d in grp: used.add(d[4])
        if not ok: continue
        x0 = grp[0][0]; x1 = grp[-1][0] + grp[-1][2]; y0 = min(d[1] for d in grp); y1 = max(d[1] + d[3] for d in grp)
        dh = int(np.median([d[3] for j, d in enumerate(grp) if j != s]))
        out.append(dict(box=(x0, y0, x1, y1), have=int(txt[0]), need=int(txt[1]), h=dh))
    return out

def read_table(img, digits, db, catalog):
    """Liefert [{'cells': [...], 'farbe': .., 'items': [(id, have, need, bbox)]}] je Sammlungs-Box."""
    counters = find_counters(img, digits)
    if len(counters) < 3: return []
    dh = float(np.median([c["h"] for c in counters])); pitch = dh * 6.3           # Ziffernhoehe -> Zellgroesse
    cells = []
    for c in counters:
        x0, y0, x1, y1 = c["box"]
        cx1 = x1 + int(dh * 0.55); cy1 = y1 + int(dh * 0.6)                          # Zellrand rechts/unten
        size = int(pitch * 0.96)
        cells.append(dict(c, cell=(cx1 - size, cy1 - size, cx1, cy1), center=(cx1 - size / 2, cy1 - size / 2)))
    # Boxen: Zellen, deren Mittelpunkte ~1 Zelle auseinander liegen, gehoeren zusammen
    n = len(cells); parent = list(range(n))
    def f(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            dx = abs(cells[i]["center"][0] - cells[j]["center"][0]); dy = abs(cells[i]["center"][1] - cells[j]["center"][1])
            if (dx < pitch * 1.18 and dy < pitch * 0.3) or (dy < pitch * 1.18 and dx < pitch * 0.3) or (dx < pitch * 1.18 and dy < pitch * 1.18):
                parent[f(i)] = f(j)
    boxes = {}
    for i, c in enumerate(cells): boxes.setdefault(f(i), []).append(c)
    out = []
    for cs in boxes.values():
        cs.sort(key=lambda c: (round(c["center"][1] / pitch), c["center"][0]))
        items = []
        farben = []
        for c in cs:
            x0, y0, x1, y1 = [max(0, v) for v in c["cell"]]
            strip = img[y1 - 10:y1 - 3, x0 + 4:x0 + int((x1 - x0) * 0.4)].reshape(-1, 3)
            farbe, _ = classify(np.median(strip, axis=0)); farben.append(farbe)
            iid, score = identify_fit(img, (x0, y0, x1, y1), farbe, db, c["box"])
            items.append(dict(id=iid, score=score, have=c["have"], need=c["need"], bbox=(x0, y0, x1, y1), farbe=farbe))
        main = [f_ for f_ in farben if f_ not in ("grau", "?")]
        farbe = max(set(main), key=main.count) if main else "grau"
        out.append(dict(farbe=farbe, items=items))
    out.sort(key=lambda b: (b["items"][0]["bbox"][1] // int(pitch * 2), b["items"][0]["bbox"][0]))
    return out

def identify_fit(img, bbox, farbe, db, counter_box):
    """Am Tisch werden Icons in die Zelle eingepasst (auch 1x2-Items) -> mehrere Einpass-Faktoren probieren."""
    x0, y0, x1, y1 = bbox; crop = img[y0:y1, x0:x1].copy()
    cx0, cy0, cx1, cy1 = counter_box
    crop[max(0, cy0 - y0 - 2):, max(0, cx0 - x0 - 2):] = crop[max(0, cy0 - y0 - 2):, :6].mean((0, 1))   # Zaehler abdecken
    crop = cv2.resize(crop, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA); hh, ww = crop.shape[:2]
    cands = [k for k, v in db.icons.items() if v["farbe"] == farbe] or list(db.icons)
    best = (-1.0, None); second = -1.0
    for k in cands:
        ic = db.icons[k]; ih, iw = ic["alpha"].shape; sc = -1.0
        for fct in (0.68, 0.76, 0.84):
            s = min(ww / iw, hh / ih) * fct; tw, th = max(6, int(iw * s)), max(6, int(ih * s))
            t = cv2.resize(ic["bgr"], (tw, th), interpolation=cv2.INTER_AREA)
            m = ((cv2.resize(ic["alpha"], (tw, th), interpolation=cv2.INTER_AREA) > 128) * 255).astype(np.uint8)
            v = float(np.nan_to_num(cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED, mask=m), nan=-1).max())
            sc = max(sc, v)
        if sc > best[0]: second = best[0]; best = (sc, k)
        elif sc > second: second = sc
    if best[0] >= 0.6 and best[0] - second >= 0.08: return best[1], best[0]
    return None, best[0]


# ======================================================================================
# Sammlungstisch im Spiel: ein normales Item-Raster, jedes Sammlungs-Item hat einen Zaehler.
# ======================================================================================
from grid import bottom_color
from detect import cell_box

def counters_in_grid(img, grid, digits):
    """Zaehler nur im Bereich eines Rasters suchen (schnell)."""
    x0, y0 = grid["xlines"][0][0], grid["ylines"][0][0]; x1, y1 = grid["xlines"][-1][1], grid["ylines"][-1][1]
    cs = find_counters(img[y0:y1, x0:x1], digits)
    for c in cs:
        a, b, c_, d = c["box"]; c["box"] = (a + x0, b + y0, c_ + x0, d + y0)
    return cs

def _cell_of(grid, x, y):
    col = next((i for i in range(grid["cols"]) if grid["xlines"][i][1] < x <= grid["xlines"][i + 1][0] + 2), None)
    row = next((i for i in range(grid["rows"]) if grid["ylines"][i][1] < y <= grid["ylines"][i + 1][0] + 2), None)
    return (col, row) if col is not None and row is not None else None

def split_by_counters(grid, items, counters):
    """Jedes Sammlungs-Item hat genau einen Zaehler -> verschmolzene Bloecke an den Zaehlern aufteilen."""
    cpos = []
    for c in counters:
        cell = _cell_of(grid, c["box"][2], c["box"][3])
        if cell: cpos.append((cell, c))
    out = []
    for it in items:
        mine = [(cell, c) for cell, c in cpos if cell in it["cells"]]
        if not mine: continue
        groups = {cell: [] for cell, _ in mine}
        for cell in it["cells"]:
            same_col = [m for m in mine if m[0][0] == cell[0] and m[0][1] >= cell[1]]
            right = [m for m in mine if m[0][1] == cell[1] and m[0][0] >= cell[0]]
            tgt = (min(same_col, key=lambda m: m[0][1]) if same_col else
                   min(right, key=lambda m: m[0][0]) if right else
                   min(mine, key=lambda m: abs(m[0][0] - cell[0]) + abs(m[0][1] - cell[1])))
            groups[tgt[0]].append(cell)
        for cell, c in mine:
            cs = sorted(groups[cell]); boxes = [cell_box(grid, *k) for k in cs]
            bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            size = (max(k[0] for k in cs) - min(k[0] for k in cs) + 1, max(k[1] for k in cs) - min(k[1] for k in cs) + 1)
            out.append(dict(cells=cs, bbox=bbox, size=size, have=c["have"], need=c["need"], counter=c["box"]))
    return out

def active_tab(img, grid, n_tabs=4):
    """Index des leuchtend gruenen Reiters ueber dem Raster (0..3) oder None."""
    p = grid["pitch"]; y1 = grid["ylines"][0][0]; y0 = max(0, int(y1 - 1.2 * p)); x0, x1 = grid["xlines"][0][0], grid["xlines"][-1][1]
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    lime = (hsv[..., 0] >= 25) & (hsv[..., 0] <= 45) & (hsv[..., 1] > 140) & (hsv[..., 2] > 150)
    if lime.sum() < p * p * 0.15: return None
    cols = lime.sum(0); seg = len(cols) / n_tabs
    return int(np.argmax([cols[int(i * seg):int((i + 1) * seg)].sum() for i in range(n_tabs)]))

def read_table_grid(img, grid, items, counters, db, known_ids, learned=None):
    """Sammlung aus einem Tisch-Raster lesen -> dict(items=[...], farbe, tab) oder None."""
    parts = split_by_counters(grid, items, counters)
    if not parts: return None
    out = []
    for it in parts:
        bottom = max(r for _, r in it["cells"])
        col = np.median([bottom_color(img, cell_box(grid, c, r)) for c, r in it["cells"] if r == bottom], axis=0)
        farbe, _ = classify(col); it["farbe"] = farbe
        iid = None
        if learned is not None:          # selbst angelernte Bilder zuerst (Spiel-Update / Stapel-Varianten)
            x0, y0, x1, y1 = it["bbox"]; lid, ls, _ = learned.match_ex(img[y0:y1, x0:x1], it["size"])
            if lid: it["id"], it["score"] = lid, ls; out.append(it); continue
        r = db.match(img, it["bbox"], farbe, it["size"], grid["pitch"], top=12)
        if r:
            top = db.stem(db.icons[r[0][1]]["item"]["name"])
            other = [s for s, k in r[1:] if db.stem(db.icons[k]["item"]["name"]) != top]
            margin = r[0][0] - (other[0] if other else -1)
            if (r[0][0] >= 0.70 and margin >= 0.12) or (r[0][0] >= 0.50 and margin >= 0.10 and r[0][1] in known_ids):
                iid = r[0][1]
        it["id"] = iid; it["score"] = r[0][0] if r else 0
        out.append(it)
    main = [i["farbe"] for i in out if i["farbe"] not in ("grau", "?")]
    farbe = max(set(main), key=main.count) if main else "grau"
    out.sort(key=lambda i: (i["cells"][0][1], i["cells"][0][0]))
    return dict(items=out, farbe=farbe, tab=active_tab(img, grid))
