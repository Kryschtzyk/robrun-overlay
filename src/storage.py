"""Lager-Gedaechtnis: erkennt Behaelter am Titel wieder und merkt sich ihren Inhalt (fuer Bestands-Uebersicht)."""
import json, pathlib, time, cv2, numpy as np
import place, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data/state.json"

def title_signature(img, grid):
    """Titelzeile ueber dem Raster finden (heller Text) und als 64x12-Bitmuster zurueckgeben."""
    p = grid["pitch"]; gx0 = grid["xlines"][0][0]; gy0 = grid["ylines"][0][0]
    y0 = max(0, int(gy0 - 1.5 * p)); y1 = int(gy0 - 0.1 * p); x0 = gx0; x1 = grid["xlines"][-1][1]   # nur Panel-Kopf, kein Kompass
    reg = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    m = (reg > 175).astype(np.uint8)
    rows = np.where(m.sum(1) >= 3)[0]
    if len(rows) == 0: return None
    # erste Textzeile von oben = Titel
    top = rows[0]; bot = top
    while bot + 1 < len(m) and m[bot + 1].sum() >= 1: bot += 1
    line = m[top:bot + 1]
    cols = np.where(line.sum(0) > 0)[0]
    if len(cols) == 0 or bot - top < p * 0.12: return None
    line = line[:, cols[0]:cols[-1] + 1]
    sig = cv2.resize(line.astype(np.float32), (64, 12), interpolation=cv2.INTER_AREA) > 0.35
    return sig.flatten()

def vehicle_title(img, grid):
    """Fahrzeugname ueber dem Kofferraum fein aufgeloest (Modelle unterscheiden sich oft nur in einem Wort)."""
    p = grid["pitch"]; gx0 = grid["xlines"][0][0]; gy0 = grid["ylines"][0][0]
    from engine import vehicle_tabs
    tb = vehicle_tabs(img, grid, both=True)
    top = tb[0] if tb else int(gy0 - 0.75 * p)          # Titel steht direkt ueber dem Reiter
    y0 = max(0, int(top - 0.72 * p)); y1 = int(top - 0.05 * p); x1 = int(gx0 + 4.2 * p)    # nur Titel, ohne Reiter und Preis
    hsv = cv2.cvtColor(img[y0:y1, gx0:x1], cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 2] > 175) & (hsv[..., 1] < 50)).astype(np.uint8)
    rows = np.where(m.sum(1) >= 3)[0]
    if len(rows) == 0: return None
    bot = rows[-1]; top = bot                      # unterste Textzeile = Fahrzeugname direkt ueber dem Reiter
    while top - 1 >= 0 and m[top - 1].sum() >= 1: top -= 1
    line = m[top:bot + 1]; cols = np.where(line.sum(0) > 0)[0]
    if len(cols) == 0 or bot - top < p * 0.12: return None
    line = line[:, cols[0]:cols[-1] + 1]
    return {"ar": round(line.shape[1] / line.shape[0], 3),
            "bits": sig_to_hex(cv2.resize(line.astype(np.float32), (192, 16), interpolation=cv2.INTER_AREA).flatten() > 0.35)}

def same_vehicle(a, b):
    if not a or not b or abs(a["ar"] - b["ar"]) / max(a["ar"], b["ar"]) > 0.06: return 0.0
    A = np.unpackbits(np.frombuffer(bytes.fromhex(a["bits"]), np.uint8))[:192 * 16].reshape(16, 192).astype(np.float32)
    B = np.unpackbits(np.frombuffer(bytes.fromhex(b["bits"]), np.uint8))[:192 * 16].reshape(16, 192).astype(np.float32)
    A = cv2.GaussianBlur(A, (5, 5), 1.0); B = cv2.GaussianBlur(B, (5, 5), 1.0)
    A -= A.mean(); B -= B.mean(); d = np.linalg.norm(A) * np.linalg.norm(B)
    return float((A * B).sum() / d) if d else 0.0

def sig_to_hex(sig): return np.packbits(sig).tobytes().hex()
def hex_to_sig(h): return np.unpackbits(np.frombuffer(bytes.fromhex(h), np.uint8))[:768].astype(bool)

class Storage:
    def __init__(self, path=STATE_FILE):
        self.path = pathlib.Path(path)
        self.orte_dir = self.path.parent / "orte2"; self._orte = {}
        self.uhr = time.time                    # gemeinsame Uhrzeit mit den Mitspielern (setzt der Sync)
        self.wer = ""                           # eigene Kennung im Team; ohne Team leer
        self.wer_ist = lambda besitzer: None    # Namensbild -> Kennung des Mitspielers (setzt der Sync)
        self.wer_name = lambda wer: ""          # Kennung -> Name (setzt der Sync)
        self.aenderungen = []                   # (zeit, cid, plus, minus) fuer den Team-Verlauf
        self.einzeln = False                    # Teammitglieder haben getrennte Bestaende
        self.spaeter = []                       # Arbeit, die nach dem Anzeigen erledigt werden kann (Ansichten lernen)
        self.team_taschen = {}                  # {Name: {item: anzahl}} – was Mitspieler gerade bei sich tragen
        self.state = self._laden()
        if self.state.get("ort_version") not in (2, 3, 4, 5):
            # neue Orts-Erkennung (Minikarte) + korrigierte Besitzer-Erkennung: alte, teils falsch zugeordnete Behaelter verwerfen
            self.state["container"] = {k: v for k, v in self.state.get("container", {}).items() if k == "tasche"}
            self.state["ort_version"] = 2
        flag = self.path.parent / "reset_behaelter.flag"      # einmaliger Komplett-Reset beim naechsten Start
        if flag.exists():
            self.vergessen()
            try: flag.unlink()
            except Exception: pass
        flag = self.path.parent / "fracht_reste.flag"         # einmalig, nur auf Wunsch: Phantom-Lager aus dem Reiter FRACHT entfernen
        if flag.exists():
            C = self.state["container"]; weg = [k for k, c in C.items() if k != "tasche" and set(c.get("items", {})) == {"gyroscope"} and self.STANDARDNAME.match(c.get("name", ""))]
            for k in weg: del C[k]; self.drop_ort(k)
            try: flag.unlink()
            except Exception: pass
        alt = self.state.get("ort_version")
        if alt in (2, 3, 4): self._doppelte_weg()          # einmalig: Duplikate (Fahrt-Flackern, Fahrzeuge ohne lesbaren Titel) entfernen
        self.aufraeumen(renummerieren=alt in (2, 3, 4))
        self.state["ort_version"] = 5

    def _laden(self):
        for f in (self.path, self.path.with_suffix(".tmp")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(d, dict): return d
            except FileNotFoundError: continue
            except Exception:                    # beschaedigt: beiseitelegen statt abstuerzen
                try: f.replace(f.with_name(f.stem + "_defekt.json"))
                except Exception: pass
        return {"container": {}}

    STANDARDNAME = re.compile(r"^(Mein Lager|Behälter|Fahrzeug) \d+$")

    def _doppelte_weg(self):
        """Behaelter mit Standardnamen und exakt gleichem Inhalt wie ein anderer -> nur den neuesten behalten."""
        C = self.state.get("container", {}); seen = {}
        for k in sorted((k for k in C if k != "tasche"), key=lambda k: C[k].get("zuletzt") or "", reverse=True):
            c = C[k]; key = json.dumps(c.get("items", {}), sort_keys=True)
            if not c.get("items") or not self.STANDARDNAME.match(c.get("name", "")): continue
            if key in seen: del C[k]; self.drop_ort(k)
            else: seen[key] = k
        fz = [k for k in C if C[k].get("typ") == "fahrzeug" and not C[k].get("vtitel") and self.STANDARDNAME.match(C[k].get("name", ""))]
        for k in fz:          # Fahrzeug-Doppel ohne Titel: Inhalt steckt komplett in einem anderen Fahrzeug -> weg
            a = C.get(k, {}).get("items", {})
            if any(o != k and C[o].get("typ") == "fahrzeug" and all(C[o].get("items", {}).get(i, 0) >= n for i, n in a.items())
                   for o in list(C)): del C[k]

    def aufraeumen(self, renummerieren=False):
        """Beim Start: leere Behaelter mit Standardnamen weglassen (entstehen z. B. durch kurz erkannte Fenster).
        Behalten werden leere EIGENE Lager mit bekanntem Ort und Fahrzeuge mit bekanntem Namen – sonst kaemen sie als 'neu' wieder.
        Einmalig (renummerieren): uebrige Behaelter lueckenlos neu durchnummerieren."""
        C = self.state.setdefault("container", {})
        for k in [k for k, c in C.items() if k != "tasche" and not c.get("items") and self.STANDARDNAME.match(c.get("name", ""))
                  and not (c.get("typ") == "fahrzeug" and c.get("vtitel")) and not (c.get("typ") == "lager" and any(self.orte(k)))]:
            del C[k]; self.drop_ort(k)
        self.merged = self.dedupe()
        if not renummerieren: return
        rest = [k for k in C if k != "tasche"]
        rest.sort(key=lambda k: int(k.split("-")[-1]) if k.split("-")[-1].isdigit() else 10 ** 6)
        neu = {"tasche": C["tasche"]} if "tasche" in C else {}
        umben = []
        for i, k in enumerate(rest, 1):
            nk = f"behaelter-{i}"; c = C[k]
            if self.STANDARDNAME.match(c.get("name", "")):
                c["name"] = ("Fahrzeug " if c.get("typ") == "fahrzeug" else "Mein Lager " if c.get("eigen") else "Behälter ") + str(i)
            neu[nk] = c
            if nk != k: umben.append((k, nk))
        self.state["container"] = neu
        for k, nk in umben:       # Orts-Daten mitnehmen (ueber Zwischennamen, damit nichts ueberschrieben wird)
            try: (self.orte_dir / f"{k}.npz").rename(self.orte_dir / f"{nk}.npz.tmp")
            except Exception: pass
        for k, nk in umben:
            try: (self.orte_dir / f"{nk}.npz.tmp").rename(self.orte_dir / f"{nk}.npz")
            except Exception: pass
        self._orte = {}

    def save(self):
        """Erst komplett in eine Zweitdatei schreiben, dann austauschen – ein Absturz hinterlaesst nie eine halbe Datei."""
        self.schreiben(self.text())

    def text(self): return json.dumps(self.state, separators=(",", ":"), ensure_ascii=False)

    def schreiben(self, text):
        tmp = self.path.with_suffix(".tmp"); tmp.write_text(text, encoding="utf-8")
        for i in range(5):
            try: tmp.replace(self.path); return
            except OSError: time.sleep(0.05)          # z. B. Virenscanner haelt die Datei kurz fest
        self.path.write_text(text, encoding="utf-8")

    @staticmethod
    def similarity(a, b):
        """Gewichtete Jaccard-Aehnlichkeit zweier Inhalte {id: anzahl} (Stapelgroessen gedeckelt, damit Munition nicht dominiert)."""
        if not a or not b: return None
        keys = set(a) | set(b); cap = lambda v: min(v, 10)
        mn = sum(min(cap(a.get(k, 0)), cap(b.get(k, 0))) for k in keys); mx = sum(max(cap(a.get(k, 0)), cap(b.get(k, 0))) for k in keys)
        return mn / mx if mx else None

    # ---------- Ort: Minikarte (Position) + Hintergrund (Szene) ----------
    def orte(self, cid):
        """-> [szene_fps, karten] (aus data/orte/<cid>.npz, gecacht)"""
        if cid not in self._orte: self._orte[cid] = list(place.load(self.orte_dir / f"{cid}.npz"))
        return self._orte[cid]

    def karten_vergleich(self, mp, cids):
        """Minikarten-Korrelation (0..1) fuer viele Behaelter auf einmal -> {cid: wert}"""
        return place.map_viele(mp, {c: self.orte(c)[1] for c in cids if self.orte(c)[1]}) if mp is not None else {}

    def add_ort(self, cid, fp, mp):
        """Ansicht merken (je max. 4) – nur wenn sie sich von den bekannten unterscheidet."""
        if cid == "tasche" or cid not in self.state["container"] or self.typ(cid) == "fahrzeug": return
        fps, maps = self.orte(cid); changed = False
        if fp is not None and (not fps or place.best(fp, fps) < 150): fps.append(fp); del fps[:-4]; changed = True
        if mp is not None and (not maps or (place.map_best(mp, maps) or 0) < 0.97): maps.append(mp); del maps[:-6]; changed = True
        if changed:
            try:
                self.orte_dir.mkdir(exist_ok=True); place.save(self.orte_dir / f"{cid}.npz", fps, maps)
            except Exception: pass

    def drop_ort(self, cid):
        self._orte.pop(cid, None)
        try: (self.orte_dir / f"{cid}.npz").unlink()
        except Exception: pass

    def vergessen(self, cids=None):
        """Behaelter samt Ort-Fingerabdruck loeschen; cids=None -> alle (Tasche bleibt)."""
        C = self.state["container"]
        for cid in list(C if cids is None else cids):
            if cid == "tasche": continue
            c = C.pop(cid, None); self.drop_ort(cid)
            if c and c.get("gid") and self.wer:                  # bewusst geloescht: auch beim Team, sonst kaeme es von dort zurueck
                for g in [c["gid"], *c.get("auch", [])]: self.state.setdefault("gruft", {})[g] = round(self.uhr(), 1)
        if cids is None:
            for f in self.orte_dir.glob("*.npz*") if self.orte_dir.exists() else []:
                try: f.unlink()
                except Exception: pass
            self._orte = {}
        self.save()

    KARTE_GLEICH, KARTE_ANDERS = 0.92, 0.88      # Minikarte: gleiche Stelle / sicher woanders
    SZENE_GLEICH, SZENE_ANDERS = 150, 6          # Hintergrund-Treffer: praktisch gleiches Bild / nichts gemeinsam

    @staticmethod
    def ist_auto(c): return c.get("typ") == "fahrzeug" or c.get("typ") == "team" and c.get("art") == "fahrzeug"

    @staticmethod
    def _besitzer_passt(c, besitzer):
        """Zwei Leute mit demselben Modell: Der Name unter dem Kofferraum unterscheidet sie."""
        return not besitzer or not c.get("besitzer") or same_name(text_name(c["besitzer"]), text_name(besitzer))

    def identify_vehicle(self, sig, owner, items, vt=None, besitzer=None):
        """Kofferraum: Ort hilft nicht (das Auto faehrt), Inhalt aendert sich staendig -> am Fahrzeugnamen (Titel) erkennen."""
        best = (0.0, None)
        for cid, c in self.state["container"].items():
            if not self.ist_auto(c) or not self._besitzer_passt(c, besitzer): continue
            v = same_vehicle(vt, c.get("vtitel")) + 0.03 * (self.similarity(items, c.get("items")) or 0)
            if v > best[0]: best = (v, cid)
        if best[1] and best[0] >= 0.85:
            self._zu_uns(best[1], owner); self.last_match = ("fahrzeug", {"titel": round(best[0], 2)}); return best[1]
        if vt is None:   # Titel nicht lesbar -> Fahrzeug mit aehnlichem Inhalt (sonst bei leerem Kofferraum: zuletzt benutztes)
            cand = [(self.similarity(items, c.get("items")) or 0, c.get("zuletzt") or "", cid) for cid, c in self.state["container"].items()
                    if c.get("typ") == "fahrzeug" and c.get("eigen") in (owner, None) and self._besitzer_passt(c, besitzer)]
            cand.sort(reverse=True)
            if cand and (cand[0][0] >= 0.5 or not items):
                if not items: cand.sort(key=lambda t: t[1], reverse=True)
                self.last_match = ("fahrzeug", {"inhalt": round(cand[0][0], 2)}); return cand[0][2]
        cid = self.identify(sig, owner=owner, new=True); c = self.state["container"][cid]
        n = 1 + sum(1 for x in self.state["container"].values() if x.get("typ") == "fahrzeug")
        c.update(typ="fahrzeug", name=f"Fahrzeug {n}", bestand=owner is True, vtitel=vt)
        self.last_match = ("neu", {}); return cid

    def identify_by_content(self, sig, owner, items, fp=None, mp=None):
        """Behaelter wiedererkennen. Reihenfolge der Beweise:
        1. Ort: Minikarte (wo stehe ich?) + Hintergrund. Sicher woanders -> scheidet aus, egal wie aehnlich der Inhalt.
        2. Gleiche Stelle -> Inhalt und Blickrichtung entscheiden (siehe _gleiche_stelle), denn in der Base stehen oft mehrere Lager
           so dicht beieinander, dass die Karte sie nicht unterscheiden kann.
        3. Ort unklar -> nur mit passendem Inhalt (>= 70 %, mit gleichem Titel >= 50 %).
        Sonst neu anlegen. Neue Ansichten werden nur bei sicherer Zuordnung gelernt (sonst 'verseucht' ein falscher Treffer den Ort)."""
        best = (0.0, None, ""); self.last_vergleich = {}
        C = self.state["container"]
        moeglich = [cid for cid, c in C.items() if cid not in ("tasche", self.FREMD) and not self.ist_auto(c)
                    and (c.get("eigen") == owner or owner is None or c.get("eigen") is None or (owner is True and c.get("eigen") is False))]
        karte = self.karten_vergleich(mp, moeglich)
        # Der Hintergrund-Vergleich ist teuer (~10 ms je Ansicht): nur, wenn die Minikarte nichts Eindeutiges liefert – dann die
        # wahrscheinlichsten zuerst und hoechstens so lange, dass man es nicht merkt.
        szene = {}
        if fp is not None and not any(k >= self.KARTE_GLEICH for k in karte.values()):
            fp = fp() if callable(fp) else fp; ende = time.time() + 0.12
            reihe = sorted((c for c in moeglich if self.orte(c)[0] and karte.get(c, 0.85) >= 0.75),
                           key=lambda c: (-karte.get(c, 0.85), -(self.similarity(items, C[c].get("items")) or 0)))
            for c in reihe:
                if time.time() > ende: break
                szene[c] = place.best(fp, self.orte(c)[0])
                if szene[c] >= self.SZENE_GLEICH: break
        for cid, c in self.state["container"].items():
            # Besitzer muss passen – ausser einer der beiden ist unbekannt (Name kurz verdeckt / nicht lesbar)
            # Besitzer muss passen – ausser einer ist unbekannt, oder ein eigenes Lager wurde frueher faelschlich als fremd
            # gespeichert (z. B. Name mit Clan-Tag nicht erkannt): das gilt nur bei sicher gleichem Ort
            nur_ort = owner is True and c.get("eigen") is False
            if cid in ("tasche", self.FREMD) or (c.get("eigen") != owner and owner is not None and c.get("eigen") is not None and not nur_ort): continue
            if self.ist_auto(c): continue          # Fahrzeuge werden am Namen erkannt (identify_vehicle)
            k, o = karte.get(cid), szene.get(cid)
            sim = self.similarity(items, c.get("items"))
            if nur_ort and not (k is not None and k >= self.KARTE_GLEICH) and not ((sim or 0) >= 0.6 and min(len(items), len(c.get("items") or {})) >= 3): continue
            td = float(np.mean(hex_to_sig(c["sig"]) != sig)) if (sig is not None and c.get("sig")) else 1.0
            title_ok = td < 0.12
            self.last_vergleich[cid] = (k, o, sim)
            anders = (k is not None and k < self.KARTE_ANDERS) or (k is None and o is not None and o < self.SZENE_ANDERS)
            gleich = (k is not None and k >= self.KARTE_GLEICH) or (o is not None and o >= self.SZENE_GLEICH)
            if anders and not (o is not None and o >= self.SZENE_GLEICH):
                # Man steht etwas woanders vor demselben Lager: ein reichhaltiger, fast gleicher Inhalt ist eindeutig genug
                arten = min(len(items), len(c.get("items") or {}))
                if sim is not None and ((sim >= 0.75 and arten >= 4) or (sim >= 0.5 and arten >= 3 and (k or 0) >= 0.6)) and 1 + sim > best[0]: best = (1 + sim, cid, "inhalt")
                continue
            if gleich:
                p = self._gleiche_stelle(cid, items, c.get("items") or {}, sim, mp, k)
                if p is None: continue                          # steht dort, ist aber nachweislich ein anderes Lager
                score, wie = 2.0 + p + 0.1 * (k or 0) + (0.1 if title_ok else 0), "ort"
            else:
                if sim is None: score = 0.55 if (title_ok and not items and not c.get("items")) else 0.0
                else: score = sim if (sim >= 0.7 or (title_ok and sim >= 0.5)) else 0.0
                if score: score += 0.05 if title_ok else 0
                wie = "inhalt"
            if score > best[0]: best = (score, cid, wie)
        if best[1] and best[0] >= 0.5:
            cid, wie = best[1], best[2]
        else:
            cid, wie = self.identify(sig, owner=owner, new=True), "neu"
        c = self.state["container"][cid]
        if owner is True and c.get("eigen") is False:          # war faelschlich 'fremd' -> korrigieren
            c["eigen"] = None
        if owner is not None and c.get("eigen") is None:      # Besitzer jetzt bekannt -> nachtragen
            c["eigen"] = owner; c["bestand"] = owner is True
            if c.get("typ") in (None, "neu", "fremd", "team"): c["typ"] = "lager" if owner else "fremd"; c.pop("art", None)
            if owner and self.STANDARDNAME.match(c.get("name", "")): c["name"] = "Mein Lager " + cid.split("-")[-1]
        k, o, sim = self.last_vergleich.get(cid, (None, None, None))
        self.last_match = (wie, {"karte": None if k is None else round(k, 2), "szene": o, "inhalt": None if sim is None else round(sim, 2)})
        if wie in ("ort", "neu") or (sim or 0) >= 0.75 and len(items) >= 4: self.spaeter.append(lambda cid=cid, fp=fp, mp=mp: self.add_ort(cid, fp() if callable(fp) else fp, mp))
        if wie == "ort":      # veraltete Doppel an exakt derselben Stelle (z. B. durch frueheren Besitzer-Fehler) aufloesen
            for kid, (k2, o2, s2) in list(self.last_vergleich.items()):
                kc = self.state["container"].get(kid)
                if kid == cid or not kc or k2 is None or k2 < 0.95 or kc.get("typ") == "fahrzeug": continue
                # nur Reste mit falschem/unbekanntem Besitzer – zwei eigene Behaelter nebeneinander bleiben getrennt
                if c.get("eigen") is not True or kc.get("eigen") is True or not self.STANDARDNAME.match(kc.get("name", "")): continue
                if len(kc.get("items") or {}) >= 3 and (s2 or 0) < 0.5: continue        # anderer Inhalt = das Lager daneben, kein Rest
                self._verweis(c, kc); del self.state["container"][kid]; self.drop_ort(kid)
        # veraltete Kopien desselben Lagers entfernen (>= 75 % gleicher Inhalt) – nur wenn der Ort nicht dagegen spricht
        # (Hintergrund hier nicht geprueft -> ohne Karten-Beleg nichts loeschen)
        if items:
            for kid in [x for x, c in self.state["container"].items() if x not in ("tasche", cid) and c.get("eigen") == owner]:
                s2 = self.similarity(items, self.state["container"][kid].get("items"))
                if s2 is None or s2 < 0.75: continue
                k2, o2, _ = self.last_vergleich.get(kid, (None, None, None))
                if (k2 is not None and k2 < self.KARTE_GLEICH) or (k2 is None and (o2 is None and self.orte(kid)[0] or o2 is not None and o2 < self.SZENE_GLEICH)): continue
                old = self.state["container"].pop(kid); c = self.state["container"][cid]; self._verweis(c, old); self.drop_ort(kid)
                if old.get("name") and not old["name"].startswith(("Mein Lager", "Behälter")) and c["name"].startswith(("Mein Lager", "Behälter")):
                    c["name"] = old["name"]
        return cid

    def _gleiche_stelle(self, cid, jetzt, alt, sim, mp, k):
        """Gleiche Stelle auf der Karte: Ist es wirklich dieses Lager oder das daneben? -> Punkte oder None (= ein anderes).
        Aenderungen am eigenen Lager sehen wir live. Voellig anderer Inhalt beim Oeffnen heisst deshalb: anderes Lager."""
        w = place.drehung(mp, self.orte(cid)[1], self.KARTE_GLEICH) if (k or 0) >= self.KARTE_GLEICH else None
        nah = 0.0 if w is None else max(0.0, 1 - w / 90)          # 1 = gleiche Blickrichtung
        if sim is not None:
            if sim >= 0.5: return 2 + sim + 0.2 * nah
            if sim < 0.2 and min(len(jetzt), len(alt)) >= 3: return None
            if sim < 0.35 and w is not None and w > 30: return None
            return 1 + sim + 0.5 * nah
        if alt and not jetzt: return 0.3 + 0.5 * nah if len(alt) <= 2 and (w is None or w <= 25) else None    # war voll, jetzt leer -> das daneben
        if w is not None and w > 30: return None                  # beide leer bzw. frueher leer: nur bei gleicher Blickrichtung
        return (0.8 if not jetzt and not alt else 0.5) + 0.5 * nah

    FREMD = "fremd"
    def fremder(self):
        """Behaelter zum Pluendern (Schublade, Safe, Kasse ...): ein gemeinsamer, wechselnder Eintrag – wird nicht dauerhaft gemerkt."""
        self.state["container"][self.FREMD] = {"name": "Fremder Behälter", "sig": "", "typ": "fremd", "bestand": False, "eigen": False, "items": {}, "zuletzt": None}
        self.last_match = ("fremd", {}); return self.FREMD

    def bekannter_fremder(self, sig, owner):
        """Vom Nutzer benannte/festgelegte fremde Fenster (z. B. Hehler) am Titel wiedererkennen."""
        if sig is None: return None
        for cid, c in self.state["container"].items():
            if cid in ("tasche", self.FREMD) or c.get("eigen") is True or not c.get("sig"): continue
            if c.get("typ") not in ("hehler", "lager", "fahrzeug") and self.STANDARDNAME.match(c.get("name", "")): continue
            if float(np.mean(hex_to_sig(c["sig"]) != sig)) < 0.12: self.last_match = ("titel", {}); return cid
        return None

    def dedupe(self):
        """Doppelt angelegte Behaelter (gleicher Besitzer, >= 75 % gleicher Inhalt) zusammenfuehren – der neueste bleibt."""
        ids = [k for k in self.state["container"] if k not in ("tasche", self.FREMD)]; removed = []
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                A, B = self.state["container"].get(a), self.state["container"].get(b)
                if not A or not B or A.get("eigen") != B.get("eigen"): continue
                if "fahrzeug" in (A.get("typ"), B.get("typ")): continue
                if A.get("gid") and B.get("gid") and set(A.get("kennt") or ()) & set(B.get("kennt") or ()): continue      # ein Mitspieler unterscheidet die beiden
                sim = self.similarity(A.get("items"), B.get("items"))
                if sim is not None and sim >= 0.75:
                    (fa, ma), (fb, mb) = self.orte(a), self.orte(b)
                    if ma and mb and max(place.map_best(m, mb) or 0 for m in ma) < self.KARTE_GLEICH: continue   # verschiedene Stellen
                    if not (ma and mb) and fa and fb and max(place.best(f, fb) for f in fa) < self.SZENE_GLEICH: continue
                    keep, drop = (a, b) if (A.get("zuletzt") or "") >= (B.get("zuletzt") or "") else (b, a)
                    K, D = self.state["container"][keep], self.state["container"][drop]
                    if D.get("name") and not D["name"].startswith(("Mein Lager", "Behälter")): K["name"] = D["name"]   # eigenen Namen behalten
                    if D.get("typ") not in (None, "neu", "lager", "fremd"): K["typ"] = D["typ"]
                    self._verweis(K, D); del self.state["container"][drop]; removed.append(drop); self.drop_ort(drop)
        return removed

    def identify(self, sig, is_bag=False, owner=None, new=False):
        """Container-ID zu Titel-Signatur + Besitzer (eigen True/False, None = kein Name). Neu anlegen, falls unbekannt.
        Eigene Behaelter werden automatisch 'lager', fremde 'fremd'; ohne Besitzernamen (Hehler, Geldautomat) bleibt 'neu'."""
        if is_bag: return "tasche"
        if sig is None and not new: return None
        best, bid = 1.0, None
        for cid, c in ([] if new else self.state["container"].items()):
            if not c.get("sig") or c.get("eigen") != owner: continue
            d = float(np.mean(hex_to_sig(c["sig"]) != sig))
            if d < best: best, bid = d, cid
        if bid and best < 0.12: return bid
        n = 1 + sum(1 for k in self.state["container"] if k != "tasche")
        while f"behaelter-{n}" in self.state["container"]: n += 1
        cid = f"behaelter-{n}"; self.new_ids = getattr(self, "new_ids", set()) | {cid}
        self.state["container"][cid] = {"name": f"Behälter {n}", "sig": sig_to_hex(sig) if sig is not None else "",
                                        "typ": {True: "lager", False: "fremd"}.get(owner, "neu"), "bestand": owner is True,
                                        "eigen": owner, "items": {}, "zuletzt": None, "erst": round(self.uhr(), 1)}
        belegt = set(self.nummern().values()) - {self.nummer(cid)} if self.wer else set()
        if self.wer: self.state["container"][cid]["nr"] = next(i for i in range(1, 9999) if i not in belegt)
        if owner is True: self.state["container"][cid]["name"] = f"Mein Lager {n}"
        return cid

    def typ(self, cid):
        """'tasche', 'lager' (eigene Lager in der Base), 'fahrzeug', 'hehler', 'fremd' (Beute-Behaelter), 'neu' (noch nicht festgelegt)."""
        if cid == "tasche": return "tasche"
        c = self.state["container"].get(cid)
        if not c: return "neu"
        return c.get("typ") or ("lager" if c.get("bestand") else "neu")

    # ---------- Team: gemeinsame Kennung, Nummer und Anzeige-Name ----------
    @staticmethod
    def _verweis(bleibt, weg):
        """Zwei Eintraege waren dasselbe Lager: die Kennung des wegfallenden merken, damit alle im Team sie zusammenfuehren."""
        g = {x for x in (bleibt.get("gid"), weg.get("gid"), *bleibt.get("auch", []), *weg.get("auch", [])) if x}
        if g: bleibt["gid"] = min(g); bleibt["auch"] = sorted(g - {bleibt["gid"]})
        a, b = [(x.get("erst") or 9e12, x.get("nr") or 9999) for x in (bleibt, weg)]          # Nummer des aelteren Eintrags gilt – bei allen gleich
        if min(a, b)[0] < 9e12: bleibt["erst"] = min(a, b)[0]
        if min(a, b)[1] < 9999: bleibt["nr"] = min(a, b)[1]
        elif weg.get("nr") and not bleibt.get("nr"): bleibt["nr"] = weg["nr"]
        if g: bleibt["kennt"] = sorted(set(bleibt.get("kennt") or ()) | set(weg.get("kennt") or ()))
        if not bleibt.get("besitzer") and weg.get("besitzer"): bleibt["besitzer"] = weg["besitzer"]

    def _zu_uns(self, cid, owner):
        """Lager/Auto eines Mitspielers selbst geoeffnet -> gehoert ab jetzt zum gemeinsamen Bestand."""
        c = self.state["container"][cid]
        if c.get("typ") == "team" and owner is not False: c["typ"] = c.pop("art", None) or "lager"; c["eigen"] = True; c["bestand"] = True

    def nummern(self):
        """{cid: Nummer} – im ganzen Team gleich: Jeder Behaelter bringt seine Wunschnummer mit, bei Streit behaelt sie der aeltere."""
        C = self.state["container"]; out = {}; belegt = set()
        wunsch = lambda k: C[k].get("nr") or (int(k.split("-")[-1]) if k.split("-")[-1].isdigit() else 0)
        for k in sorted((k for k in C if k not in ("tasche", self.FREMD)), key=lambda k: (C[k].get("erst") or 9e12, C[k].get("gid") or k)):
            n = wunsch(k)
            if n < 1 or n in belegt: n = next(i for i in range(1, 9999) if i not in belegt)
            out[k] = n; belegt.add(n)
        return out

    def nummer(self, cid): return self.nummern().get(cid, cid)

    def besitzer_name(self, c):
        """Name des Mitspielers, dem der Behaelter gehoert; '' = mir oder unbekannt."""
        w = self.wer_ist(c.get("besitzer")) if c.get("besitzer") else None
        if not w and c.get("typ") == "team": return self.wer_name(c.get("von")) or ""        # Besitzer noch unbekannt: wer es gemeldet hat
        return (w or {}).get("name", "")

    def anzeige(self, cid, kurz=False):
        """Anzeige-Name: selbst vergebener Name, sonst 'Lager 3' / 'Lager 3 (Max)' / 'Fahrzeug 5'. kurz: ohne Nummer (steht schon daneben)."""
        c = self.state["container"].get(cid) or {}
        if cid == "tasche": return "Tasche"
        if cid == self.FREMD: return c.get("name", "Fremder Behälter")
        if c.get("name") and not self.STANDARDNAME.match(c["name"]): return c["name"]
        art = "Fahrzeug" if self.ist_auto(c) else "Lager" if c.get("typ") in ("lager", "team") else "Behälter"
        wem = self.besitzer_name(c)
        if kurz: return f"{art} von {wem}" if wem else f"Mein {art}" if c.get("eigen") else art
        return f"{art} {self.nummer(cid)}" + (f" ({wem})" if wem else "")

    def _zellen_abziehen(self, c, iid, n):
        """Verbrauchte Stuecke auch aus dem gemerkten Lagerplan nehmen (kleinste Stapel zuerst)."""
        z = c.get("zellen") or {}
        for k in sorted((k for k, v in z.items() if v[0] == iid), key=lambda k: z[k][1]):
            weg = min(n, z[k][1]); n -= weg
            if weg >= z[k][1]: del z[k]
            else: z[k] = [iid, z[k][1] - weg]
            if n <= 0: break

    ANDERER = "?"                 # geaendert, waehrend ich davorstand – aber nicht von mir (der Mitspieler meldet es gleich selbst)
    VORGEFUNDEN = "-"             # beim Oeffnen schon anders als zuletzt bekannt

    def _vermerken(self, cid, alt, neu, von=None):
        """Geaendert: Zeit und Person festhalten, Unterschied fuer den Team-Verlauf."""
        c = self.state["container"][cid]; c["zeit"] = round(self.uhr(), 1); c["von"] = von or self.wer
        d = {k: neu.get(k, 0) - alt.get(k, 0) for k in {*alt, *neu}}
        plus, minus = {k: v for k, v in d.items() if v > 0}, {k: -v for k, v in d.items() if v < 0}
        if (plus or minus) and self.wer: self.aenderungen.append((c["zeit"], cid, plus, minus, c["von"])); del self.aenderungen[:-50]

    def update(self, cid, items, values=None, plan=None, von=None):
        """items: {item_id: anzahl}. Inhalt eines gerade sichtbaren Behaelters merken.
        Fuer die Tasche wird Neues als Beute im Verlauf protokolliert."""
        if cid is None or self.typ(cid) == "hehler": return False   # Hehler-Fenster ist kein Lager
        c = self.state["container"].setdefault(cid, {"name": "Tasche" if cid == "tasche" else cid, "bestand": False, "items": {}})
        changed = c.get("items") != items
        if cid == "tasche" and changed:     # was die Tasche verlassen hat (fuer: am Tisch abgegeben -> schon abgezogen)
            raus = self.__dict__.setdefault("_tasche_raus", {}); now = time.time()
            for k, v in (c.get("items") or {}).items():
                d = v - items.get(k, 0)
                if d > 0: n0, t0 = raus.get(k, (0, 0)); raus[k] = ((n0 if now - t0 < 300 else 0) + d, now)
        umgeraeumt = plan is not None and plan != c.get("zellen")
        if cid not in ("tasche", self.FREMD):
            erst_mal = not c.get("zeit")
            if changed or umgeraeumt or erst_mal: self._vermerken(cid, items if erst_mal and not c.get("items") else c.get("items") or {}, items, von)
            c["gesehen"] = round(self.uhr(), 1)
        if umgeraeumt: c["zellen"] = plan
        c["items"] = items; c["zuletzt"] = time.strftime("%Y-%m-%d %H:%M")
        return changed or umgeraeumt

    def verbraucht(self, iid, n):
        """n Stueck wurden verbraucht (am Sammeltisch abgegeben/gepackt), ohne dass wir sie die Tasche verlassen sahen
        -> aus den eigenen Lagern abziehen (zuerst Tasche, dann das Lager mit den meisten). -> Liste [(name, n)]."""
        raus = self.__dict__.setdefault("_tasche_raus", {})
        ges, t0 = raus.get(iid, (0, 0))
        if time.time() - t0 < 300 and ges > 0:          # kam aus der Tasche -> ist schon abgezogen
            weg = min(ges, n); raus[iid] = (ges - weg, t0); n -= weg
        out = []
        if n <= 0: return out
        C = self.state["container"]
        cands = sorted((cid for cid, c in C.items() if c.get("items", {}).get(iid) and (cid == "tasche" or c.get("eigen") is True or c.get("bestand"))),
                       key=lambda cid: (cid != "tasche", -C[cid]["items"][iid]))
        for cid in cands:
            if n <= 0: break
            have = C[cid]["items"][iid]; weg = min(have, n); vorher = dict(C[cid]["items"])
            if weg >= have: del C[cid]["items"][iid]
            else: C[cid]["items"][iid] = have - weg
            if cid != "tasche": self._zellen_abziehen(C[cid], iid, weg); self._vermerken(cid, vorher, C[cid]["items"])
            n -= weg; out.append((self.anzeige(cid), weg))
        return out

    def stock(self, exclude=()):
        """Gesamtbestand aller Behaelter, die als Bestand zaehlen (ohne gerade sichtbare) – plus Taschen der Mitspieler."""
        tot = {}
        for t in self.team_taschen.values():
            for k, v in t.items(): tot[k] = tot.get(k, 0) + v
        for cid, c in self.state["container"].items():
            if cid in exclude or not c.get("bestand", False): continue
            for k, v in c["items"].items(): tot[k] = tot.get(k, 0) + v
        return tot

    def overview(self):
        """{item_id: {container_name: anzahl}} ueber alle Behaelter."""
        out = {}
        for cid, c in self.state["container"].items():
            for k, v in c["items"].items(): out.setdefault(k, {})[self.anzeige(cid)] = v
        return out


# ---------------------------------------------------------------------------------------------
# Spielernamen: Name unter einem Behaelter mit dem eigenen Namen am Lebensbalken vergleichen.
# Beide werden in derselben Schrift dargestellt -> Bitmuster-Vergleich, keine Texterkennung noetig.
# ---------------------------------------------------------------------------------------------
def _text_mask(bgr, ab=170):
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY); hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return ((g > ab) & (hsv[..., 1] < 60)).astype(np.uint8)

def _name_after_icon(mask, icon_x1, base_y0, base_y1, h):
    """Textzeile rechts vom Icon ausschneiden (bis zu einer grossen Luecke) -> normiertes Bitmuster."""
    band = mask[base_y0:base_y1, icon_x1:]
    cols = band.sum(0) > 0
    xs = np.where(cols)[0]
    if len(xs) == 0: return None
    start = xs[0]; end = start; gap = 0
    for x in range(start, len(cols)):
        if cols[x]: end = x; gap = 0
        else:
            gap += 1
            if gap > h * 0.9: break
    t = band[:, start:end + 1]
    rows = np.where(t.sum(1) > 0)[0]
    if len(rows) == 0: return None
    t = t[rows[0]:rows[-1] + 1]
    sig = {"ar": t.shape[1] / t.shape[0], "x1": int(icon_x1 + end),
           "bits": cv2.resize(t.astype(np.float32), (96, 14), interpolation=cv2.INTER_AREA) > 0.4}
    # Clan-Tag wie "[DACH] Name": zusaetzlich den Teil nach dem ersten Wort merken (Vergleich klappt dann mit und ohne Tag)
    cols_on = t.sum(0) > 0; th = t.shape[0]; run = 0
    for x in range(t.shape[1]):
        if cols_on[x]:
            if run >= max(3, 0.18 * th) and x > 0.08 * t.shape[1]:
                rest = t[:, x:]; rr = np.where(rest.sum(1) > 0)[0]
                if len(rr) and rest.shape[1] > th:
                    rest = rest[rr[0]:rr[-1] + 1]
                    sig["tail"] = {"ar": rest.shape[1] / rest.shape[0],
                                   "bits": cv2.resize(rest.astype(np.float32), (96, 14), interpolation=cv2.INTER_AREA) > 0.4}
                break
            run = 0
        else: run += 1
    return sig

def name_text(n):
    """Namens-Muster fuer die Datei"""
    f = lambda x: {"ar": round(float(x["ar"]), 3), "bits": np.packbits(x["bits"]).tobytes().hex()}
    return dict(f(n), **({"tail": f(n["tail"])} if n.get("tail") else {}))

def text_name(t):
    f = lambda x: {"ar": x["ar"], "bits": np.unpackbits(np.frombuffer(bytes.fromhex(x["bits"]), np.uint8))[:96 * 14].reshape(14, 96) > 0}
    return dict(f(t), **({"tail": f(t["tail"])} if t.get("tail") else {}))

def hud_name(img):
    n = hud_names(img); return n[-1] if n else None

def hud_names(img):
    """Namen unten links (farbiger Punkt + Name) von oben nach unten. In einer Gruppe stehen die anderen darueber,
    der eigene ist immer der unterste."""
    H, W = img.shape[:2]; y0, y1, x1 = int(H * 0.82), int(H * 0.95), int(W * 0.2)
    reg = img[y0:y1, :x1]; hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    green = ((hsv[..., 1] > 120) & (hsv[..., 2] > 140)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(green, 8)
    dots = [s for s in st[1:] if 6 <= s[3] <= 40 and 0.7 <= s[2] / max(1, s[3]) <= 1.4 and s[4] > 0.6 * s[2] * s[3]]
    if not dots: return []
    unten = max(dots, key=lambda s: s[1]); m = _text_mask(reg); hell = _text_mask(reg, 205); out = []
    for x, y, w, h, _ in sorted(dots, key=lambda s: s[1]):
        if abs(x + w / 2 - unten[0] - unten[2] / 2) > 6 or abs(h - unten[3]) > 5: continue      # Punkte der Gruppe stehen genau untereinander
        n = _name_after_icon(m, x + w + 1, max(0, y - 3), y + h + 3, h)
        n2 = _name_after_icon(hell, x + w + 1, max(0, y - 3), y + h + 3, h)            # heller Untergrund (z. B. Tisch hinter dem Namen)
        n = n or n2
        if n and n2: n["alt"] = n2
        if n and n["ar"] > 1.5: out.append(n)
    return out

def footer_name(img, grid):
    """Besitzername unter einem Behaelter (Personen-Icon + Name)."""
    p = grid["pitch"]; gx0 = grid["xlines"][0][0]; gy1 = grid["ylines"][-1][1]
    y0, y1 = gy1, min(img.shape[0], int(gy1 + 6.5 * p)); x0, x1 = max(0, gx0 - int(0.3 * p)), int(gx0 + 4 * p)
    reg = img[y0:y1, x0:x1]; m = _text_mask(reg)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    icons = [s for s in st[1:] if p * 0.12 <= s[3] <= p * 0.35 and 0.8 <= s[2] / max(1, s[3]) <= 1.25 and s[4] > 0.45 * s[2] * s[3]
             and s[0] < p * 0.8]
    for x, y, w, h, _ in sorted(icons, key=lambda s: s[1]):
        sig = _name_after_icon(m, x + w + 1, max(0, y - 3), y + h + 3, h)
        if sig and sig["ar"] > 1.5:
            # Position des Namens (fuer das ID-Schild im Overlay): rechts neben dem Namen
            sig["pos"] = (int(x0 + sig["x1"] + max(10, h * 0.6)), int(y0 + y), int(h))
            return sig
    return None

def same_name(a, b):
    """Gleicher Spielername? Auch wenn einer davon einen Clan-Tag davor hat ('[DACH] Name' vs. 'Name')."""
    if a is None or b is None: return False
    f = lambda n: [x for x in (n, n.get("tail"), n.get("alt"), (n.get("alt") or {}).get("tail")) if x]
    return any(_same_bits(x, y) for x in f(a) for y in f(b))

def _same_bits(a, b):
    if abs(a["ar"] - b["ar"]) / max(a["ar"], b["ar"]) > 0.08: return False
    A = cv2.GaussianBlur(a["bits"].astype(np.float32), (5, 5), 1.2); B = cv2.GaussianBlur(b["bits"].astype(np.float32), (5, 5), 1.2)
    A -= A.mean(); B -= B.mean(); d = np.linalg.norm(A) * np.linalg.norm(B)
    return bool(d and float((A * B).sum() / d) >= 0.80)
