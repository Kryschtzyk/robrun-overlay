"""Bildschirmaufnahme: dxcam (DXGI, schnell) mit Fallback auf mss. Liefert BGR-Bilder.

Wichtig: dxcam und mss nummerieren Monitore unterschiedlich. Massgeblich ist die mss-Nummer (Einstellung "monitor",
1 = Hauptmonitor). Fuer dxcam wird die Ausgabe gesucht, deren Bild genau so gross ist wie dieser Monitor.

dxcam liefert None, wenn es seit der letzten Aufnahme kein neues Bild gab. Ein altes Bild wird hier NIE als aktuelles
ausgegeben (sonst wuerde z. B. ein laengst geschlossenes Inventar noch einmal 'erkannt').
"""
import time
import numpy as np


def _dxcam():
    """dxcam laden und einen Fehler darin beheben (0.3.0): release() ruft bei COM-Objekten von Hand Release() auf, comtypes tut das beim
    Aufraeumen noch einmal. Das passiert bei jedem Wechsel der Ausschnittsgroesse und liess das Programm ab und zu ohne Meldung abstuerzen."""
    import dxcam
    from dxcam.core.dxgi_duplicator import DXGIDuplicator
    from dxcam.core.stagesurf import StageSurface
    if not getattr(StageSurface, "_robrun", False):
        def flaeche_frei(self):
            self.width = self.height = 0; self.interface = None; self.texture = None      # comtypes gibt beides genau einmal frei
        def dup_frei(self):
            if self.duplicator is not None: self.release_frame(); self.duplicator = None
        StageSurface.release = flaeche_frei; DXGIDuplicator.release = dup_frei; StageSurface._robrun = True
    return dxcam


def monitor_lage(monitor=0):
    """-> (Nummer, (links, oben, breite, hoehe)); 0 = automatisch der Hauptmonitor. Oeffnet keine Aufnahme."""
    import mss
    with mss.mss() as s:
        mons = s.monitors
        if monitor < 1 or monitor >= len(mons):            # Hauptmonitor liegt bei 0,0
            monitor = next((i for i in range(1, len(mons)) if (mons[i]["left"], mons[i]["top"]) == (0, 0)), 1)
        m = mons[monitor]
    return monitor, (m["left"], m["top"], m["width"], m["height"])


class Capture:
    def __init__(self, monitor=1):
        import mss
        self.sct = None; self.cam = None; self.info = ""; self.voll = None      # voll: letztes ganzes Bild (Leinwand)
        self.monitor, self.rect = monitor_lage(monitor)
        try:
            dxcam = _dxcam()
            for idx in range(8):
                try: cam = dxcam.create(output_idx=idx, output_color="BGR")
                except Exception: break
                if cam is None: break
                w, h = cam.width, cam.height
                if (w, h) == self.rect[2:]:      # passende Ausgabe gefunden
                    self.cam = cam; self.info = f"dxcam Ausgabe {idx}"; break
                try: cam.release()
                except Exception: pass
        except Exception as e:
            self.info = f"dxcam nicht verfuegbar ({e})"
        if self.cam is None:
            self.sct = mss.mss(); self.info = self.info or "mss"
            if not self.info.startswith("mss"): self.info += ", nutze mss"

    # ---- Grundfunktionen ----
    def _mss(self, box=None):
        import mss
        self.sct = self.sct or mss.mss(); m = self.sct.monitors[self.monitor]; x0, y0, x1, y1 = box or (0, 0, self.rect[2], self.rect[3])
        shot = self.sct.grab({"left": m["left"] + x0, "top": m["top"] + y0, "width": x1 - x0, "height": y1 - y0})
        return np.ascontiguousarray(np.asarray(shot)[..., :3])

    def grab_region(self, box):
        """Nur einen Ausschnitt (x0, y0, x1, y1) holen – deutlich billiger als das ganze Bild. None, wenn kein neues Bild."""
        if self.cam is not None:
            try: return self.cam.grab(region=tuple(box))
            except Exception: return None
        return self._mss(box)

    def grab(self, warten=0.15):
        """Ganzes, aktuelles Bild (beschreibbar). Wartet kurz auf ein neues Bild; kommt keins (stehendes Bild), hilft mss aus."""
        f = None
        if self.cam is not None:
            ende = time.time() + warten
            while f is None:
                try: f = self.cam.grab()
                except Exception: break
                if f is None:
                    if time.time() > ende: break
                    time.sleep(0.003)
        if f is None:
            try: f = self._mss()
            except Exception: return None
        if not f.flags.writeable or not f.flags.c_contiguous: f = np.array(f)
        self.voll = f; return f

    def auffrischen(self, box):
        """Nur den Ausschnitt im letzten ganzen Bild erneuern (Rest bleibt stehen). -> ganzes Bild oder None (nichts Neues)."""
        if self.voll is None: return self.grab()
        c = self.grab_region(box)
        if c is None: return None
        x0, y0, x1, y1 = box; self.voll[y0:y1, x0:x1] = c; return self.voll

    def close(self):
        try:
            if self.cam is not None: self.cam.release()
        except Exception: pass
