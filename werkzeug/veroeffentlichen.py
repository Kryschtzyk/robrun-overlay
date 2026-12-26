"""Neue Version herausgeben:  python werkzeug/veroeffentlichen.py <schluessel.pem> "Was ist neu" [test]
Mit "test" geht sie nur an die Testversion (Zweig test, eigener Ordner auf dem PC) – sonst an alle.
Zaehlt die Versionsnummer hoch, schreibt Pruefsummen + Commit der Dateien, signiert und laedt hoch.
Der geheime Schluessel gehoert NIE in dieses Repository."""
import base64, hashlib, json, pathlib, subprocess, sys
R = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(R / "src"))
import updater

VORGABE = {"data/sets.json", "data/fundorte.json", "start.bat", "start_debug.bat"}     # nur anlegen, nie ueberschreiben

def git(*a): return subprocess.run(["git", "-C", str(R), *a], check=True, capture_output=True, text=True).stdout

def main(schluessel, hinweis, kanal="main"):
    dateien = {}; inst = (R / "install.ps1").read_text(encoding="utf-8")
    (R / "install-test.ps1").write_text(inst.replace("$kanal = 'main'", "$kanal = 'test'").replace("$name = 'RobRun-Overlay'", "$name = 'RobRun-Overlay-Test'").replace("/main/install.ps1", "/test/install-test.ps1"), encoding="utf-8")
    git("add", "-A")
    for p in sorted(git("ls-files").splitlines()):
        if p in updater.EINZELN or p.startswith(updater.ERLAUBT):
            e = {"sha": hashlib.sha256((R / p).read_bytes()).hexdigest()}
            if p in VORGABE or p.startswith("data/learned/"): e["vorgabe"] = True
            dateien[p] = e
    assert "assets/wurzeln.crt" in dateien, "Zertifikate fehlen im Paket"
    for p in dateien:
        if p.endswith(".py"): compile((R / p).read_text(encoding="utf-8"), p, "exec")
    git("fetch", "-q", "origin"); bisher = [updater.installiert(R)]
    for z in ("main", "test"):
        try: bisher.append(json.loads(json.loads(git("show", f"origin/{z}:version.json"))["daten"])["version"])
        except (subprocess.CalledProcessError, ValueError, KeyError): pass
    nr = max(bisher) + 1
    if git("status", "--porcelain").strip(): git("commit", "-m", f"Version {nr}: {hinweis}")
    daten = json.dumps({"version": nr, "stand": git("rev-parse", "HEAD").strip(), "hinweis": hinweis, "laufzeit": updater.LAUFZEIT, "dateien": dateien}, ensure_ascii=False, indent=0)
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", schluessel], input=daten.encode("utf-8"), check=True, capture_output=True).stdout
    roh = json.dumps({"daten": daten, "signatur": base64.b64encode(sig).decode()}, ensure_ascii=False)
    updater.lesen(roh.encode("utf-8"))                        # so wie es die Overlays pruefen
    (R / "version.json").write_text(roh, encoding="utf-8")
    git("add", "-A"); git("commit", "-m", f"Version {nr} freigegeben"); git("push", "origin", f"HEAD:{kanal}")
    print(f"Version {nr} ({kanal}) ist draussen ({len(dateien)} Dateien)")

if __name__ == "__main__": main(sys.argv[1], sys.argv[2], "test" if sys.argv[3:] == ["test"] else "main")
