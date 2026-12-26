"""Bildsprache des Overlays – EINE Stelle fuer Farbe, Symbol und Wort jeder Kennzeichnung (Items, Uebersicht, F10, F11).
Regel: gefuelltes Schild = hier gibt es etwas zu tun, dunkles Schild = Info. Farbe, Symbol und Wort sagen dasselbe (auch bei Farbschwaeche)."""
from PySide6.QtCore import Qt, QRect, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainterPath, QPen, QPolygonF

SCHWARZ, WEISS, DUNKEL = QColor(10, 12, 14), QColor(255, 255, 255), QColor(14, 20, 28, 235)
#            Farbe (Rahmen/Schild)      Schrift             gefuellt  Symbol     Wort          Bedeutung
MARKEN = {
    "nehmen":     (QColor(62, 222, 92),    SCHWARZ,            True,  "pfeil",   "NEHMEN",     "fehlt dem Sammeltisch"),
    "tisch":      (QColor(62, 222, 92),    SCHWARZ,            True,  "haken",   "TISCH",      "braucht der Sammeltisch"),
    "lupe":       (QColor(62, 222, 92),    SCHWARZ,            True,  "lupe",    "TISCH",      "braucht der Sammeltisch"),
    "behalten":   (QColor(120, 185, 255),  QColor(150, 202, 255), False, "merken", "BEHALTEN", "für spätere Sammlungen"),
    "zuviel":     (QColor(255, 168, 30),   SCHWARZ,            True,  "stapel",  "ZU VIEL",    "Überschuss verkaufen"),
    "verkaufen":  (QColor(226, 32, 56),    WEISS,              True,  "dollar",  "VERKAUFEN",  "braucht keine Sammlung"),
    "wegwerfen":  (QColor(108, 114, 122),  WEISS,              True,  "tonne",   "WEGWERFEN",  "kein Nutzen, kaum was wert"),
    "unbekannt":  (QColor(240, 240, 240),  SCHWARZ,            True,  "frage",   "",           "nicht erkannt – F8 zuordnen"),
    "warnung":    (QColor(255, 0, 220),    SCHWARZ,            True,  "achtung", "BEHALTEN!", "nicht verkaufen – für Sammlung"),
    "fehlt":      (QColor(235, 235, 235),  QColor(240, 240, 240), False, "kreis", "FEHLT",     "fehlt noch"),
    "kumpel":     (QColor(172, 128, 255),  SCHWARZ,            True,  "person",  "",           "braucht ein Mitspieler"),
    "egal":       (QColor(150, 150, 150),  QColor(200, 200, 200), False, None,   "",           "Ausrüstung"),
}

def art(it):
    """Welche Kennzeichnung bekommt dieses Item? None = kein Schild."""
    st = it.get("status")
    if it.get("tipp") == "nehmen": return "nehmen"
    if st == "tisch": return "lupe"
    if st == "behalten": return {"tisch": "tisch", "sammlung": "behalten"}.get(it.get("grund"))
    return {"genug": "zuviel", "weg": "verkaufen" if it.get("teuer") else "wegwerfen"}.get(st, st if st in MARKEN else None)

def symbol(p, name, x, y, s, farbe):
    """Kleines gezeichnetes Symbol (kein Emoji – sieht auf jedem PC gleich aus) in einem Quadrat der Groesse s."""
    P = lambda a, b: QPointF(x + a * s, y + b * s)
    stift = QPen(farbe, max(1.4, s * 0.17), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin); p.save(); p.setPen(stift); p.setBrush(Qt.NoBrush)
    if name == "haken": p.drawPolyline(QPolygonF([P(.1, .55), P(.4, .85), P(.92, .2)]))
    elif name == "pfeil":
        p.drawLine(P(.5, .05), P(.5, .62)); p.drawPolyline(QPolygonF([P(.22, .38), P(.5, .66), P(.78, .38)])); p.drawLine(P(.1, .95), P(.9, .95))
    elif name == "lupe": p.drawEllipse(P(.4, .4), s * .32, s * .32); p.drawLine(P(.66, .66), P(.95, .95))
    elif name == "merken":
        p.setPen(Qt.NoPen); p.setBrush(farbe); p.drawPolygon(QPolygonF([P(.2, .02), P(.8, .02), P(.8, .98), P(.5, .7), P(.2, .98)]))
    elif name == "stapel":
        p.setPen(QPen(farbe, max(1.2, s * .13))); p.drawRect(QRectF(P(.3, .05), P(.95, .62))); p.setBrush(farbe); p.drawRect(QRectF(P(.05, .36), P(.68, .95)))
    elif name == "tonne":
        p.setPen(QPen(farbe, max(1.2, s * .13), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(P(.08, .22), P(.92, .22)); p.drawLine(P(.38, .06), P(.62, .06)); p.drawPolyline(QPolygonF([P(.2, .24), P(.27, .96), P(.73, .96), P(.8, .24)]))
        p.drawLine(P(.42, .42), P(.43, .78)); p.drawLine(P(.58, .42), P(.57, .78))
    elif name == "kreis": p.drawEllipse(P(.5, .5), s * .36, s * .36)
    elif name == "person":
        p.setPen(Qt.NoPen); p.setBrush(farbe); p.drawEllipse(P(.5, .27), s * .24, s * .24); w = QPainterPath(P(.05, .98)); w.cubicTo(P(.05, .5), P(.95, .5), P(.95, .98)); p.drawPath(w)
    elif name in ("dollar", "frage", "achtung"):
        f = QFont("Segoe UI"); f.setPixelSize(max(8, int(s * 1.3))); f.setBold(True); p.setFont(f)
        p.drawText(QRectF(x - s * .4, y - s * .4, s * 1.8, s * 1.8), Qt.AlignCenter, {"dollar": "$", "frage": "?", "achtung": "!"}[name])
    p.restore()

def schild(p, x, y, name, text=None, h=18, maxw=None, malen=True):
    """Schild zeichnen -> Breite. Passt es nicht in maxw, faellt erst das Symbol weg, dann wird die Schrift kleiner."""
    farbe, schrift, voll, sym, wort, _ = MARKEN[name]; text = wort if text is None else text
    px = max(9, int(h * 0.66)); pad = max(3, int(h * 0.26)); s = h * 0.52
    def breite(px, mit):
        f = QFont("Bahnschrift"); f.setPixelSize(px); f.setBold(True); fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(text) if text else 0
        return f, int(2 * pad + (s if mit else 0) + (pad * 0.8 if mit and text else 0) + tw + 1)
    mit = bool(sym); f, w = breite(px, mit)
    while maxw and w > maxw and px > 9: px -= 1; f, w = breite(px, mit)
    if maxw and w > maxw and mit and text: mit = False; px = max(9, int(h * 0.66)); f, w = breite(px, mit)
    while maxw and w > maxw and px > 8: px -= 1; f, w = breite(px, mit)
    if not malen: return w
    p.save(); p.setPen(Qt.NoPen if voll else QPen(farbe, 1.2)); p.setBrush(farbe if voll else DUNKEL)
    p.drawRoundedRect(QRectF(x, y, w, h), h * 0.24, h * 0.24); tx = x + pad
    if mit: symbol(p, sym, tx, y + (h - s) / 2, s, schrift); tx += s + pad * 0.8
    p.setFont(f); p.setPen(schrift); p.drawText(QRectF(tx, y, w, h), Qt.AlignLeft | Qt.AlignVCenter, text or ""); p.restore()
    return w

def item(p, box, name, text, k, rahmen=3):
    """Ganzes Item kennzeichnen: Rahmen (Staerke = Dringlichkeit) + Schild oben links; Wertloses wird abgedunkelt."""
    farbe, _, voll, *_ = MARKEN[name]; x, y, w, h = box; p.save(); r = 6 * k
    if name == "wegwerfen":            # wirkt 'ausgegraut' – das Auge springt auf den Rest
        p.setPen(Qt.NoPen); p.setBrush(QColor(8, 9, 11, 115)); p.drawRoundedRect(QRectF(x + 1, y + 1, w - 2, h - 2), r, r)
    st = {"nehmen": rahmen + 2, "warnung": rahmen + 3, "behalten": 1.3, "egal": 1.3, "fehlt": 1.5, "wegwerfen": 1.5}.get(name, rahmen)
    stift = QPen(farbe if name != "behalten" else QColor(120, 185, 255, 130), st)
    if name == "unbekannt": stift.setStyle(Qt.DashLine); stift.setWidthF(2)
    if name != "lupe": p.setPen(stift); p.setBrush(Qt.NoBrush); m = st / 2 + 1; p.drawRoundedRect(QRectF(x + m, y + m, w - 2 * m, h - 2 * m), r, r)
    if text is not None: schild(p, x + 3, y + 3, name, text, max(14, int(21 * k)), w - 6)
    p.restore()
