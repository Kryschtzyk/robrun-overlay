"""Was ist das fuer ein PC? Spiel-Monitor, Vollbild-Art, Skalierung – fuer automatische Anpassung und die Hilfe-Datei.
Es werden nur Windows-Auskuenfte ueber das Vordergrundfenster gelesen (Lage und Titel), nichts im Spiel."""
import ctypes, platform, sys

WIN = sys.platform == "win32"


def vordergrund():
    """-> dict(titel, rect, monitor, deckt) des aktiven Fensters oder None. monitor/rect = (x, y, Breite, Hoehe)."""
    if not WIN: return None
    try:
        from ctypes import wintypes as w
        u = ctypes.windll.user32
        class MI(ctypes.Structure): _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]
        u.GetForegroundWindow.restype = w.HWND; u.MonitorFromWindow.restype = ctypes.c_void_p
        u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]; u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        h = u.GetForegroundWindow()
        if not h: return None
        r = w.RECT(); u.GetWindowRect(w.HWND(h), ctypes.byref(r)); m = MI(); m.cbSize = ctypes.sizeof(MI)
        if not u.GetMonitorInfoW(u.MonitorFromWindow(h, 2), ctypes.byref(m)): return None
        t = ctypes.create_unicode_buffer(200); u.GetWindowTextW(w.HWND(h), t, 200)
        q = m.rcMonitor; mon = (q.left, q.top, q.right - q.left, q.bottom - q.top)
        deckt = r.left <= q.left + 2 and r.top <= q.top + 2 and r.right >= q.right - 2 and r.bottom >= q.bottom - 2
        return dict(titel=t.value, rect=(r.left, r.top, r.right - r.left, r.bottom - r.top), monitor=mon, deckt=deckt)
    except Exception: return None


def exklusiv():
    """Laeuft gerade ein Spiel im exklusiven Vollbild? Dann kann Windows kein Fenster darueber anzeigen."""
    if not WIN: return False
    try:
        z = ctypes.c_int(0); ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(z)); return z.value == 3
    except Exception: return False


def bericht(cap=None):
    """Technische Angaben fuer die Hilfe-Datei (keine persoenlichen Daten ausser dem Titel des aktiven Fensters)."""
    z = [f"System: {platform.platform()}", f"Python: {sys.version.split()[0]}"]
    if WIN:
        try: z.append(f"Skalierung: {ctypes.windll.user32.GetDpiForSystem() / 96:.0%}")
        except Exception: pass
        try: z.append(f"Als Administrator: {bool(ctypes.windll.shell32.IsUserAnAdmin())}")
        except Exception: pass
    try:
        import mss
        with mss.mss() as s: z += [f"Monitor {i}: {m['width']}x{m['height']} bei {m['left']},{m['top']}" for i, m in enumerate(s.monitors) if i]
    except Exception as e: z.append(f"Monitore: {e}")
    if cap: z.append(f"Überwacht: Monitor {cap.monitor} {cap.rect} über {cap.info}")
    z += [f"Aktives Fenster: {vordergrund()}", f"Exklusives Vollbild: {exklusiv()}"]
    return z
