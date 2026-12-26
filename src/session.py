"""Session-Statistik: was passiert mit der Tasche?

Grundidee: Eine "Inventar-Sitzung" laeuft vom Oeffnen bis zum Schliessen des Inventars.
- WAEHREND einer Sitzung vergleichen wir Tasche + sichtbare Behaelter am Anfang und am Ende:
    Tasche minus, Hehler offen                 -> verkauft   (Wert x (1 + Hehler-Bonus))
    Tasche minus, eigenes Lager/Fahrzeug plus    -> eingelagert
    Tasche minus, sonst                          -> weggeworfen
    Tasche plus, eigenes Lager/Fahrzeug minus    -> entnommen  (keine Beute)
    Tasche plus, sonst (Safe, Geldautomat, ...)  -> Beute
- ZWISCHEN zwei Sitzungen (Inventar zu):
    Tasche plus   -> Beute (aufgehoben)
    Ware weg und Bargeld da -> verkauft (echter Erloes), nur Bargeld weg -> ausgegeben
    Tasche minus  -> verloren (Tod / Verhaftung). Verbrauchsgueter (Munition, Medizin, Waffen, Panzerung) zaehlen nicht.
"""
import time

IGNORE_GROUPS = {"Ammo & Grenades", "Medicine", "Weapons", "Armor & Bags"}   # werden verbraucht/gewechselt
OWN = {"lager", "fahrzeug"}


def _diff(a, b):
    """b - a pro Item."""
    keys = set(a) | set(b); return {k: b.get(k, 0) - a.get(k, 0) for k in keys if b.get(k, 0) != a.get(k, 0)}


class SessionTracker:
    def __init__(self, storage, catalog, values):
        self.storage, self.catalog, self.values = storage, catalog, values
        self.s = storage.state.setdefault("session", {})
        if "start" not in self.s: self.reset()
        self.open = False; self.cur = None

    def reset(self):
        self.s.clear(); self.s.update({"start": time.time(), "events": [], "last_tasche": None})

    def _tracked(self, items):
        return {k: v for k, v in items.items() if self.catalog.get(k, {}).get("gruppe") not in IGNORE_GROUPS}

    def _erloes(self, plus, minus):
        """Ware weg + Bargeld mehr = Verkauf. Der Zugewinn ist der echte Erloes. Aendert plus/minus. -> True, wenn verbucht"""
        geld = plus.get("cash", 0); ware = {k: v for k, v in minus.items() if k != "cash"}
        liste = sum(self.values.get(k, 0) * n for k, n in ware.items())
        if not geld or not liste or not 0.3 * liste <= geld <= 3 * liste: return False
        self._event("verkauft", ware, wert=geld); plus.pop("cash"); minus.clear(); return True

    def _event(self, typ, items, bonus=0.0, wert=None):
        items = {k: v for k, v in items.items() if v > 0}
        if not items: return
        if wert is None: wert = int(sum(self.values.get(k, 0) * n for k, n in items.items()) * (1 + bonus))
        self.s["events"].append({"zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "t": time.time(), "typ": typ, "items": items, "wert": wert})
        del self.s["events"][:-2000]

    # ---- Aufrufe aus der Engine / App -------------------------------------------------
    def frame(self, tasche, containers, types):
        """tasche: {id: n} oder None (Tasche nicht sichtbar); containers: {cid: {id: n}}; types: {cid: typ}."""
        if tasche is None: return
        tasche = self._tracked(tasche)
        if not self.open:                     # neue Inventar-Sitzung (der Aufrufer meldet nur bestaetigte Staende)
            self.open = True
            last = self.s.get("last_tasche")
            if last is not None:
                d = _diff(last, tasche)
                plus = {k: v for k, v in d.items() if v > 0}; minus = {k: -v for k, v in d.items() if v < 0}
                self._erloes(plus, minus)
                if set(minus) == {"cash"} and (tasche.get("cash") or len(tasche) > 0): self._event("ausgegeben", minus); minus = {}
                self._event("beute", plus); self._event("verloren", minus)
            self.cur = {"start": tasche, "last": tasche, "cont": {}}
        self.cur["last"] = tasche
        for cid, items in containers.items():
            c = self.cur["cont"].setdefault(cid, {"start": self._tracked(items), "typ": types.get(cid, "neu")})
            c["last"] = self._tracked(items); c["typ"] = types.get(cid, c["typ"])

    def closed(self, hehler_bonus=0.5):
        """Inventar wurde geschlossen: Sitzung auswerten."""
        if not self.open or not self.cur: self.open = False; return
        self.open = False; cur = self.cur; self.cur = None
        d = _diff(cur["start"], cur["last"])
        has_hehler = any(c["typ"] == "hehler" for c in cur["cont"].values())
        own_gain, own_loss = {}, {}
        for c in cur["cont"].values():
            if c["typ"] not in OWN: continue
            for k, v in _diff(c["start"], c.get("last", c["start"])).items():
                if v > 0: own_gain[k] = own_gain.get(k, 0) + v
                else: own_loss[k] = own_loss.get(k, 0) - v
        sold, stored, dropped, taken, loot = {}, {}, {}, {}, {}
        for k, v in d.items():
            if v < 0:
                n = -v
                if has_hehler: sold[k] = n; continue
                s_ = min(n, own_gain.get(k, 0)); stored[k] = s_
                if n - s_: dropped[k] = n - s_
            else:
                t = min(v, own_loss.get(k, 0)); taken[k] = t
                if v - t: loot[k] = v - t
        if not self._erloes(loot, sold or dropped): self._event("verkauft", sold, bonus=hehler_bonus)
        self._event("eingelagert", stored); self._event("entnommen", taken)
        self._event("weggeworfen", dropped); self._event("beute", loot)
        self.s["last_tasche"] = cur["last"]

    # ---- Auswertung --------------------------------------------------------------------
    def stats(self, since=None):
        since = since or self.s.get("start", 0)
        ev = [e for e in self.s.get("events", []) if e.get("t", 0) >= since]
        sums = {}
        for e in ev: sums[e["typ"]] = sums.get(e["typ"], 0) + e["wert"]
        hours = max((time.time() - since) / 3600, 1 / 60)
        return {"dauer_h": hours, "summen": sums, "pro_stunde": int(sums.get("beute", 0) / hours),
                "verkauft_pro_stunde": int(sums.get("verkauft", 0) / hours), "events": ev}
