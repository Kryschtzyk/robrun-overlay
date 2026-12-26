"""Verbindung zu Team und Clan: empfaengt sofort (eine offene Leitung), schickt eigene Aenderungen gebuendelt.
Was geteilt wird und wie Staende zusammengefuehrt werden, steht in team.py; Verschluesselung und Uebertragung in funk.py."""
import collections, json, os, pathlib, secrets, threading, time
import appsettings, funk, netz
from funk import code_aus, neuer_code            # noqa: F401 (Einstellungen nutzen das)
from team import Team, Clan
import sync_alt

CACHE = pathlib.Path(__file__).resolve().parent.parent / "data/freunde.json"


def standard_name(): return os.environ.get("USERNAME") or os.environ.get("USER") or "Spieler"


class Sync(threading.Thread):
    def __init__(self, engine, lock, log=print):
        super().__init__(daemon=True); self.engine, self.lock, self.log = engine, lock, log
        self.wake = threading.Event(); self.status = "aus"; self.clan_status = "aus"; self.ok_zeit = None; self.an = True
        z = self._laden(); self.wer = z.get("wer") or secrets.token_hex(4); self._z = z
        self.sender = funk.Verteiler(z.get("funk")); self.sender.auch_pub = self._auch_pub; self._beide = False; self._weg = {}; self._eigen_war = None; self.versatz = float(z.get("versatz") or 0); self.seit = z.get("seit") if isinstance(z.get("seit"), dict) else {"n": z["seit"]} if z.get("seit") else {}
        self.team = self.clan = self.k_team = self.k_clan = self.empfang = None; self.alt = {}; self._alt_gehoert = self._alt_zeit = 0.0
        self.eingang = collections.deque(); self._codes = None; self._gesichert = 0.0; self._fehler = None; self._verb = 0; self._getrennt = 0.0; self._muell = False
        engine.storage.uhr = lambda: time.time() + self.versatz

    def _laden(self):
        try: d = json.load(open(CACHE, encoding="utf-8")); return d if isinstance(d, dict) else {}
        except Exception: return {}

    def sichern(self):
        z = {"wer": self.wer, "funk": self.sender.zustand(), "versatz": round(self.versatz, 1), "seit": self.empfang.seit() if self.empfang else self.seit}
        with self.lock:
            z["team"] = dict(self.team.zustand(), code=self.k_team.code) if self.team else self._z.get("team")
            z["clan"] = dict(self.clan.zustand(), code=self.k_clan.code) if self.clan else self._z.get("clan"); t = json.dumps(z, ensure_ascii=False)
        self._z = z
        try: tmp = CACHE.with_suffix(".tmp"); tmp.write_text(t, encoding="utf-8"); tmp.replace(CACHE)
        except OSError: pass
        self._gesichert = time.time()

    def jetzt(self):
        self.wake.set(); e = self.empfang
        if e: e.wecken()

    def gelernt(self, bild, groesse, iid):
        """Im Lernmodus (F8) zugeordnet -> auch fuer das Team."""
        if self.team and self.team.gelernt(bild, groesse, iid): self.wake.set()

    # ---------- Einrichtung ----------
    def _einrichten(self, cfg):
        an = cfg.get("sync_aktiv"); t = code_aus(cfg.get("sync_code")) if an else ""; c = code_aus(cfg.get("clan_code")) if cfg.get("clan_aktiv") else ""
        if (t, c) == self._codes: return
        if self._codes is not None: self.sichern()
        self._codes = (t, c); E = self.engine
        if self.empfang: self.seit = self.empfang.seit(); self.empfang.stop(); self.empfang = None
        self.eingang.clear(); self._weg = {}; self._eigen_war = None; self.sender.leitung = None
        with self.lock:
            hole = lambda art, code: (self._z.get(art) or {}) if (self._z.get(art) or {}).get("code") == code else {}
            zt, zc = hole("team", t), hole("clan", c)
            if (t and not zt) or (c and not zc): self.seit = {}                         # neuer Code: alles holen, was noch da ist
            self.k_team = funk.Kanal(t, "team") if t else None; self.k_clan = funk.Kanal(c, "clan") if c else None
            self.team = Team(E, self.wer, self.log, zt) if t else None; self.clan = Clan(E, self.wer, self.log, zc) if c else None
            if t: self.team.sparsam = self.sender.sparsam
            E.storage.wer = self.wer if t else ""; E.storage.wer_ist = self.team.wer_ist if t else (lambda b: None); E.storage.wer_name = (lambda w: (self.team.leute.get(w) or {}).get("name", "")) if t else (lambda w: ""); E.team = self.team; E.clan = self.clan
            if not t: E.storage.team_taschen = {}
            else: self.team.zuordnen()
            E.friends = {}; self.alt = {}; E.state_nr += 1
        topics = [k.topic for k in (self.k_team, self.k_clan) if k] + ([sync_alt.topic(t)] if t else [])
        if topics:
            self.empfang = self.sender.leitung = funk.Leitung(topics, self.seit, self._rein, self.log); self._verb = 0; self.empfang.start()
        if cfg.get("sync_aktiv") and cfg.get("sync_code") and not t: self.status = "Code ungültig – bitte neu erstellen oder vollständig einfügen"
        elif not t: self.status = "aus"
        if cfg.get("clan_aktiv") and cfg.get("clan_code") and not c: self.clan_status = "Code ungültig – bitte vollständig einfügen"
        elif not c: self.clan_status = "aus"

    def _rein(self, topic, text, zeit): self.eingang.append((topic, text, zeit)); self.wake.set()

    # ---------- Empfangen ----------
    def _verarbeiten(self):
        n = 0
        while self.eingang and n < 60:
            topic, text, zeit = self.eingang.popleft(); n += 1
            k = self.k_team if self.k_team and topic == self.k_team.topic else self.k_clan if self.k_clan and topic == self.k_clan.topic else None
            if k is None:
                e = sync_alt.auspacken(text) if self.k_team and topic == sync_alt.topic(self.k_team.code) else None
                if e and e["wer"] != self.wer: self.alt[e["wer"][:16]] = dict(sync_alt.sauber(e), name=e["name"][:24], zeit=zeit); self._alt_gehoert = max(self._alt_gehoert, zeit)
                continue
            d = k.auspacken(text)
            if not d or not isinstance(d.get("z"), list) or not isinstance(d.get("w"), str): self._muell = True; continue
            wer = d["w"][:16]
            if wer == self.wer: continue
            if zeit >= self._weg.get(wer, (0,))[0]: self._weg[wer] = (zeit, bool(d.get("e")), any(isinstance(t, dict) and "B" in t for t in d["z"]))
            ziel = self.team if k is self.k_team else self.clan
            with self.lock: ziel.empfangen(wer, d.get("n"), d["z"][:80], zeit)
        return n

    # ---------- Senden ----------
    def _auch_pub(self):
        """Ist gerade jemand da, der den eigenen Server nicht erreicht oder eine alte Version hat? Dann zusaetzlich ueber ntfy.sh."""
        t = self.engine.storage.uhr(); return any(not eigen and not weg and t - z < 3600 for z, eigen, weg in list(self._weg.values()))

    def _huelle(self, name, teile):
        d = {"v": 2, "w": self.wer, "n": name, "z": teile}
        if self.empfang and self.empfang.eigen_da: d["e"] = 1
        return d

    def _senden(self, k, ziel, name, jetzt):
        """Faelliges eines Kanals in moeglichst wenige Nachrichten packen. -> True, wenn noch mehr wartet"""
        with self.lock: teile = ziel.faellig(jetzt)
        if not teile or not self.sender.bereit(): return bool(teile)
        rein, fertig, text = [], [], None
        for i, (_, t, f) in enumerate(teile):
            p = k.packen(self._huelle(name, rein + [t]))
            if len(p) > funk.MAX_BYTES:
                if rein: continue                       # passt nicht mehr dazu -> naechste Nachricht
                t = self._kuerzen(t); p = k.packen(self._huelle(name, [t]))
                if len(p) > funk.MAX_BYTES: self.log("Team: Eintrag zu groß, übersprungen"); f(); continue
            rein.append(t); fertig.append(f); text = p
        if not text: return False
        vor = time.time(); zeit = self.sender.senden(k.topic, text); nach = time.time()
        if nach - vor < 5:                               # gemeinsame Uhr: Zeit des Dienstes (auf 1 s genau)
            v = zeit + 0.5 - (vor + nach) / 2
            if abs(v - self.versatz) > 1.5: self.versatz = round(v, 1)
        with self.lock:
            for f in fertig: f()
        return len(rein) < len(teile)

    @staticmethod
    def _kuerzen(t):
        """Ein einzelnes Riesenlager: erst zweiten Ort, dann Lagerplan weglassen."""
        t = dict(t)
        if "L" in t:
            d = dict(t["L"])
            if len(d.get("o") or []) > 1: d["o"] = d["o"][:1]
            if len(d.get("p") or {}) > 60: d.pop("p", None)
            t["L"] = d
        elif "S" in t: d = dict(t["S"]); d["b"] = dict(list(d.get("b", {}).items())[:40]); t["S"] = d
        return t

    def _alt_senden(self, cfg, name, jetzt):
        """Spielt jemand im Team noch mit der alten Version, bekommt er deinen Stand im alten Format (hoechstens alle 10 min)."""
        if not self.alt or jetzt - self._alt_gehoert > 6 * 3600 or time.time() - self._alt_zeit < 600 or time.time() < self.sender.gesperrt or time.time() - self.sender.zuletzt < 4: return
        with self.lock: e = sync_alt.eintrag(self.engine)
        self.sender.pub_senden(sync_alt.topic(self.k_team.code), sync_alt.packen(dict(e, name=name, wer=self.wer))); self._alt_zeit = time.time()

    def takt(self, cfg):
        """Ein Durchgang. -> Sekunden bis zum naechsten"""
        self._einrichten(cfg)
        if not self.empfang: return 3
        name = (cfg.get("sync_name") or standard_name()).strip()[:24]; self._verarbeiten(); jetzt = self.engine.storage.uhr(); warten = False
        v = self.empfang.neu_verbunden
        if v != self._verb:
            if self.team and (self._verb == 0 or time.time() - self._getrennt > 900): self.team._hallo = True
            self._verb = v
            if self._fehler: self.log("Sync wieder verbunden"); self._fehler = None
        da = self.empfang.eigen_da
        if da != self._eigen_war and self.empfang.verbunden:         # Weg gewechselt: allen sagen, wie ich erreichbar bin, und Verpasstes nachholen
            if self._eigen_war is not None and self.team and (not da or self._eigen_war is False): self.team._hallo = True
            if self._eigen_war is not None and self.clan: self.clan.erneut()
            self._eigen_war = da
        beide = self._auch_pub()
        if beide and not self._beide and self.clan: self.clan.erneut()          # jemand ohne eigenen Server ist dazugekommen
        self._beide = beide
        if not self.empfang.verbunden: self._getrennt = self._getrennt or time.time()
        else: self._getrennt = 0.0
        try:
            for k, z in ((self.k_team, self.team), (self.k_clan, self.clan)):
                if not z: continue
                with self.lock: z.takt(jetzt)
                if self.empfang.verbunden and not self.eingang: warten |= self._senden(k, z, name, jetzt)
            if self.team and self.empfang.verbunden: self._alt_senden(cfg, name, jetzt)
        except Exception as e:
            g = netz.grund(e) if isinstance(e, (OSError, funk.Fehler)) else netz.Grund("sonst", "Fehler beim Abgleich", "", f"{type(e).__name__}: {e}")
            if g != self._fehler: self.log(f"Sync-Fehler: {g.kurz} ({g.technik})"); self._fehler = g
        else:
            if self._fehler and self.empfang.verbunden and time.time() > self.sender.gesperrt: self._fehler = None
        self._freunde(jetzt, name); self._status(jetzt)
        if any(z and z.neu for z in (self.team, self.clan)) and time.time() - self._gesichert > 10 or time.time() - self._gesichert > 300:
            for z in (self.team, self.clan):
                if z: z.neu = False
            self.sichern()
        return 1 if warten else 2

    def _freunde(self, jetzt, mein_name):
        """engine.friends fuer Markierungen, F10 und F11."""
        out = {}; versatz = self.versatz
        def rein(n, e): out[n if n not in out and n != mein_name else f"{n} ({e['wer'][:3]})"] = e
        with self.lock:
            if self.team:
                for w, p in self.team.leute.items():
                    g = p.get("grow")
                    rein(p["name"], {"wer": w, "art": "team", "zeit": p.get("zeit", 0) - versatz, "online": self.team.online(w, jetzt), "gemeinsam": self.team.gemeinsam(w), "gleicher_tisch": self.team.gleicher_tisch(w),
                                     "bedarf": {k: v[0] for k, v in (p.get("bedarf") or {}).items()}, "rest": {k: v[1] for k, v in (p.get("bedarf") or {}).items()}, "tasche": p.get("tasche") or {},
                                     "sets": self._sets(p), "grow": {"bereit_um": g["s"] + max(g["z"]) - versatz, "erster_um": g["s"] + min(g["z"]) - versatz} if g else None})
                for w, e in self.alt.items():
                    if w not in self.team.leute: rein(e["name"], dict(e, wer=w, art="alt", online=jetzt - e["zeit"] < 3 * 3600, gemeinsam=False, gleicher_tisch=False))
            if self.clan:
                for w, p in self.clan.leute.items():
                    if self.team and w in self.team.leute: continue
                    rein(p["name"], {"wer": w, "art": "clan", "zeit": p["zeit"] - versatz, "online": self.clan.online(w, jetzt), "gemeinsam": False, "gleicher_tisch": False,
                                     "bedarf": {k: v[0] for k, v in p["bedarf"].items()}, "rest": {k: v[1] for k, v in p["bedarf"].items()}, "uebrig": p["uebrig"], "sets": [], "grow": None})
            kern = lambda f: {n: (e["art"], e["bedarf"], e.get("uebrig"), e["gleicher_tisch"], e["gemeinsam"]) for n, e in f.items()}
            if kern(out) != kern(self.engine.friends): self.engine.state_nr += 1
            self.engine.friends = out

    def _sets(self, p):
        nm = self.engine._name; out = []
        for tab, r in sorted(((p.get("tisch") or {}).get("r") or {}).items()):
            offen = {i: a - h for i, a, h in r["i"] if a > h}
            if offen: out.append({"name": self.engine.TAB_NAMEN[int(tab)] + ": " + ", ".join(nm(i) for i, _, _ in r["i"][:4]), "farbe": r["f"], "offen": offen})
        return out

    def _status(self, jetzt):
        f = self._fehler or (self.empfang.fehler if self.empfang and not self.empfang.verbunden else None)
        def text(z):
            if f: return f"⚠ {f.kurz}"
            if not self.empfang.verbunden: return "verbinde …"
            n = len(z.leute); on = sum(z.online(w, jetzt) for w in z.leute)
            return f"verbunden · {on} von {n} online" if n else "verbunden · warte auf Mitspieler mit demselben Code"
        if self.team: self.status = text(self.team) + (f" · {len(self.alt)} mit alter Version" if self.alt else ""); self.ok_zeit = time.time() if not f else self.ok_zeit
        if self.clan: self.clan_status = text(self.clan)

    def tschuess(self):
        """Beim Beenden: letzten Stand schicken, abmelden, sichern (hoechstens ~3 s)."""
        self.an = False
        try:
            if self.empfang and self.empfang.verbunden and (self.sender.eigen_ok() or time.time() > self.sender.gesperrt):
                name = (appsettings.load().get("sync_name") or standard_name()).strip()[:24]; jetzt = self.engine.storage.uhr()
                for k, z in ((self.k_team, self.team), (self.k_clan, self.clan)):
                    if not z: continue
                    teile, fertig = [], []
                    if z is self.team:
                        with self.lock:
                            z.takt(jetzt)
                            for g in list(z._seit): z._seit[g] = (z._seit[g][0], 0, 0)
                            for s, t, f in z.faellig(jetzt):
                                if s[0] in "LX" and len(k.packen(self._huelle(name, teile + [t, {"B": 1}]))) <= funk.MAX_BYTES: teile.append(t); fertig.append(f)
                    self.sender.senden(k.topic, k.packen(self._huelle(name, teile + [{"B": 1}])), timeout=2)
                    for f in fertig: f()
        except Exception: pass
        if self.team or self.clan: self.sichern()
        if self.empfang: self.empfang.stop()

    def run(self):
        pause = 3; cfg, cz = None, 0.0
        while self.an:
            if cfg is None or self.wake.is_set() or time.time() - cz > 5: cfg, cz = appsettings.load(), time.time()
            self.wake.clear()
            try: pause = self.takt(cfg)
            except Exception as e:
                import traceback; self.log(f"Sync: unerwarteter Fehler {type(e).__name__}: {e} | {traceback.format_exc().splitlines()[-2].strip()}"); pause = 15
            self.wake.wait(pause)
