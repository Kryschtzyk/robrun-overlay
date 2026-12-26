"""Laedt die Item-Icons aus data/items.json nach data/icons/.
   python download_icons.py          -> nur fehlende
   python download_icons.py --alle   -> alle neu (nach einem Spiel-Update mit neuen Bildern)"""
import json, pathlib, urllib.request, time, sys
base = pathlib.Path(__file__).parent / "data"
out = base / "icons"; out.mkdir(parents=True, exist_ok=True)
alle = "--alle" in sys.argv
items = json.load(open(base / "items.json", encoding="utf-8"))["items"]
seen = set()
for it in items:
    if it["icon"] in seen: continue
    seen.add(it["icon"]); dst = out / it["icon"]
    if dst.exists() and not alle: continue
    req = urllib.request.Request(it["icon_url"] + (f"?v={int(time.time())}" if alle else ""), headers={"User-Agent": "robrun-overlay/0.1", "Cache-Control": "no-cache"})
    try:
        data = urllib.request.urlopen(req, timeout=15).read()
        if not dst.exists() or dst.read_bytes() != data: dst.write_bytes(data); print("ok ", it["icon"])
    except Exception as e:
        print("FEHLER", it["icon"], e)
    time.sleep(0.05)  # Server schonen
