"""Erkennung an Screenshots testen (ohne Spiel): python src/test_screenshot.py bild.png ..."""
import sys, pathlib, cv2
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from engine import Engine
from render import render
E = Engine()
for f in sys.argv[1:]:
    img = cv2.imread(f); r = E.process(img)
    print(f"{f}: {len(r['grids'])} Raster, {r['zeit_ms']} ms")
    for g in r["grids"]:
        print(f"  [{g['container']}]")
        for it in g["items"]: print(f"    {it['name']:<34} x{it['count']:<4} {it['status']:<9} {it.get('info','')}")
    out = str(pathlib.Path(f).with_suffix("")) + "_overlay.png"; cv2.imwrite(out, render(img, r)); print("  ->", out)
