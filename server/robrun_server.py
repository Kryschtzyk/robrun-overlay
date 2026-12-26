"""Kleiner Server fuer das RobRun-Overlay: reicht verschluesselte Nachrichten zwischen Mitspielern weiter und nimmt Logs an.
Nur Python-Bordmittel. Zwei getrennte Zugaenge:
  8791 oeffentlich (ueber Tailscale Funnel): /v1/health, /<kanal>/json, POST /<kanal>, POST /log
  8792 privat (nur im eigenen Tailscale-Netz): Logs ansehen
Der Server kennt keine Codes: Er sieht nur Kanalnamen (aus dem Code berechnet) und verschluesselten Text."""
import asyncio, collections, html, io, json, os, pathlib, re, secrets, sqlite3, time, urllib.parse, zipfile

DATEN = pathlib.Path(os.environ.get("DATEN", "/daten")); LOGS = DATEN / "logs"
HOST, OFFEN, PRIVAT = os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", 8791)), int(os.environ.get("PORT_PRIVAT", 8792))
KANAL = re.compile(r"rr[0-9a-f]{30}"); TEXT = re.compile(r"RR2:[!-~]{20,8000}")
BEHALTEN = 48 * 3600; JE_KANAL = 3000; ALLE = 200_000                    # Nachrichten
LOG_MAX = 6_000_000; LOG_TAGE = 60; LOG_PLATZ = 1_000_000_000; LOG_JE_STUNDE = 10
VERBINDUNGEN, JE_IP = 600, 40


class Eimer:
    """Anfragen je Anschluss begrenzen: 'gross' auf einmal, danach 'nach' pro Sekunde."""
    def __init__(self, gross, nach): self.gross, self.nach, self.d = gross, nach, {}
    def darf(self, ip):
        t = time.monotonic(); n, z = self.d.get(ip, (self.gross, t)); n = min(self.gross, n + (t - z) * self.nach); ok = n >= 1; self.d[ip] = (n - 1 if ok else n, t)
        if len(self.d) > 5000: self.d = {k: v for k, v in self.d.items() if t - v[1] < 3600}
        return ok


class Speicher:
    def __init__(self):
        DATEN.mkdir(parents=True, exist_ok=True); LOGS.mkdir(exist_ok=True)
        self.db = sqlite3.connect(DATEN / "nachrichten.db", isolation_level=None); self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS m(nr INTEGER PRIMARY KEY AUTOINCREMENT, kanal TEXT, zeit INTEGER, text TEXT)"); self.db.execute("CREATE INDEX IF NOT EXISTS i ON m(kanal, zeit)")
        global START
        self.db.execute("CREATE TABLE IF NOT EXISTS k(n TEXT PRIMARY KEY, w TEXT)"); self.db.execute("INSERT OR IGNORE INTO k VALUES('start',?)", (secrets.token_hex(3),)); START = self.db.execute("SELECT w FROM k WHERE n='start'").fetchone()[0]
    def neu(self, kanal, zeit, text): return self.db.execute("INSERT INTO m(kanal,zeit,text) VALUES(?,?,?)", (kanal, zeit, text)).lastrowid
    def ab(self, kanaele, seit):
        aus = []
        for k in kanaele: aus += self.db.execute("SELECT nr,kanal,zeit,text FROM (SELECT * FROM m WHERE kanal=? AND zeit>=? ORDER BY nr DESC LIMIT ?) ORDER BY nr", (k, seit, JE_KANAL)).fetchall()
        return sorted(aus)
    def aufraeumen(self):
        self.db.execute("DELETE FROM m WHERE zeit<?", (int(time.time()) - BEHALTEN,)); self.db.execute("DELETE FROM m WHERE nr<=(SELECT max(nr) FROM m)-?", (ALLE,))
        platz = 0
        for p in sorted(LOGS.glob("*.zip"), reverse=True):
            platz += p.stat().st_size
            if platz > LOG_PLATZ or time.time() - p.stat().st_mtime > LOG_TAGE * 86400: p.unlink(missing_ok=True)


def zeile(nr, kanal, zeit, text): return (json.dumps({"id": f"{START}-{nr}", "time": zeit, "event": "message", "topic": kanal, "message": text}) + "\n").encode()
START = "e"          # je Datenbank eindeutig (nach einem Neuaufsetzen duerfen sich ids nicht wiederholen)


class Server:
    def __init__(self):
        self.s = Speicher(); self.hoerer = collections.defaultdict(set); self.offen = 0; self.je_ip = collections.Counter()
        self.anfragen, self.logs = Eimer(150, 3), Eimer(LOG_JE_STUNDE, LOG_JE_STUNDE / 3600)

    # ---------- HTTP ----------
    @staticmethod
    async def kopf(r):
        roh = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 10); z = roh.decode("latin-1").split("\r\n"); art, pfad, _ = z[0].split(" ", 2)
        return art, pfad, {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in z[1:] if x)}

    @staticmethod
    async def antwort(w, code, d, typ="application/json; charset=utf-8", mehr=""):
        b = d if isinstance(d, bytes) else json.dumps(d, ensure_ascii=False).encode()
        w.write(f"HTTP/1.1 {code} {'OK' if code == 200 else 'Fehler'}\r\nContent-Type: {typ}\r\nContent-Length: {len(b)}\r\nDate: {time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime())}\r\n"
                f"X-Content-Type-Options: nosniff\r\nCache-Control: no-store\r\nConnection: close\r\n{mehr}\r\n".encode() + b); await asyncio.wait_for(w.drain(), 30)

    async def koerper(self, r, k, grenze):
        try: n = int(k.get("content-length", ""))
        except ValueError: return None
        return await asyncio.wait_for(r.readexactly(n), 60) if 0 <= n <= grenze else None

    async def behandeln(self, r, w, privat):
        ip = None
        try:
            if self.offen >= VERBINDUNGEN: return await self.antwort(w, 503, {"error": "voll"})
            self.offen += 1
            try:
                art, pfad, k = await self.kopf(r)
                if privat: return await self.ansehen(w, art, pfad)
                ip = (k.get("x-forwarded-for") or "").split(",")[-1].strip()[:45] or (w.get_extra_info("peername") or ["?"])[0]      # setzt Tailscale
                self.je_ip[ip] += 1
                if self.je_ip[ip] > JE_IP or not self.anfragen.darf(ip): return await self.antwort(w, 429, {"error": "zu viele Anfragen"})
                await self.oeffentlich(r, w, art, pfad, k, ip)
            finally:
                self.offen -= 1
                if ip:
                    self.je_ip[ip] -= 1
                    if self.je_ip[ip] <= 0: del self.je_ip[ip]
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError, ValueError): pass
        finally:
            try: w.close()
            except Exception: pass

    async def oeffentlich(self, r, w, art, pfad, k, ip):
        u = urllib.parse.urlsplit(pfad); p = u.path; q = dict(urllib.parse.parse_qsl(u.query))
        if art == "GET" and p == "/v1/health": return await self.antwort(w, 200, {"healthy": True, "robrun": 1})
        if art == "POST" and p == "/log": return await self.log_annehmen(r, w, k, ip)
        if art == "POST" and KANAL.fullmatch(p[1:]):
            b = await self.koerper(r, k, 8100); t = (b or b"").decode("ascii", "replace")
            if not TEXT.fullmatch(t): return await self.antwort(w, 400, {"error": "keine Overlay-Nachricht"})
            zeit = int(time.time()); nr = self.s.neu(p[1:], zeit, t); z = zeile(nr, p[1:], zeit, t)
            for schlange in list(self.hoerer.get(p[1:], ())):
                try: schlange.put_nowait(z)
                except asyncio.QueueFull: pass                    # haengt: bekommt es beim naechsten Verbinden
            return await self.antwort(w, 200, z)
        kanaele = p[1:-5].split(",") if art == "GET" and p.endswith("/json") else []
        if not kanaele or len(kanaele) > 6 or not all(KANAL.fullmatch(x) for x in kanaele): return await self.antwort(w, 404, {"error": "nicht gefunden"})
        seit = q.get("since", ""); seit = int(seit) if seit.isdigit() else int(time.time()) - BEHALTEN if seit else int(time.time())
        if q.get("poll") == "1": return await self.antwort(w, 200, b"".join(zeile(*m) for m in self.s.ab(kanaele, seit)), "application/x-ndjson")
        await self.hoeren(r, w, kanaele, seit)

    async def hoeren(self, r, w, kanaele, seit):
        schlange = asyncio.Queue(500); ende = asyncio.ensure_future(r.read(1))                    # Gegenseite legt auf -> fertig
        for x in kanaele: self.hoerer[x].add(schlange)
        try:
            w.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            stueck = lambda b: w.write(f"{len(b):x}\r\n".encode() + b + b"\r\n"); lebt = lambda e: (json.dumps({"id": "", "time": int(time.time()), "event": e, "topic": kanaele[0]}) + "\n").encode()
            stueck(lebt("open")); alt = self.s.ab(kanaele, seit)                 # Doppelte (zugleich in der Schlange) erkennt das Overlay an der id
            for m in alt: stueck(zeile(*m)); await asyncio.wait_for(w.drain(), 30)
            await asyncio.wait_for(w.drain(), 30)
            while not ende.done():
                hol = asyncio.ensure_future(schlange.get()); fertig, _ = await asyncio.wait({hol, ende}, timeout=45, return_when=asyncio.FIRST_COMPLETED)
                if hol in fertig: stueck(hol.result())
                else:
                    hol.cancel()
                    if not fertig: stueck(lebt("keepalive"))
                await asyncio.wait_for(w.drain(), 30)
        finally:
            ende.cancel()
            for x in kanaele:
                self.hoerer[x].discard(schlange)
                if not self.hoerer[x]: del self.hoerer[x]

    # ---------- Logs ----------
    async def log_annehmen(self, r, w, k, ip):
        if not self.logs.darf(ip): return await self.antwort(w, 429, {"error": "zu viele Logs, bitte in einer Stunde noch einmal"})
        b = await self.koerper(r, k, LOG_MAX)
        if not b or not b.startswith(b"PK"): return await self.antwort(w, 400, {"error": "keine Log-Datei"})
        try: z = zipfile.ZipFile(io.BytesIO(b)); gut = "info.txt" in z.namelist() and len(z.namelist()) <= 12 and sum(i.file_size for i in z.infolist()) < 40_000_000
        except Exception: gut = False
        if not gut: return await self.antwort(w, 400, {"error": "keine Log-Datei"})
        name = re.sub(r"[^A-Za-z0-9_-]", "", urllib.parse.unquote(k.get("x-name", "")))[:24] or "unbekannt"; nr = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(5))
        ziel = LOGS / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{name}_{nr}.zip"; tmp = ziel.with_suffix(".teil"); tmp.write_bytes(b); tmp.replace(ziel); self.s.aufraeumen()
        print(f"Log angenommen: {ziel.name} ({len(b) // 1024} KB)", flush=True); await self.antwort(w, 200, {"nr": nr})

    async def ansehen(self, w, art, pfad):
        """Private Seite: Liste der Logs, Texte und Bild direkt lesbar."""
        t = [urllib.parse.unquote(x) for x in urllib.parse.urlsplit(pfad).path.split("/") if x]; schutz = "Content-Security-Policy: default-src 'none'; img-src 'self'; style-src 'unsafe-inline'\r\n"
        if art != "GET": return await self.antwort(w, 405, {"error": "nur ansehen"})
        namen = {p.name: p for p in LOGS.glob("*.zip")}
        stil = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><style>body{background:#121315;color:#e6e6e6;font:15px system-ui;margin:16px;max-width:1100px}a{color:#c8f03c}pre{white-space:pre-wrap;word-break:break-word;background:#1c1d20;padding:12px;border-radius:8px;font-size:12px}img{max-width:100%}li{margin:10px 0}</style>"
        if not t:
            z = "".join(f"<li><a href='/{urllib.parse.quote(n)}'>{html.escape(n[:-4].replace('_', ' '))}</a> · {namen[n].stat().st_size // 1024} KB</li>" for n in sorted(namen, reverse=True)[:300])
            return await self.antwort(w, 200, (stil + f"<h2>RobRun-Overlay: Logs ({len(namen)})</h2><ul>{z or '<li>Noch keine Logs da.</li>'}</ul>").encode(), "text/html; charset=utf-8", schutz)
        p = namen.get(t[0])
        if p is None: return await self.antwort(w, 404, {"error": "gibt es nicht"})
        with zipfile.ZipFile(p) as z:
            if len(t) == 2 and t[1] == "bild.jpg" and "bild.jpg" in z.namelist(): return await self.antwort(w, 200, z.read("bild.jpg"), "image/jpeg")
            if len(t) == 2 and t[1] == "zip": return await self.antwort(w, 200, p.read_bytes(), "application/zip", f'Content-Disposition: attachment; filename="{p.name}"\r\n')
            q = urllib.parse.quote(p.name); teile = [f"<p><a href='/'>← alle Logs</a> · <a href='/{q}/zip'>als ZIP laden</a></p><h2>{html.escape(p.name[:-4])}</h2>"]
            for n in sorted(z.namelist(), key=lambda n: (n != "info.txt", n)):
                if n == "bild.jpg": teile.append(f"<h3>Bild</h3><img src='/{q}/bild.jpg'>")
                elif n.endswith(".txt"): teile.append(f"<h3>{html.escape(n)}</h3><pre>{html.escape(z.read(n).decode('utf-8', 'replace')[-300_000:])}</pre>")
        await self.antwort(w, 200, (stil + "".join(teile)).encode(), "text/html; charset=utf-8", schutz)

    async def lauf(self):
        a = await asyncio.start_server(lambda r, w: self.behandeln(r, w, False), HOST, OFFEN, limit=16384); b = await asyncio.start_server(lambda r, w: self.behandeln(r, w, True), HOST, PRIVAT, limit=16384)
        print(f"RobRun-Server laeuft (Anschluss {OFFEN}, Logs {PRIVAT})", flush=True)
        async with a, b:
            while True: self.s.aufraeumen(); await asyncio.sleep(3600)


if __name__ == "__main__": asyncio.run(Server().lauf())
