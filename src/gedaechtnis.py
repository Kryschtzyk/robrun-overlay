"""Bildgedaechtnis: sicher erkannte Items sofort wiedererkennen (statt sie jedes Mal gegen alle Icons zu pruefen).

Gemerkt wird das Aussehen im Spiel (24 px je Zelle, ohne Stapelzahl- und Lupen-Ecke). Gemessen an 392 Items:
gleiches Item ~0.98-0.99, verschiedene Items hoechstens 0.935 -> Schwelle 0.97 ist sicher.
Bleibt ueber Neustarts erhalten (data/gedaechtnis.npz)."""
import pathlib, threading
import cv2
import numpy as np

FILE = pathlib.Path(__file__).resolve().parent.parent / "data" / "gedaechtnis.npz"
N, SCHWELLE, JE_ITEM = 24, 0.97, 6


def aussehen(crop, size):
    w, h = size
    a = cv2.resize(crop, (N * w, N * h), interpolation=cv2.INTER_AREA).astype(np.float32)
    m = np.ones((N * h, N * w), bool); m[-int(0.36 * N):, :int(0.36 * N)] = False; m[-int(0.34 * N):, -int(0.64 * N):] = False
    v = a[m]; v -= v.mean(0); n = float(np.sqrt((v * v).sum()))
    return (v / n).reshape(-1) if n > 1 else None


class Gedaechtnis:
    def __init__(self, stand="", datei=FILE):
        self.stand, self.datei = str(stand), pathlib.Path(datei) if datei else None
        self.d = {}; self.lock = threading.Lock(); self.neu = False      # (w, h, farbe) -> [ids, Matrix]
        try:
            z = np.load(self.datei, allow_pickle=False)
            if str(z["stand"]) == self.stand:
                for k in z.files:
                    if k.startswith("m|"):
                        _, w, h, f = k.split("|"); self.d[(int(w), int(h), f)] = [list(z["i" + k[1:]]), z[k].astype(np.float32)]
        except Exception: self.d = {}

    def suchen(self, v, size, farbe):
        """-> (id, wert) oder (None, wert)"""
        e = self.d.get((*size, farbe))
        if v is None or not e: return None, 0.0
        s = e[1] @ v; i = int(s.argmax())
        return (str(e[0][i]) if s[i] >= SCHWELLE else None), float(s[i])

    def merken(self, v, size, farbe, iid):
        if v is None or size[0] * size[1] > 12: return
        with self.lock:
            k = (*size, farbe); e = self.d.get(k)
            if e is None: self.d[k] = [[iid], v[None].copy()]; self.neu = True; return
            idx = [i for i, x in enumerate(e[0]) if x == iid]
            if idx and float((e[1][idx] @ v).max()) >= 0.985: return
            if len(idx) >= JE_ITEM:                                       # aeltestes Aussehen dieses Items ersetzen
                ids = [x for i, x in enumerate(e[0]) if i != idx[0]] + [iid]
                self.d[k] = [ids, np.vstack([np.delete(e[1], idx[0], 0), v[None]])]
            else: self.d[k] = [e[0] + [iid], np.vstack([e[1], v[None]])]
            self.neu = True

    def leeren(self):
        with self.lock: self.d = {}; self.neu = True

    def sichern(self):
        if not self.neu or not self.datei: return
        with self.lock:
            self.neu = False; out = {"stand": np.array(self.stand)}
            for (w, h, f), (ids, m) in self.d.items(): out[f"m|{w}|{h}|{f}"] = m.astype(np.float16); out[f"i|{w}|{h}|{f}"] = np.array(ids)
        try:
            tmp = self.datei.with_suffix(".tmp.npz"); np.savez_compressed(tmp, **out); tmp.replace(self.datei)
        except Exception: pass
