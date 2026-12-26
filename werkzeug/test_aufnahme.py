"""Nur Windows: Wird Grafikspeicher beim Freigeben genau einmal freigegeben? (Fehler in dxcam 0.3.0, behoben in capture._dxcam)"""
import ctypes, gc, os, pathlib, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
import dxcam, capture
from dxcam.core.stagesurf import StageSurface
from dxcam.core.dxgi_duplicator import DXGIDuplicator

def zaehler(adresse, nr):       # nr 1 = AddRef, 2 = Release
    vt = ctypes.cast(ctypes.cast(adresse, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[nr])(adresse)

def rest(cam, was):
    """20 Verweise dazulegen, freigeben: danach muessen genau 20 uebrig sein. Weniger = doppelt freigegeben, mehr = Speicherleck."""
    o = cam._stagesurf if was == "flaeche" else cam._duplicator
    a = ctypes.cast(o.texture if was == "flaeche" else o.duplicator, ctypes.c_void_p).value
    for _ in range(20): zaehler(a, 1)
    o.release(); gc.collect(); n = zaehler(a, 1) - 1
    for _ in range(n): zaehler(a, 2)
    return n

if len(sys.argv) == 3:           # eine Messung je Prozess
    if sys.argv[1] == "neu": capture._dxcam()
    print(rest(dxcam.create(output_idx=0), sys.argv[2])); sys.stdout.flush(); os._exit(0)
messen = lambda art: [int(subprocess.run([sys.executable, __file__, art, w], capture_output=True, text=True).stdout or -1) for w in ("flaeche", "duplikat")]
neu = messen("neu"); print("Original dxcam  (soll 20, 20):", messen("alt")); print("Korrigiert      (soll 20, 20):", neu)
sys.exit(neu != [20, 20])
