"""Grow Room: Ernte-Timer.

Spielmechanik (Community-Spieldaten, wikily.gg / Metaforge):
- Ein Busch braucht 100 Wachstumspunkte, der Tisch tickt alle 36 s -> 60 min pro Zyklus ohne Ausruestung.
- Fan +12 %, Wasserpumpe +14 %, UV-Lampe +24 % – die Boni werden addiert (alle drei = 50 % -> 30 min).
- Anzahl Tische/Bueche und Seltenheit aendern die Zeit nicht. Nach der Ernte waechst der Busch von selbst neu.

Start: automatisch, sobald Harvest Packages neu in der Tasche auftauchen (= gerade geerntet), oder von Hand.
"""
import json, pathlib, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "grow.json"
BASIS_S = 3600
BONUS = {"fan": 0.12, "pumpe": 0.14, "uv": 0.24}
NAMEN = {"fan": "Fan", "pumpe": "Wasserpumpe", "uv": "UV-Lampe"}
ERNTE = ("harvest-package-1", "harvest-package-2", "harvest-package-3")


def zyklus_s(tisch):
    return BASIS_S * (1 - sum(v for k, v in BONUS.items() if tisch.get(k)))


def fmt(s):
    s = max(0, int(round(s))); h, r = divmod(s, 3600); m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class Grow:
    def __init__(self):
        self.d = {"tische": [{"name": "Tisch 1", "fan": False, "pumpe": False, "uv": False}],
                  "start": None, "gemeldet": False, "letzte_ernte": None, "verlauf": []}
        try: self.d.update(json.load(open(FILE, encoding="utf-8")))
        except Exception: pass
        self._tasche = None

    def save(self):
        try: json.dump(self.d, open(FILE, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        except Exception: pass

    # ---------- Zeiten ----------
    def zyklen(self):
        if self.d.get("team_zyklen"): return self.d["team_zyklen"]          # Timer vom Mitspieler uebernommen: seine Tische gelten
        return [zyklus_s(t) for t in self.d["tische"]] or [BASIS_S]

    def status(self, now=None):
        """-> dict(laeuft, rest_erster, rest_alle, bereit, zyklus_min, zyklus_max) oder None, wenn kein Timer laeuft."""
        if not self.d.get("start"): return None
        now = now or time.time(); el = now - self.d["start"]; z = self.zyklen()
        return {"rest_erster": min(z) - el, "rest_alle": max(z) - el, "bereit": el >= min(z), "alle_bereit": el >= max(z),
                "zyklus_min": min(z), "zyklus_max": max(z), "bereit_um": self.d["start"] + max(z)}

    def start(self, wann=None, grund="von Hand"):
        self.d["start"] = wann or time.time(); self.d["gemeldet"] = False; self.d.pop("team_zyklen", None)
        self.d["verlauf"] = (self.d.get("verlauf") or [])[-49:] + [{"zeit": time.strftime("%Y-%m-%d %H:%M"), "grund": grund}]
        self.save()

    def stop(self):
        self.d["start"] = None; self.d["gemeldet"] = False; self.d["gestoppt"] = time.time(); self.d.pop("team_zyklen", None); self.save()

    def vom_team(self, start, zyklen, name):
        """Ein Mitspieler hat im gemeinsamen Grow Room geerntet."""
        self.start(start, f"Ernte von {name}"); self.d["team_zyklen"] = [int(z) for z in zyklen]; self.d["team_start"] = start; self.save()

    def faellig_melden(self):
        """True genau einmal, wenn der erste Tisch reif ist."""
        st = self.status()
        if st and st["bereit"] and not self.d.get("gemeldet"):
            self.d["gemeldet"] = True; self.save(); return True
        return False

    # ---------- automatische Erkennung ----------
    def inventar_gesehen(self, behaelter, in_base=None):
        """behaelter: {container_id: {item_id: anzahl}} aller gerade sichtbaren Fenster (inkl. 'tasche').
        Geerntet = in der Tasche sind MEHR Harvest Packages, ohne dass sie aus einem offenen Lager kamen.
        Der Timer startet nur, wenn keiner laeuft oder die Ernte reif ist – ein laufender Zyklus wird nie verschoben."""
        cnt = {cid: sum(it.get(k, 0) for k in ERNTE) for cid, it in behaelter.items()}
        alt, self._tasche = self._tasche, dict(cnt)
        if alt is None or "tasche" not in cnt or "tasche" not in alt: return None
        plus = cnt["tasche"] - alt["tasche"]
        if plus <= 0: return None
        umgelagert = sum(alt[c] - cnt[c] for c in cnt if c != "tasche" and c in alt and alt[c] > cnt[c])
        netto = plus - umgelagert
        if netto <= 0: return None                       # nur aus einem Lager in die Tasche gelegt
        st = self.status()
        if st is not None and not st["bereit"]: return None   # Zyklus laeuft -> nicht anfassen
        if in_base is not None and not in_base(): return None   # nur in der eigenen Base (Haus auf der Minimap) = wirklich geerntet
        self.d["letzte_ernte"] = time.strftime("%Y-%m-%d %H:%M")
        self.start(time.time(), "Ernte erkannt (+%d Pakete)" % netto)
        return f"Grow-Timer gestartet: +{netto} Harvest Packages geerntet"

    def ernte_popup(self):
        """'+N Erntetasche' rechts im Bild gesehen -> Timer starten, falls keiner laeuft oder die Ernte reif war."""
        st = self.status()
        if st is not None and not st["bereit"]: return None
        self.d["letzte_ernte"] = time.strftime("%Y-%m-%d %H:%M")
        self.start(time.time(), "Ernte erkannt (Meldung +Erntetasche)")
        return "Grow-Timer gestartet: Ernte erkannt"

    def sync_info(self):
        st = self.status()
        return {"bereit_um": int(st["bereit_um"]), "erster_um": int(self.d["start"] + st["zyklus_min"])} if st else None
