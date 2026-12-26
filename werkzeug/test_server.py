"""Eigener Server von aussen: erreichbar, sofortige Zustellung, Fremdes abgewiesen, Logs nicht oeffentlich.   python werkzeug/test_server.py [minuten warten] [log]"""
import os, pathlib, secrets, socket, sys, threading, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src")); import funk, netz
U = funk.EIGEN; H = U.split("/")[2].split(":")[0]; ende = time.time() + 60 * float((sys.argv[1:] or ["1"])[0]); g = None; fehler = []
def ok(n, w, m=""): print(("ok      " if w else "FEHLER  ") + n, m, flush=True); None if w else fehler.append(n)
while True:
    try: funk._anfrage(U + "/v1/health").read(); break
    except (OSError, funk.Fehler) as e:
        g = netz.grund(e)
        if time.time() > ende: print("NICHT ERREICHBAR:", g.kurz, g.technik); sys.exit(2)
        time.sleep(15)
ok("erreichbar", True); k = funk.Kanal(funk.neuer_code(), "team"); da = {}
E = funk.Empfang([k.topic], None, lambda t, x, z: da.setdefault(k.auspacken(x)["n"], time.time()), print, U); E.start()
t = time.time()
while not E.verbunden and time.time() - t < 20: time.sleep(.1)
ok("offene Leitung", E.verbunden and not E.ersatz); d = []; O = funk.Offen()
for i in range(5):
    t = time.time(); O.senden(k.topic, k.packen({"n": i}))
    while i not in da and time.time() - t < 15: time.sleep(.01)
    d.append(round(da.get(i, 0) - t, 2)); time.sleep(1)
ok("Zustellung ueber die offene Leitung in unter 1 s", all(0 <= x < 1 for x in d[1:]), f"erste {d[0]} s (Aufbau), dann {d[1:]}"); ok("nachtraeglich abholbar", len(funk.holen([k.topic], api=U)) == 5)
time.sleep(100); ok("Leitung haelt laenger als 100 s", E.neu_verbunden == 1 and E.verbunden); E.stop()
for n, p, b in (("Spam", "/" + k.topic, b"Hallo"), ("fremder Kanal", "/irgendwas", b"RR2:" + b"x" * 50), ("falscher Log", "/log", b"PKxx")):
    try: funk._anfrage(U + p, b).read(); ok(n + " abgewiesen", False)
    except funk.Fehler as e: ok(n + " abgewiesen", True, e.grund.technik)
for p in (10443, 8443, 22, 80, 8123, 8791, 8792):
    try: socket.create_connection((H, p), 5).close(); offen = True
    except OSError: offen = False
    if offen:
        try: netz.urllib.request.urlopen(f"https://{H}:{p}/", timeout=8); antwort = True
        except Exception: antwort = False
    ok(f"Anschluss {p} gibt von aussen nichts preis", not offen or not antwort)
if "log" in sys.argv:
    import logversand; ok("Log kommt an", *logversand.senden(logversand.packen("Probe-Log von der automatischen Prüfung", "Pruefung"), "Pruefung"))
print("ALLES OK" if not fehler else f"{len(fehler)} FEHLER"); sys.exit(bool(fehler))
