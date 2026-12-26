"""Prueft Update, Faelschungsschutz, Ruecknahme und dass eigene Daten bleiben – ohne Internet, mit einem Wegwerf-Schluessel."""
import base64, functools, hashlib, http.server, json, os, pathlib, shutil, subprocess, sys, tempfile, threading
R = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(R / "src"))
import updater as U
N, D = int("cda883eb8ddc2482e0198448b75fb5c18419a6bb7c43aa9312d1d52f1748d6a600b474dfc29e2c2695c8434607e378dc736aeab8f73b863310756bb2f3ec72206b1db25325f8d64c9f2216c11ca4f3c46475f5b62b77d9a3809b6b76cba6245675129c98b8e1e33d3b2daf22fcdb0abb7ff4c449c5519ca7f4a57c489160c713", 16), int("bd396c07f402b5e5656494fe831aa11569026112e8872a0f20a5c8cd0753918c33e1d6177bee25196b7f53c6bfc3609515ed2e02fa17dea6656264b1c715aafada15e391fc481bc83df1c294de59f33f92753e07aaf2270727e8310c2e3b30baf4259b29d90b72c35d3a3bdfc7ea2903268702a897d25aac7f8f5ddc88a90c61", 16)      # nur fuer diesen Test
U.SCHLUESSEL_N = N; U._holen = functools.partial(U._holen, versuche=1)
T = pathlib.Path(tempfile.mkdtemp()); WEB = T / "web"; PC = T / "pc"
APP = "import pathlib\nR = pathlib.Path(__file__).resolve().parent.parent\n(R / 'lief.txt').write_text('{}')\n"

def signieren(b):
    k = (N.bit_length() + 7) // 8; t = U._SHA256 + hashlib.sha256(b).digest()
    return pow(int.from_bytes(b"\0\1" + b"\xff" * (k - len(t) - 3) + b"\0" + t, "big"), D, N).to_bytes(k, "big")

def herausgeben(nr, dateien, vorgabe=(), falsch=False, luege=None, laufzeit=1):
    d = {}
    for p, inhalt in dateien.items():
        z = WEB / f"v{nr}" / p; z.parent.mkdir(parents=True, exist_ok=True); z.write_text(inhalt, encoding="utf-8", newline="")
        d[p] = {"sha": hashlib.sha256((luege or {}).get(p, inhalt).encode()).hexdigest()}
        if p in vorgabe: d[p]["vorgabe"] = True
    t = json.dumps({"version": nr, "stand": f"v{nr}", "hinweis": f"neu {nr}", "laufzeit": laufzeit, "dateien": d}); sig = signieren(t.encode())
    if falsch: t = t.replace("neu", "böse")
    (WEB / "main").mkdir(parents=True, exist_ok=True)
    (WEB / "main/version.json").write_text(json.dumps({"daten": t, "signatur": base64.b64encode(sig).decode()}), encoding="utf-8")

def start(): return subprocess.run([sys.executable, str(PC / "starter.py")], capture_output=True, text=True, timeout=60)
def lief(): p = PC / "lief.txt"; t = p.read_text() if p.exists() else None; p.unlink(missing_ok=True); return t
def ok(name, wert): print(("ok      " if wert else "FEHLER  ") + name); FEHLER.append(name) if not wert else None
FEHLER = []

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a): super().__init__(*a, directory=str(WEB))
    def log_message(self, *a): pass
WEB.mkdir(); s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1"
U.BASIS = f"http://127.0.0.1:{s.server_port}"
ST = (R / "starter.py").read_text(encoding="utf-8")

herausgeben(1, {"starter.py": ST, "src/app.py": APP.format("v1"), "src/alt.py": "x=1", "data/sets.json": "{}", "data/learned/learned.json": "[]"}, vorgabe=("data/sets.json", "data/learned/learned.json"))
U.installieren(PC); start(); ok("frisch installiert und gestartet", U.installiert(PC) == 1 and lief() == "v1")
(PC / "data/state.json").write_text("meine Lager"); (PC / "data/sets.json").write_text('{"meins": 1}'); (PC / "data/settings.json").write_text("meine Einstellungen")
eigene = lambda: (PC / "data/state.json").read_text() == "meine Lager" and "meins" in (PC / "data/sets.json").read_text() and (PC / "data/settings.json").exists()
ok("gleiche Version: nichts zu tun", U.suchen(PC)[0] == "aktuell")

herausgeben(2, {"starter.py": ST, "src/app.py": APP.format("v2"), "src/neu.py": "y=1", "data/sets.json": '{"b": 2}'}, vorgabe=("data/sets.json",))
ok("Update geladen", U.suchen(PC)[:2] == ("bereit", 2)); ok("vor dem Neustart unveraendert", U.installiert(PC) == 1 and "v1" in (PC / "src/app.py").read_text())
start(); ok("Update eingespielt", lief() == "v2" and U.installiert(PC) == 2 and (PC / "src/neu.py").exists() and not (PC / "src/alt.py").exists()); ok("eigene Daten unveraendert", eigene())
ok("Hinweis fuer den Nutzer liegt bereit", "neu 2" in (PC / "update/neuigkeit.txt").read_text())

def abgelehnt():
    try: return U.suchen(PC)[0] not in ("bereit",)
    except (ValueError, OSError): return not (PC / "update/bereit").exists()
herausgeben(3, {"src/app.py": APP.format("boese")}, falsch=True); ok("gefaelschte Signatur abgelehnt", abgelehnt())
herausgeben(3, {"src/app.py": APP.format("boese")}, luege={"src/app.py": "etwas anderes"}); ok("vertauschte Datei abgelehnt", abgelehnt())
herausgeben(3, {"../boese.py": "x"}); ok("Pfad ausserhalb abgelehnt", abgelehnt())
herausgeben(3, {"data/state.json": "x"}); ok("Zugriff auf eigene Daten abgelehnt", abgelehnt())
herausgeben(1, {"src/app.py": APP.format("v1")}); ok("aeltere Version abgelehnt", abgelehnt())
herausgeben(3, {"src/app.py": "x"}, laufzeit=99); ok("neue Laufzeit -> Hinweis statt Update", U.suchen(PC)[0] == "neu_installieren")
start(); ok("laeuft danach weiter mit v2", lief() == "v2")

herausgeben(4, {"starter.py": ST, "src/app.py": "import gibtsnicht", "src/dazu.py": "z=1"}); U.suchen(PC); start()
import time
for _ in range(50):
    if (PC / "lief.txt").exists(): break
    time.sleep(0.1)
ok("kaputte Version: alte laeuft sofort wieder", lief() == "v2" and U.installiert(PC) == 2 and (PC / "src/neu.py").exists() and not (PC / "src/dazu.py").exists())
ok("kaputte Version wird nicht noch einmal geladen", U.suchen(PC)[0] == "gesperrt")

herausgeben(5, {"starter.py": ST, "src/app.py": "import os; os._exit(3)"}); U.suchen(PC); start(); start(); ok("harter Absturz: noch in Probe", U.installiert(PC) == 5)
start(); ok("nach zwei harten Abstuerzen zurueck auf v2", lief() == "v2" and U.installiert(PC) == 2)
herausgeben(6, {"starter.py": ST, "src/app.py": APP.format("v6")}); U.suchen(PC); (PC / "update/neu/src/app.py").write_text("abgeschnitten"); start()
ok("beschaedigter Download wird verworfen", lief() == "v2" and U.installiert(PC) == 2)
U.suchen(PC); start(); start(); ok("korrigierte Version kommt an", lief() == "v6" and U.installiert(PC) == 6); ok("eigene Daten am Ende unveraendert", eigene())
s.shutdown(); shutil.rmtree(T, ignore_errors=True)
print("ALLES OK" if not FEHLER else f"{len(FEHLER)} FEHLER"); sys.exit(bool(FEHLER))
