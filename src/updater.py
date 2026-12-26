"""Automatische Updates ueber GitHub: neue Version suchen, geaenderte Dateien laden und pruefen. Eingespielt wird erst beim naechsten Start (starter.py).

version.json im Repository: {"daten": "<JSON-Text>", "signatur": "<Base64>"}; daten = Versionsnummer, fester Stand (Commit) + Pruefsumme jeder Datei.
Die Signatur wird mit dem Schluessel unten geprueft – ohne den passenden geheimen Schluessel laesst sich kein Update unterschieben.
Persoenliche Daten (Lager, Einstellungen, Gelerntes) stehen nie in der Liste und werden nie angefasst.
"""
import base64, hashlib, json, pathlib, shutil, sys, threading, time, urllib.parse, urllib.request
try: import netz            # mitgelieferte Zertifikate; beim allerersten Installieren liegt die Datei noch nicht da
except ImportError: pass

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "Kryschtzyk/robrun-overlay"; BASIS = f"https://raw.githubusercontent.com/{REPO}"
def kanal(root=ROOT):
    """'main' = fuer alle, 'test' = Testversion (steht in kanal.txt, die nur das Test-Installationsprogramm anlegt)."""
    try: return "test" if (root / "kanal.txt").read_text(encoding="utf-8").strip() == "test" else "main"
    except (OSError, UnicodeDecodeError): return "main"
LAUFZEIT = 1                                     # Stand von Python + Paketen; braucht ein Update mehr, muss der Installationsbefehl neu laufen
ERLAUBT = ("src/", "assets/", "data/learned/")   # dazu nur einzelne, bekannte Dateien:
EINZELN = {"starter.py", "download_icons.py", "README.md", "ANLEITUNG.txt", "start.bat", "start_debug.bat",
           "data/items.json", "data/digits.json", "data/sets.json", "data/fundorte.json"}
SCHLUESSEL_E = 65537
SCHLUESSEL_N = int("""
b983bae4a1b7cbe76e33b5aa742440918632fa33c9bd636072170cb2f74d7d9cf51dcdc6cfe018da2bfc8885af25f55f
2e6acefad930e2b2ad43ba44513c321155afbe7de01373ec8ac6cc194808c6f141d356c2328d090d59cd6ade19f91ab4
62ba7ce07708f24eaa59e825f54e384e75b645254e57af9321330441f29e87c8ec80f8a3374e3f986f3fba89a89e4895
1d5d7eba3cd29a0986f83148f812c7e67e4b61ba2167c6f98e59f38a9b332968637a9f29ddaa977512925a10f9f4d0f6
2edd7fd33be0be08103f2a570d1e6edef1c6da7e262a5c14d5244a72ce0f5f25e89a90e16a79b9ebe821978d2d80c671
29ab943d598f165b4deb97f4c5ed2541c2c9cc6559d1c376acd45e08875c6a9e459efe29c1929aa737f33412f6093c8b
e7cb8a1f1600ec762d701f5020d1f91627c95d5c6e1ec561543985f243be8c5c9d8ba6c404c77ab1340cdac609546fe2
2aba51bad310d3ded228e86dd91e641ccbd3c299e442a5493fcf91c221099cc733cce30bc00a3673e6c424c4cdf59327
""".replace("\n", ""), 16)
_SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")


def echt(daten: bytes, signatur: bytes) -> bool:
    """RSA-PKCS#1-v1.5-Signatur mit SHA-256 pruefen (ohne Zusatzpaket)."""
    k = (SCHLUESSEL_N.bit_length() + 7) // 8
    if len(signatur) != k: return False
    s = int.from_bytes(signatur, "big")
    if s >= SCHLUESSEL_N: return False
    t = _SHA256 + hashlib.sha256(daten).digest()
    return pow(s, SCHLUESSEL_E, SCHLUESSEL_N).to_bytes(k, "big") == b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def lesen(roh: bytes) -> dict:
    """version.json pruefen und auspacken; wirft ValueError bei falscher Signatur oder unerlaubten Pfaden."""
    try: h = json.loads(roh.decode("utf-8")); daten = h["daten"].encode("utf-8"); sig = base64.b64decode(h["signatur"], validate=True)
    except (KeyError, TypeError, AttributeError, UnicodeDecodeError) as e: raise ValueError(f"Versionsdatei unlesbar: {e}")
    if not echt(daten, sig): raise ValueError("Signatur stimmt nicht")
    m = json.loads(daten)
    if not str(m.get("stand", "")).isalnum(): raise ValueError("Stand fehlt")          # Commit, aus dem die Dateien geladen werden
    for p in m["dateien"]:
        if ".." in p.split("/") or "\\" in p or ":" in p or not (p in EINZELN or p.startswith(ERLAUBT)): raise ValueError(f"unerlaubte Datei {p}")
    return m


def installiert(root=ROOT) -> int:
    try: return int(json.loads(json.loads((root / "version.json").read_text(encoding="utf-8"))["daten"])["version"])
    except (OSError, ValueError, KeyError, TypeError): return 0


def _holen(url, versuche=5):
    for i in range(versuche):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "robrun-overlay", "Cache-Control": "no-cache"}), timeout=25) as r: return r.read()
        except OSError:
            if i == versuche - 1: raise
            time.sleep(1.5 * (i + 1))


def _sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def noetig(m, root):
    """Dateien, die sich geaendert haben. „vorgabe“ = nur anlegen, wenn sie noch fehlt (gehoert danach dem Nutzer)."""
    gelernt = (root / "data/learned/learned.json").exists()
    for p, e in m["dateien"].items():
        ziel = root / p
        if e.get("vorgabe") and (ziel.exists() or (gelernt and p.startswith("data/learned/"))): continue
        if not ziel.is_file() or _sha(ziel) != e["sha"]: yield p, e["sha"]


def laden(m, roh, root, ziel, fortschritt=None):
    """Alle geaenderten Dateien nach ziel laden; jede muss zur Pruefsumme passen."""
    liste = list(noetig(m, root))
    for i, (p, sha) in enumerate(liste):
        d = _holen(f"{BASIS}/{m['stand']}/{urllib.parse.quote(p)}")
        if hashlib.sha256(d).hexdigest() != sha: raise ValueError(f"Pruefsumme passt nicht: {p}")
        (ziel / p).parent.mkdir(parents=True, exist_ok=True); (ziel / p).write_bytes(d)
        if fortschritt: fortschritt(i + 1, len(liste))
    ziel.mkdir(parents=True, exist_ok=True); (ziel / "version.json").write_bytes(roh)
    return len(liste)


def suchen(root=ROOT):
    """-> (zustand, version, text): 'aktuell' | 'bereit' | 'gesperrt' | 'neu_installieren'"""
    upd = root / "update"; roh = _holen(f"{BASIS}/{kanal(root)}/version.json"); m = lesen(roh); nr = m["version"]
    if nr <= installiert(root): return "aktuell", nr, ""
    try:
        if nr <= int((upd / "gesperrt").read_text(encoding="utf-8")): return "gesperrt", nr, ""
    except (OSError, ValueError): pass
    if m.get("laufzeit", 1) > LAUFZEIT: return "neu_installieren", nr, m.get("hinweis", "")
    try: schon = int((upd / "bereit").read_text(encoding="utf-8"))
    except (OSError, ValueError): schon = 0
    if schon != nr:
        (upd / "bereit").unlink(missing_ok=True); shutil.rmtree(upd / "neu", ignore_errors=True)
        laden(m, roh, root, upd / "neu"); (upd / "bereit").write_text(str(nr), encoding="utf-8")
    return "bereit", nr, m.get("hinweis", "")


class Dienst(threading.Thread):
    """Sucht im Hintergrund: 40 s nach dem Start, danach alle 3 Stunden."""
    def __init__(self, an, log, root=ROOT):
        super().__init__(daemon=True); self.an, self.log, self.root = an, log, root
        self.version = installiert(root); self.stand = None; self.neues = []; self._los = threading.Event(); self._hand = False
        self.sucht = False; self.fehler = False; self.geprueft = None      # fuer die Anzeige in F11

    def jetzt(self): self._hand = self.sucht = True; self._los.set()

    def anzeige(self):
        """-> (Versionszeile, Zustand in Worten, Farbe, Knopftext)"""
        z, nr = (self.stand or (None, 0))[:2]; kopf = f"Version {self.version}" + (" · TEST" if kanal(self.root) == "test" else "")
        if z == "bereit": return kopf, f"Version {nr} ist geladen und kommt beim nächsten Start", "#C8F03C", "Jetzt einspielen"
        if self.sucht: return kopf, "suche nach Updates …", "#9A9A9A", ""
        if self.fehler: return kopf, "Update-Suche hat nicht geklappt", "#F0A030", "Nochmal suchen"
        if z == "neu_installieren": return kopf, f"Version {nr} braucht eine neue Installation", "#F0A030", "Nochmal suchen"
        if z == "gesperrt": return kopf, f"Version {nr} lief hier nicht und wird übersprungen", "#F0A030", "Updates suchen"
        if z == "aktuell": return kopf, f"neueste Version, geprüft um {self.geprueft} Uhr", "#8FD16A", "Updates suchen"
        return kopf, "noch nicht nach Updates gesucht", "#9A9A9A", "Updates suchen"

    def run(self):
        warten = 40
        while True:
            self._los.wait(warten); self._los.clear(); hand, self._hand = self._hand, False; warten = 3 * 3600
            if not (hand or self.an()): continue
            self.sucht = True
            try:
                r = suchen(self.root); neu = r != self.stand; self.stand = r; self.fehler = False; self.geprueft = time.strftime("%H:%M")
                if hand or (neu and r[0] in ("bereit", "neu_installieren")): self.neues.append((r[0], r[1], r[2]))
                if neu: self.log(f"Update-Suche: {r[0]} (installiert {self.version}, neueste {r[1]})")
            except Exception as e:
                self.fehler = True; self.log(f"Update-Suche fehlgeschlagen: {e}"); warten = 1800
                if hand: self.neues.append(("fehler", 0, str(e)))
            finally: self.sucht = self._hand


def installieren(ziel):
    """Vom Installationsbefehl aufgerufen: alles frisch laden und direkt einsetzen."""
    ziel = pathlib.Path(ziel); roh = _holen(f"{BASIS}/{kanal(ziel)}/version.json"); m = lesen(roh); zwischen = ziel / "update" / "frisch"
    if m.get("laufzeit", 1) > LAUFZEIT: raise SystemExit("Installationsprogramm ist veraltet, bitte in ein paar Minuten noch einmal versuchen.")
    shutil.rmtree(zwischen, ignore_errors=True)
    laden(m, roh, ziel, zwischen, lambda i, n: print(f"\r  Datei {i} von {n} ", end="", flush=True)); print()
    for q in sorted(zwischen.rglob("*")):
        if q.is_file(): z = ziel / q.relative_to(zwischen); z.parent.mkdir(parents=True, exist_ok=True); shutil.move(str(q), str(z))
    shutil.rmtree(ziel / "update", ignore_errors=True); print(f"  Version {m['version']} ist eingerichtet.")


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--installieren": installieren(sys.argv[2])
