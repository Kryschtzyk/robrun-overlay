"""Ganzen Screenshot scannen: alle Raster finden, Items je Raster bestimmen und erkennen."""
import sys, time, collections, cv2
from detect import find_grids
from grid import analyze, draw
from match import IconDB

def scan(img, db):
    out = []
    for g in find_grids(img):
        items = analyze(img, g)
        for it in items:
            it["id"], it["kandidaten"] = db.identify(img, it, g["pitch"])
        out.append(dict(grid=g, items=items))
    return out

if __name__ == "__main__":
    db = IconDB(); names = {k: v["item"].get("name_de") or v["item"]["name"] for k, v in db.icons.items()}
    for f in sys.argv[1:]:
        img = cv2.imread(f); db.templates(103.0)  # Vorlagen vorab
        t = time.time(); res = scan(img, db); dt = (time.time() - t) * 1000
        print(f"\n{f.split('/')[-1]}: {len(res)} Raster, {dt:.0f} ms")
        out = img.copy()
        for i, r in enumerate(res):
            g = r["grid"]; print(f"  Raster {i}: {g['cols']}x{g['rows']}")
            for it in r["items"]:
                s, k = it["kandidaten"][0]
                print(f"    {it['cells'][0]} {it['farbe']:5} -> {names[it['id']] if it['id'] else '??? (' + names[k] + f' {s:.2f})'}")
            draw(out, r["items"], label=lambda it: (names[it["id"]][:16] if it["id"] else "?"))
        cv2.imwrite("/tmp/scan_" + f.split("/")[-1], out)
