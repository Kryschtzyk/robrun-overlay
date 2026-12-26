"""Zwei Spieler auf einem PC, jeder mit eigenem Datenordner, verbunden ueber den echten Dienst: gemeinsame Lager, Entnahme, Neustart, Clan.
   python werkzeug/test_team.py [http://eigener-ntfy-server]"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, time
R = pathlib.Path(__file__).resolve().parent.parent

def spieler(ordner, api):
    """Kindprozess: echte Engine + echter Sync, gesteuert ueber stdin."""
    import threading, traceback
    aus = os.fdopen(os.dup(1), "w", encoding="utf-8"); os.dup2(2, 1); sys.path.insert(0, str(ordner / "src")); os.chdir(ordner)
    import funk
    if api: funk.API = api
    import engine, sync, appsettings
    log = []; E = engine.Engine(); lock = threading.RLock(); S = sync.Sync(E, lock, log.append); E.sync = S; C = E.storage.state["container"]
    def ein(**k): c = appsettings.load(); c.update(k); appsettings.save(c); E.cfg = c; S.is_alive() or S.start(); S.jetzt()
    def inhalt(cid, items):
        with lock: E.storage.update(cid, items, plan={f"{i // 6},{i % 6}": [k, v] for i, (k, v) in enumerate(items.items())}); E.dirty = True
    def neu(name, items):
        with lock: cid = E.storage.identify(None, owner=True, new=True); C[cid]["name"] = name
        inhalt(cid, items); return cid
    def lager():
        with lock: return {c["name"]: c["items"] for k, c in C.items() if k != "tasche"}
    G = dict(globals(), **locals()); sag = lambda o: (aus.write(json.dumps(o, default=str) + "\n"), aus.flush()); sag("bereit")
    for z in sys.stdin:
        try: sag({"r": eval(json.loads(z), G)})
        except Exception: sag({"f": traceback.format_exc()[-900:]})
    os._exit(0)

class Kind:
    def __init__(self, basis, name, api):
        self.o = basis / name
        if not self.o.exists():
            for d in ("src", "assets", "data"): shutil.copytree(R / d, self.o / d, ignore=shutil.ignore_patterns("__pycache__", "state.json", "settings.json", "freunde.json"))
        self.p = subprocess.Popen([sys.executable, __file__, "--spieler", str(self.o), api], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"); assert json.loads(self.p.stdout.readline()) == "bereit"
    def __call__(self, z):
        self.p.stdin.write(json.dumps(z) + "\n"); self.p.stdin.flush(); a = json.loads(self.p.stdout.readline())
        if "f" in a: raise RuntimeError(a["f"])
        return a["r"]
    def aus(self): self("(S.tschuess(), E.storage.save())"); self.p.kill(); self.p.wait()

def main(api):
    sys.path.insert(0, str(R / "src")); import funk
    code, clan = funk.neuer_code(), funk.neuer_code(); T = pathlib.Path(tempfile.mkdtemp()); fehler = []
    def ok(n, f, sek=45):
        t = time.time(); w = False
        while time.time() - t < sek and not w:
            try: w = f()
            except (RuntimeError, KeyError): w = False
            if not w: time.sleep(0.5)
        print(("ok      " if w else "FEHLER  ") + n + (f"  ({time.time() - t:.1f} s)" if w else ""), flush=True)
        if not w: fehler.append(n); print("   A:", A("(S.status, log[-4:], lager())"), "\n   B:", B("(S.status, log[-4:], lager())"))
    A, B = Kind(T, "a", api), Kind(T, "b", api)
    A("neu('Schrank', {'nurdan-watch': 3, 'dashcam': 2, 'alcohol': 40})"); A(f"ein(sync_aktiv=True, sync_code='{code}', sync_name='Anna')"); B(f"ein(sync_aktiv=True, sync_code='{code}', sync_name='Ben')")
    ok("B sieht das Lager von A, ohne dort gewesen zu sein", lambda: B("lager()") == {"Schrank": {"nurdan-watch": 3, "dashcam": 2, "alcohol": 40}})
    B("inhalt(next(k for k in C if k != 'tasche'), {'nurdan-watch': 1, 'alcohol': 40})"); ok("B nimmt etwas heraus, A sieht es", lambda: A("lager()") == {"Schrank": {"nurdan-watch": 1, "alcohol": 40}})
    ok("Verlauf nennt B", lambda: A("E.team.verlauf[-1]['n']") == "Ben"); B.aus(); ok("B ist abgemeldet", lambda: A("[e['online'] for e in E.friends.values()]") == [False])
    A("inhalt(next(k for k in C if k != 'tasche'), {'refier-necklace': 1})"); time.sleep(5); B = Kind(T, "b", api); B("S.start()"); ok("B war aus und bekommt die Aenderung nach dem Start", lambda: B("lager()") == {"Schrank": {"refier-necklace": 1}})
    print("    eigener Server benutzt:", A("S.empfang.eigen_da"), "| ueber ihn geschickt:", A("S.sender.eigen_zahl"), "| ueber ntfy.sh:", A("S.sender.zahl"), flush=True); print("   ", A("log"), B("log"), flush=True)
    if os.environ.get("MIT_SERVER"): ok("eigener Server wird benutzt", lambda: A("S.empfang.eigen_da and S.sender.eigen_zahl > 0"), 30)
    pr = lambda x, art, c: x(f"[p := __import__('pruefung').Pruefung(S, '{art}', '{c}', 'Test', log.append), p.run(), [p.gut, p.zeilen]][2]")
    t = pr(A, "team", code); print("   ", t); ok("Verbindungstest: findet Ben", lambda: t[0] is True and "Ben" in t[1][-1][1], 1)
    t2 = pr(A, "clan", code); ok("Verbindungstest: Team-Code im Clan-Feld", lambda: t2[0] is False and "im Team" in t2[1][-2][1], 1)
    for x in (A, B): x(f"ein(clan_aktiv=True, clan_code='{clan}')")
    ok("Clan-Status verbunden", lambda: "verbunden" in A("S.clan_status")); A.aus(); B.aus(); shutil.rmtree(T, ignore_errors=True)
    print("ALLES OK" if not fehler else f"{len(fehler)} FEHLER"); sys.exit(bool(fehler))

if __name__ == "__main__":
    if sys.argv[1:2] == ["--spieler"]: spieler(pathlib.Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "")
    else: main(sys.argv[1] if len(sys.argv) > 1 else "")
