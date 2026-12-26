"""Uebertragung zwischen Mitspielern ueber ntfy.sh (kostenlos, ohne Konto).

- Empfang: EINE offene Verbindung fuer alle Kanaele – Nachrichten kommen sofort, ohne staendiges Nachfragen.
- Alles ist mit dem Code verschluesselt und gegen Faelschung gesichert. Der Kanalname wird aus dem Code berechnet, verraet ihn aber nicht:
  Weder der Betreiber des Dienstes noch jemand, der den Kanal findet, kann etwas lesen oder einschleusen.
- Der Dienst hebt Nachrichten 12 Stunden auf; wer spaeter kommt, bekommt sie nachgeliefert.
"""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.error, urllib.request, zlib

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


class Voll(RuntimeError):
    """Der Dienst nimmt gerade nichts mehr an (Tagesgrenze oder zu schnell)."""


def _anfrage(url, data=None, timeout=12):
    r = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers={"User-Agent": "RobRun-Overlay/2", "Firebase": "no"})
    try: return urllib.request.urlopen(r, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 429: raise Voll("Dienst ausgelastet – wird automatisch nachgeholt") from None
        raise RuntimeError("Dienst gerade nicht erreichbar" if e.code >= 500 else f"Dienst antwortet mit Fehler {e.code}") from None


class Empfang(threading.Thread):
    """Haelt die Verbindung offen und reicht jede Nachricht genau einmal weiter: eingang(topic, text, zeit)."""
    RUHE = 100          # Sekunden ohne Lebenszeichen (der Dienst schickt alle 45 s eins) -> neu verbinden

    def __init__(self, topics, seit, eingang, log=print):
        super().__init__(daemon=True); self.topics, self.seit, self.eingang, self.log = list(topics), seit, eingang, log
        self.an = True; self.verbunden = False; self.fehler = None; self._r = None; self._ids = {}; self.neu_verbunden = 0

    def stop(self):
        self.an = False; r = self._r
        if r is not None: threading.Thread(target=lambda: _still(r.close), daemon=True).start()

    def run(self):
        pause = 2
        while self.an:
            t0 = time.time()
            try:
                since = max(0, int(self.seit) - 2) if self.seit else "12h"
                with _anfrage(f"{API}/{','.join(self.topics)}/json?since={since}", timeout=self.RUHE) as r:
                    self._r = r; self.verbunden = True; self.fehler = None; self.neu_verbunden += 1
                    while self.an:
                        z = r.readline(400_000)
                        if not z: break
                        self._zeile(z)
            except Exception as e:
                self.fehler = str(e) if isinstance(e, RuntimeError) else "keine Verbindung"
            self._r = None; self.verbunden = False
            if not self.an: return
            pause = 2 if time.time() - t0 > 60 else min(120, pause * 2)
            time.sleep(pause)

    def _zeile(self, z):
        try: m = json.loads(z)
        except ValueError: return
        if m.get("event") != "message" or m.get("id") in self._ids: return
        self._ids[m.get("id")] = 1
        if len(self._ids) > 3000: self._ids = dict(list(self._ids.items())[-1500:])
        t = int(m.get("time") or 0); self.eingang(m.get("topic") or "", m.get("message") or "", t); self.seit = max(self.seit or 0, t)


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
