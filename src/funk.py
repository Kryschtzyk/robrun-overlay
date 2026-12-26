"""Uebertragung zwischen Mitspielern ueber ntfy.sh (kostenlos, ohne Konto).

- Empfang: EINE offene Verbindung fuer alle Kanaele – Nachrichten kommen sofort, ohne staendiges Nachfragen.
- Alles ist mit dem Code verschluesselt und gegen Faelschung gesichert. Der Kanalname wird aus dem Code berechnet, verraet ihn aber nicht:
  Weder der Betreiber des Dienstes noch jemand, der den Kanal findet, kann etwas lesen oder einschleusen.
- Der Dienst hebt Nachrichten 12 Stunden auf; wer spaeter kommt, bekommt sie nachgeliefert.
"""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.error, urllib.request, zlib
import netz

API = "https://ntfy.sh"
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


def _anfrage(url, data=None, timeout=12):
    r = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers={"User-Agent": "RobRun-Overlay/2", "Firebase": "no"})
    try: return urllib.request.urlopen(r, timeout=timeout)
    except urllib.error.HTTPError as e: raise (Voll if e.code == 429 else Fehler)(e) from None
    except OSError as e: raise Fehler(e) from None


def holen(topics, seit="12h", timeout=12):
    """Alles Vorhandene auf einmal abholen. -> [(topic, text, zeit)]"""
    aus = []
    with _anfrage(f"{API}/{','.join(topics)}/json?poll=1&since={seit}", timeout=timeout) as r:
        for z in r.read(6_000_000).splitlines():
            try: m = json.loads(z)
            except ValueError: continue
            if m.get("event") == "message": aus.append((m.get("topic") or "", m.get("message") or "", int(m.get("time") or 0), m.get("id")))
    return aus


class Empfang(threading.Thread):
    """Haelt die Verbindung offen und reicht jede Nachricht genau einmal weiter: eingang(topic, text, zeit)."""
    RUHE = 100          # Sekunden ohne Lebenszeichen (der Dienst schickt alle 45 s eins) -> neu verbinden
    ANLAUF = 15         # so lange darf die erste Antwort dauern (sie kommt sonst sofort)
    ABHOLEN = 10        # Ersatzweg: Manche Virenscanner halten offene Verbindungen zurueck -> alle 10 s abholen

    def __init__(self, topics, seit, eingang, log=print):
        super().__init__(daemon=True); self.topics, self.seit, self.eingang, self.log = list(topics), seit, eingang, log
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
                with _anfrage(f"{API}/{','.join(self.topics)}/json?since={self._ab()}", timeout=self.ANLAUF) as r:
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
            try: neu = holen(self.topics, self._ab())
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
