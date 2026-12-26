"""„Log senden“ in F11: technische Protokolle an den eigenen Server schicken (server/). Codes, Tokens und Benutzername bleiben draussen."""
import io, json, os, pathlib, re, time, urllib.parse, zipfile
import appsettings, funk, netz, updater

DATEN = pathlib.Path(__file__).resolve().parent.parent / "data"
GEHEIM = ("sync_code", "clan_code", "telegram_token", "telegram_chat")
INHALT = "Version, Bildschirm- und Windows-Angaben, Einstellungen, die letzten Protokollzeilen und Fehlermeldungen"


def _saeubern(t, cfg):
    """Alles Geheime herausnehmen – auch dort, wo es nicht hingehoert."""
    for k in GEHEIM:
        w = str(cfg.get(k) or "").strip()
        if len(w) >= 5: t = re.sub(re.escape(w), "[entfernt]", t, flags=re.I)
    t = re.sub(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}", "[Token entfernt]", t)                       # Telegram-Bot
    t = re.sub(r"\b[a-hj-km-np-z2-9]{5}(?:-[a-hj-km-np-z2-9]{5}){3}\b", "[Code entfernt]", t, flags=re.I)
    t = re.sub(r"(?i)([a-z]:\\+users\\+)[^\\/\s\"']+", r"\1…", t); n = os.environ.get("USERNAME") or ""
    return re.sub(rf"\b{re.escape(n)}\b", "[Benutzer]", t, flags=re.I) if len(n) >= 4 else t


def _ende(p, zeichen):
    try: return p.read_text(encoding="utf-8", errors="replace")[-zeichen:]
    except OSError: return ""


def packen(text="", name="", angaben=(), bild=None):
    """-> ZIP als bytes. bild = fertiges JPEG oder None"""
    cfg = appsettings.load(); sauber = lambda t: _saeubern(t, cfg); aus = io.BytesIO()
    info = [f"Version: {updater.installiert()} ({updater.kanal()})", f"Zeit: {time.strftime('%d.%m.%Y %H:%M:%S')}", f"Name: {name}", "", "Was ist passiert:", text.strip()[:4000] or "(nichts angegeben)", ""] + [str(a) for a in angaben]
    e = {k: ("[gesetzt]" if v else "") if k in GEHEIM else v for k, v in cfg.items()}
    with zipfile.ZipFile(aus, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("info.txt", sauber("\n".join(info))); z.writestr("einstellungen.txt", sauber(json.dumps(e, indent=1, ensure_ascii=False)))
        for n, p, l in (("protokoll.txt", "scan.log", 250_000), ("fehler.txt", "fehler.log", 60_000), ("absturz.txt", "absturz.log", 60_000), ("start.txt", "startfehler.txt", 20_000)):
            t = _ende(DATEN / p, l)
            if t: z.writestr(n, sauber(t))
        if bild: z.writestr("bild.jpg", bild)
    return aus.getvalue()


def senden(paket, name=""):
    """-> (True, Kennung) oder (False, Grund in Worten)"""
    if not funk.EIGEN: return False, "Der Server für Logs ist noch nicht eingerichtet."
    try:
        with funk._anfrage(f"{funk.EIGEN}/log", paket, 40, {"Content-Type": "application/zip", "X-Name": urllib.parse.quote(name[:24])}) as r: return True, json.loads(r.read(2000))["nr"]
    except funk.Voll: return False, "Von deinem Anschluss kamen gerade schon viele Logs. Versuche es in einer Stunde noch einmal."
    except (OSError, ValueError, KeyError, funk.Fehler) as e: g = netz.grund(e); return False, f"Der Server ist nicht erreichbar ({g.kurz})."


def ablegen(paket):
    """Ersatz, wenn der Server nicht erreichbar ist: Datei im Overlay-Ordner."""
    p = DATEN.parent / f"Log_{time.strftime('%Y%m%d-%H%M%S')}.zip"; p.write_bytes(paket); return p
