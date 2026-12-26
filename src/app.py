"""RobRun Inventar-Overlay – Live-App (Windows).

Start:  python src/app.py   (oder start.bat)
- erkennt Tab/E/F/I und sucht dann nach Inventar-Rastern (optional auch alle 1,5 s ohne Taste)
- zeichnet ein klick-durchlaessiges Overlay ueber das Spiel (randloses Fenster noetig)
- das Overlay ist fuer die eigene Bildschirmaufnahme unsichtbar (WDA_EXCLUDEFROMCAPTURE)
- Tray-Symbol: Einstellungen, Uebersicht, Pause, Beenden
"""
import os, sys, time, threading, ctypes, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"): os.environ.setdefault(_v, "1")   # NumPy soll dem Spiel keine Kerne wegnehmen

# Pixelgenaue Koordinaten: DPI-Skalierung von Windows und Qt ausschalten
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
os.environ.setdefault("QT_SCALE_FACTOR", "1")
try:
    import cv2 as _cv2; _cv2.setNumThreads(1)            # Parallelitaet steuert die Engine selbst (cpu_kerne)
except Exception: pass
if sys.platform == "win32":
    try: ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL
    except Exception: pass
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try: ctypes.windll.user32.SetProcessDPIAware()
        except Exception: pass

from PySide6.QtCore import QPoint, Qt, QThread, Signal, QRect, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QIcon, QPixmap, QAction, QFontMetrics
from PySide6.QtWidgets import QApplication, QWidget, QSystemTrayIcon, QMenu

import appsettings, umgebung, werte
LOG = pathlib.Path(__file__).resolve().parent.parent / "data" / "scan.log"

def log(msg):
    try:
        if LOG.exists() and LOG.stat().st_size > 400_000: LOG.write_text("")
        with open(LOG, "a", encoding="utf-8") as f: f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception: pass
from engine import Engine
import cv2

def cfg_keys(c): return c.get("tasten_oeffnen")

def cursor_pos():
    """Mausposition in Bildschirm-Pixeln (Windows) oder None."""
    if sys.platform != "win32": return None
    class P(ctypes.Structure): _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    p = P(); ctypes.windll.user32.GetCursorPos(ctypes.byref(p)); return (p.x, p.y)
from capture import Capture, monitor_lage
from keys import Keys
import karte

import marken
VIOLETT_ = marken.MARKEN["kumpel"][0].lighter(112)          # gehoert einem Mitspieler / liegt bei ihm


def _np_arr(shot):
    import numpy as np
    return np.ascontiguousarray(np.asarray(shot)[..., :3])


class Worker(QThread):
    """Aufnahme + Erkennung im Hintergrund.

    Zu:    Es wird NICHTS aufgenommen – nur nach TAB/E/F/I ein schmaler Streifen mit den Fenstertiteln (0,2 ms Pruefung) und alle
           paar Sekunden die Minimap. Erst wenn 'TASCHE' und 'AUSRUESTUNG' wirklich dastehen, wird ein ganzes Bild geholt.
    Offen: Nur der Fensterbereich wird erneuert; gerechnet wird nur, wenn sich eine Zelle geaendert hat.
    Tasten laufen in einem eigenen Thread -> Schliessen wirkt sofort."""
    result = Signal(object)
    status = Signal(str)
    menu_request = Signal()
    dash_request = Signal()
    learn_request = Signal(object)
    pause_request = Signal()
    diag_request = Signal()
    diag_ready = Signal(object)
    grow_request = Signal()
    grow_started = Signal(str)
    monitor_neu = Signal(object)          # Spiel laeuft auf einem anderen Monitor -> Fenster umziehen
    hinweis = Signal(str)                 # Problem, das der Nutzer beheben kann (Windows-Meldung)

    def __init__(self, engine, lock):
        super().__init__()
        self.engine, self.lock = engine, lock
        self.paused = False; self.running = True; self.force = False; self.want_diag = False
        self.cfg = appsettings.load()
        self.visible = False; self.closed_at = 0.0
        self.suche_ab = 0.0; self.suche_bis = 0.0            # Zeitfenster, in dem nach einem offenen Inventar geschaut wird
        self.nr = 0                                          # zaehlt jedes Ausblenden: veraltete Ergebnisse werden verworfen
        self.vis_lock = threading.Lock()
        self.karte_an = False; self.karte_until = 0.0; self.in_base_until = 0.0
        self.taste_zeit = 0.0; self.ohne_tasten = False; self.je_erkannt = False; self._gemeldet = set(); self.cap = None; self.neustart = False
        self.frueher_erkannt = bool(((engine.storage.state.get("container") or {}).get("tasche") or {}).get("zuletzt"))

    # ---- Tasten (eigener Thread) ----
    def _keys(self):
        keys = Keys()
        while self.running:
            try: self._keys_einmal(keys)
            except Exception as e: log(f"Tastenabfrage: {e}"); time.sleep(0.5)
            time.sleep(0.012)

    def _keys_einmal(self, keys):
        cfg = self.cfg; now = time.time()
        if keys.pressed(cfg.get("taste_menue", "F11")): self.menu_request.emit()
        if keys.pressed(cfg.get("taste_bestand", "F10")): log("Taste Bestand gedrückt"); self.dash_request.emit()
        if keys.pressed(cfg.get("taste_pause", "F7")): self.pause_request.emit()
        if keys.pressed(cfg.get("taste_diagnose", "F6")): self.diag_request.emit()
        if cfg.get("taste_grow") and keys.pressed(cfg["taste_grow"]): self.grow_request.emit()
        if keys.pressed(cfg.get("taste_lernen", "F8")) and self.visible: self.learn_request.emit(cursor_pos())
        if keys.pressed(cfg.get("taste_karte", "M")):
            if self.karte_an: self.karte_an = False; self.result.emit(None)      # M nochmal = Karte zu
            else: self.karte_until = now + 3.0
        for k in cfg["tasten_oeffnen"]:
            if keys.pressed(k):
                self.taste_zeit = now
                if self.visible and k.upper() in ("TAB", "I"):
                    self.hide("Taste " + k); self.suche_ab = now + 0.45; self.suche_bis = now + 1.2      # doch noch offen? -> wieder zeigen
                elif not self.visible: self.suche_ab = now; self.suche_bis = now + 6.0
            elif not self.visible and self.suche_bis and k.upper() not in ("TAB", "I") and keys.held(k):
                self.suche_bis = max(self.suche_bis, now + 6.0)                   # Durchsuchen dauert: Taste wird noch gehalten
        if keys.pressed("ESC") and self.visible: self.hide("ESC")

    def hide(self, why=""):
        """Overlay sofort ausblenden = Inventar zu -> Session-Sitzung auswerten."""
        with self.vis_lock:
            self.nr += 1
            if not self.visible: return
            self.visible = False; self.closed_at = time.time(); self.suche_bis = 0
            self.result.emit(None)                      # zuerst ausblenden, dann aufraeumen
        log(f"Overlay aus ({why})")
        threading.Thread(target=self._aufraeumen, args=(why.startswith(("Taste", "ESC")),), daemon=True).start()

    def _aufraeumen(self, letzte_aenderung):
        with self.lock:
            if letzte_aenderung: self.engine.abschliessen()
            self.engine._stand = self.engine._unbestaetigt = None
            for g in self.engine.grids: g.pop("cid", None)
            self.engine.session.closed(self.cfg.get("hehler_bonus_prozent", 50) / 100); self.engine.dirty = True

    def _zeigen(self, res, nr):
        """Ergebnis nur anzeigen, wenn seit der Aufnahme nicht geschlossen wurde."""
        with self.vis_lock:
            if nr != self.nr or self.paused: return False
            self.visible = True; self.result.emit(res); return True

    def run(self):
        """Faengt jeden unerwarteten Fehler ab und startet die Erkennung neu – das Overlay darf nie still ausfallen."""
        import traceback
        keys_started = False
        while self.running:
            try:
                self._run(keys_started); keys_started = True
            except Exception as e:
                keys_started = True
                log(f"FEHLER in der Erkennung, starte neu: {e}")
                try:
                    c = appsettings.load()
                    if c.get("telegram_fehler") and time.time() - getattr(self, "_tg_fehler", 0) > 600:
                        self._tg_fehler = time.time(); import tg_nachricht as telegram
                        telegram.senden(c, f"⚠️ RobRun-Overlay: Fehler in der Erkennung ({e}) – startet neu.", log=log)
                except Exception: pass
                try: open(LOG.parent / "fehler.log", "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
                except Exception: pass
                self.visible = False; self.result.emit(None); time.sleep(1.0)

    # ---- Hauptschleife ----
    def _melden(self, art, text):
        """Problem einmal je Programmstart melden."""
        if art in self._gemeldet: return
        self._gemeldet.add(art); log("HINWEIS: " + text); self.hinweis.emit(text)

    def _nachsehen(self, cap, st):
        """Inventar-Taste gedrueckt, aber nichts gefunden: Woran liegt es? -> True, wenn die Aufnahme neu gestartet werden muss."""
        if umgebung.exklusiv(): self._melden("vollbild", "Das Spiel läuft im exklusiven Vollbild. Bitte im Spiel „Randloses Fenster“ einstellen – sonst kann das Overlay nicht angezeigt werden.")
        v = umgebung.vordergrund()
        if v and v["deckt"] and tuple(v["monitor"]) != tuple(cap.rect):
            import mss
            with mss.mss() as s: nr = next((i for i, m in enumerate(s.monitors) if i and (m["left"], m["top"], m["width"], m["height"]) == tuple(v["monitor"])), None)
            if nr:
                log(f"Spiel läuft auf Monitor {nr} {v['monitor']} statt {cap.rect} – wechsle"); self.monitor_wahl = nr; self.monitor_neu.emit((nr, tuple(v["monitor"]))); return True
        if st is not None and int(st.max()) < 12:
            if cap.cam is not None:
                log("Aufnahme ist schwarz – wechsle auf mss")
                try: cap.cam.release()
                except Exception: pass
                cap.cam = None; cap.voll = None; cap.info = "mss (Fallback, dxcam war schwarz)"
            else: self._melden("schwarz", "Der Bildschirm lässt sich nicht aufnehmen (schwarzes Bild). Bitte im Spiel „Randloses Fenster“ einstellen.")
        return False

    def _run(self, keys_started=False):
        self.cap = cap = Capture(getattr(self, "monitor_wahl", None) or self.cfg.get("monitor", 0)); eng = self.engine; eng.cap = cap
        self.status.emit(f"Monitor {cap.monitor} {cap.rect} – {cap.info}")
        log(f"START Monitor {cap.monitor} Rechteck={cap.rect} Aufnahme: {cap.info} Tasten={cfg_keys(self.cfg)}")
        if getattr(eng.storage, "merged", None): log(f"Doppelte Behälter zusammengeführt: {eng.storage.merged}"); eng.dirty = True
        if not keys_started:
            threading.Thread(target=self._keys, daemon=True).start()
            threading.Thread(target=eng.vorwaermen, args=(cap.rect[3], cap.rect[2]), daemon=True).start()
        W, H = cap.rect[2], cap.rect[3]; self.last_save = time.time(); self.letztes_bild = 0.0
        self._t = dict(leerlauf=0.0, streifen=0.0, base=0.0, hue=0.0, feed=0.0, karte=0.0, karte_neu=0.0, sprache=0.0, probe=0.0, pruef=0.0); titel_bekannt = self.je_erkannt
        try:
            while self.running:
                now = time.time()
                if self.neustart: self.neustart = False; self.hide("Monitor gewechselt"); return
                if self.paused:
                    if self.visible: self.hide("Pause")
                    if self.want_diag: self._diagnose(cap)
                    time.sleep(0.2); continue
                if self.want_diag: self._diagnose(cap)
                self._nebenbei(cap, now, W, H)
                if self.karte_an: time.sleep(0.1); continue
                # Steht das Inventar da? Nur der schmale Titel-Streifen wird angesehen.
                nr = self.nr; seit = now - self.suche_ab
                suche = 0 <= seit and now < self.suche_bis and now - self._t["streifen"] >= (0.035 if seit < 1.0 else 0.12 if seit < 3.0 else 0.25)
                leer = (self.cfg.get("leerlauf_pruefen") and now < self.in_base_until and now - self.closed_at > 1.5
                        and now - self._t["leerlauf"] >= max(1.0, self.cfg.get("leerlauf_intervall_ms", 2000) / 1000))
                # Noch nie ein Inventar gesehen (andere Taste belegt, Tasten nicht lesbar): ab und zu auch ohne Tastendruck nachsehen
                probe = not (suche or leer) and (self.ohne_tasten or not titel_bekannt and not self.frueher_erkannt) and now - self.closed_at > 1.0 \
                    and now - self._t["probe"] >= (0.6 if self.ohne_tasten else 1.5)
                if probe: self._t["probe"] = now
                if not (suche or leer or probe or self.force):
                    self._speichern(); time.sleep(0.02 if now < self.suche_bis else 0.04); continue
                self._t["streifen"] = now
                if leer: self._t["leerlauf"] = now
                st = cap.grab_region(eng.anker.streifen_box(W, H)); lay = None
                if st is None and not self.force: time.sleep(0.004); self._t["streifen"] = 0.0; continue
                if st is not None: lay = eng.anker.streifen(st, W, H)
                if lay is None and not self.force:
                    # Spiel in einer anderen Sprache? Einmal je Suche genauer hinsehen – nur bis die Titel bekannt sind
                    if suche and seit > 1.2 and self._t["pruef"] < self.suche_ab and not titel_bekannt:
                        self._t["pruef"] = now
                        if self._nachsehen(cap, st): return
                    if titel_bekannt: continue
                    if suche and (seit < 0.7 or self._t["sprache"] >= self.suche_ab) or now - self._t["sprache"] < (3.0 if suche else 6.0): continue
                    self._t["sprache"] = now; frame = cap.grab()
                    if frame is None: continue
                    with self.lock: lay = eng._andere_sprache(frame, pruefen=False)
                    self._ereignisse()
                    if lay is None: continue
                self.force = False
                if probe and lay is not None and now - self.taste_zeit > 4.0 and not self.ohne_tasten:
                    self.ohne_tasten = True; log("Inventar offen, aber keine der eingestellten Tasten gesehen – schaue ab jetzt auch ohne Taste nach")
                hell = eng.anker.helligkeit(st, W, H, lay, True) if lay and st is not None else 999
                titel_bekannt = self._offen(cap, nr, W, H, hell) or titel_bekannt; self.je_erkannt = titel_bekannt
        finally:
            cap.close()
            with self.lock: text = eng.storage.text()
            eng.storage.schreiben(text); eng.gedaechtnis.sichern(); eng.preise.sichern()

    def _ereignisse(self):
        while self.engine.events: log(self.engine.events.pop(0))

    def _diagnose(self, cap):
        self.want_diag = False
        try: f = cap.grab(); self.diag_ready.emit(None if f is None else f.copy())
        except Exception as e: log(f"Diagnose-Aufnahme fehlgeschlagen: {e}")

    def _speichern(self, pause=5.0):
        """Bestand sichern – die Datei wird ausserhalb der Sperre geschrieben."""
        if not self.engine.dirty or time.time() - self.last_save < pause: return
        with self.lock: text = self.engine.storage.text(); self.engine.dirty = False
        self.last_save = time.time()
        try: self.engine.storage.schreiben(text); self.engine.gedaechtnis.sichern(); self.engine.preise.sichern()
        except Exception as e: self.engine.dirty = True; log(f"Speichern fehlgeschlagen: {e}")

    def _nebenbei(self, cap, now, W, H):
        """Ausserhalb des Inventars nur winzige Ausschnitte: Minimap alle 3 s (Haus = in der Base, gilt 2 min nach),
        Spielerfarbe alle 20 s, Weltkarte nur nach Taste M bzw. solange sie offen ist."""
        cfg, t, sk, eng = self.cfg, self._t, H / 1440, self.engine
        if now - t["hue"] >= 20.0:            # Spielerfarbe (Punkt vor deinem Namen) = Farbe deines Hauses
            hc = cap.grab_region(karte.bereich("hud", W, H)); hu = karte.spielerfarbe(hc) if hc is not None else None
            if hu is not None:
                if eng.__dict__.get("spieler_hue") != hu: log(f"Spielerfarbe erkannt: Farbton {hu}")
                eng.spieler_hue = hu; t["hue"] = now
            else: t["hue"] = now - 17.0       # nicht lesbar: in 3 s erneut (nicht in jedem Durchlauf)
        elif now - t["base"] >= 3.0:
            mm = cap.grab_region(karte.bereich("minimap", W, H))
            if mm is not None:
                t["base"] = now
                if karte.base_haus(mm, sk, getattr(eng, "spieler_hue", None)):
                    if now >= self.in_base_until: log("Base erkannt (Minimap)")
                    self.in_base_until = now + 120; eng.in_base_until = self.in_base_until
        if now < self.in_base_until and cfg.get("grow_meldung", False) and now - t["feed"] >= 1.0:   # aus: Start ueber die Tasche
            t["feed"] = now; fd = cap.grab_region(karte.bereich("feed", W, H))
            if fd is not None and karte.ernte_meldung(fd, sk):
                with self.lock: msg = eng.grow.ernte_popup()
                if msg: log(msg); self.grow_started.emit(msg)
        if cfg.get("karten_info", True) and (self.karte_an or now < self.karte_until) and now - t["karte"] >= 0.3:
            ti = cap.grab_region(karte.bereich("titel", W, H))
            if ti is None: return
            t["karte"] = now
            if karte.ist_karte(ti, sk):
                if not self.karte_an: log("KARTE erkannt")
                self.karte_an = True
                if now - t["karte_neu"] >= 1.0:          # Timer laufen -> 1x pro Sekunde neu zeichnen
                    with self.lock: info = eng.karten_info()
                    self.result.emit({"karte": info, "grids": [], "offset": cap.rect[:2]}); t["karte_neu"] = now
            elif self.karte_an:
                self.karte_an = False; t["karte_neu"] = 0.0; self.result.emit(None); log("Karte zu")

    def _offen(self, cap, nr, W, H, hell=999):
        """Inventar ist offen: erkennen, anzeigen und beobachten, bis es zugeht. -> True, wenn wirklich eins offen war."""
        eng = self.engine; t0 = time.time(); frame = cap.grab()
        if frame is None: return False
        if (frame.shape[1], frame.shape[0]) != (W, H):
            log(f"WARNUNG: Aufnahme {frame.shape[1]}x{frame.shape[0]} passt nicht zum Monitor {cap.rect} – wechsle auf mss")
            try: cap.cam.release()
            except Exception: pass
            cap.cam = None; cap.voll = None; cap.info = "mss (Fallback)"; return False
        while time.time() - t0 < 0.4:                  # Fenster blendet gerade ein? -> warten, bis der Titel nicht mehr heller wird
            lay = eng.anker.finde(frame); h = eng.anker.helligkeit(frame, W, H, lay) if lay else 999
            if h <= hell + 4: break
            hell = h; f = cap.grab(); frame = f if f is not None else frame
        with self.lock:
            eng.grids = []; eng.refresh_grids(frame, force=True)
        self._ereignisse()
        if eng.offen is None: return False
        box = eng.anker.fenster_box(W, H, eng.offen); last_fp = None; offen_seit = time.time(); erst = True
        weg = 0; sig_alt = None; scroll_aus = False; warten = False; naechste = 0.0; nochmal = None; stand_nr = eng.state_nr; ruhe = 0.033; last_tt = 0.0; geaendert = time.time()
        while self.running and nr == self.nr and not self.paused:
            now = time.time()
            if self.want_diag: self._diagnose(cap)
            if not erst:
                f = cap.auffrischen(box)
                if f is None and not warten and not eng.storage.spaeter and not nochmal:        # kein neues Bild -> es kann sich nichts geaendert haben
                    time.sleep(0.01); continue
                frame = f if f is not None else cap.voll
                if not eng.noch_offen(frame):          # keine der drei Beschriftungen mehr da -> nach zwei Bildern aus
                    weg += 1
                    if weg >= 2: self.hide("Inventar zu"); return True
                    time.sleep(0.012); continue
                weg = 0
                with self.lock: bewegt = eng.scroll_bewegung(frame)
                if bewegt:                             # Lager wird gescrollt -> Markierungen dort weg, nach Stillstand neu
                    if not scroll_aus and eng.last_result:
                        xs = {g["xlines"][0][0] for g in bewegt}; r0 = eng.last_result
                        self._zeigen(dict(r0, grids=[dict(g, items=[]) if g["grid"]["xlines"][0][0] in xs else g for g in r0["grids"]], offset=cap.rect[:2]), nr)
                        scroll_aus = True; sig_alt = None
                    time.sleep(0.03); continue
                if scroll_aus: scroll_aus = False; last_fp = None
                if now - last_tt >= 0.9:               # Sammeltisch-Countdown (laeuft unabhaengig von den Items)
                    last_tt = now
                    try:
                        with self.lock: tt = eng.tisch_timer(frame)
                    except Exception as e: tt = None; log(f"Sammeltisch-Countdown: {e}")
                    if tt: log(f"Sammeltisch Tab {tt[0] + 1}: erneuern in {tt[1] // 60:02d}:{tt[1] % 60:02d}")
            with self.lock: fp = eng.fingerprint(frame)
            if stand_nr != eng.state_nr: stand_nr = eng.state_nr; last_fp = None      # gelernt / Einstellungen geaendert -> sofort neu bewerten
            gleich = eng.same_fingerprint(fp, last_fp)
            if not gleich: geaendert = now
            if (gleich and not warten and not (nochmal and now >= nochmal)) or now < naechste:       # nichts geaendert -> nichts rechnen
                if eng.storage.spaeter and (now - geaendert > 0.25 or now - offen_seit > 1.5):      # in Ruhe: Ansicht dieses Lagers dazulernen
                    with self.lock: job = eng.storage.spaeter.pop(0)
                    try: job()
                    except Exception as e: log(f"Ansicht lernen: {e}")
                self._speichern(); time.sleep(0.033 if now - geaendert < 1.0 else 0.05); continue
            if last_fp is not None and len(fp) != len(last_fp) or (not gleich and self._links_anders(eng, frame)):
                f = cap.grab()                         # anderes Fenster links -> ganzes Bild (Minimap + Umgebung) auffrischen
                if f is not None: frame = f
            last_fp = fp
            with self.lock:
                try:
                    cp = cursor_pos(); eng.cursor = (cp[0] - cap.rect[0], cp[1] - cap.rect[1]) if cp else None
                    res = eng.process(frame, budget_ms=80 if erst else 250, weiter=gleich, ruhig=now - geaendert > 0.05 or now - offen_seit > 0.6)
                    if len(eng.fingerprint(frame)) != len(fp): last_fp = eng.fingerprint(frame)     # links kam/ging ein Fenster
                except Exception as e:  # Erkennung darf die App nie abschiessen
                    import traceback
                    log(f"Fehler bei der Erkennung: {e} | {traceback.format_exc().splitlines()[-2].strip()}"); res = {"grids": []}
            warten = bool(res.get("pending")); nochmal = time.time() + 0.12 if eng.nochmal else None; self._ereignisse()
            if not res["grids"]:                       # Anker weg, waehrend gerechnet wurde
                weg += 1; erst = False; last_fp = None
                if weg >= 2: self.hide("Inventar zu"); return True
                time.sleep(0.02); continue
            res["offset"] = cap.rect[:2]; sig = _signatur(res)
            if sig != sig_alt:                         # nur neu zeichnen, wenn sich etwas Sichtbares geaendert hat
                if not self._zeigen(res, nr): return True
                sig_alt = sig; ruhe = 0.033
            else: ruhe = min(0.2, ruhe * 1.6)          # Bild flackert nur im Hintergrund -> seltener rechnen
            naechste = 0.0 if warten else time.time() + ruhe
            if erst:
                erst = False
                log(f"INVENTAR erkannt nach {int((time.time() - t0) * 1000)} ms: {[('Tisch' if g.get('tisch') else g['grid']['cols'], g['grid']['rows'], int(g['grid']['xlines'][0][0])) for g in res['grids']]}, "
                    f"Items {sum(len(g['items']) for g in res['grids'])}, Rechenzeit {res.get('zeit_ms')} ms, ausstehend {eng.pending}")
            if not warten and self.cfg.get("diagnose", True) and time.time() - self.letztes_bild > 120:
                self.letztes_bild = time.time(); b = frame.copy()          # hoechstens alle 2 min, als JPG (belastet den PC nicht)
                threading.Thread(target=lambda: cv2.imwrite(str(LOG.parent / "letztes_bild.jpg"), b, [cv2.IMWRITE_JPEG_QUALITY, 93]), daemon=True).start()
            self._speichern(); time.sleep(0.004 if warten else 0.02)
        if self.paused: self.hide("Pause")
        return True

    @staticmethod
    def _links_anders(eng, frame):
        """Ist das zuletzt bekannte linke Fenster nicht mehr an seinem Platz?"""
        links = next((g for g in eng.grids if not g.get("is_bag")), None)
        return links is not None and not eng.grid_valid(frame, links)


def _signatur(res):
    """Alles, was im Overlay zu sehen ist – aendert sich davon nichts, wird nicht neu gezeichnet."""
    return repr(([(g.get("schild"), [(it.get("id"), it.get("status"), it.get("label"), tuple(it["bbox"]), it.get("tipp"), it.get("je_feld"), it.get("bohrer"), it.get("keep")) for it in g["items"]]) for g in res["grids"]],
                 res.get("summary"), res.get("session"), res.get("beute"), res.get("legende"), res.get("tisch_panel"), [(f["id"], f.get("bei")) for f in res.get("fehlt_sammlung") or []], res.get("neu"), res.get("team")))


def _fenster_flags(w, schutz=True):
    """Klick-durchlaessig, nie aktiv, fuer die eigene Aufnahme unsichtbar."""
    if sys.platform != "win32": return
    hwnd = int(w.winId()); u32 = ctypes.windll.user32
    GWL_EXSTYLE = -20; WS_EX_TRANSPARENT = 0x20; WS_EX_NOACTIVATE = 0x08000000; WS_EX_TOOLWINDOW = 0x80
    st = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)     # WS_EX_LAYERED setzt Qt selbst – hier NICHT erneut setzen
    u32.SetWindowLongW(hwnd, GWL_EXSTYLE, st | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    ok = 0
    if schutz:
        try: ok = u32.SetWindowDisplayAffinity(hwnd, 0x11)   # WDA_EXCLUDEFROMCAPTURE: eigene Aufnahme sieht das Overlay nicht
        except Exception: ok = 0
    if getattr(w, "_schutz_ok", None) == ok: return        # wird bei jedem Einblenden erneuert, aber nur bei Aenderung protokolliert
    w._schutz_ok = ok
    log(f"{type(w).__name__}-Fenster {w.geometry().getRect()} exstyle={hex(u32.GetWindowLongW(hwnd, GWL_EXSTYLE))} aufnahme_schutz={ok}")

def _nach_vorn(w):
    """Ueber das Spiel legen, ohne ihm den Fokus zu nehmen."""
    if sys.platform != "win32": return
    try:
        f = ctypes.windll.user32.SetWindowPos; f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
        f(int(w.winId()), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)       # NOSIZE | NOMOVE | NOACTIVATE
    except Exception: pass


class StatusAnzeige(QWidget):
    """Kleines eigenes Fenster unten rechts: Statuspunkt + Grow-Timer. Nur so gross wie noetig – dadurch muss Windows im Spiel
    kein bildschirmgrosses durchsichtiges Fenster mitrechnen."""
    B, H = 470, 40

    def __init__(self, geom):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.schirm = geom; self.cfg = appsettings.load(); self.paused = False; self.offen = False; self.grow = None; self._alt = None; self.b = 0
        self.setGeometry(geom[0] + geom[2] - 40, geom[1] + geom[3] - self.H, 40, self.H)
        self.winId(); _fenster_flags(self, self.cfg.get("aufnahme_schutz", True)); self.tick()

    def _chip(self):
        """-> (Text, Farbe, Hintergrund) des Grow-Timers oder None"""
        if self.grow is None or not self.cfg.get("grow_anzeige", True): return None
        st = self.grow.status()
        if not st: return None
        import grow as _g
        LIME = QColor(200, 240, 60)
        if st["alle_bereit"]: txt, col = "🌿  ERNTE BEREIT", LIME
        elif st["bereit"]: txt, col = f"🌿  1. Tisch bereit · alle in {_g.fmt(st['rest_alle'])}", LIME
        else: txt, col = f"🌿  {_g.fmt(st['rest_erster'])}", QColor(225, 225, 225)
        hell = bool(st["bereit"] and int(time.time()) % 2 == 0)          # bereit: dezentes Blinken im Sekundentakt
        return txt, col, (QColor(60, 80, 10, 230) if hell else QColor(16, 16, 16, 215)), bool(st["bereit"])

    def _font(self): f = QFont("Bahnschrift", 11); f.setBold(True); return f

    def tick(self):
        """1x pro Sekunde und bei Aenderungen: nur neu zeichnen, wenn sich etwas Sichtbares geaendert hat."""
        punkt = self.cfg.get("statuspunkt", True); chip = self._chip()
        zustand = (punkt, self.paused, self.offen, chip and (chip[0], chip[2].rgba()))
        if zustand == self._alt: return
        self._alt = zustand
        if not punkt and chip is None: self.hide(); return
        w = (30 if punkt else 6) + (QFontMetrics(self._font()).horizontalAdvance(chip[0]) + 34 if chip else 0)
        w = min(self.B, max(w, 30)); x, y, W, H = self.schirm
        if w > self.b or w < self.b - 24 or not self.isVisible():        # Breite nur bei echtem Unterschied aendern (Ziffern wackeln)
            self.b = w; self.setGeometry(x + W - w, y + H - self.H, w, self.H)
        if not self.isVisible(): self.show(); _fenster_flags(self, self.cfg.get("aufnahme_schutz", True)); _nach_vorn(self)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); r = self.rect(); punkt = self.cfg.get("statuspunkt", True)
        if punkt:      # gruen = aktiv, orange = pausiert; Ring = Inventar wird gerade erkannt
            d = 12; m = 10; cx, cy = r.width() - m - d // 2, r.height() - m - d // 2
            p.setPen(QPen(QColor(0, 0, 0, 170), 2)); p.setBrush(QColor(255, 160, 30) if self.paused else QColor(120, 220, 60)); p.drawEllipse(QPoint(cx, cy), d // 2, d // 2)
            if self.offen and not self.paused:
                p.setPen(QPen(QColor(200, 240, 60, 200), 2)); p.setBrush(Qt.NoBrush); p.drawEllipse(QPoint(cx, cy), d // 2 + 4, d // 2 + 4)
        chip = self._chip()
        if chip:
            txt, col, bg, bereit = chip; f = self._font(); p.setFont(f); w = QFontMetrics(f).horizontalAdvance(txt) + 22; h = 26
            x = r.width() - (32 if punkt else 8) - w; y = r.height() - 7 - h
            p.setPen(QPen(col if bereit else QColor(255, 255, 255, 40), 1.5)); p.setBrush(bg); p.drawRoundedRect(x, y, w, h, 8, 8)
            p.setPen(col); p.drawText(QRect(x, y, w, h), Qt.AlignCenter, txt)
        p.end()


class Overlay(QWidget):
    """Grosses, klick-durchlaessiges Fenster ueber dem Spiel. Existiert auf dem Bildschirm nur, solange es etwas zu zeigen gibt;
    im normalen Spielverlauf ist es komplett ausgeblendet. Der Inhalt wird einmal gezeichnet und zwischengespeichert,
    das Pulsieren der Lupen-Items erneuert nur diese kleinen Flaechen."""

    def __init__(self, geom, status=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setGeometry(QRect(*geom)); self.res = None; self.cfg = appsettings.load(); self.paused = False; self.status = status
        self.bild = None; self.puls = []
        self.puls_timer = QTimer(self); self.puls_timer.setInterval(90); self.puls_timer.timeout.connect(self._pulsieren)
        self.winId(); _fenster_flags(self, self.cfg.get("aufnahme_schutz", True))

    def set_result(self, res):
        self.res = res; self.neu_zeichnen()
        if self.status: self.status.offen = bool(res and res.get("grids")); self.status.tick()

    def neu_zeichnen(self):
        """Inhalt neu aufbauen; Fenster nur zeigen, wenn es etwas zu zeigen gibt."""
        now = time.time(); hinweis = getattr(self, "notice_until", 0) > now or getattr(self, "test_until", 0) > now
        if not self.res and not hinweis:
            self.puls_timer.stop(); self.puls = []; self.bild = None
            if self.isVisible(): self.repaint(); self.hide()         # erst leeren, dann ausblenden (kein Aufblitzen beim naechsten Mal)
            return
        pm = QPixmap(self.size()); pm.fill(Qt.transparent); p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); self.puls = []
        try: self._inhalt(p)
        except Exception as e: log(f"Zeichnen: {type(e).__name__}: {e}")
        p.end(); self.bild = pm
        if self.puls and not self.puls_timer.isActive(): self.puls_timer.start()
        elif not self.puls: self.puls_timer.stop()
        if not self.isVisible(): self.show(); _fenster_flags(self, self.cfg.get("aufnahme_schutz", True)); _nach_vorn(self)
        self.update()

    def _pulsieren(self):
        for r in self.puls: self.update(r)

    def test(self, secs=5):
        self.test_until = time.time() + secs; self.neu_zeichnen()
        QTimer.singleShot(int(secs * 1000) + 50, self.neu_zeichnen)

    def notice(self, text, color=QColor(200, 240, 60), secs=1.6):
        """Kurzer Hinweis oben in der Mitte (z. B. Pause an/aus)."""
        self.notice_text, self.notice_color, self.notice_until = text, color, time.time() + secs
        self.neu_zeichnen(); QTimer.singleShot(int(secs * 1000) + 50, self.neu_zeichnen)

    _pix = {}
    def _bild(self, path, size):
        key = (path, size)
        if key not in self._pix:
            pm = QPixmap()
            try:
                from PIL import Image
                im = Image.open(path).convert("RGBA"); im.thumbnail((size, size), Image.LANCZOS)
                import numpy as _np
                a = _np.ascontiguousarray(_np.array(im))
                from PySide6.QtGui import QImage
                pm = QPixmap.fromImage(QImage(a.data, a.shape[1], a.shape[0], 4 * a.shape[1], QImage.Format_RGBA8888).copy())
            except Exception: pass
            self._pix[key] = pm
        return self._pix[key]

    FARB = {"grau": QColor(190, 190, 190), "gruen": QColor(120, 220, 60), "lila": QColor(185, 120, 255),
            "gold": QColor(240, 200, 60), "rot": QColor(255, 90, 90)}

    def _anker(self):
        """Linke Kante des linken Fensters. Das Spiel ordnet die Fenster fest an: linkes Fenster = Tasche - 6,67 Zellen.
        So bleibt die Leiste daneben, auch wenn vom linken Fenster nur ein Teil erkannt wurde (grosse Items / Tooltip)."""
        grids = [r["grid"] for r in self.res["grids"]]
        p_ = grids[0]["pitch"]; xs = [g["xlines"][0][0] for g in grids]
        bag = next((r["grid"] for r in self.res["grids"] if r.get("container") == "tasche"), None)
        if bag is not None: xs.append(int(bag["xlines"][0][0] - 6.67 * p_))
        top = min(g["ylines"][0][0] for g in grids); bottom = max(g["ylines"][-1][1] for g in grids)
        return min(xs), top, bottom, p_

    def _tisch_panel(self, p, ox, oy):
        """Seitenleiste links neben dem Inventar: was die Sammlungen am Tisch noch brauchen und wo es liegt."""
        tp = self.res["tisch_panel"]
        ax, atop, abot, pitch = self._anker(); k = pitch / 103
        W = int(410 * k); right = ax + ox - int(pitch * 0.45); x = right - W
        if x < 8: return None
        top = atop + oy; ymax = abot + oy
        f_h = QFont("Bahnschrift", max(9, int(15 * k))); f_h.setBold(True)
        f_s = QFont("Bahnschrift", max(8, int(11 * k))); f_s.setBold(True)
        f_n = QFont("Bahnschrift", max(8, int(12 * k))); f_w = QFont("Bahnschrift", max(7, int(10.5 * k)))
        rh, ic = int(44 * k), int(36 * k); pad = int(12 * k)
        # Inhalt vorab aufbauen (Hoehe bestimmen)
        sets = tp.get("sets") or []
        offen = sum(1 for st in sets for r in st["rows"] if r["rest"] > 0)
        bereit = sum(1 for st in sets for r in st["rows"] if 0 < r["rest"] <= r["hat"])
        h = pad + int(26 * k)
        plan = []
        for st in sets:
            rows = [r for r in st["rows"] if r["rest"] > 0]
            fertig = len(st["rows"]) - len(rows)
            if h + int(26 * k) + rh > ymax - top: break
            plan.append(("set", st, fertig)); h += int(26 * k)
            for r in rows:
                if h + rh > ymax - top - pad: break
                plan.append(("row", r, None)); h += rh
        if not sets: h += int(40 * k)
        h += pad
        p.setPen(Qt.NoPen); p.setBrush(QColor(16, 16, 16, 220)); p.drawRoundedRect(x, top, W, h, 10, 10)
        p.setBrush(QColor(200, 240, 60)); p.drawRoundedRect(x, top, int(4 * k), h, 2, 2)
        y = top + pad
        p.setFont(f_h); p.setPen(QColor(200, 240, 60)); p.drawText(x + pad, y + int(18 * k), "SAMMELTISCH")
        p.setFont(f_w); p.setPen(QColor(170, 170, 170))
        info = (f"{offen} offen · {bereit} bereit" if bereit else f"{offen} offen") if sets else ""
        p.drawText(QRect(x, y, W - pad, int(22 * k)), Qt.AlignRight | Qt.AlignVCenter, info)
        y += int(26 * k)
        if not sets:
            p.setFont(f_n); p.setPen(QColor(200, 200, 200))
            p.drawText(QRect(x + pad, y, W - 2 * pad, int(40 * k)), Qt.AlignLeft | Qt.TextWordWrap,
                       "Noch nichts bekannt – öffne den Sammeltisch einmal (jeden Reiter kurz anklicken).")
            return top + h
        for kind, d, fertig in plan:
            if kind == "set":
                col = self.FARB.get(d.get("farbe"), QColor(200, 200, 200))
                rt = f"{fertig}/{len(d['rows'])} abgegeben"; p.setFont(f_w); rw = QFontMetrics(f_w).horizontalAdvance(rt) + int(10 * k)
                p.setPen(QColor(150, 150, 150)); p.drawText(QRect(x, y, W - pad, int(24 * k)), Qt.AlignRight | Qt.AlignVCenter, rt)
                p.setFont(f_s); p.setPen(col)
                p.drawText(QRect(x + pad, y, W - 2 * pad - rw, int(24 * k)), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(f_s).elidedText(d["titel"].upper(), Qt.ElideRight, W - 2 * pad - rw))
                y += int(26 * k); continue
            r = d
            if r.get("bild"):
                pm = self._bild(r["bild"], ic)
                if not pm.isNull(): p.drawPixmap(x + pad + (ic - pm.width()) // 2, y + (rh - pm.height()) // 2 - int(2 * k), pm)
            else:
                p.setFont(f_h); p.setPen(QColor(255, 220, 0)); p.drawText(QRect(x + pad, y, ic, rh), Qt.AlignCenter, "?")
            tx = x + pad + ic + int(10 * k); tw = W - (tx - x) - pad - int(70 * k)
            p.setFont(f_n); p.setPen(QColor(235, 235, 235))
            p.drawText(QRect(tx, y + int(3 * k), tw, int(20 * k)), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f_n).elidedText(r["name"], Qt.ElideRight, tw))
            if r["hat"]:              # wer hat es und wo? meins gruen, beim Mitspieler violett
                fm, cx, rest_w = QFontMetrics(f_w), tx, tw + int(60 * k); p.setFont(f_w); teile = []
                for i, (wer, ort) in enumerate(r["bei"]): teile += [("  ·  ", QColor(120, 120, 120))] * bool(i) + [((f"bei {wer}: " if wer else "bei dir: ") + ort, VIOLETT_ if wer else QColor(200, 240, 60))]
                if r["hat"] < r["rest"]: teile.insert(0, (f"{r['rest'] - r['hat']} fehl{'t' if r['rest'] - r['hat'] == 1 else 'en'} noch  ·  ", QColor(255, 170, 40)))
                for t, c in teile:
                    if rest_w < int(14 * k): break
                    t = fm.elidedText(t, Qt.ElideRight, rest_w); p.setPen(c); p.drawText(QRect(cx, y + int(22 * k), rest_w, int(18 * k)), Qt.AlignLeft | Qt.AlignVCenter, t); b = fm.horizontalAdvance(t); cx += b; rest_w -= b
            else: wc, wt = (QColor(120, 190, 255), r["fundort"]) if r.get("fundort") else (QColor(140, 140, 140), "noch nicht gefunden")
            if not r["hat"]:
                p.setFont(f_w); p.setPen(wc)
                p.drawText(QRect(tx, y + int(22 * k), tw + int(60 * k), int(18 * k)), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(f_w).elidedText(wt, Qt.ElideRight, tw + int(60 * k)))
            p.setFont(f_h); p.setPen(QColor(235, 235, 235))
            p.drawText(QRect(x, y, W - pad, rh), Qt.AlignRight | Qt.AlignVCenter, f"{r['rest']}×")
            y += rh
        return top + h

    @staticmethod
    def _set_name(sid):
        """'50k-6' -> '50k #6', 'tisch-3' -> 'Tisch #3'"""
        a, _, b = sid.rpartition("-")
        return (f"{'Tisch' if a == 'tisch' else a} #{b}") if a and b.isdigit() else sid

    def _hud(self, p, ox, oy, panel_bottom):
        """Uebersichts-Karte im selben Stil wie die Sammeltisch-Leiste (links neben dem Inventar)."""
        s = self.res["summary"]
        ax, atop, abot, pitch = self._anker(); k = pitch / 103
        W = int(410 * k); right = ax + ox - int(pitch * 0.45); x = right - W
        y0 = (panel_bottom + int(12 * k)) if panel_bottom else atop + oy
        if x < 8:   # kein Platz links -> unter das Inventar
            x = ax + ox; y0 = abot + oy + int(pitch * 0.95)
        F = lambda pt, bold=False: (lambda f: (f.setBold(bold), f)[1])(QFont("Bahnschrift", max(7, int(pt * k))))
        f_t, f_l, f_v, f_n = F(15, True), F(12), F(12, True), F(10.5)
        RED, GRN, ORG, YEL, CYA, LIME, GRY = (QColor(235, 80, 70), QColor(90, 220, 90), QColor(255, 165, 30), QColor(255, 215, 0),
                                              QColor(0, 200, 255), QColor(200, 240, 60), QColor(150, 150, 150))
        money = lambda v: f"${v:,}".replace(",", ".")
        taste = lambda key, d: self.cfg.get(key, d)
        rows = []; titel, akzent = "ÜBERSICHT", LIME
        h_ = s.get("hehler")
        if s.get("tisch"):
            titel = "AM SAMMELTISCH"
            rows.append(("note", s["tisch"].replace("Sammlungstisch · ", ""), QColor(220, 220, 220)))
            for l in (s.get("tisch_wo") or [])[1:]:
                nm, _, wo = l.partition(": "); rows.append(("stat", nm, wo, VIOLETT_ if wo.startswith("bei ") else LIME))
            if not s.get("tisch_wo"): rows.append(("note", "Nichts davon liegt in deinen Lagern.", GRY))
        else:
            if h_:
                titel, akzent = f"HEHLER  +{int(h_['bonus'] * 100)} %", ORG
                rows.append(("stat", "Im Hehler-Fenster", "~" + money(h_["im_fenster_bonus"]), ORG))
                rows.append(("stat", "Kannst du noch verkaufen", "~" + money(h_["vorschlag_bonus"]), ORG))
                if h_["warnungen"]: rows.append(("note", f"⚠ {h_['warnungen']} Item(s) im Fenster werden für Sammlungen gebraucht!", RED))
                rows.append(("sep",))
            b = self.res.get("beute")
            if b:
                if b["wert"] is not None: rows.append(("stat", "Wert der Tasche", money(b["wert"]), LIME))
                rows.append(("stat", "Freie Felder", f"{b['frei']} von {b['felder']}", RED if b["frei"] <= 0 else ORG if b["frei"] <= 3 else GRN))
                if b["schwach"] and b["frei"] <= 3: rows.append(("note", f"Am wenigsten wert: {b['schwach'][0]} ({money(b['schwach'][1])} pro Feld)", GRY))
                rows.append(("sep",))
            if s.get("tisch_ungelesen"): rows.append(("note", f"Sammeltisch: {s['tisch_ungelesen']} Reiter noch nicht gelesen – einmal öffnen", YEL))
            z = self.res.get("legende") or {}
            for a in ("warnung", "nehmen", "tisch", "behalten", "zuviel", "verkaufen", "wegwerfen", "kumpel", "unbekannt"):     # nur, was gerade zu sehen ist
                if a in z: rows.append(("marke", a, money(int(z[a][1])) if a in ("zuviel", "verkaufen", "wegwerfen") and z[a][1] else str(z[a][0])))
            if s.get("sets_komplett"): rows.append(("chips", "Abgabebereit", [self._set_name(x) for x in s["sets_komplett"]]))
            ses = self.res.get("session")
            if ses: rows.append(("note", ses.replace("Session: ", "Session · "), GRY))
            if self.res.get("team"): rows.append(("team", self.res["team"]))
        if self.res.get("neu"):                          # das Wichtigste zuerst: Was hat ein Mitspieler hier geaendert?
            kopf, teile = self.res["neu"]; zeilen = []; f_ = QFontMetrics(f_n); cur = ""
            for t in teile:
                if cur and f_.horizontalAdvance(cur + ", " + t) > W - int(30 * k): zeilen.append(cur); cur = t
                else: cur = cur + ", " + t if cur else t
            zeilen.append(cur)
            if len(zeilen) > 4: zeilen = zeilen[:3] + [f"… und {len(', '.join(zeilen[3:]).split(', '))} weitere (F10 → Team-Verlauf)"]
            rows = [("note", kopf, marken.MARKEN["kumpel"][0])] + [("note", z, QColor(225, 225, 225)) for z in zeilen] + [("sep",)] + rows
        hints = []
        if s.get("neues_lager"): hints.append((taste("taste_menue", "F11"), f"Neues Lager benennen ({', '.join(s['neues_lager'])})"))
        if s.get("neue_behaelter"): hints.append((taste("taste_menue", "F11"), "Typ des neuen Behälters festlegen"))
        if s.get("unbekannt"): hints.append((taste("taste_lernen", "F8"), "Maus über ein ? – Item zuordnen"))
        pad, rs, rn = int(12 * k), int(24 * k), int(21 * k)
        # Chips umbrechen
        fmc = QFontMetrics(f_n); chip_lines = {}
        for i, r in enumerate(rows):
            if r[0] == "chips":
                lines, cur, wsum = [], [], 0; avail = W - 2 * pad
                for c in r[2]:
                    cw = fmc.horizontalAdvance(c) + int(16 * k)
                    if cur and wsum + cw > avail: lines.append(cur); cur, wsum = [], 0
                    cur.append((c, cw)); wsum += cw + int(6 * k)
                if cur: lines.append(cur)
                chip_lines[i] = lines
        h = pad + int(26 * k)
        for i, r in enumerate(rows):
            h += {"stat": rs, "note": rn, "team": rn, "sep": int(10 * k), "marke": int(27 * k)}.get(r[0], 0)
            if r[0] == "chips": h += rs + len(chip_lines[i]) * int(24 * k)
        if hints: h += int(8 * k) + len(hints) * int(24 * k)
        h += pad - int(4 * k)
        p.setPen(Qt.NoPen); p.setBrush(QColor(16, 16, 16, 220)); p.drawRoundedRect(x, y0, W, h, 10, 10)
        p.setBrush(akzent); p.drawRoundedRect(x, y0, int(4 * k), h, 2, 2)
        y = y0 + pad
        p.setFont(f_t); p.setPen(akzent); p.drawText(x + pad, y + int(18 * k), titel); y += int(26 * k)
        for i, r in enumerate(rows):
            if r[0] == "sep":
                p.setPen(QPen(QColor(255, 255, 255, 30), 1)); p.drawLine(x + pad, y + int(5 * k), x + W - pad, y + int(5 * k)); y += int(10 * k); continue
            if r[0] == "note":
                p.setFont(f_n); p.setPen(r[2])
                p.drawText(QRect(x + pad, y, W - 2 * pad, rn), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_n).elidedText(r[1], Qt.ElideRight, W - 2 * pad))
                y += rn; continue
            if r[0] == "team":          # Team · ● Max  ○ Ben
                p.setFont(f_n); fm_ = QFontMetrics(f_n); cx = x + pad; p.setPen(GRY); p.drawText(QRect(cx, y, W, rn), Qt.AlignLeft | Qt.AlignVCenter, "Team"); cx += fm_.horizontalAdvance("Team") + int(12 * k)
                for name, on in r[1][:4]:
                    d = int(7 * k); p.setPen(Qt.NoPen if on else QPen(GRY, 1)); p.setBrush(GRN if on else Qt.NoBrush); p.drawEllipse(cx, y + (rn - d) // 2, d, d); cx += d + int(5 * k)
                    t = fm_.elidedText(name, Qt.ElideRight, int(95 * k)); p.setPen(QColor(225, 225, 225) if on else GRY); p.drawText(QRect(cx, y, W, rn), Qt.AlignLeft | Qt.AlignVCenter, t); cx += fm_.horizontalAdvance(t) + int(14 * k)
                y += rn; continue
            if r[0] == "marke":         # Schild wie auf dem Item + was es heisst
                hm = int(27 * k); hs = int(19 * k); marken.schild(p, x + pad, y + (hm - hs) // 2, r[1], None, hs, int(108 * k))
                p.setFont(f_n); fw = QFontMetrics(f_n); p.setPen(QColor(235, 235, 235)); vw = fw.horizontalAdvance(r[2]) + int(4 * k)
                p.drawText(QRect(x, y, W - pad, hm), Qt.AlignRight | Qt.AlignVCenter, r[2])
                tx = x + pad + int(116 * k); lw = W - pad - vw - int(6 * k) - (tx - x); p.setPen(QColor(190, 190, 190))
                p.drawText(QRect(tx, y, lw, hm), Qt.AlignLeft | Qt.AlignVCenter, fw.elidedText(marken.MARKEN[r[1]][5], Qt.ElideRight, lw)); y += hm; continue
            if r[0] == "stat":
                p.setFont(f_v); vw = min(QFontMetrics(f_v).horizontalAdvance(r[2]) + int(6 * k), int(W * 0.55))
                p.setPen(r[3]); p.drawText(QRect(x, y, W - pad, rs), Qt.AlignRight | Qt.AlignVCenter, QFontMetrics(f_v).elidedText(r[2], Qt.ElideRight, vw))
                p.setBrush(r[3]); p.setPen(Qt.NoPen); d = int(7 * k); p.drawEllipse(x + pad, y + (rs - d) // 2, d, d)
                p.setFont(f_l); p.setPen(QColor(225, 225, 225)); lw = W - 2 * pad - vw - int(26 * k)
                p.drawText(QRect(x + pad + int(14 * k), y, lw, rs), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_l).elidedText(r[1], Qt.ElideRight, lw))
                y += rs; continue
            if r[0] == "chips":
                p.setFont(f_l); p.setPen(LIME); p.drawText(QRect(x + pad, y, W, rs), Qt.AlignLeft | Qt.AlignVCenter, "✔ " + r[1]); y += rs
                p.setFont(f_n)
                for line in chip_lines[i]:
                    cx = x + pad
                    for c, cw in line:
                        p.setPen(QPen(LIME, 1)); p.setBrush(QColor(200, 240, 60, 35)); p.drawRoundedRect(cx, y + int(2 * k), cw, int(20 * k), 6, 6)
                        p.setPen(LIME); p.drawText(QRect(cx, y + int(2 * k), cw, int(20 * k)), Qt.AlignCenter, c); cx += cw + int(6 * k)
                    y += int(24 * k)
        if hints:
            y += int(4 * k); p.setPen(QPen(QColor(255, 255, 255, 30), 1)); p.drawLine(x + pad, y, x + W - pad, y); y += int(4 * k)
            for key, txt in hints:
                p.setFont(f_n); kw = QFontMetrics(f_n).horizontalAdvance(key) + int(12 * k)
                p.setPen(QPen(QColor(200, 200, 200), 1)); p.setBrush(QColor(255, 255, 255, 18))
                p.drawRoundedRect(x + pad, y + int(3 * k), kw, int(18 * k), 4, 4)
                p.drawText(QRect(x + pad, y + int(3 * k), kw, int(18 * k)), Qt.AlignCenter, key)
                p.setPen(QColor(170, 170, 170)); tw = W - 3 * pad - kw
                p.drawText(QRect(x + pad + kw + int(8 * k), y, tw, int(24 * k)), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_n).elidedText(txt, Qt.ElideRight, tw))
                y += int(24 * k)
        return x, y0 + h, W

    def _fehlt_panel(self, p, x, top, W):
        """Unter der Uebersicht: Items aus Sammlungen, von denen du noch gar nichts hast – zwei Spalten mit Bild."""
        lst = self.res.get("fehlt_sammlung") or []
        ax, atop, abot, pitch = self._anker(); k = pitch / 103
        ymax = self.rect().height() - int(70 * k)            # Platz fuer die Tasten-Leiste lassen
        pad, rh, ic, kopf = int(12 * k), int(34 * k), int(28 * k), int(28 * k)
        if top + pad + kopf + rh + pad > ymax: return
        f_h = QFont("Bahnschrift", max(9, int(13 * k))); f_h.setBold(True); f_n = QFont("Bahnschrift", max(7, int(10.5 * k)))
        colw = (W - 2 * pad) // 2
        if not lst:
            h = pad + kopf + int(22 * k) + pad
        else:
            n_rows = (len(lst) + 1) // 2; max_rows = max(1, (ymax - top - 2 * pad - kopf - int(20 * k)) // rh)
            rows = min(n_rows, max_rows); zeigen = lst[:rows * 2] if rows < n_rows else lst
            if rows < n_rows: zeigen = lst[:rows * 2 - 1]
            h = pad + kopf + rows * rh + (int(20 * k) if len(zeigen) < len(lst) else 0) + pad
        p.setPen(Qt.NoPen); p.setBrush(QColor(16, 16, 16, 220)); p.drawRoundedRect(x, top, W, h, 10, 10)
        p.setBrush(QColor(120, 190, 255)); p.drawRoundedRect(x, top, int(4 * k), h, 2, 2)
        y = top + pad
        p.setFont(f_h); p.setPen(QColor(120, 190, 255)); p.drawText(QRect(x + pad, y, W, kopf), Qt.AlignLeft | Qt.AlignVCenter, "FEHLT IN SAMMLUNGEN")
        p.setFont(f_n); p.setPen(QColor(160, 160, 160))
        fa = self.cfg.get("fehlt_farben"); alle = fa is None or len(fa) >= 5
        nm_f = {"gruen": "Grün", "lila": "Lila", "gold": "Gold", "rot": "Rot", "grau": "Grau"}
        p.drawText(QRect(x, y, W - pad, kopf), Qt.AlignRight | Qt.AlignVCenter,
                   (f"{len(lst)} Items" + ("" if alle else " · " + "/".join(nm_f.get(f, f) for f in fa))) if lst else "")
        y += kopf
        if not lst:
            p.setPen(QColor(200, 240, 60)); p.drawText(QRect(x + pad, y, W - 2 * pad, int(22 * k)), Qt.AlignLeft | Qt.AlignVCenter, "✓ Von jedem Sammlungs-Item hast du mindestens eins.")
            return
        fm = QFontMetrics(f_n)
        for i, r in enumerate(zeigen):
            cx = x + pad + (i % 2) * colw; cy = y + (i // 2) * rh
            col = self.FARB.get(r["farbe"], QColor(190, 190, 190))
            p.setPen(QPen(col, max(1, int(1.5 * k)))); p.setBrush(QColor(255, 255, 255, 12))
            p.drawRoundedRect(cx, cy + (rh - ic) // 2, ic, ic, 4, 4)
            if r.get("bild"):
                pm = self._bild(r["bild"], ic - int(4 * k))
                if not pm.isNull(): p.drawPixmap(cx + (ic - pm.width()) // 2, cy + (rh - pm.height()) // 2, pm)
            tw = colw - ic - int(14 * k)
            p.setPen(QColor(225, 225, 225)); tx = cx + ic + int(7 * k)
            if r.get("bei") or r.get("liegt"):          # ein Clan-Mitglied hat es uebrig
                p.drawText(QRect(tx, cy + int(2 * k), tw, rh // 2), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(r["name"], Qt.ElideRight, tw)); p.setPen(marken.MARKEN["kumpel"][0])
                b = r.get("bei") or []; t = "liegt bei " + ", ".join(r["liegt"]) if r.get("liegt") else f"{b[0]} hat es übrig" if len(b) == 1 else f"{len(b)} im Clan haben es übrig"
                p.drawText(QRect(tx, cy + rh // 2 - int(1 * k), tw, rh // 2), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(t, Qt.ElideRight, tw))
            else: p.drawText(QRect(tx, cy, tw, rh), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(r["name"], Qt.ElideRight, tw))
        if len(zeigen) < len(lst):
            p.setPen(QColor(150, 150, 150))
            p.drawText(QRect(x + pad, y + ((len(zeigen) + 1) // 2) * rh, W - 2 * pad, int(20 * k)), Qt.AlignLeft | Qt.AlignVCenter,
                       f"+ {len(lst) - len(zeigen)} weitere – komplette Liste mit {self.cfg.get('taste_bestand', 'F10')}")

    def _karte(self, p, d):
        """Info-Karte auf der Weltkarte, ueber dem Meer (rechte Bildhaelfte)."""
        r = self.rect(); k = r.height() / 1440
        W = int(470 * k); x = int(r.width() * 0.62); y0 = int(r.height() * 0.53)
        F = lambda pt, bold=False: (lambda f: (f.setBold(bold), f)[1])(QFont("Bahnschrift", max(7, int(pt * k))))
        f_t, f_big, f_l, f_v, f_n = F(15, True), F(26, True), F(12), F(12, True), F(10.5)
        LIME, GRY, CYA, ORG = QColor(200, 240, 60), QColor(150, 150, 150), QColor(0, 200, 255), QColor(255, 165, 30)
        money = lambda v: f"${int(v):,}".replace(",", ".")
        import grow as _g
        rows = []
        rows.append(("stat", f"{d['n_lager']} Lager · {d['n_items']} Items", money(d["wert_lager"]), LIME))
        if d["n_autos"]: rows.append(("stat", f"Fahrzeug{'e' if d['n_autos'] > 1 else ''} ({d['n_autos']})", money(d["wert_auto"]), LIME))
        if d["wert_tasche"]: rows.append(("stat", "Tasche", money(d["wert_tasche"]), GRY))
        if d["top"]:
            rows.append(("sep",))
            for v, nm, n in d["top"]: rows.append(("klein", f"{n}× {nm}", money(v)))
        rows.append(("sep",))
        pts = d.get("packtisch") or []
        if not pts: rows.append(("stat", "Sammlung aktualisieren", "Tisch einmal öffnen", GRY))
        for pt in pts:
            if pt["rest"] > 0: rows.append(("stat", f"Aktualisieren {pt['name']}", f"in {_g.fmt(pt['rest'])} · {time.strftime('%H:%M', time.localtime(pt['bereit_um']))}", ORG))
            else: rows.append(("stat", f"Aktualisieren {pt['name']}", "JETZT MÖGLICH", LIME))
        for t in d["tisch"]: rows.append(("klein", f"Sammlung {t['name']}", f"{t['fertig']}/{t['gesamt']}"))
        if d.get("fehlt"):
            rows.append(("sep",)); rows.append(("kopf", "FEHLT NOCH – WO ZU FINDEN"))
            for iid, nm, n, fo in d["fehlt"]:
                rows.append(("klein", f"{n}× {nm}", ""))
                rows.append(("fund", fo or "📍 wird geladen …"))
        gs = getattr(self, "grow", None); st = gs.status() if gs else None
        if st:
            txt = "ERNTE BEREIT" if st["alle_bereit"] else (f"1. bereit · alle in {_g.fmt(st['rest_alle'])}" if st["bereit"] else _g.fmt(st["rest_erster"]))
            rows.append(("stat", "🌿 Grow Room", txt, LIME if st["bereit"] else QColor(225, 225, 225)))
        pad, rs, rk = int(14 * k), int(26 * k), int(21 * k)
        h = pad + int(24 * k) + int(40 * k) + int(6 * k)
        for rw in rows: h += {"stat": rs, "klein": rk, "sep": int(12 * k), "kopf": rk, "fund": int(19 * k)}[rw[0]]
        if d.get("stand"): h += int(22 * k)
        h += pad
        p.setPen(Qt.NoPen); p.setBrush(QColor(14, 16, 18, 215)); p.drawRoundedRect(x, y0, W, h, 12, 12)
        p.setBrush(LIME); p.drawRoundedRect(x, y0, int(4 * k), h, 2, 2)
        y = y0 + pad
        p.setFont(f_t); p.setPen(LIME); p.drawText(x + pad, y + int(18 * k), "DEINE BASE"); y += int(24 * k)
        p.setFont(f_big); p.setPen(QColor(240, 240, 240))
        p.drawText(QRect(x + pad, y, W - 2 * pad, int(40 * k)), Qt.AlignLeft | Qt.AlignVCenter, money(d["wert_lager"] + d["wert_auto"]))
        p.setFont(f_n); p.setPen(GRY); p.drawText(QRect(x, y, W - pad, int(40 * k)), Qt.AlignRight | Qt.AlignVCenter, "Gesamtwert")
        y += int(46 * k)
        for rw in rows:
            if rw[0] == "sep":
                p.setPen(QPen(QColor(255, 255, 255, 30), 1)); p.drawLine(x + pad, y + int(6 * k), x + W - pad, y + int(6 * k)); y += int(12 * k); continue
            if rw[0] == "kopf":
                p.setFont(f_n); p.setPen(LIME); p.drawText(QRect(x + pad, y, W - 2 * pad, rk), Qt.AlignLeft | Qt.AlignVCenter, rw[1]); y += rk; continue
            if rw[0] == "fund":
                p.setFont(f_n); p.setPen(QColor(120, 190, 255)); lw = W - 2 * pad - int(28 * k)
                p.drawText(QRect(x + pad + int(28 * k), y, lw, int(19 * k)), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_n).elidedText(rw[1], Qt.ElideRight, lw))
                y += int(19 * k); continue
            if rw[0] == "klein":
                p.setFont(f_n); p.setPen(QColor(200, 200, 200)); vw = QFontMetrics(f_n).horizontalAdvance(rw[2]) + int(6 * k)
                p.drawText(QRect(x, y, W - pad, rk), Qt.AlignRight | Qt.AlignVCenter, rw[2])
                p.setPen(GRY); lw = W - 2 * pad - vw - int(18 * k)
                p.drawText(QRect(x + pad + int(14 * k), y, lw, rk), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_n).elidedText(rw[1], Qt.ElideRight, lw))
                y += rk; continue
            p.setFont(f_v); vw = min(QFontMetrics(f_v).horizontalAdvance(rw[2]) + int(6 * k), int(W * 0.6))
            p.setPen(rw[3]); p.drawText(QRect(x, y, W - pad, rs), Qt.AlignRight | Qt.AlignVCenter, QFontMetrics(f_v).elidedText(rw[2], Qt.ElideRight, vw))
            p.setBrush(rw[3]); p.setPen(Qt.NoPen); dd = int(7 * k); p.drawEllipse(x + pad, y + (rs - dd) // 2, dd, dd)
            p.setFont(f_l); p.setPen(QColor(225, 225, 225)); lw = W - 2 * pad - vw - int(26 * k)
            p.drawText(QRect(x + pad + int(14 * k), y, lw, rs), Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(f_l).elidedText(rw[1], Qt.ElideRight, lw))
            y += rs
        if d.get("stand"):
            p.setFont(f_n); p.setPen(QColor(120, 120, 120))
            p.drawText(QRect(x + pad, y, W - 2 * pad, int(22 * k)), Qt.AlignLeft | Qt.AlignVCenter, f"Ältester Lager-Stand: {d['stand'][5:].replace('-', '.')}")

    def _tasten_leiste(self, p, ox, oy):
        """Tasten-Leiste direkt unter den Inventar-Fenstern (zwischen Fensterkante und Spiel-Leiste)."""
        if not self.cfg.get("tasten_leiste", True) or not self.res.get("grids"): return
        c = self.cfg; ax, atop, abot, pitch = self._anker(); k = pitch / 103
        right = max(r["grid"]["xlines"][-1][1] for r in self.res["grids"])
        keys = [(c.get("taste_lernen", "F8"), "Item zuordnen"), (c.get("taste_diagnose", "F6"), "Problem festhalten"),
                (c.get("taste_pause", "F7"), "Pause"), (c.get("taste_bestand", "F10"), "Bestand"),
                (c.get("taste_menue", "F11"), "Einstellungen")]
        if c.get("taste_grow"): keys.append((c["taste_grow"], "Grow-Timer starten"))
        f_k = QFont("Bahnschrift", max(7, int(10 * k))); f_k.setBold(True); f_t = QFont("Bahnschrift", max(7, int(10.5 * k)))
        fk, ft = QFontMetrics(f_k), QFontMetrics(f_t)
        h = int(24 * k); gap = int(18 * k); pad = int(10 * k)
        parts = [(fk.horizontalAdvance(t) + int(12 * k), ft.horizontalAdvance(l)) for t, l in keys]
        W = sum(a + int(6 * k) + b for a, b in parts) + gap * (len(keys) - 1) + 2 * pad
        x = int((ax + right) / 2 - W / 2) + ox; y = abot + oy + int(pitch * 0.99)
        if y + h > self.height() - 4: return
        p.setPen(Qt.NoPen); p.setBrush(QColor(16, 16, 16, 200)); p.drawRoundedRect(x, y, W, h, 8, 8)
        cx = x + pad
        for (t, l), (kw, lw) in zip(keys, parts):
            p.setPen(QPen(QColor(200, 240, 60, 200), 1)); p.setBrush(QColor(200, 240, 60, 30))
            p.drawRoundedRect(cx, y + int(3 * k), kw, h - int(6 * k), 4, 4)
            p.setFont(f_k); p.setPen(QColor(200, 240, 60)); p.drawText(QRect(cx, y, kw, h), Qt.AlignCenter, t)
            cx += kw + int(6 * k)
            p.setFont(f_t); p.setPen(QColor(210, 210, 210)); p.drawText(QRect(cx, y, lw + 2, h), Qt.AlignLeft | Qt.AlignVCenter, l)
            cx += lw + gap

    def paintEvent(self, ev):
        p = QPainter(self); r = ev.rect()
        p.setCompositionMode(QPainter.CompositionMode_Source); p.fillRect(r, Qt.transparent); p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if self.bild is None: p.end(); return
        if self.puls:         # Lupen-Items: pulsierender Rahmen + leichte Fuellung (unter der Beschriftung)
            p.setRenderHint(QPainter.Antialiasing); ph = (time.time() * 1.6) % 2; st = 1 - abs(ph - 1); m = self.cfg.get("rahmen_breite", 3) * 2 + 1
            for q in self.puls:
                if not q.intersects(r): continue
                k = 2 + m // 2; p.setPen(QPen(QColor(62, 222, 92, int(70 + 185 * st)), m)); p.setBrush(QColor(62, 222, 92, int(12 + 58 * st)))
                p.drawRoundedRect(q.adjusted(k, k, -k, -k), 7, 7)
        p.drawPixmap(r, self.bild, r); p.end()

    def _preisschild(self, p, it, ox, oy, k=1.0):
        """Unten links, immer dunkel (= Info): Wert pro Feld, hoher Wert groesser und in Gold – bei Schluesseln die noetigen Mini-Bohrer."""
        x0, y0, x1, y1 = it["bbox"]; gross = False
        if it.get("bohrer"): n, da = it["bohrer"]; t = f"{n} Bohrer"; c = QColor(120, 220, 90) if da else QColor(255, 175, 60)
        else: v = it["je_feld"]; t = werte.kurz(v); gross = v >= 2000; c = QColor(255, 212, 80) if gross else QColor(215, 215, 215)
        f = QFont("Bahnschrift"); f.setPixelSize(max(9, int((15 if gross else 11.5) * k))); f.setBold(True); fm = QFontMetrics(f)
        h = max(12, int((20 if gross else 16) * k)); w = fm.horizontalAdvance(t) + int(10 * k); y = y1 + oy - h - int(4 * k) - (int(26 * k) if it.get("lupe") else 0)
        p.save(); p.setPen(QPen(QColor(255, 212, 80, 190), 1.2) if gross else Qt.NoPen); p.setBrush(QColor(12, 12, 12, 225)); p.drawRoundedRect(x0 + ox + 4, y, w, h, 4, 4)
        p.setFont(f); p.setPen(c); p.drawText(QRect(x0 + ox + 4, y, w, h), Qt.AlignCenter, t); p.restore()

    def _inhalt(self, p):
        if getattr(self, "notice_until", 0) > time.time():
            f = QFont("Bahnschrift", 15); f.setBold(True); p.setFont(f)
            r = self.rect(); bx = QRect(r.width() // 2 - 190, int(r.height() * 0.11), 380, 46)
            p.setPen(QPen(self.notice_color, 2)); p.setBrush(QColor(15, 15, 15, 215)); p.drawRoundedRect(bx, 10, 10)
            p.setPen(self.notice_color); p.drawText(bx, Qt.AlignCenter, self.notice_text)
        if getattr(self, "test_until", 0) > time.time():
            p.setPen(QPen(QColor(200, 240, 60), 12)); p.drawRect(self.rect().adjusted(6, 6, -6, -6))
            f = QFont("Segoe UI", 28); f.setBold(True); p.setFont(f)
            p.setBrush(QColor(20, 20, 20, 220)); p.setPen(Qt.NoPen); r = self.rect(); bx = QRect(r.width() // 2 - 420, r.height() // 2 - 60, 840, 120)
            p.drawRoundedRect(bx, 16, 16); p.setPen(QColor(200, 240, 60)); p.drawText(bx, Qt.AlignCenter, "RobRun-Overlay ist sichtbar ✓")
        if not self.res: return
        if self.res.get("karte"): self._karte(p, self.res["karte"]); return
        show = self.cfg["anzeigen"]; bw = self.cfg.get("rahmen_breite", 3)
        f = QFont("Segoe UI", 9); f.setBold(True); p.setFont(f); fm = QFontMetrics(f)
        ox, oy = self.res.get("offset", (0, 0)); ox -= self.geometry().x(); oy -= self.geometry().y()
        schalter = {"nehmen": "behalten", "tisch": "behalten", "behalten": "sammlung", "zuviel": "genug", "verkaufen": "weg", "wegwerfen": "weg", "lupe": "tisch"}
        for r in self.res["grids"]:
            k = r["grid"]["pitch"] / 103
            for it in r["items"]:
                x0, y0, x1, y1 = it["bbox"]; a = marken.art(it)
                if a and show.get(schalter.get(a, a), True):
                    if a == "lupe": self.puls.append(QRect(x0 + ox, y0 + oy, x1 - x0, y1 - y0))      # vom Spiel markiert -> pulsiert (paintEvent)
                    marken.item(p, (x0 + ox, y0 + oy, x1 - x0, y1 - y0), a, it.get("label") if self.cfg.get("beschriftung") else None, k, bw)
                if it.get("je_feld") or it.get("bohrer"): self._preisschild(p, it, ox, oy, k)
        for r in self.res["grids"]:   # ID-Schild neben dem Besitzernamen
            sch = r.get("schild")
            if not sch: continue
            g = r["grid"]
            if sch.get("pos"): x, y, h = sch["pos"]; x += ox; y += oy
            else: x, y, h = g["xlines"][0][0] + ox, g["ylines"][-1][1] + oy + int(g["pitch"] * 0.35), int(g["pitch"] * 0.2)
            t = sch["text"]; w = fm.horizontalAdvance(t) + 16; hh = max(20, h + 6)
            col = QColor(200, 240, 60) if sch.get("typ") == "lager" else QColor(170, 170, 170)
            p.setPen(Qt.NoPen); p.setBrush(QColor(20, 20, 20, 225)); p.drawRoundedRect(x, y - 3, w, hh, 6, 6)
            p.setPen(QPen(col, 1.5)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(x, y - 3, w, hh, 6, 6)
            p.setPen(col); p.drawText(x + 8, y - 3 + hh - 6, t)
        if self.res.get("markt"): return          # Schwarzmarkt: links neben der Tasche liegt die Ware – Tafeln und Tasten-Leiste weglassen
        panel_bottom = self._tisch_panel(p, ox, oy) if self.res.get("tisch_panel") and self.res.get("grids") else None
        self._tasten_leiste(p, ox, oy)
        if self.cfg.get("hud") and self.res.get("summary"):
            hb = self._hud(p, ox, oy, panel_bottom)
            if hb and not self.res["summary"].get("tisch") and self.res.get("fehlt_sammlung") is not None:
                self._fehlt_panel(p, hb[0], hb[1] + int(12 * self._anker()[3] / 103), hb[2])


def _focus(w):
    """Fenster ueber dem Spiel anzeigen (ohne simulierte Tastendruecke – nichts geht ans Spiel)."""
    w.setWindowFlag(Qt.WindowStaysOnTopHint, True); w.show(); w.raise_(); w.activateWindow()
    if sys.platform == "win32":
        try: ctypes.windll.user32.SetForegroundWindow(int(w.winId()))
        except Exception: pass


def tray_icon():
    pm = QPixmap(64, 64); pm.fill(Qt.transparent); p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(40, 40, 40)); p.setPen(Qt.NoPen); p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setBrush(QColor(60, 220, 60)); p.drawRoundedRect(12, 12, 18, 18, 4, 4)
    p.setBrush(QColor(235, 60, 60)); p.drawRoundedRect(34, 12, 18, 18, 4, 4)
    p.setBrush(QColor(170, 80, 230)); p.drawRoundedRect(12, 34, 18, 18, 4, 4)
    p.setBrush(QColor(255, 200, 0)); p.drawRoundedRect(34, 34, 18, 18, 4, 4); p.end()
    return QIcon(pm)


def _log_errors():
    import traceback, pathlib
    log = pathlib.Path(__file__).resolve().parent.parent / "data" / "fehler.log"
    def hook(t, v, tb):
        with open(log, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(t, v, tb)) + "\n")
    sys.excepthook = hook
    try:
        import faulthandler
        d = log.parent / "absturz.log"
        if d.exists() and d.stat().st_size > 200_000: d.write_text("")
        _log_errors.datei = open(d, "a", encoding="utf-8"); _log_errors.datei.write(time.strftime("%Y-%m-%d %H:%M:%S Start\n")); _log_errors.datei.flush()
        faulthandler.enable(_log_errors.datei, all_threads=True)      # harte Abstuerze (ohne Python-Fehlermeldung) festhalten
    except Exception: pass
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def main():
    _log_errors()
    app = QApplication(sys.argv); app.setQuitOnLastWindowClosed(False)
    import theme; app.setStyleSheet(theme.QSS)
    lock = threading.Lock(); engine = Engine()
    cfg = appsettings.load()
    cap_rect = list(monitor_lage(cfg.get("monitor", 0))[1])
    appsettings.umstellen(); status = StatusAnzeige(cap_rect); overlay = Overlay(cap_rect, status)
    worker = Worker(engine, lock); worker.result.connect(overlay.set_result)
    from sync import Sync
    engine.sichtbar = lambda: worker.visible
    sync = Sync(engine, lock, log); engine.sync = sync; sync.start()
    overlay.grow = status.grow = engine.grow; status.tick()
    import updater
    updates = updater.Dienst(lambda: appsettings.load().get("auto_update", True), log); engine.updates = updates; updates.start()

    def grow_tick():
        """Jede Sekunde: Countdown neu zeichnen; bei Reife einmal melden (Overlay, Windows-Benachrichtigung, Ton)."""
        status.tick()
        if engine.grow.faellig_melden():
            log("Grow Room: Ernte bereit")
            overlay.notice("🌿  Ernte bereit – ab in den Grow Room!", QColor(200, 240, 60), 5)
            tray.showMessage("RobRun – Grow Room", "Ernte bereit! Die Büsche sind reif.", QSystemTrayIcon.Information, 8000)
            c = appsettings.load()
            if c.get("telegram_ernte", True):
                import tg_nachricht as telegram; telegram.senden(c, f"🌿 Grow Room: Ernte bereit! ({time.strftime('%H:%M')})", log=log)
            if sys.platform == "win32":
                try: import winsound; winsound.MessageBeep(0x40)
                except Exception: pass
        # Sammeltisch: Countdown eines Reiters abgelaufen -> einmal melden
        for pt in engine.packtisch_info():
            key = (pt["tab"], pt["bereit_um"])
            if pt["bereit_um"] and pt["rest"] <= 0 and key not in tisch_gemeldet:
                tisch_gemeldet.add(key)
                if time.time() - pt["bereit_um"] < 120:      # nur frisch abgelaufene, nicht alte beim Start
                    log(f"Sammeltisch {pt['name']}: Aktualisieren möglich")
                    c = appsettings.load()
                    if c.get("telegram_tisch", True):
                        import tg_nachricht as telegram; telegram.senden(c, f"📦 Sammeltisch {pt['name']}: Sammlung kann jetzt aktualisiert werden.", log=log)
        while updates.neues:                                     # Update-Suche hat etwas gemeldet
            z, nr, text = updates.neues.pop(0)
            if z == "bereit": t = f"Update {nr} ist geladen und wird beim nächsten Start eingespielt." + (f"\n{text}" if text else "")
            elif z == "neu_installieren": t = f"Version {nr} braucht eine neue Installation. Anleitung: github.com/{updater.REPO}"
            elif z == "fehler": t = "Update-Suche hat nicht geklappt. Ist das Internet erreichbar?"
            elif z == "gesperrt": t = f"Update {nr} ist auf diesem PC nicht gestartet und wird übersprungen."
            else: t = f"Du hast die neueste Version ({updates.version})."
            tray.showMessage("RobRun-Overlay", t, QSystemTrayIcon.Information, 8000)
            a_upd.setText(f"Update {nr} jetzt einspielen (startet neu)" if z == "bereit" else f"Nach Updates suchen  (Version {updates.version})")
    tisch_gemeldet = set()
    grow_timer = QTimer(); grow_timer.timeout.connect(grow_tick); grow_timer.start(1000)
    if updater.kanal() == "test": log("TESTVERSION")
    tray = QSystemTrayIcon(tray_icon()); tray.setToolTip("RobRun Inventar-Overlay")
    menu = QMenu(); windows = {}

    def open_settings():
        from settings_ui import SettingsWindow
        def applied():
            c = appsettings.load()
            if c.get("monitor", 0) != worker.cfg.get("monitor", 0):      # Monitor umgestellt -> sofort umziehen, kein Neustart noetig
                r = monitor_lage(c.get("monitor", 0))[1]; worker.monitor_wahl = c.get("monitor", 0) or None; worker.neustart = True
                overlay.setGeometry(QRect(*r)); status.schirm = r; status.b = 0; cap_rect[:] = r
                log(f"Monitor umgestellt auf {c.get('monitor', 0)} {r}"); QTimer.singleShot(300, lambda: overlay.test(4))
            worker.cfg = c; overlay.cfg = status.cfg = c; overlay.neu_zeichnen(); status._alt = None; status.tick()
            a_pause.setText(f"Pause  ({c.get('taste_pause','F7')})"); a_dash.setText(f"Bestands-Übersicht (2. Bildschirm) …  ({c.get('taste_bestand','F10')})")
            with lock: engine.reload()
        w = windows.get("s") or SettingsWindow(engine, lock, on_apply=applied); windows["s"] = w
        w.refresh(); w.show(); _focus(w)

    a_set = QAction(f"Einstellungen & Übersicht …  ({cfg.get('taste_menue','F11')})"); a_set.triggered.connect(open_settings)
    a_pause = QAction(f"Pause  ({cfg.get('taste_pause','F7')})"); a_pause.setCheckable(True)
    def set_pause(on):
        worker.paused = on; overlay.paused = status.paused = on; status.tick(); log("Pausiert" if on else "Fortgesetzt")
        tray.setToolTip("RobRun Inventar-Overlay\n" + ("PAUSIERT" if on else "läuft"))
        overlay.notice(f"⏸  Overlay pausiert  ({worker.cfg.get('taste_pause','F7')})" if on else "▶  Overlay läuft wieder",
                       QColor(255, 170, 40) if on else QColor(200, 240, 60))
    a_pause.toggled.connect(set_pause)
    a_scan = QAction("Jetzt scannen"); a_scan.triggered.connect(lambda: setattr(worker, "force", True))
    a_dash = QAction(f"Bestands-Übersicht (2. Bildschirm) …  ({cfg.get('taste_bestand','F10')})"); a_dash.triggered.connect(lambda: open_dash())
    a_icons = QAction("Icons von Metaforge aktualisieren")
    def update_icons(alle=True):
        def job():
            import subprocess
            log("Icons werden aktualisiert ..." if alle else "Fehlende Icons werden geladen ...")
            r = subprocess.run([sys.executable.replace("pythonw", "python"), str(pathlib.Path(__file__).resolve().parent.parent / "download_icons.py")] + (["--alle"] if alle else []),
                               capture_output=True, text=True, creationflags=0x08000000 if sys.platform == "win32" else 0)
            with lock:
                from match import IconDB
                neu = IconDB(); neu.vorwaermen(103.0) if hasattr(neu, "vorwaermen") else None
                engine.db = neu; engine._leeren(gedaechtnis=True)
            log(f"Icons aktualisiert: {r.stdout.count('ok ')} neu geladen, {r.stdout.count('FEHLER')} Fehler")
            worker.status.emit("Icons aktualisiert")
        threading.Thread(target=job, daemon=True).start()
        tray.showMessage("RobRun Inventar-Overlay", "Icons werden von Metaforge neu geladen …", QSystemTrayIcon.Information, 3000)
    a_icons.triggered.connect(lambda: update_icons())
    if any(not (updater.ROOT / "data/icons" / i["icon"]).exists() for i in engine.db.items): QTimer.singleShot(3000, lambda: update_icons(alle=False))   # z. B. neue Items nach einem Update
    a_hilfe = QAction("Es wird nichts angezeigt? Hilfe-Datei erstellen …")
    def hilfe():
        """In 6 s ein Bild + technische Angaben in eine ZIP legen, die man weiterschicken kann."""
        tray.showMessage("RobRun-Overlay – Hilfe-Datei", "Wechsle jetzt ins Spiel und öffne dein Inventar. In 8 Sekunden wird EIN Bild vom Bildschirm gespeichert.", QSystemTrayIcon.Information, 7000)
        def machen():
            import zipfile
            try:
                import mss
                wurzel = pathlib.Path(__file__).resolve().parent.parent; ziel = wurzel / f"Hilfe-Datei_{time.strftime('%Y%m%d-%H%M%S')}.zip"
                cap = worker.cap; info = umgebung.bericht(cap); v = umgebung.vordergrund(); bild = None
                with mss.mss() as s:
                    ms = [m for m in s.monitors[1:]]; m = next((m for m in ms if v and (m["left"], m["top"], m["width"], m["height"]) == tuple(v["monitor"])), ms[0])
                    bild = _np_arr(s.grab(m))
                from oberflaeche import Anker, NORMAL, geo
                A = Anker(); info += [f"Bild: {bild.shape[1]}x{bild.shape[0]}, hellster Punkt {int(bild.max())}", f"Einmessung: {geo(bild.shape)}",
                    "Titel: " + ", ".join(f"{n} {A._wert(bild, n, *p):.2f}" for n, p in NORMAL["titel"].items()) + f", ESC {A.esc_sichtbar(bild)}",
                    f"Einmessen klappt: {A.finde(bild) is not None or A.kalibrieren(bild)} {getattr(A, 'gefunden', '')}",
                    f"Je ein Inventar erkannt: {worker.je_erkannt}, letzte Inventar-Taste vor {time.time() - worker.taste_zeit:.0f} s, ohne Tasten: {worker.ohne_tasten}",
                    f"Fensterschutz: Overlay {getattr(overlay, '_schutz_ok', None)}, Punkt sichtbar {status.isVisible()} {status.geometry().getRect()}"]
                with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
                    z.writestr("bild.jpg", cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 93])[1].tobytes()); z.writestr("info.txt", "\n".join(info))
                    if LOG.exists(): z.writestr("protokoll.txt", "\n".join(LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]))
                    if (LOG.parent / "fehler.log").exists(): z.writestr("fehler.txt", (LOG.parent / "fehler.log").read_text(encoding="utf-8", errors="replace")[-6000:])
                log(f"Hilfe-Datei gespeichert: {ziel.name}"); worker.hinweis.emit(f"Hilfe-Datei gespeichert: {ziel.name} (im Overlay-Ordner). Darin ist ein Bild deines Bildschirms.")
                if sys.platform == "win32": import subprocess; subprocess.Popen(["explorer", "/select,", str(ziel)])
            except Exception as e: log(f"Hilfe-Datei fehlgeschlagen: {e}"); worker.hinweis.emit(f"Hilfe-Datei fehlgeschlagen: {e}")
        QTimer.singleShot(8000, lambda: threading.Thread(target=machen, daemon=True).start())
    a_hilfe.triggered.connect(hilfe)
    a_log = QAction("Log senden …")
    def log_senden():
        from log_ui import LogFenster
        windows.setdefault("log", None)
        if windows["log"] is None: windows["log"] = LogFenster(engine)
        windows["log"].oeffnen(); _focus(windows["log"])
    a_log.triggered.connect(log_senden)
    a_test = QAction("Overlay testen (5 s)"); a_test.triggered.connect(lambda: (log("Overlay-Test"), overlay.test()))
    test = " TEST" if updater.kanal() == "test" else ""; a_upd = QAction(f"Nach Updates suchen  (Version {updates.version}{test})")
    def update_klick():
        if not (updates.stand and updates.stand[0] == "bereit"): updates.jetzt(); return
        import subprocess
        subprocess.Popen([sys.executable, "-E", "-s", str(updater.ROOT / "starter.py"), "--warte", str(os.getpid())], cwd=str(updater.ROOT), close_fds=True)
        quit_app()
    a_upd.triggered.connect(update_klick); engine.update_klick = update_klick
    a_ordner = QAction("Ordner des Overlays öffnen"); a_ordner.triggered.connect(lambda: __import__("subprocess").Popen(["explorer", str(updater.ROOT)]) if sys.platform == "win32" else None)
    a_grow = QAction("Grow-Timer jetzt starten (gerade geerntet)")
    def grow_start():
        engine.grow.start(grund="von Hand"); log("Grow-Timer von Hand gestartet"); status.tick(); sync.jetzt()
        import grow as _g
        overlay.notice(f"🌿  Grow-Timer gestartet – {_g.fmt(max(engine.grow.zyklen()))}", QColor(200, 240, 60), 2.5)
    a_grow.triggered.connect(grow_start)
    a_quit = QAction("Beenden")
    def quit_app():
        log("Beendet"); worker.running = False; worker.wait(2000); tray.hide()
        t = threading.Thread(target=sync.tschuess, daemon=True); t.start(); t.join(4); app.quit()       # letzten Stand noch an das Team geben
    a_quit.triggered.connect(quit_app)
    for a in (a_dash, a_set, a_grow, a_test, a_log, a_hilfe, a_scan, a_icons, a_ordner, a_upd, a_pause): menu.addAction(a)
    menu.addSeparator(); menu.addAction(a_quit)
    tray.setContextMenu(menu); tray.activated.connect(lambda r: open_settings() if r == QSystemTrayIcon.DoubleClick else None)
    tray.show()
    worker.status.connect(lambda m: tray.setToolTip("RobRun Inventar-Overlay\n" + m))
    worker.hinweis.connect(lambda t: tray.showMessage("RobRun Inventar-Overlay", t, QSystemTrayIcon.Information, 12000))
    def umziehen(x):
        nr, r = x; c = appsettings.load(); c["monitor"] = nr; appsettings.save(c); worker.cfg = c
        overlay.setGeometry(QRect(*r)); status.schirm = r; status.b = 0; status._alt = None; status.tick(); overlay.neu_zeichnen()
        cap_rect[:] = r; log(f"Overlay liegt jetzt auf Monitor {nr} {overlay.geometry().getRect()}")
        overlay.notice("✓  Spiel auf diesem Monitor gefunden", secs=3)
    worker.monitor_neu.connect(umziehen)
    worker.menu_request.connect(open_settings)

    def open_dash():
        import traceback
        try:
            from dashboard import Dashboard
            d = windows.get("d") or Dashboard(engine, lock); windows["d"] = d
            if d.isVisible() and not d.isMinimized(): d.close(); log("Bestands-Übersicht geschlossen"); return
            d.show(); d.showNormal(); d.raise_(); d.activateWindow()
            log(f"Bestands-Übersicht geöffnet auf {d.screen().name() if d.screen() else '?'} {d.geometry().getRect()}")
        except Exception as e:
            log(f"FEHLER Bestands-Übersicht: {e}")
            try: open(LOG.parent / "fehler.log", "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
            except Exception: pass
    worker.dash_request.connect(open_dash)
    worker.pause_request.connect(lambda: a_pause.setChecked(not a_pause.isChecked()))

    def diagnose(frame):
        """Problem festhalten: Bild (ohne Overlay), Erkennungsergebnis und Protokoll in data/diagnose/<Zeit>/."""
        import json as _j
        with lock:
            res = engine.last_result
            if frame is None: frame = getattr(engine, "last_raw", None)
            grids = [{k: g[k] for k in ("xlines", "ylines", "cols", "rows", "pitch") if k in g} for g in (engine.grids or [])]
        d = LOG.parent / "diagnose" / time.strftime("%Y%m%d-%H%M%S"); d.mkdir(parents=True, exist_ok=True)
        try:
            if frame is not None: cv2.imwrite(str(d / "bild.png"), frame)
            clean = lambda o: {k: v for k, v in o.items() if not k.startswith("_")} if isinstance(o, dict) else o
            out = {"raster": grids, "ergebnis": [{"container": r.get("container"), "tisch": r.get("tisch"),
                                                  "items": [clean(i) for i in r.get("items", [])]} for r in (res or {}).get("grids", [])],
                   "summary": (res or {}).get("summary")}
            (d / "ergebnis.json").write_text(_j.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            if LOG.exists(): (d / "protokoll.txt").write_text("\n".join(LOG.read_text(encoding="utf-8").splitlines()[-300:]), encoding="utf-8")
            log(f"Diagnose gespeichert: {d.name}")
            overlay.notice(f"📸  Diagnose gespeichert ({d.name})", QColor(120, 200, 255), 2.2)
        except Exception as e:
            log(f"Diagnose fehlgeschlagen: {e}")
    worker.diag_request.connect(lambda: setattr(worker, "want_diag", True))
    worker.diag_ready.connect(diagnose)
    worker.grow_request.connect(grow_start)
    def grow_auto(msg):
        import grow as _g
        status.tick(); sync.jetzt()
        overlay.notice(f"🌿  Ernte erkannt – Timer {_g.fmt(max(engine.grow.zyklen()))}", QColor(200, 240, 60), 3)
    worker.grow_started.connect(grow_auto)

    def open_learn(pos=None):
        from learn_ui import LearnDialog, QuickLearn
        with lock:
            frame, res = engine.last_frame, engine.last_result
        if frame is None or not res: return
        # Item unter der Maus? -> Schnell-Zuordnung direkt an der Maus, sonst Liste aller unbekannten Items
        if pos is not None:
            ox, oy = cap_rect[0], cap_rect[1]; mx, my = pos[0] - ox, pos[1] - oy
            for r in res["grids"]:
                for it in r["items"]:
                    x0, y0, x1, y1 = it["bbox"]
                    if x0 <= mx < x1 and y0 <= my < y1:
                        d = QuickLearn(engine, lock, frame, it, r["grid"]["pitch"], pos); windows["q"] = d; d.show(); _focus(d); return
        d = LearnDialog(engine, lock, frame, res); windows["l"] = d; d.show(); _focus(d)
    worker.learn_request.connect(open_learn)
    worker.start(); log(f"App gestartet (Version {updates.version})")
    def laeuft():
        """20 s ohne Absturz: neue Version gilt als in Ordnung (starter.py nimmt sie sonst zurueck)."""
        u = updater.ROOT / "update"; (u / "probe").unlink(missing_ok=True); neu = u / "neuigkeit.txt"
        if neu.exists():
            tray.showMessage("RobRun-Overlay wurde aktualisiert", neu.read_text(encoding="utf-8"), QSystemTrayIcon.Information, 9000); neu.unlink(missing_ok=True)
    QTimer.singleShot(20000, laeuft)
    QTimer.singleShot(1500, lambda: overlay.test(4))   # beim Start kurz zeigen, dass das Overlay sichtbar ist
    tray.showMessage("RobRun Inventar-Overlay", f"Läuft. Im Spiel „Randloses Fenster“ einstellen und das Inventar öffnen – {cfg.get('taste_menue','F11')} für Einstellungen, {cfg.get('taste_lernen','F8')} für den Lernmodus.",
                     QSystemTrayIcon.Information, 4000)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
