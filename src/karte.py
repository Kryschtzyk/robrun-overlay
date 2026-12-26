"""Kleine Bild-Pruefungen ausserhalb des Inventars – jeweils nur auf winzigen Ausschnitten (spart FPS):
- base_haus(): orangenes Haus-Symbol auf der Minimap -> du bist in deiner Base
- ernte_meldung(): '+N Erntetasche' im Aufnahme-Feed rechts
- ist_karte(): Weltkarte offen (Schriftzug 'BUNDESSTAAT' + lindgruene Server-ID)
Alle Bereiche sind fuer 1440p angegeben und werden mit der Bildhoehe skaliert."""
import pathlib
import cv2
import numpy as np

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
BEREICHE = {"minimap": (465, 40, 780, 305), "feed": (None, 720, None, 1224), "titel": (0, 0, 1100, 173), "hud": None}
_C = {}


def _img(name, flags=cv2.IMREAD_COLOR):
    if name not in _C: _C[name] = cv2.imread(str(ASSETS / name), flags)
    return _C[name]


def bereich(name, W, H):
    """-> (x0, y0, x1, y1) in Bildschirm-Pixeln."""
    if name == "feed": return int(0.66 * W), int(0.5 * H), int(0.85 * W), int(0.85 * H)
    if name == "hud": return 0, int(0.82 * H), int(0.2 * W), int(0.95 * H)
    s = H / 1440; x0, y0, x1, y1 = BEREICHE[name]
    return int(x0 * s), int(y0 * s), min(W, int(x1 * s)), min(H, int(y1 * s))


def spielerfarbe(hud_crop):
    """Farbton (OpenCV-Hue 0..179) des eigenen Punkts links neben deinem Namen unten links (unterster farbiger Punkt).
    Das Haus auf der Minimap hat dieselbe Farbe. -> int oder None."""
    if hud_crop is None or hud_crop.size == 0: return None
    hsv = cv2.cvtColor(hud_crop, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 1] > 120) & (hsv[..., 2] > 140)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    dots = [(i, s) for i, s in enumerate(st) if i and 6 <= s[3] <= 40 and 0.7 <= s[2] / max(1, s[3]) <= 1.4 and s[4] > 0.6 * s[2] * s[3]]
    if not dots: return None
    i, _ = max(dots, key=lambda d: d[1][1])
    h = hsv[..., 0][lab == i].astype(np.float32) * (np.pi / 90)          # Hue ist zirkulaer
    return int(round(np.arctan2(np.sin(h).mean(), np.cos(h).mean()) * 90 / np.pi)) % 180


def _farbmaske(b, hue=None, tol=18):
    """Kraeftige, helle Pixel; mit hue nur in der Naehe deiner Spielerfarbe (Minimap-Symbol weicht leicht vom HUD-Punkt ab)."""
    h = cv2.cvtColor(b, cv2.COLOR_BGR2HSV); m = (h[..., 1] > 130) & (h[..., 2] > 170)
    if hue is not None:
        d = np.abs(h[..., 0].astype(np.int16) - hue); m &= np.minimum(d, 180 - d) <= tol
    return (m * 255).astype(np.uint8)


def base_haus(crop, s, hue=None):
    """Haus-Symbol auf der Minimap – es hat deine Spielerfarbe (Punkt vor deinem Namen). Form-Vergleich."""
    t = _img("base_haus.png")
    if t is None or crop is None: return False
    tm = _farbmaske(t)
    if abs(s - 1) > 0.02: tm = cv2.resize(tm, None, fx=s, fy=s)
    m = _farbmaske(crop, hue)
    if m.shape[0] < tm.shape[0] or m.shape[1] < tm.shape[1] or m.sum() == 0: return False
    return float(cv2.matchTemplate(m, tm, cv2.TM_CCOEFF_NORMED).max()) >= 0.62


def ernte_meldung(crop, s):
    t = _img("ernte_icon.png")
    if t is None or crop is None: return False
    reg = cv2.resize(crop, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    t = cv2.resize(t, None, fx=s * 0.5, fy=s * 0.5, interpolation=cv2.INTER_AREA)
    if reg.shape[0] < t.shape[0] or reg.shape[1] < t.shape[1]: return False
    return float(cv2.matchTemplate(reg, t, cv2.TM_CCOEFF_NORMED).max()) >= 0.8


def ist_karte(crop, s=None):
    """crop: Ausschnitt 'titel' (oder ganzes Bild). ~2 ms."""
    t = _img("karte_bundesstaat.png", cv2.IMREAD_GRAYSCALE)
    if t is None or crop is None: return False
    if s is None:            # ganzes Bild uebergeben
        H, W = crop.shape[:2]; s = H / 1440; x0, y0, x1, y1 = bereich("titel", W, H); crop = crop[y0:y1, x0:x1]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    m = (((hsv[..., 2] > 200) & (hsv[..., 1] < 60)) * 255).astype(np.uint8)
    tt = cv2.resize(t, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if abs(s - 1) > 0.02 else t
    if m.shape[0] < tt.shape[0] or m.shape[1] < tt.shape[1]: return False
    r = cv2.matchTemplate(m, tt, cv2.TM_CCOEFF_NORMED); _, v, _, (x, y) = cv2.minMaxLoc(r)
    if v < 0.6: return False
    z = hsv[y:y + tt.shape[0], x + tt.shape[1]:x + tt.shape[1] + int(140 * s)]
    lime = (z[..., 0] >= 28) & (z[..., 0] <= 45) & (z[..., 1] > 150) & (z[..., 2] > 180)
    return bool(lime.mean() > 0.08)
