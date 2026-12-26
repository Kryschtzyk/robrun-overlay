"""Code pruefen, sobald er eingetragen ist: Schritt fuer Schritt, mit Grund und Abhilfe, wenn etwas nicht geht (F11 -> Team & Clan)."""
import re, threading, time
import funk, netz, sync_alt

WORT = {"team": "Team", "clan": "Clan"}
MUSTER = re.compile(r"[a-z0-9]{5}(-[a-z0-9]{5}){3}")          # so sehen alle erstellten Codes aus


def vollstaendig(text): return bool(MUSTER.fullmatch(funk.code_aus(text).lower()))


def code_fehler(text):
    """-> (kurz, hilfe) oder None. Nur was man dem Code ansieht."""
    t = (text or "").strip(); c = funk.code_aus(t); neu = "Lass ihn dir noch einmal schicken und füge ihn mit Strg+V ein."
    if not t: return "Es ist kein Code eingetragen", "Füge den Code deines Mitspielers ein oder erstelle rechts einen neuen."
    if not c: return ("Der Code ist zu kurz", neu) if len(t) < 10 else ("Das ist kein gültiger Code", "Ein Code sieht so aus: abcde-fghjk-mnpqr-stuvw. " + neu)
    if vollstaendig(c):
        falsch = sorted(set(c.lower()) & set("0o1li"))
        return (f"Im Code steht {' und '.join(f'„{x}“' for x in falsch)} – das kommt in Codes nie vor", "Da ist ein Zeichen vertippt. " + neu) if falsch else None
    n = len(c.replace("-", "")); return (f"Der Code ist unvollständig ({n} statt 20 Zeichen)", neu) if n < 20 else ("Der Code ist zu lang", neu) if n > 20 else ("Die Striche im Code stimmen nicht", neu)


class Pruefung(threading.Thread):
    """zeilen: [(zustand, text)] mit zustand laeuft | ok | hinweis | fehler | hilfe – die Oberflaeche liest nur mit."""
    def __init__(self, sync, art, code, name, log=print):
        super().__init__(daemon=True); self.sync, self.art, self.eingabe, self.name, self.log = sync, art, code, name, log
        self.zeilen = []; self.fertig = False; self.gut = None; self.technik = ""; self.abgebrochen = False

    def _z(self, zustand, text):
        z = [x for x in self.zeilen if x[0] != "laeuft"]; self.zeilen = z + [(zustand, text)]

    def _schluss(self, kurz, hilfe="", technik=""):
        self._z("fehler", kurz); self.gut = False; self.technik = technik
        if hilfe: self._z("hilfe", hilfe)
        self.log(f"Verbindungstest {WORT[self.art]}: {kurz}" + (f" ({technik})" if technik else ""))

    def bericht(self):
        """Zum Weiterschicken – ohne den Code."""
        import updater
        z = {"ok": "OK", "hinweis": "Hinweis", "fehler": "FEHLER", "hilfe": "Abhilfe", "laeuft": "läuft"}
        return "\n".join([f"RobRun-Overlay {updater.installiert()} – Verbindungstest {WORT[self.art]}, {time.strftime('%d.%m.%Y %H:%M')}"] + [f"{z[a]}: {t}" for a, t in self.zeilen] + ([f"Technisch: {self.technik}"] if self.technik else []))

    def run(self):
        try: self._pruefen()
        except Exception as e: self._schluss("Der Test ist abgebrochen", "Bitte noch einmal testen. Bleibt es dabei, schick diese Meldung weiter.", f"{type(e).__name__}: {e}")
        self.fertig = True

    def _pruefen(self):
        f = code_fehler(self.eingabe)
        if f: return self._schluss(*f)
        code = funk.code_aus(self.eingabe); self._z("ok", "Code ist vollständig und gespeichert"); s = self.sync; andere = "clan" if self.art == "team" else "team"
        self._z("laeuft", "Verbindung zum Übertragungsdienst …"); k, k2 = funk.Kanal(code, self.art), funk.Kanal(code, andere); alt = sync_alt.topic(code); topics = [k.topic, k2.topic, alt]
        alles, eigen, e = funk.holen_beide(topics)
        if e is not None and not eigen:
            g = netz.grund(e); self._z("laeuft", "Geht nicht – ich suche den Grund …"); g = netz.genauer(g); return self._schluss(g.kurz, g.hilfe, g.technik)
        self._z("ok", "Unser Server ist erreichbar" if eigen else "Übertragungsdienst ist erreichbar")
        if eigen is False: self._z("hinweis", "Unser eigener Server antwortet gerade nicht, es läuft über den Ersatzdienst ntfy.sh")
        self._z("laeuft", "Testnachricht hin und zurück …")
        if not eigen and time.time() < s.sender.gesperrt: return self._voll()
        d = {"v": 2, "w": s.wer, "n": self.name, "z": []}
        try:
            if eigen:
                with funk._anfrage(f"{funk.EIGEN}/{k.topic}", k.packen(dict(d, e=1)).encode()) as r: zeit = int(funk.json.loads(r.read(20_000))["time"])
            else: zeit = s.sender.pub_senden(k.topic, k.packen(d))
        except (OSError, funk.Fehler) as e: g = netz.grund(e); return self._voll() if g.art == "voll" else self._schluss("Empfangen geht, Senden nicht: " + g.kurz, g.hilfe, g.technik)
        da = False
        for _ in range(6):
            time.sleep(1)
            neu = funk.holen_beide(topics, max(0, zeit - 5))[0]
            if any(t == k.topic and (k.auspacken(x) or {}).get("w") == s.wer for t, x, _, _ in neu): da = True; alles += neu; break
        if not da: return self._schluss("Die Testnachricht kam nicht zurück", "Der Dienst hat gerade Probleme. In ein paar Minuten noch einmal testen.", "gesendet, nicht wieder gefunden")
        self._z("ok", "Senden und Empfangen klappt")
        leute, fremd, alte = {}, set(), {}
        for t, x, z, _ in alles:
            if t == alt:
                e = sync_alt.auspacken(x)
                if e and e["wer"] != s.wer: alte[e["wer"]] = (e["name"][:24], z)
                continue
            d = (k if t == k.topic else k2).auspacken(x)
            if not d or not isinstance(d.get("w"), str) or d["w"] == s.wer: continue
            if t == k2.topic: fremd.add(d["w"]); continue
            weg = any(isinstance(a, dict) and "B" in a for a in d.get("z") or [] if isinstance(d.get("z"), list))
            if z >= leute.get(d["w"], ("", 0, 0))[1]: leute[d["w"]] = (str(d.get("n") or "Spieler")[:24], z, weg)
        self.gut = True; jetzt = zeit; self.log(f"Verbindungstest {WORT[self.art]}: in Ordnung, {len(leute)} Mitspieler gefunden")
        from engine import vor
        if leute:
            t = [f"{n} ({'online' if jetzt - z < 2700 and not weg else 'zuletzt ' + vor(jetzt - z)})" for n, z, weg in sorted(leute.values(), key=lambda e: -e[1])]
            self._z("ok", "Verbunden mit " + ", ".join(t[:6]) + (f" und {len(t) - 6} weiteren" if len(t) > 6 else ""))
        for w, (n, z) in list(alte.items())[:4]:
            if w not in leute: self._z("hinweis", f"{n} nutzt noch eine alte Version – bitte dort das Overlay aktualisieren (neu starten genügt)")
        if not leute and fremd:
            self.gut = False; self._z("fehler", f"Mit diesem Code sind andere im {WORT[andere]} verbunden, nicht im {WORT[self.art]}"); self._z("hilfe", f"Trage ihn im Feld „{WORT[andere]}“ ein – oder die anderen tragen ihn bei „{WORT[self.art]}“ ein.")
        elif not leute and not alte:
            self._z("hinweis", "Bei dir ist alles in Ordnung, aber mit diesem Code war in den letzten 12 Stunden noch niemand sonst da")
            self._z("hilfe", f"Dein Mitspieler muss genau diesen Code bei „{WORT[self.art]}“ eintragen und dort testen. Danach erscheint er hier von selbst.")

    def _voll(self): g = netz.grund(netz.urllib.error.HTTPError("", 429, "", None, None)); self._schluss(g.kurz, g.hilfe, g.technik)
