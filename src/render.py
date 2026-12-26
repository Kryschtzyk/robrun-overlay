"""Overlay als Bild rendern (fuer Tests ohne Windows und als Vorschau)."""
import cv2
COL = {"behalten": (60, 220, 60), "genug": (0, 165, 255), "weg": (60, 60, 235), "egal": (150, 150, 150), "unbekannt": (0, 230, 255), "warnung": (220, 0, 255), "fehlt": (255, 160, 120)}
SYM = {"fehlt": "fehlt", "warnung": "! behalten", "behalten": "OK", "genug": "genug", "weg": "X", "egal": "", "unbekannt": "?"}

def render(img, result, show_egal=False):
    out = img.copy()
    for r in result["grids"]:
        for it in r["items"]:
            st = it["status"]
            if st == "egal" and not show_egal: continue
            x0, y0, x1, y1 = it["bbox"]; c = COL[st]
            cv2.rectangle(out, (x0 + 2, y0 + 2), (x1 - 2, y1 - 2), c, 5)
            label = it.get("label") or SYM.get(st, "")
            label = label.replace("✓", "OK").replace("✗", "X").replace("⚠", "!")
            cv2.rectangle(out, (x0 + 2, y0 + 2), (x0 + 12 + 11 * len(label), y0 + 26), c, -1)
            cv2.putText(out, label, (x0 + 6, y0 + 21), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    s = result["summary"]
    lines = [f"Wegwerfen/Verkaufen: {s['weg_anzahl']} Stapel  ~${s['weg_wert']:,}".replace(",", "."),
             f"Fuer Sammlungen behalten: {s['behalten']}   schon genug: {s['genug']}   unbekannt: {s['unbekannt']}"]
    if s["sets_komplett"]: lines.append("Abgabebereit: " + ", ".join(s["sets_komplett"]))
    x, y = 40, 260
    cv2.rectangle(out, (x - 10, y - 30), (x + 760, y + 32 * len(lines) - 10), (25, 25, 25), -1)
    for i, l in enumerate(lines):
        cv2.putText(out, l, (x, y + 32 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (240, 240, 240), 2, cv2.LINE_AA)
    return out
