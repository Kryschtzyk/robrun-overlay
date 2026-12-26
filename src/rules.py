"""Regel-Engine: entscheidet pro sichtbarem Item 'behalten' / 'genug' / 'weg' / 'egal' / 'unbekannt'.

Reihenfolge:
 1. unbekannt           -> gelb (nie wegwerfen)
 2. Item-Override        -> wie eingestellt (behalten/weg/egal)
 3. von aktiven Sets gebraucht (Bedarf - schon abgegeben - Bestand in anderen Lagern)
                         -> 'behalten' bis Bedarf gedeckt, Rest 'genug'
 4. Standard pro Gruppe  (Schluessel, Waffen, Munition, Base ...)
 5. Standard pro Farbe   (Wertsachen)
"""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SETS_FILE = ROOT / "data/sets.json"

DEFAULT_RULES = {
    "standard_pro_farbe": {"grau": "egal", "gruen": "weg", "lila": "weg", "gold": "behalten", "rot": "behalten"},
    "standard_pro_gruppe": {"Keys & Tools": "behalten", "Weapons": "egal", "Ammo & Grenades": "egal", "Medicine": "egal",
                            "Armor & Bags": "egal", "Drugs": "egal", "Base Building": "behalten", "Car Upgrades": "behalten"},
    "standard_pro_kategorie": {"Valuables": "behalten", "Cash": "behalten"},   # Action-Kameras u. ae. (fuellen sich, Full = $50k+)
    "item_overrides": {},
    "unbekannt": "gelb_markieren",
}
STATUS = ("behalten", "genug", "weg", "egal", "unbekannt", "warnung", "fehlt", "kumpel", "tisch")

class Rules:
    def __init__(self, path=SETS_FILE):
        self.path = pathlib.Path(path); self.load()

    def load(self):
        self.cfg = json.load(open(self.path, encoding="utf-8"))
        r = self.cfg.setdefault("regeln", {})
        for k, v in DEFAULT_RULES.items():
            if isinstance(v, dict): r.setdefault(k, {}); [r[k].setdefault(a, b) for a, b in v.items()]
            else: r.setdefault(k, v)
        self.cfg.setdefault("fortschritt", {})

    def save(self):
        json.dump(self.cfg, open(self.path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    # ---- Sammlungstisch ------------------------------------------------------
    TAB_STUFE = {0: ("Sammlungskiste", 50000, "gruen"), 1: ("Sammlungskiste", 50000, "gruen"),
                 2: ("Kiste mit seltener Sammlung", 150000, "lila"), 3: ("Kiste mit einzigartiger Sammlung", 500000, "gold")}
    FARBE_TAB = {"gruen": (0, 1), "lila": (2,), "gold": (3,)}

    def tisch_von(self, besitzer, ich, gleich):
        """Wessen Sammeltisch ist offen? -> True, wenn es ein fremder ist und wir unseren eigenen schon kennen (dann nur anzeigen, nichts uebernehmen).
        gleich(a, b): sind das dieselben Namensbilder? Ein gemeinsamer Tisch in der Base gilt fuer alle, die ihn benutzen."""
        if not besitzer: return False
        alt = self.cfg.get("tisch_wer")
        if alt and not gleich(alt, besitzer):
            if ich and gleich(alt, ich): return True
            self.cfg["tisch"] = {}; self.cfg["tisch_zeit"] = {}             # bisher den Tisch eines anderen benutzt -> jetzt gilt dieser
        self.cfg["tisch_wer"] = besitzer; return False

    def tisch_stand(self):
        """{reiter: {"z": zeit, "f": farbe, "i": [[item, soll, drin], ...]}} fuer die Mitspieler."""
        out = {}
        for tab, sid in self.cfg.get("tisch", {}).items():
            st = next((x for x in self.cfg["sets"] if x["id"] == sid), None); z = self.cfg.get("tisch_zeit", {}).get(tab)
            if not st or not z or any(e["item"].startswith("unbekannt:") for e in st["items"]): continue
            done = self.cfg["fortschritt"].get(sid, {}); out[tab] = {"z": z, "f": st.get("farbe"), "i": [[e["item"], e["need"], min(done.get(e["item"], 0), e["need"])] for e in st["items"]]}
        return out

    def tisch_uebernehmen(self, reiter):
        """Neueren Stand desselben Tisches von einem Mitspieler uebernehmen. -> Anzahl geaenderter Reiter"""
        n = 0; zeit = self.cfg.setdefault("tisch_zeit", {})
        for tab, r in reiter.items():
            if tab not in ("0", "1", "2", "3") or r["z"] <= zeit.get(tab, 0) or not r["i"]: continue
            vorher = (self.cfg.get("tisch", {}).get(tab), dict(self.cfg["fortschritt"].get(self.cfg.get("tisch", {}).get(tab), {})))
            sid, _ = self.sync_table({"tab": int(tab), "farbe": r["f"], "items": [{"id": i, "need": a, "have": h} for i, a, h in r["i"]]})
            zeit[tab] = r["z"]; n += vorher != (sid, self.cfg["fortschritt"].get(sid))
        if n: self.save()
        return n

    def sync_table(self, coll, fremd=False):
        """Am Tisch gelesene Sammlung uebernehmen. Gibt (set_id, 'neu'|'bekannt'|'unvollstaendig') zurueck."""
        items = coll["items"]
        tisch = self.cfg.setdefault("tisch", {})
        PH = "unbekannt:"            # Platzhalter fuer (noch) unbekannte Items – werden ersetzt, sobald sie erkannt sind
        def ids(st): return [(e["item"], e["need"]) for e in st["items"]]
        kn = {(i["id"], i["need"]) for i in items if i["id"]}
        unk = [i for i in items if not i["id"]]
        if not kn: return None, "unvollstaendig"
        def passt(st):   # gleiche Anzahl; erkannte Items sind drin oder ersetzen Platzhalter; der Rest = die unbekannten
            if len(st["items"]) != len(items): return False
            rest = [x for x in ids(st) if x not in kn]
            for it_, nd in [x for x in kn if x not in set(ids(st))]:
                ph = next((x for x in rest if x[0].startswith(PH) and x[1] == nd), None)
                if ph is None: return False
                rest.remove(ph)
            return len(rest) == len(unk)
        hit = next((st for st in self.cfg["sets"] if passt(st)), None)
        if hit is not None and any(e["item"].startswith(PH) for e in hit["items"]):      # Platzhalter durch Erkanntes ersetzen
            fehlt = [x for x in kn if x not in set(ids(hit))]
            for e in hit["items"]:
                if e["item"].startswith(PH):
                    m = next((x for x in fehlt if x[1] == e["need"]), None)
                    if m: e["item"] = m[0]; fehlt.remove(m)
        status = "bekannt"
        if fremd: return hit["id"] if hit else None, "fremd"
        if hit is None:
            stufe, reward, farbe = self.TAB_STUFE.get(coll.get("tab"), ("Sammlung", 0, coll["farbe"]))
            n = 1 + sum(1 for s in self.cfg["sets"] if s["id"].startswith("tisch-"))
            hit = {"id": f"tisch-{n}", "stufe": stufe, "reward": reward, "farbe": farbe, "aktiv": True,
                   "quelle": "Sammlungstisch", "erstellt": __import__("time").strftime("%Y-%m-%d %H:%M"),
                   "items": [{"item": i["id"] or f"{PH}{n}-{k}", "need": i["need"]} for k, i in enumerate(items)]}
            self.cfg["sets"].append(hit); status = "neu"
        if coll.get("tab") is not None:
            hit["tab"] = coll["tab"]
            prev = tisch.get(str(coll["tab"]))
            if prev and prev != hit["id"]:   # andere Sammlung als zuletzt -> gepackt oder per Refresh getauscht
                hist = self.cfg.setdefault("tisch_verlauf", [])
                hist.append({"zeit": __import__("time").strftime("%Y-%m-%d %H:%M"), "reiter": coll["tab"], "alt": prev, "neu": hit["id"]})
            tisch[str(coll["tab"])] = hit["id"]
        hit["aktiv"] = True
        prog = {e["item"]: 0 for e in hit["items"]}
        for k, i in enumerate(items):
            key = i["id"] or next((e["item"] for e in hit["items"] if (e["item"], e["need"]) not in kn and e["need"] == i["need"]), None)
            if key: prog[key] = min(i["have"], i["need"])
        self.cfg["fortschritt"][hit["id"]] = prog   # Tisch ist die Wahrheit
        self.save()
        return hit["id"], ("unvollstaendig" if unk else status)

    def counted_sets(self):
        """Welche Sets zaehlen als "gebraucht"? Nur die, die der Sammeltisch gerade anbietet. Ungelesene Reiter zaehlen nicht
        (sonst gaelte fast jedes Item als gebraucht) – dafuer erinnert die Uebersicht ans Oeffnen des Tisches."""
        tisch = self.cfg.get("tisch", {}); frei = self.cfg.get("tisch_reiter_frei", [True, True, True, True])
        only = self.cfg.get("nur_tisch_sammlungen", True)
        out = []
        for s in self.cfg["sets"]:
            if not s.get("aktiv", True): continue
            if only and s["id"] not in {tisch[str(t)] for t in range(len(frei)) if frei[t] and str(t) in tisch}: continue
            out.append(s)
        return out

    def _nur_teil(self, s):
        """Am Tisch nur halb gelesene Sammlung (Teil einer bekannten, unbekanntes Item oder unter 3 Sorten)? Zaehlt sonst doppelt."""
        if not s["id"].startswith("tisch-"): return False
        m = {(e["item"], e["need"]) for e in s["items"]}
        if len(m) < 3 or any(i.startswith("unbekannt:") for i, _ in m): return True
        for o in self.cfg["sets"]:
            if o is s: continue
            n = {(e["item"], e["need"]) for e in o["items"]}
            if m < n or m == n and (not o["id"].startswith("tisch-") or o["id"] < s["id"]): return True
        return False

    def alle_sets(self):
        """Alle moeglichen Sammlungen der freigeschalteten Reiter (egal, welche gerade am Tisch angeboten wird)."""
        frei = self.cfg.get("tisch_reiter_frei", [True, True, True, True])
        out = []
        for s in self.cfg["sets"]:
            if not s.get("aktiv", True): continue
            if self._nur_teil(s): continue
            tabs = self.FARBE_TAB.get(s.get("farbe"), ())
            if tabs and not any(frei[t] for t in tabs if t < len(frei)): continue
            out.append(s)
        return out

    # ---- Bedarf -------------------------------------------------------------
    def tisch_bedarf(self):
        """Was die gerade am Tisch liegenden Sammlungen noch brauchen: [(set, [(item, rest, need), ...]), ...]"""
        out = []; seen = set()
        for tab, sid in sorted(self.cfg.get("tisch", {}).items()):
            st = next((x for x in self.cfg["sets"] if x["id"] == sid), None)
            if not st or sid in seen: continue
            seen.add(sid); done = self.cfg["fortschritt"].get(sid, {})
            rows = [(e["item"], max(0, e["need"] - done.get(e["item"], 0)), e["need"]) for e in st["items"]]
            out.append((dict(st, tab=int(tab)), rows))
        return out

    def need(self):
        """Offener Bedarf pro Item ueber alle zaehlenden Sets (abzueglich schon abgegeben)."""
        need = {}
        for s in self.counted_sets():
            done = self.cfg["fortschritt"].get(s["id"], {})
            for e in s["items"]:
                rest = max(0, e["need"] - done.get(e["item"], 0))
                if rest: need[e["item"]] = need.get(e["item"], 0) + rest
        return need

    def tisch_ungelesen(self):
        """Wie viele freigeschaltete Reiter des Sammeltischs kennen wir noch nicht?"""
        frei = self.cfg.get("tisch_reiter_frei", [True] * 4); return sum(1 for t in range(len(frei)) if frei[t] and str(t) not in self.cfg.get("tisch", {}))

    def hoechstbedarf(self):
        """{item: Stueck, um JEDE freigeschaltete Sammlung einmal (x Vorrat aus den Einstellungen) zu fuellen} – alles darueber ist 'zu viel'.
        Gruene Items: mindestens 'gruen_max' Stueck (Standard 10) behalten."""
        out = {}
        for s in self.alle_sets():
            for e in s["items"]: out[e["item"]] = out.get(e["item"], 0) + e["need"]
        gruen = lambda k: (getattr(self, "catalog", {}).get(k) or {}).get("farbe") == "gruen"
        return {k: max(v * max(1, getattr(self, "vorrat", 1)), getattr(self, "gruen_max", 10) if gruen(k) else 0) for k, v in out.items()}

    def sets_for(self, item_id):
        return [s["id"] for s in self.cfg["sets"] if s.get("aktiv", True) and any(e["item"] == item_id for e in s["items"])]

    def default_status(self, meta):
        r = self.cfg["regeln"]
        if meta is None: return "unbekannt"
        o = r["item_overrides"].get(meta["id"])
        if o: return o
        kat = meta.get("category")
        if kat in r.get("standard_pro_kategorie", {}): return r["standard_pro_kategorie"][kat]
        if "(Filling)" in meta["name"] or "Filling" in meta["name"] or "(Full)" in meta["name"]: return "behalten"
        g = meta.get("gruppe", "Valuables")
        if g != "Valuables" and g in r["standard_pro_gruppe"]: return r["standard_pro_gruppe"][g]
        return r["standard_pro_farbe"].get(meta.get("farbe"), "egal")

    def ohne_sammlung(self, meta):
        """Status fuer Items, die keine Sammlung braucht: Ware -> 'weg' (auch grauer Schrott), Ausruestung/Seltenes nach den Regeln."""
        st = self.default_status(meta)
        if st == "egal" and meta.get("gruppe") == "Valuables" and meta.get("category") and meta["id"] not in self.cfg["regeln"]["item_overrides"]: return "weg"
        return st

    # ---- Bewertung ----------------------------------------------------------
    def evaluate(self, visible, catalog, stock_elsewhere=None, friend_need=None):
        """visible: Liste von dicts mit 'id' (oder None), 'count', optional 'container' ('tasche' zuerst bewerten).
        Setzt in jedem dict: status, info. Gibt Zusammenfassung zurueck."""
        stock_elsewhere = stock_elsewhere or {}
        bedarf = self.need(); remaining = {k: max(0, v - stock_elsewhere.get(k, 0)) for k, v in bedarf.items()}
        # Platz bis "zu viel": mehr als jede moegliche Sammlung (und der Tisch gerade) davon braucht
        luft = {k: max(v, bedarf.get(k, 0)) - stock_elsewhere.get(k, 0) for k, v in self.hoechstbedarf().items()}
        # Reihenfolge: eigene Lager, Tasche, fremde Behaelter. Was in Lagern liegt, zaehlt zuerst; sichtbare Lager vor der Tasche, damit die Tasche 'genug' zeigt
        order = sorted(range(len(visible)), key=lambda i: (2 if visible[i].get("fremd") else visible[i].get("container") == "tasche", i))
        summary = {"weg_wert": 0, "weg_anzahl": 0, "behalten": 0, "genug": 0, "unbekannt": 0, "kumpel": 0, "sammlung": 0}
        fneed = {k: [v[0], v[1]] for k, v in (friend_need or {}).items()}   # {item: [anzahl, [namen]]}
        for i in order:
            it = visible[i]; iid = it.get("id"); meta = catalog.get(iid) if iid else None; cnt = it.get("count") or 1
            override = self.cfg["regeln"]["item_overrides"].get(iid) if iid else None
            if meta is None:
                it["status"], it["info"] = "unbekannt", "?"
            elif iid == "cash":
                it["status"], it["info"] = "egal", "Bargeld"
            elif override:
                it["status"], it["info"] = override, "eigene Regel"
            elif remaining.get(iid, 0) > 0:
                rest = remaining[iid]; keep = min(rest, cnt); remaining[iid] = rest - keep
                it["status"], it["grund"], it["keep"] = "behalten", "tisch", keep
                it["info"] = f"Set {keep}/{cnt}" if keep < cnt else f"Set (noch {rest} offen)"
            elif iid in luft and luft[iid] < cnt:           # mehr, als irgendeine Sammlung braucht
                it["status"], it["zuviel"] = "genug", cnt - max(0, luft[iid]); it["info"] = f"{it['zuviel']} zu viel"
            elif iid in luft:
                it["status"], it["grund"], it["info"] = "behalten", "sammlung", "für eine Sammlung"      # gerade nicht gefragt, kommt aber dran
            else:
                it["status"] = self.ohne_sammlung(meta); it["info"] = meta.get("farbe", "")
            # Was ich nicht brauche, ein Freund aber schon -> fuer ihn aufheben (eigene Sammlungen haben Vorrang)
            if it["status"] in ("weg", "genug", "egal") and iid in fneed and fneed[iid][0] > 0 and override != "behalten":
                it["status"], it["fuer"] = "kumpel", fneed[iid][1]
                it["info"] = "für " + ", ".join(fneed[iid][1]) + f" (braucht {fneed[iid][0]})"; fneed[iid][0] -= cnt
            if iid in luft: luft[iid] -= cnt
            if it.get("fremd"):                              # beim Pluendern nur zeigen, was man brauchen kann
                if it["status"] in ("weg", "genug"): it["status"] = "egal"
                if it["status"] != "unbekannt": continue
            st = it["status"]; summary["sammlung"] += it.get("grund") == "sammlung"
            if st in summary and (st != "behalten" or it.get("grund") == "tisch"): summary[st] += 1
            surplus = cnt - it.get("keep", 0) if st == "behalten" else it.get("zuviel", cnt)
            if st in ("weg", "genug") and meta and meta.get("value"):
                summary["weg_wert"] += meta["value"] * surplus; summary["weg_anzahl"] += 1
        summary["sets_komplett"] = self.completable(visible, stock_elsewhere)
        return summary

    def _in_any_set(self, iid):
        return any(e["item"] == iid for s in self.cfg["sets"] for e in s["items"])

    def completable(self, visible, stock_elsewhere):
        """Aktive Sets, die mit dem, was du hast (sichtbar + Lager), jetzt komplett abgegeben werden koennen."""
        have = dict(stock_elsewhere)
        for it in visible:
            if it.get("id"): have[it["id"]] = have.get(it["id"], 0) + (it.get("count") or 1)
        out = []
        for s in self.counted_sets():
            done = self.cfg["fortschritt"].get(s["id"], {})
            open_items = [(e["item"], e["need"] - done.get(e["item"], 0)) for e in s["items"] if e["need"] - done.get(e["item"], 0) > 0]
            if open_items and all(have.get(i, 0) >= n for i, n in open_items):
                out.append(s["id"])
                for i, n in open_items: have[i] -= n     # Items nicht doppelt fuer zwei Sets zaehlen
        return out

    def deliver(self, set_id):
        """Set als abgegeben markieren."""
        s = next(x for x in self.cfg["sets"] if x["id"] == set_id)
        self.cfg["fortschritt"][set_id] = {e["item"]: e["need"] for e in s["items"]}; self.save()

    def reset_set(self, set_id):
        self.cfg["fortschritt"].pop(set_id, None); self.save()
