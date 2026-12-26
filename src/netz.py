"""Internetzugriff fuer alles im Overlay: mitgelieferte Zertifikate und verstaendliche Fehlergruende.

Windows laedt Wurzelzertifikate erst nach, wenn ein Windows-Programm sie braucht; Python loest das nicht aus. Auf manchen PCs fehlt deshalb
z. B. „ISRG Root X2“ (ntfy.sh): Updates von GitHub gehen, das Team aber nicht. Darum zaehlen zusaetzlich die von Mozilla gepflegten
Zertifikate in assets/wurzeln.pem (Paket certifi, MPL 2.0). Geprueft wird die Verbindung immer."""
import collections, email.utils, errno, os, pathlib, socket, ssl, tempfile, time, urllib.error, urllib.request

WURZELN = pathlib.Path(__file__).resolve().parent.parent / "assets/wurzeln.pem"
KOPF = {"User-Agent": "robrun-overlay"}
Grund = collections.namedtuple("Grund", "art kurz hilfe technik")        # hilfe = was man tun kann
_ctx = None


def kontext():
    global _ctx
    if _ctx is None:
        try: c = ssl.create_default_context()                       # Zertifikate von Windows (auch die von Virenscannern)
        except (ssl.SSLError, OSError): c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)     # beschaedigter Windows-Speicher
        try: c.load_verify_locations(str(WURZELN))
        except (ssl.SSLError, OSError): pass
        _ctx = c
    return _ctx


def einrichten():
    """Ab jetzt nutzt jedes urllib.request.urlopen die Zertifikate (Updates, Item-Daten, Telegram, Team)."""
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=kontext())))


def grund(e):
    """Ausnahme -> Grund in Alltagssprache (ohne weitere Netzzugriffe)."""
    if isinstance(getattr(e, "grund", None), Grund): return e.grund
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 429: return Grund("voll", "Tageslimit erreicht", "Der Dienst nimmt von eurem Internetanschluss heute nichts mehr an (250 Nachrichten am Tag). Das Overlay versucht es von selbst weiter.", "HTTP 429")
        if e.code >= 500: return Grund("dienst", "Übertragungsdienst gestört", "Das liegt am Dienst ntfy.sh, nicht an deinem PC. Das Overlay versucht es von selbst weiter.", f"HTTP {e.code}")
        if e.code == 407: return Grund("proxy", "Proxy verlangt eine Anmeldung", "Dein Netzwerk nutzt einen Proxy mit Anmeldung (z. B. Firma oder Schule). Probiere ein anderes Netz.", "HTTP 407")
        return Grund("gesperrt", f"Zugriff abgelehnt (Fehler {e.code})", "Oft ist das ein Filter im Netzwerk oder ein VPN. Probiere es ohne VPN oder kurz über den Handy-Hotspot.", f"HTTP {e.code}")
    r = e.reason if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException) else e
    technik = f"{type(r).__name__}: {r}"[:220]; text = str(r).lower(); nr = getattr(r, "winerror", None) or getattr(r, "errno", None)
    if isinstance(r, ssl.SSLCertVerificationError) or "certificate_verify_failed" in text:
        if "expired" in text or "not yet valid" in text: return Grund("uhr", "Zertifikat gilt zeitlich nicht", "Meist stimmt die Uhr des PCs nicht. Windows-Einstellungen → Zeit und Sprache → „Jetzt synchronisieren“.", technik)
        return Grund("zertifikat", "Sichere Verbindung wird abgefangen", "Ein Virenscanner, Filter oder VPN schaltet sich in die Verbindung ein. Erlaube dort die Adresse ntfy.sh oder probiere es ohne VPN.", technik)
    if isinstance(r, socket.gaierror): return Grund("name", "ntfy.sh wird nicht gefunden", "Ein Werbeblocker oder Filter im Router (z. B. Pi-hole, AdGuard, Kindersicherung) kann die Adresse sperren. Dort ntfy.sh erlauben.", technik)
    if nr in (10013, errno.EACCES, errno.EPERM): return Grund("firewall", "Firewall lässt das Overlay nicht ins Internet", "Erlaube in der Firewall das Programm pythonw.exe aus dem Overlay-Ordner für ausgehende Verbindungen.", technik)
    if isinstance(r, (TimeoutError, socket.timeout)) or nr in (10060, errno.ETIMEDOUT): return Grund("zeit", "ntfy.sh antwortet nicht", "Oft blockiert eine Firewall, ein VPN oder das Netzwerk. Probiere es ohne VPN oder kurz über den Handy-Hotspot.", technik)
    if nr in (10061, 10054, 10053, errno.ECONNREFUSED, errno.ECONNRESET, errno.ECONNABORTED): return Grund("abgelehnt", "Verbindung wird abgebrochen", "Meist blockiert ein Virenscanner, eine Firewall oder das Netzwerk die Adresse ntfy.sh. Dort erlauben oder kurz über den Handy-Hotspot probieren.", technik)
    if nr in (10050, 10051, 10065, errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH): return Grund("offline", "Kein Internet", "Prüfe die Internetverbindung des PCs.", technik)
    if isinstance(r, ssl.SSLError): return Grund("zertifikat", "Sichere Verbindung kommt nicht zustande", "Oft stört ein Virenscanner, Filter oder VPN. Erlaube dort die Adresse ntfy.sh oder probiere es ohne VPN.", technik)
    return Grund("sonst", "Keine Verbindung", "Prüfe Internet, VPN und Firewall. Das Overlay versucht es von selbst weiter.", technik)


def _geht(url):
    """-> (erreichbar, Uhrzeit des Servers oder None)"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=KOPF), timeout=6) as r: d = r.headers.get("Date")
    except urllib.error.HTTPError as e: d = e.headers.get("Date") if e.headers else None
    except Exception: return False, None
    try: return True, email.utils.parsedate_to_datetime(d).timestamp()
    except (TypeError, ValueError): return True, None


def _aussteller(host):
    """Wer hat das Zertifikat ausgestellt, das hier ankommt? Nur ansehen, es wird nichts uebertragen."""
    try:
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, 443), 6) as s, c.wrap_socket(s, server_hostname=host) as t: pem = ssl.DER_cert_to_PEM_cert(t.getpeercert(True))
        f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False); f.write(pem); f.close()
        try: d = ssl._ssl._test_decode_cert(f.name)
        finally: os.unlink(f.name)
        d = {k: v for x in d.get("issuer", ()) for k, v in x}; return (d.get("organizationName") or d.get("commonName") or "")[:40]
    except Exception: return ""


def genauer(g, host="ntfy.sh"):
    """Nachpruefen, was wirklich los ist: Internet da? Uhr richtig? Wer sitzt dazwischen?"""
    if g.art in ("voll", "dienst", "proxy", "firewall"): return g
    ms, uhr = _geht("http://www.msftconnecttest.com/connecttest.txt"); gh, uhr2 = _geht("https://raw.githubusercontent.com/"); uhr = uhr or uhr2
    if uhr and abs(uhr - time.time()) > 86400:
        return Grund("uhr", "Die Uhr des PCs geht falsch", f"Laut PC ist {time.strftime('%d.%m.%Y')}, richtig ist {time.strftime('%d.%m.%Y', time.localtime(uhr))}. Windows-Einstellungen → Zeit und Sprache → „Jetzt synchronisieren“.", g.technik)
    if not ms and not gh: return Grund("offline", "Das Overlay kommt gar nicht ins Internet", "Prüfe die Internetverbindung. Geht der Browser, blockiert vermutlich eine Firewall das Programm pythonw.exe aus dem Overlay-Ordner – dort erlauben.", g.technik)
    if g.art == "zertifikat":
        a = _aussteller(host)
        if a and "let's encrypt" not in a.lower(): return g._replace(kurz=f"„{a}“ fängt die sichere Verbindung ab", hilfe=f"Erlaube in „{a}“ die Adresse {host} (Ausnahme für verschlüsselte Verbindungen).", technik=f"{g.technik} | Aussteller: {a}")
    return g._replace(hilfe="Das Internet geht, nur dieser Dienst nicht. " + g.hilfe)


einrichten()
