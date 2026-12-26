"""Uebertragung zwischen Mitspielern: ueber den eigenen Server (ohne Tageslimit) und ntfy.sh (kostenlos, ohne Konto) als Ersatz.

- Jeder hoert auf beiden Wegen. Geschickt wird ueber den eigenen Server; ueber ntfy.sh nur, wenn er nicht erreichbar ist oder
  jemand online ist, der ihn nicht erreicht (oder noch eine alte Version hat). So geht nichts verloren, wenn der Server aus ist.

- Empfang: EINE offene Verbindung fuer alle Kanaele – Nachrichten kommen sofort, ohne staendiges Nachfragen.
- Alles ist mit dem Code verschluesselt und gegen Faelschung gesichert. Der Kanalname wird aus dem Code berechnet, verraet ihn aber nicht:
  Weder der Betreiber des Dienstes noch jemand, der den Kanal findet, kann etwas lesen oder einschleusen.
- Der Dienst hebt Nachrichten 12 Stunden auf; wer spaeter kommt, bekommt sie nachgeliefert.
"""
import base64, collections, hashlib, hmac, http.client, json, os, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, zlib
import netz

API = "https://ntfy.sh"
EIGEN = "https://robrun-overlay.tail2ca618.ts.net"              # eigener Server (server/); leer = nur ntfy.sh
MAX_BYTES = 4000        # Grenze des Dienstes: 4096
KOPF = "RR2:"


def code_aus(text):
    """Code aus Eingabe holen – auch wenn jemand mehr als den Code einfuegt. Zu kurze Codes waeren erratbar."""
    t = (text or "").strip().rstrip("/").split("/")[-1].split("?")[0].split()[-1:] or [""]
    t = t[0].removeprefix("robrun-"); return t if re.fullmatch(r"[A-Za-z0-9-]{10,50}", t) else ""


def neuer_code(teile=4):
    """Zufaelliger, nicht erratbarer Code. Braucht kein Internet – der Kanal entsteht beim ersten Abgleich."""
    z = "abcdefghjkmnpqrstuvwxyz23456789"          # ohne 0/o/1/l/i: laesst sich auch abtippen
    return "-".join("".join(secrets.choice(z) for _ in range(5)) for _ in range(teile))


class Kanal:
    """Ein Code = ein Kanal + Schluessel. art trennt Team und Clan, auch wenn jemand denselben Code fuer beides nimmt."""
    def __init__(self, code, art):
        self.code, self.art = code, art
        haupt = hashlib.pbkdf2_hmac("sha256", code.lower().encode(), b"robrun-overlay|" + art.encode(), 60_000)
        k = lambda zweck: hmac.new(haupt, zweck, hashlib.sha256).digest()
        self.topic = "rr" + k(b"kanal").hex()[:30]; self._ks, self._km = k(b"schluessel"), k(b"siegel")

    def _strom(self, nonce, n):
        return b"".join(hashlib.sha256(self._ks + nonce + i.to_bytes(4, "big")).digest() for i in range(n // 32 + 1))[:n]

    def packen(self, d):
        roh = zlib.compress(json.dumps(d, separators=(",", ":"), ensure_ascii=False).encode(), 9); nonce = os.urandom(12)
        zu = bytes(a ^ b for a, b in zip(roh, self._strom(nonce, len(roh))))
        return KOPF + base64.b85encode(nonce + zu + hmac.new(self._km, nonce + zu, hashlib.sha256).digest()[:16]).decode()

    def auspacken(self, t):
        """-> dict oder None (fremd, veraendert, kaputt)"""
        if not isinstance(t, str) or not t.startswith(KOPF): return None
        try:
            b = base64.b85decode(t[len(KOPF):]); nonce, zu, siegel = b[:12], b[12:-16], b[-16:]
            if not hmac.compare_digest(siegel, hmac.new(self._km, nonce + zu, hashlib.sha256).digest()[:16]): return None
            z = zlib.decompressobj(); d = json.loads(z.decompress(bytes(a ^ b for a, b in zip(zu, self._strom(nonce, len(zu)))), 300_000).decode())
            return d if isinstance(d, dict) else None
        except Exception: return None


class Fehler(RuntimeError):
    """Uebertragung ging nicht; .grund sagt warum und was hilft (netz.Grund)."""
    def __init__(self, e): self.grund = netz.grund(e); super().__init__(self.grund.kurz)


class Voll(Fehler):
    """Der Dienst nimmt gerade nichts mehr an (Tagesgrenze oder zu schnell)."""


def _anfrage(url, data=None, timeout=12, kopf=None):
    r = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers={"User-Agent": "RobRun-Overlay/2", "Firebase": "no", **(kopf or {})})
    try: return urllib.request.urlopen(r, timeout=timeout)
    except urllib.error.HTTPError as e: raise (Voll if e.code == 429 else Fehler)(e) from None
    except OSError as e: raise Fehler(e) from None


def holen(topics, seit="12h", timeout=12, api=None):
    """Alles Vorhandene auf einmal abholen. -> [(topic, text, zeit, id)]"""
    if api and api != API: topics = eigene(topics)
    aus = []
    with _anfrage(f"{api or API}/{','.join(topics)}/json?poll=1&since={seit}", timeout=timeout) as r:
        for z in r.read(6_000_000).splitlines():
            try: m = json.loads(z)
            except ValueError: continue
            if m.get("event") == "message": aus.append((m.get("topic") or "", m.get("message") or "", int(m.get("time") or 0), m.get("id")))
    return aus


def holen_beide(topics, seit="12h"):
    """Fuer den Verbindungstest. -> (Nachrichten, eigener Server erreichbar?, Fehler von ntfy.sh oder None)"""
    aus, eigen, fehler = [], None, None
    if EIGEN:
        try: aus += holen(topics, seit, 8, EIGEN); eigen = True
        except (OSError, Fehler): eigen = False
    try: aus += holen(topics, seit)
    except (OSError, Fehler) as e: fehler = e
    return aus, eigen, fehler


def eigene(topics): return [t for t in topics if t.startswith("rr")]          # das alte Format laeuft nur ueber ntfy.sh


class Empfang(threading.Thread):
    """Haelt die Verbindung offen und reicht jede Nachricht genau einmal weiter: eingang(topic, text, zeit)."""
    RUHE = 100          # Sekunden ohne Lebenszeichen (der Dienst schickt alle 45 s eins) -> neu verbinden
    ANLAUF = 15         # so lange darf die erste Antwort dauern (sie kommt sonst sofort)
    ABHOLEN = 10        # Ersatzweg: Manche Virenscanner halten offene Verbindungen zurueck -> alle 10 s abholen

    def __init__(self, topics, seit, eingang, log=print, api=None):
        super().__init__(daemon=True); self.api = api or API; self.topics, self.seit, self.eingang, self.log = list(topics), seit, eingang, log
        self.an = True; self.verbunden = False; self.fehler = None; self._r = None; self._ids = {}; self.neu_verbunden = 0; self.ersatz = False; self._weiter = threading.Event()

    def wecken(self):
        """Nicht auf die Pause warten, sondern gleich neu versuchen."""
        if not self.verbunden: self._weiter.set()

    def stop(self):
        self.an = False; self._weiter.set(); r = self._r
        if r is not None: threading.Thread(target=lambda: _still(r.close), daemon=True).start()

    def run(self):
        pause = 2
        while self.an:
            t0 = time.time()
            try:
                with _anfrage(f"{self.api}/{','.join(self.topics)}/json?since={self._ab()}", timeout=self.ANLAUF) as r:
                    self._r = r; z = r.readline(400_000)
                    if not z: raise TimeoutError("offene Verbindung liefert nichts")
                    try: r.fp.raw._sock.settimeout(self.RUHE)
                    except AttributeError: pass
                    self.verbunden = True; self.fehler = None; self.neu_verbunden += 1; self._zeile(z)
                    while self.an:
                        z = r.readline(400_000)
                        if not z: break
                        self._zeile(z)
            except Exception as e:
                g = netz.grund(e); self._r = None; war = self.verbunden
                if not war and self.an and g.art in ("zeit", "abgelehnt", "sonst") and self._abholen(): t0 = 0
                elif self.an:
                    if g != self.fehler: self.log(f"Team-Verbindung: {g.kurz} ({g.technik})")
                    self.fehler = g
            self._r = None; self.verbunden = self.ersatz = False
            if not self.an: return
            pause = 2 if time.time() - t0 > 60 else min(120, pause * 2)
            self._weiter.wait(pause); self._weiter.clear()

    def _ab(self): return max(0, int(self.seit) - 2) if self.seit else "12h"

    def _abholen(self):
        """Ersatzweg fuer 10 Minuten, danach wieder die offene Verbindung probieren. -> True, wenn er funktioniert hat"""
        ende = time.time() + 600; ging = False
        while self.an and time.time() < ende:
            try: neu = holen(self.topics, self._ab(), api=self.api)
            except Exception: return ging
            if not ging: ging = self.verbunden = self.ersatz = True; self.fehler = None; self.neu_verbunden += 1; self.log("Team-Verbindung: offene Leitung geht hier nicht, hole Nachrichten alle 10 s ab")
            for t, text, zeit, i in neu: self._nachricht(i, t, text, zeit)
            self._weiter.wait(self.ABHOLEN); self._weiter.clear()
        return ging

    def _zeile(self, z):
        try: m = json.loads(z)
        except ValueError: return
        if m.get("event") == "message": self._nachricht(m.get("id"), m.get("topic") or "", m.get("message") or "", int(m.get("time") or 0))

    def _nachricht(self, i, topic, text, t):
        if i in self._ids: return
        self._ids[i] = 1
        if len(self._ids) > 3000: self._ids = dict(list(self._ids.items())[-1500:])
        self.eingang(topic, text, t); self.seit = max(self.seit or 0, t)


def _still(f):
    try: f()
    except Exception: pass


class Sender:
    """Schickt Nachrichten und teilt sich das Tageskontingent des Dienstes (250 je Internetanschluss) ein."""
    def __init__(self, zustand=None):
        z = zustand or {}; self.tag, self.zahl = z.get("tag"), z.get("zahl", 0); self.zuletzt = 0.0; self.gesperrt = 0.0

    def zustand(self): return {"tag": self.tag, "zahl": self.zahl}

    def abstand(self):
        """Mindestabstand in Sekunden: erst flott, gegen Ende des Tageskontingents sparsamer."""
        if self.tag != time.strftime("%Y%m%d", time.gmtime()): return 4
        return 4 if self.zahl < 80 else 12 if self.zahl < 150 else 40 if self.zahl < 200 else 120 if self.zahl < 235 else 900

    def sparsam(self):
        """Faktor fuer weniger Wichtiges (Taschen, Bedarf): 1 am Anfang, spaeter 3 und 8."""
        return 1 if self.tag != time.strftime("%Y%m%d", time.gmtime()) or self.zahl < 70 else 3 if self.zahl < 150 else 8

    def bereit(self): return time.time() >= self.gesperrt and time.time() - self.zuletzt >= self.abstand()

    def senden(self, topic, text, timeout=12):
        """-> Uhrzeit des Dienstes"""
        tag = time.strftime("%Y%m%d", time.gmtime())
        if tag != self.tag: self.tag, self.zahl = tag, 0
        self.zuletzt = time.time()
        try:
            with _anfrage(f"{API}/{topic}", text.encode(), timeout) as r: a = json.loads(r.read(20_000) or b"{}")
        except Voll: self.gesperrt = time.time() + 300; raise
        self.zahl += 1; return int(a.get("time") or time.time())


class Leitung:
    """Beide Wege zusammen. Nach aussen wie ein Empfang: verbunden, fehler, neu_verbunden, ersatz."""
    def __init__(self, topics, seit, eingang, log=print):
        seit = seit if isinstance(seit, dict) else {}; self._rein, self._gesehen, self._sperre = eingang, collections.OrderedDict(), threading.Lock()
        self.pub = Empfang(topics, seit.get("n"), self._weiter, log)
        self.eigen = Empfang(eigene(topics), seit.get("e"), self._weiter, lambda m: log(m.replace("Team-Verbindung", "Eigener Server")), EIGEN) if EIGEN else None
        self.wege = [e for e in (self.eigen, self.pub) if e]

    def _weiter(self, topic, text, zeit):
        """Kommt dieselbe Nachricht ueber beide Wege, zaehlt sie einmal."""
        k = hashlib.sha1(text.encode()).digest()[:10]
        with self._sperre:
            if k in self._gesehen: return
            self._gesehen[k] = 1
            if len(self._gesehen) > 4000: self._gesehen.popitem(last=False)
        self._rein(topic, text, zeit)

    def start(self): [e.start() for e in self.wege]
    def stop(self): [e.stop() for e in self.wege]
    def wecken(self): [e.wecken() for e in self.wege]
    def seit(self): return {k: e.seit for k, e in (("n", self.pub), ("e", self.eigen)) if e and e.seit}
    @property
    def verbunden(self): return any(e.verbunden for e in self.wege)
    @property
    def eigen_da(self): return bool(self.eigen and self.eigen.verbunden)
    @property
    def ersatz(self): return any(e.ersatz for e in self.wege)
    @property
    def neu_verbunden(self): return sum(e.neu_verbunden for e in self.wege)
    @property
    def fehler(self): return self.pub.fehler


class Offen:
    """Eine offen gehaltene Verbindung zum eigenen Server: Der Aufbau dauert dort bis zu 3 s, danach geht jede Nachricht in ~0,1 s."""
    RUHE = 80            # laenger unbenutzt -> lieber neu verbinden als auf eine tote Leitung warten

    def __init__(self): self.c = None; self.zuletzt = 0.0; self._sperre = threading.Lock()

    def zu(self):
        c, self.c = self.c, None
        if c is not None: _still(c.close)

    def senden(self, topic, text, timeout=12):
        """-> Uhrzeit des Servers"""
        with self._sperre:
            if self.c is not None and time.time() - self.zuletzt > self.RUHE: self.zu()
            for versuch in (0, 1):
                neu = self.c is None
                try:
                    if neu:
                        u = urllib.parse.urlsplit(EIGEN); self.c = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=netz.kontext()) if u.scheme == "https" else http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
                    elif self.c.sock is not None: self.c.sock.settimeout(min(timeout, 5))
                    self.c.request("POST", f"/{topic}", text.encode(), {"User-Agent": "RobRun-Overlay/2"}); r = self.c.getresponse(); b = r.read(20_000)
                    if r.status != 200: self.zu(); raise Fehler(urllib.error.HTTPError(EIGEN, r.status, r.reason, None, None))
                    self.zuletzt = time.time(); return int(json.loads(b).get("time") or time.time())
                except (OSError, http.client.HTTPException) as e:
                    self.zu()
                    if neu or versuch: raise e if isinstance(e, OSError) else OSError(str(e))          # doppelt Angekommenes erkennt der Empfaenger


class Verteiler(Sender):
    """Waehlt den Weg zum Senden. Das Tageskontingent zaehlt nur fuer ntfy.sh."""
    def __init__(self, zustand=None): super().__init__(zustand); self.leitung = None; self.auch_pub = lambda: False; self._eigen_zuletzt = self._eigen_aus = 0.0; self.eigen_zahl = 0; self.offen = Offen()

    def eigen_ok(self): return bool(self.leitung and self.leitung.eigen_da and time.time() > self._eigen_aus)

    def nur_eigen(self): return self.eigen_ok() and not self.auch_pub()
    def abstand(self): return 1.5 if self.nur_eigen() else super().abstand()
    def sparsam(self): return 1 if self.nur_eigen() else super().sparsam()

    def bereit(self):
        if self.eigen_ok() and (time.time() < self.gesperrt or not self.auch_pub()): return time.time() - self._eigen_zuletzt >= 1.5
        return super().bereit()

    def pub_senden(self, topic, text, timeout=12): return super().senden(topic, text, timeout)

    def senden(self, topic, text, timeout=12):
        zeit = None
        if self.eigen_ok():
            self._eigen_zuletzt = time.time()
            try:
                zeit = self.offen.senden(topic, text, timeout); self.eigen_zahl += 1
            except (OSError, ValueError, Fehler): self._eigen_aus = time.time() + 60          # erst einmal nur ntfy.sh
            if zeit is not None and (not self.auch_pub() or time.time() < self.gesperrt): return zeit
        try: z = super().senden(topic, text, timeout)
        except (OSError, Fehler):
            if zeit is None: raise
            return zeit                                        # der eigene Server hat sie, der Rest gleicht sich spaeter ab
        return zeit or z
