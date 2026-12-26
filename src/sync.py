"""Freunde-Sync ueber einen gemeinsamen Code – laeuft ueber ntfy.sh (kostenlos, kein Konto noetig).
Der Code ist ein zufaelliger Kanalname: Jeder schickt dorthin seinen eigenen Stand (Sammlungs-Bedarf, Bestand, offene Sets, Grow-Timer)
und liest die der anderen. Wer den Code kennt, kann diese Spieldaten lesen – es wird nichts anderes uebertragen.
(Bis 25.12.2026 lief das ueber jsonblob.com; dort braucht das Speichern inzwischen ein bezahltes Konto -> 403.)"""
import base64, json, os, pathlib, re, secrets, threading, time, urllib.request, urllib.error, zlib
import appsettings

API = "https://ntfy.sh"
CACHE = pathlib.Path(__file__).resolve().parent.parent / "data/freunde.json"     # letzter Stand der Freunde (der Dienst hebt nur 12 h auf)
INTERVALL = 30          # Sekunden zwischen zwei Abfragen
SENDEN_ABSTAND = 150    # eigene Aenderungen gebuendelt schicken (der Dienst erlaubt 250 Nachrichten am Tag)
AUFFRISCHEN = 3 * 3600  # auch ohne Aenderung, damit Freunde den Stand immer finden
MAX_BYTES = 3900        # Grenze des Dienstes: 4096
VERALTET = 14 * 86400   # Freunde, die sich so lange nicht gemeldet haben, werden ausgeblendet


def code_aus(text):
    """Code aus Eingabe holen – auch wenn jemand die ganze Adresse einfuegt. Zu kurze Codes waeren erratbar."""
    t = (text or "").strip().rstrip("/").split("/")[-1].split("?")[0].removeprefix("robrun-")
    return t if re.fullmatch(r"[A-Za-z0-9-]{10,50}", t) else ""


def neuer_code():
    """Zufaelliger, nicht erratbarer Code. Braucht kein Internet – der Kanal entsteht beim ersten Abgleich."""
    z = "abcdefghjkmnpqrstuvwxyz23456789"          # ohne 0/o/1/l/i: laesst sich auch abtippen
    return "-".join("".join(secrets.choice(z) for _ in range(5)) for _ in range(4))


def standard_name():
    return os.environ.get("USERNAME") or os.environ.get("USER") or "Spieler"


def _req(method, url, data=None, timeout=12):
    r = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": "RobRun-Overlay/1.1", "Cache": "yes", "Firebase": "no"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as a: return a.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError("Dienst ausgelastet – versuche es gleich wieder" if e.code in (429, 502, 503, 507) else f"Dienst antwortet mit Fehler {e.code}") from None


def packen(d):
    """Eintrag -> kurzer Text. Wird er zu lang, fallen zuerst die Bestaende weg, die kein Freund braucht (kleinste Mengen)."""
    d = dict(d)
    while True:
        t = "RR1:" + base64.b64encode(zlib.compress(json.dumps(d, separators=(",", ":"), ensure_ascii=False).encode(), 9)).decode()
        if len(t) <= MAX_BYTES or not d.get("bestand"): return t
        b = sorted(d["bestand"].items(), key=lambda e: -e[1]); d["bestand"] = dict(b[:int(len(b) * .85)])


def auspacken(t):
    if not t.startswith("RR1:"): return None
    try:
        z = zlib.decompressobj(); d = json.loads(z.decompress(base64.b64decode(t[4:]), 200_000).decode())
        return d if isinstance(d, dict) and isinstance(d.get("name"), str) and isinstance(d.get("wer"), str) else None
    except Exception: return None


def sauber(d):
    """Fremde Daten nur in der erwarteten Form uebernehmen."""
    zahlen = lambda m: {str(k)[:60]: int(v) for k, v in (m if isinstance(m, dict) else {}).items() if isinstance(v, (int, float))}
    sets = [{"name": str(s.get("name", "?"))[:90], "farbe": s.get("farbe") if isinstance(s.get("farbe"), str) else None, "offen": zahlen(s.get("offen"))}
            for s in (d.get("sets") if isinstance(d.get("sets"), list) else [])[:12] if isinstance(s, dict)]
    return {"bedarf": zahlen(d.get("bedarf")), "bestand": zahlen(d.get("bestand")), "sets": sets, "grow": d.get("grow") if isinstance(d.get("grow"), dict) else None}


class Sync(threading.Thread):
    def __init__(self, engine, lock, log=print):
        super().__init__(daemon=True)
        self.engine, self.lock, self.log = engine, lock, log
        self.wake = threading.Event(); self.status = "aus"; self.ok_zeit = None; self.eilig = False
        self._last_put, self._last_put_t, self._seit = None, 0, "12h"
        self._laden(None)

    def _laden(self, code):
        try: c = json.load(open(CACHE, encoding="utf-8"))
        except Exception: c = {}
        self.wer = c.get("wer") or secrets.token_hex(4)          # diese Installation (zwei Spieler duerfen gleich heissen)
        self.code = code; self.alle = c.get("alle", {}) if code and c.get("code") == code else {}
        self._last_put, self._last_put_t, self._seit = None, 0, "12h"

    def _sichern(self):
        try: json.dump({"wer": self.wer, "code": self.code, "alle": self.alle}, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
        except OSError: pass

    def jetzt(self): self.eilig = True; self.wake.set()

    def eigener_eintrag(self):
        with self.lock:
            rules, st = self.engine.rules, self.engine.storage.state["container"]
            need = rules.need()
            have = {}
            for cid, c in st.items():
                if cid == "tasche" or c.get("bestand") or c.get("typ") in ("lager", "fahrzeug"):
                    for k, v in c.get("items", {}).items(): have[k] = have.get(k, 0) + v
            sets = []
            for s in rules.counted_sets():
                done = rules.cfg["fortschritt"].get(s["id"], {})
                offen = {e["item"]: e["need"] - done.get(e["item"], 0) for e in s["items"] if e["need"] - done.get(e["item"], 0) > 0}
                if offen:
                    nm = lambda i: (self.engine.catalog.get(i, {}).get("name_de") or self.engine.catalog.get(i, {}).get("name") or i)
                    titel = s.get("name") or (f"${s['reward'] // 1000}k-Sammlung: " if s.get("reward") else "Sammlung: ") + ", ".join(nm(e["item"]) for e in s["items"][:3])
                    sets.append({"name": titel[:90], "farbe": s.get("farbe"), "offen": offen})
        bedarf = {k: n - have.get(k, 0) for k, n in need.items() if n - have.get(k, 0) > 0}
        g = getattr(self.engine, "grow", None)
        return {"bedarf": bedarf, "bestand": have, "sets": sets, "grow": g.sync_info() if g else None}

    def abgleich(self, cfg):
        code, name = code_aus(cfg.get("sync_code")), (cfg.get("sync_name") or standard_name()).strip()[:24]
        if code != self.code: self._laden(code)
        url = f"{API}/robrun-{code}"; now = int(time.time()); neu = False
        # 1. was haben die anderen geschickt?
        for zeile in _req("GET", f"{url}/json?poll=1&since={self._seit}").splitlines():
            try: m = json.loads(zeile)
            except ValueError: continue
            if m.get("event") != "message": continue
            self._seit = m.get("id") or self._seit
            d = auspacken(m.get("message") or "")
            if d and d["wer"] != self.wer: self.alle[d["wer"][:16]] = dict(sauber(d), name=d["name"][:24], zeit=min(int(m.get("time") or now), now)); neu = True
        # 2. eigenen Stand schicken: bei Aenderungen (gebuendelt), sonst alle paar Stunden
        mine = self.eigener_eintrag(); abstand = now - self._last_put_t
        if (mine != self._last_put and (abstand >= SENDEN_ABSTAND or self.eilig and abstand >= 10)) or abstand > AUFFRISCHEN:
            _req("POST", url, packen(dict(mine, name=name, wer=self.wer)).encode()); self._last_put, self._last_put_t = mine, now; neu = True
        self.eilig = False
        self.alle = {w: e for w, e in self.alle.items() if now - e.get("zeit", 0) < VERALTET}
        if neu: self._sichern()
        friends = {}
        for w, e in sorted(self.alle.items(), key=lambda x: x[1]["zeit"]):          # gleicher Name zweimal -> unterscheidbar halten
            n = e["name"] if e["name"] not in friends and e["name"] != name else f"{e['name']} ({w[:3]})"
            friends[n] = e
        self.engine.friends = friends
        return friends

    def run(self):
        fehler_vorher, pause = None, INTERVALL
        while True:
            cfg = appsettings.load(); pause = INTERVALL
            if cfg.get("sync_aktiv") and code_aus(cfg.get("sync_code")):
                try:
                    fr = self.abgleich(cfg); self.ok_zeit = time.time()
                    self.status = f"verbunden · {len(fr)} Freund(e) · zuletzt {time.strftime('%H:%M:%S')}" if fr else \
                        f"verbunden · warte auf deinen Freund (gleicher Code, Sync aktiv) · {time.strftime('%H:%M:%S')}"
                    if fehler_vorher: self.log("Sync wieder verbunden"); fehler_vorher = None
                except Exception as e:
                    msg = str(e) if isinstance(e, RuntimeError) else f"keine Verbindung ({e.__class__.__name__})"
                    self.status = "Fehler: " + msg; pause = 120
                    if msg != fehler_vorher: self.log("Sync-Fehler: " + msg); fehler_vorher = msg
            else:
                self.status = "Code ungültig – bitte neu erstellen oder vollständig einfügen" if cfg.get("sync_aktiv") and cfg.get("sync_code") else "aus"
                self.engine.friends = {}
            self.wake.wait(pause); self.wake.clear()
