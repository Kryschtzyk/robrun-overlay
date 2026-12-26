"""Startet das Overlay. Spielt vorher ein fertig geladenes Update ein und nimmt die alte Version zurueck, wenn die neue nicht startet.

Diese Datei ist absichtlich eigenstaendig (nur Standardbibliothek), damit sie auch mit einem kaputten src/ noch laeuft.
Ordner update/:  neu/ + bereit = geladenes Update   alt/ = vorherige Version   probe = neue Version noch nicht bestaetigt
"""
import hashlib, json, os, pathlib, runpy, shutil, subprocess, sys, time, traceback

ROOT = pathlib.Path(__file__).resolve().parent
UPD = ROOT / "update"; NEU, ALT, BEREIT, PROBE, SPERRE = UPD / "neu", UPD / "alt", UPD / "bereit", UPD / "probe", UPD / "gesperrt"


def log(t):
    try:
        with open(ROOT / "data" / "scan.log", "a", encoding="utf-8") as f: f.write(time.strftime("%H:%M:%S ") + t + "\n")
    except OSError: pass


def manifest(datei):
    try: return json.loads(json.loads(datei.read_text(encoding="utf-8"))["daten"])
    except (OSError, ValueError, KeyError, TypeError): return {"version": 0, "dateien": {}}


def nummer(datei):
    try: return int(datei.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError): return 0


def einspielen():
    """Geladenes Update pruefen, alte Dateien sichern, neue einsetzen. -> True, wenn etwas eingespielt wurde."""
    if not BEREIT.exists(): return False
    m, vorher = manifest(NEU / "version.json"), manifest(ROOT / "version.json")
    dateien = [p for p in m["dateien"] if (NEU / p).is_file()]
    heil = m["version"] > vorher["version"] and all(hashlib.sha256((NEU / p).read_bytes()).hexdigest() == m["dateien"][p]["sha"] for p in dateien)
    if not heil:
        log("Update verworfen (unvollstaendig oder veraltet)"); BEREIT.unlink(missing_ok=True); shutil.rmtree(NEU, ignore_errors=True); return False
    shutil.rmtree(ALT, ignore_errors=True); ALT.mkdir(parents=True)
    weg = [p for p in vorher["dateien"] if p not in m["dateien"] and p.startswith(("src/", "assets/")) and (ROOT / p).is_file()]
    neu_dazu = [p for p in dateien + ["version.json"] if not (ROOT / p).exists()]
    for p in dateien + weg + ["version.json"]:
        if (ROOT / p).is_file(): (ALT / p).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT / p, ALT / p)
    (ALT / "liste.json").write_text(json.dumps({"dazu": neu_dazu, "version": m["version"]}), encoding="utf-8")
    try:
        for p in dateien + ["version.json"]:
            (ROOT / p).parent.mkdir(parents=True, exist_ok=True); os.replace(NEU / p, ROOT / p)
        for p in weg: (ROOT / p).unlink(missing_ok=True)
    except OSError as e:
        log(f"Update abgebrochen: {e}"); zurueck(sperren=False); return False
    PROBE.write_text("0", encoding="utf-8"); BEREIT.unlink(missing_ok=True); shutil.rmtree(NEU, ignore_errors=True)
    if m.get("hinweis"): (UPD / "neuigkeit.txt").write_text(f"Version {m['version']}: {m['hinweis']}", encoding="utf-8")
    log(f"Update eingespielt: Version {vorher['version']} -> {m['version']}")
    return True


def zurueck(sperren=True):
    """Vorherige Version wiederherstellen; die fehlerhafte wird nicht noch einmal geladen."""
    try: liste = json.loads((ALT / "liste.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): PROBE.unlink(missing_ok=True); return False
    for p in liste["dazu"]: (ROOT / p).unlink(missing_ok=True)
    for q in ALT.rglob("*"):
        p = q.relative_to(ALT)
        if q.is_file() and p.as_posix() != "liste.json": (ROOT / p).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(q, ROOT / p)
    if sperren: SPERRE.write_text(str(liste["version"]), encoding="utf-8")
    for x in (PROBE, BEREIT, UPD / "neuigkeit.txt"): x.unlink(missing_ok=True)
    log(f"Update {liste['version']} zurueckgenommen, alte Version laeuft weiter")
    return True


def warte_auf(pid):
    """Nach „Update einspielen“: warten, bis das alte Overlay wirklich beendet ist."""
    if sys.platform != "win32": return
    import ctypes
    k = ctypes.windll.kernel32; k.OpenProcess.restype = ctypes.c_void_p; h = k.OpenProcess(0x00100000, False, pid)
    if h: k.WaitForSingleObject(ctypes.c_void_p(h), 20000); k.CloseHandle(ctypes.c_void_p(h))


def neu_starten(extra=()):
    subprocess.Popen([sys.executable, "-E", "-s", str(ROOT / "starter.py"), *extra], cwd=str(ROOT), close_fds=True)


def allein():
    """Laeuft das Overlay schon? Zwei gleichzeitig wuerden doppelt zeichnen. Die Testversion loest die normale ab und umgekehrt."""
    if sys.platform != "win32": return True
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateMutexW.restype = k.OpenProcess.restype = w.HANDLE; k.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]; k.CloseHandle.argtypes = [w.HANDLE]; k.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    allein.schloss = k.CreateMutexW(None, False, "RobRunOverlay-" + hashlib.md5(str(ROOT).lower().encode()).hexdigest()[:12])
    if ctypes.get_last_error() == 183: return False                       # gleiche Installation laeuft schon
    andere = ROOT.with_name("RobRun-Overlay" if ROOT.name == "RobRun-Overlay-Test" else "RobRun-Overlay-Test") / "python"
    if ROOT.name in ("RobRun-Overlay", "RobRun-Overlay-Test") and andere.exists():
        pids = (w.DWORD * 4096)(); n = w.DWORD(); ctypes.WinDLL("psapi").EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(n))
        for pid in pids[:n.value // 4]:
            h = k.OpenProcess(0x1001, False, pid)                        # beenden + Pfad lesen
            if not h: continue
            b = ctypes.create_unicode_buffer(1024); l = w.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(l)) and pathlib.Path(b.value).parent == andere: k.TerminateProcess(h, 0); log("Andere Version (Test/normal) beendet")
            k.CloseHandle(h)
    return True


def main():
    if "--warte" in sys.argv: warte_auf(int(sys.argv[sys.argv.index("--warte") + 1]))
    (ROOT / "data").mkdir(exist_ok=True)
    try: frei = allein()
    except Exception as e: frei = True; log(f"Pruefung auf zweiten Start nicht moeglich: {e}")
    if not frei:
        if "--still" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "Das Overlay läuft schon.\n\nDu findest es als Symbol unten rechts neben der Uhr.", "RobRun-Overlay", 0x40)
        return
    if PROBE.exists() and nummer(PROBE) >= 2: zurueck()          # zweimal hintereinander nicht hochgekommen (Absturz ohne Fehlermeldung)
    else: einspielen()
    if PROBE.exists(): PROBE.write_text(str(nummer(PROBE) + 1), encoding="utf-8")
    sys.argv = [str(ROOT / "src" / "app.py")]
    try: runpy.run_path(sys.argv[0], run_name="__main__"); PROBE.unlink(missing_ok=True)
    except SystemExit as e:
        if not e.code: PROBE.unlink(missing_ok=True)
        raise
    except Exception:
        text = traceback.format_exc()
        try:
            with open(ROOT / "data" / "fehler.log", "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError: pass
        if PROBE.exists() and zurueck(): neu_starten(("--warte", str(os.getpid()))); return
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "Das Overlay konnte nicht starten. Bitte ein Foto davon machen:\n\n" + text[-900:], "RobRun-Overlay", 0x10)
        raise


if __name__ == "__main__": main()
