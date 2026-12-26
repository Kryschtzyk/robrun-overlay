"""Wo bekommt man ein Item? Liest 'Where to find it' / 'Found in' / 'May appear in' von der Metaforge-Itemseite.
Laeuft im Hintergrund, nur fuer Items, die gerade gebraucht werden; Ergebnis wird in data/fundorte.json gespeichert (7 Tage)."""
import html, json, pathlib, re, threading, time, urllib.request
from html.parser import HTMLParser

FILE = pathlib.Path(__file__).resolve().parent.parent / "data" / "fundorte.json"
URL = "https://metaforge.app/rob-run/database/{}"
DE = {"Alcohol & cigars": "Alkohol & Zigarren", "Art & antiques": "Kunst & Antiquitäten", "Jewelry": "Schmuck",
      "Electronics": "Elektronik", "Medicine": "Medizin", "Weapons": "Waffen", "Tools": "Werkzeug", "Cash": "Bargeld",
      "Documents": "Dokumente", "Gear": "Ausrüstung", "Jewellery displays": "Schmuckvitrinen", "Drugs": "Drogen", "Gold": "Gold", "Clothing": "Kleidung", "Car parts": "Autoteile"}
BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "br", "tr", "ul", "ol", "header", "article"}
INLINE = {"span", "a", "td", "small", "strong", "em", "b"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(); self.out = []; self.skip = 0
    def handle_starttag(self, tag, a):
        if tag in ("script", "style", "noscript"): self.skip += 1
        elif tag in BLOCK: self.out.append("\n")
        elif tag in INLINE: self.out.append("\t")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"): self.skip = max(0, self.skip - 1)
        elif tag in BLOCK: self.out.append("\n")
        elif tag in INLINE: self.out.append("\t")
    def handle_data(self, d):
        if not self.skip: self.out.append(d)


def zeilen(page):
    t = _Text(); t.feed(page)
    out = []
    for l in "".join(t.out).split("\n"):
        parts = [re.sub(r"\s+", " ", x).strip() for x in l.split("\t")]
        parts = [x for x in parts if x]
        if parts: out.append(parts)
    return out


def parse(page):
    """-> dict(spot, anzahl, orte[...], roh) oder None."""
    P = zeilen(page); L = [" ".join(x) for x in P]
    try: i = next(n for n, l in enumerate(L) if l.lower().startswith("where to find"))
    except StopIteration: return None
    seg = []; segp = []
    for l, parts in zip(L[i + 1:i + 80], P[i + 1:i + 80]):
        if l.startswith("More ") or l.lower().startswith(("similar", "related", "frequently asked", "faq", "sell", "used in", "recipe")): break
        seg.append(l); segp.append(parts)
    text = re.sub(r"\s+,", ",", " ".join(seg))
    spot = anz = None
    m = re.search(r"loot spots? marked (.+?), (\d+) in ([A-Z][\w' ]+?)\.", text)
    if m: spot, anz = m.group(1).strip(), int(m.group(2))
    orte = []
    try:
        j = next(n for n, l in enumerate(seg) if l.lower().startswith(("found in", "may appear in")))
        for parts in segp[j + 1:]:
            parts = [x for x in parts if not re.fullmatch(r"[×x]?\s*\d+[×x]?", x)]
            if not parts or parts[0].lower().startswith(("open ", "show ", "view ")) or len(parts[0]) > 50: continue
            o = parts[0] + (f" ({parts[1]})" if len(parts) > 1 and not parts[1].startswith("(") else (" " + parts[1] if len(parts) > 1 else ""))
            if o not in orte: orte.append(o)
            if len(orte) >= 6: break
    except StopIteration: pass
    satz = None if spot else next((l for l in seg if len(l) > 20 and not l.lower().startswith(("open ", "show ", "view "))), None)
    return _norm({"spot": spot, "anzahl": anz, "orte": orte, "satz": satz, "roh": seg[:30]})


def details(page):
    """Verkaufspreis und benoetigte Mini-Bohrer von der Itemseite ('Sell price: $2,250', 'bring 2 Mini Drills')."""
    t = re.sub(r"\s+", " ", " ".join(" ".join(x) for x in zeilen(page))); out = {"v": 2}
    m = re.search(r"Sell price\s*:?\s*\$\s*(\d[\d,]*)", t, re.I)
    if m: out["preis"] = int(m.group(1).replace(",", ""))
    b = [int(x) for x in re.findall(r"bring (\d+) Mini Drill", t, re.I)]
    if b: out["bohrer"] = max(b)
    return out


def _norm(e):
    """'Buy from' aus der Ortsliste loesen -> e['kauf'] = Haendler."""
    if not e or e.get("fehler"): return e
    orte = e.get("orte") or []; roh = e.get("roh") or []
    if "Buy from" in orte: orte = orte[:orte.index("Buy from")]
    if "kauf" not in e and "Buy from" in roh:
        i = roh.index("Buy from")
        if i + 1 < len(roh): e["kauf"] = re.split(r"\s+price\b|\s+·|\s+×", roh[i + 1])[0].strip()
    sauber = []
    for o in orte:
        o = re.sub(r"\s*·\s*[×x]\s*\d+", "", o)                       # Anzahl weg
        m = re.match(r"(.+?) \((.+)\)$", o)
        if m and m.group(2) in m.group(1): o = m.group(1)                # 'Pharmacy · Sunny Beach (Sunny Beach)'
        sauber.append(o)
    e["orte"] = list(dict.fromkeys(sauber))
    if e.get("satz") and e["satz"].lower().startswith(("open ", "show ", "view ")): e["satz"] = None
    return e


def kurz(e):
    """Kurztext fuer die Anzeige, z. B. '📍 Kunst & Antiquitäten · Seasons Hotel, Reef Hotel'."""
    if not e or e.get("fehler"): return None
    e = _norm(e); teile = []
    if e.get("spot"): teile.append(DE.get(e["spot"], e["spot"]))
    elif e.get("satz"): teile.append(e["satz"][:60])
    if e.get("orte"): teile.append(", ".join(dict.fromkeys(e["orte"][:2])))
    if e.get("kauf"): teile.append("🛒 " + e["kauf"])
    if teile and teile[0].startswith("🛒"): return " · ".join(teile)
    if not teile: return None
    return teile[0] if teile[0].startswith("🛒") else "📍 " + " · ".join(teile)


class Fundorte:
    def __init__(self, catalog, log=print):
        self.catalog = catalog; self.log = log; self.lock = threading.Lock()
        try: self.d = json.load(open(FILE, encoding="utf-8"))
        except Exception: self.d = {}
        self.queue = []; self.busy = False

    def get(self, iid): return self.d.get(iid)

    def text(self, iid):
        e = self.d.get(iid)
        if e is None or time.time() - e.get("zeit", 0) > 7 * 86400: self.anfordern([iid])
        return kurz(e)

    def details_holen(self, ids):
        """Preis/Bohrer nachladen – je Item hoechstens einmal pro Woche."""
        ids = [i for i in ids if (self.d.get(i) or {}).get("v") != 2 or time.time() - self.d[i].get("zeit", 0) > 7 * 86400]
        if ids: self.anfordern(ids)

    def anfordern(self, ids):
        with self.lock:
            for i in ids:
                if i and not i.startswith("unbekannt:") and i not in self.queue: self.queue.append(i)
            if self.busy or not self.queue: return
            self.busy = True
        threading.Thread(target=self._arbeit, daemon=True).start()

    def _laden(self, iid):
        meta = self.catalog.get(iid) or {}
        slugs = [iid] + ([re.sub(r"[^a-z0-9]+", "-", meta["name"].lower()).strip("-")] if meta.get("name") else [])
        for s in dict.fromkeys(slugs):
            try:
                req = urllib.request.Request(URL.format(s), headers={"User-Agent": "robrun-overlay/0.1"})
                page = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "replace")
                e = parse(page); d = details(page)
                if e or len(d) > 1: return dict(e or {}, slug=s, **d)
            except Exception: continue
        return {"fehler": True, "v": 2}

    def _arbeit(self):
        try:
            while True:
                with self.lock:
                    if not self.queue: self.busy = False; return
                    iid = self.queue.pop(0)
                e = self.d.get(iid)
                if e and e.get("v") == 2 and time.time() - e.get("zeit", 0) < (86400 if e.get("fehler") else 7 * 86400): continue
                e = self._laden(iid); e["zeit"] = time.time(); self.d[iid] = e
                try: json.dump(self.d, open(FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                except Exception: pass
                if not e.get("fehler"): self.log(f"Fundort geladen: {iid} -> {kurz(e)}")
                time.sleep(0.6)       # Server schonen
        except Exception:
            with self.lock: self.busy = False
