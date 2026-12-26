"""Lernmodus: eigene Vorlagen fuer unbekannte oder falsch erkannte Items + eigene Items (nicht bei Metaforge)."""
import json, pathlib, time, cv2, numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIR = ROOT / "data/learned"; INDEX = DIR / "learned.json"; CUSTOM = ROOT / "data/custom_items.json"
RAR_FARBE = {"grau": "Common", "gruen": "Uncommon", "lila": "Epic", "gold": "Legendary", "rot": "Exotic"}

MIT = ROOT / "assets/vorlagen"          # mitgelieferte Vorlagen/Items, die bei MetaForge fehlen
def mitgeliefert():
    try: return json.load(open(MIT / "index.json", encoding="utf-8"))
    except Exception: return {"vorlagen": [], "items": []}

def _prep(crop, size):
    """Ausschnitt vergleichbar machen: feste Groesse, Maske ohne Stack-Zahl-Ecke (unten rechts)
    und ohne Mauszeiger (beim Lernen per Hover + Taste liegt der weisse Pfeil genau auf dem Item)."""
    w, h = 32 * size[0], 32 * size[1]
    small = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA)
    a = small.astype(np.float32)
    ch, cw = int(32 * 0.32), int(32 * 0.62)
    m = np.ones((h, w), bool); m[h - ch:, w - cw:] = False
    m[h - int(32 * 0.34):, :int(32 * 0.34)] = False          # Lupe "fuer Sammlung gesucht" (unten links)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    cur = ((hsv[..., 2] > 215) & (hsv[..., 1] < 40)).astype(np.uint8)
    m &= ~(cv2.dilate(cur, np.ones((3, 3), np.uint8)) > 0)
    return a, m

def _score(A, B):
    (a, ma), (b, mb) = A, B
    if a.shape != b.shape: return 0.0
    k = ma & mb
    if k.sum() < 0.4 * k.size: return 0.0
    x = a[k] - a[k].mean(); y = b[k] - b[k].mean(); d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 0 else 0.0

SICHER = 0.95        # darueber gilt eine gelernte Vorlage allein; darunter entscheidet der Vergleich mit allen Icons mit

class LearnStore:
    def __init__(self):
        DIR.mkdir(parents=True, exist_ok=True)
        self.index = json.load(open(INDEX, encoding="utf-8")) if INDEX.exists() else []
        self.vecs = []
        for e in self.index:
            img = cv2.imread(str(DIR / e["file"]))
            if img is not None: self.vecs.append((e, _prep(img, tuple(e["size"]))))

        for e in mitgeliefert()["vorlagen"]:
            img = cv2.imread(str(MIT / e["file"]))
            if img is not None: self.vecs.append((dict(e, fest=True), _prep(img, tuple(e["size"]))))

    def add(self, crop, size, item_id):
        f = f"{item_id}_{int(time.time() * 1000)}.png"; cv2.imwrite(str(DIR / f), crop)
        e = {"file": f, "id": item_id, "size": list(size)}; self.index.append(e); self.vecs.append((e, _prep(crop, size)))
        json.dump(self.index, open(INDEX, "w", encoding="utf-8"), indent=1)

    def remove_item(self, item_id):
        keep = [(e, v) for e, v in self.vecs if e.get("fest") or e["id"] != item_id]
        for e, _ in self.vecs:
            if e["id"] == item_id and not e.get("fest"): (DIR / e["file"]).unlink(missing_ok=True)
        self.vecs = keep; self.index = [e for e, _ in keep if not e.get("fest")]
        json.dump(self.index, open(INDEX, "w", encoding="utf-8"), indent=1)

    def match_ex(self, crop, size, min_score=0.85):
        """-> (sicherer Treffer oder None, bester Wert, bestes Item). Das beste Item dient als Vorschlag
        fuer andere Varianten desselben Items (z. B. Alkohol: 1 Dose / 2 Dosen / 4er-Pack je nach Stapelgroesse)."""
        if not self.vecs: return None, 0.0, None
        v = _prep(crop, size); best = (None, 0.0)
        for e, t in self.vecs:
            if tuple(e["size"]) != tuple(size): continue
            s = _score(v, t)
            if s > best[1]: best = (e["id"], s)
        return (best[0] if best[1] >= SICHER else None), best[1], best[0]

    def match(self, crop, size, min_score=0.85):
        if not self.vecs: return None, 0.0
        v = _prep(crop, size); best = (None, 0.0)
        for e, t in self.vecs:
            if tuple(e["size"]) != tuple(size): continue
            s = _score(v, t)
            if s > best[1]: best = (e["id"], s)
        return best if best[1] >= min_score else (None, best[1])

def load_custom():
    return json.load(open(CUSTOM, encoding="utf-8")) if CUSTOM.exists() else []

def add_custom(name, farbe, gruppe="Valuables", value=0, iid=None):
    items = load_custom(); iid = iid or "eigen-" + "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")
    if not any(i["id"] == iid for i in items):
        items.append({"id": iid, "name": name, "rarity": RAR_FARBE.get(farbe), "farbe": farbe, "gruppe": gruppe,
                      "category": "Eigene", "value": value or None, "icon": ""})
        json.dump(items, open(CUSTOM, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return iid

def set_custom_icon(item_id, icon):
    items = load_custom()
    for i in items:
        if i["id"] == item_id: i["icon"] = icon
    json.dump(items, open(CUSTOM, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
