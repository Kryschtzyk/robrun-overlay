"""Was Mitspieler miteinander teilen – und wie daraus bei allen derselbe Stand wird.

TEAM (Party, hoechstens 3, gegenseitig Zugriff auf die Lager): Lager und Autos samt Lagerplan, Sammeltisch, Taschen, Grow-Timer, Gelerntes.
CLAN (kein Zugriff auf fremde Lager): nur, was jemand braucht und was er uebrig hat – nie, wo etwas liegt oder wie viel jemand besitzt.

Regeln fuer gemeinsame Lager:
- Jedes Lager hat eine gemeinsame Kennung (gid). Kennen zwei Spieler es schon unabhaengig voneinander, finden sich beide Eintraege ueber den Ort
  auf der Minikarte und den Inhalt; ab dann gelten beide Kennungen (kleinste gewinnt, die andere bleibt als Verweis).
- Es gilt, was zuletzt jemand GESEHEN hat (gemeinsame Uhr). Was gerade auf deinem Bildschirm offen ist, stimmt immer.
- Jeder Schritt laesst sich beliebig oft und in beliebiger Reihenfolge anwenden – am Ende haben alle denselben Stand, auch nach Ausfaellen.
"""
import base64, hashlib, json, secrets, time
import cv2, numpy as np
import place
from storage import name_text, text_name, same_name, same_vehicle

ONLINE = 15 * 60          # so lange gilt jemand nach der letzten Nachricht als online
TASCHE_GILT = 3 * 3600
MONAT = 14 * 86400


# ---------- kompakte Formen fuer die Uebertragung ----------
def ort_packen(m, n=64):
    a = cv2.resize(m["m"], (n, n), interpolation=cv2.INTER_AREA); o = cv2.resize(m["ok"].astype(np.float32), (n, n), interpolation=cv2.INTER_AREA) > 0.6
    g = (np.clip(a / (np.percentile(m["m"], 99.5) or 1), 0, 1) * 255).astype(np.uint8); _, j = cv2.imencode(".jpg", g, [cv2.IMWRITE_JPEG_QUALITY, 30])
    import zlib
    return [base64.b85encode(j.tobytes()).decode(), base64.b85encode(zlib.compress(np.packbits(_ring(n) & ~o).tobytes(), 9)).decode()]

def _ring(n):
    yy, xx = np.mgrid[:n, :n]; d = np.hypot(xx - n / 2, yy - n / 2) * place.MAP_N / n; return (d < place.MAP_N / 2 - 1) & (d > 10)

def ort_auspacken(t, n=64):
    import zlib
    try:
        g = cv2.imdecode(np.frombuffer(base64.b85decode(t[0]), np.uint8), cv2.IMREAD_GRAYSCALE)
        loch = np.unpackbits(np.frombuffer(zlib.decompressobj().decompress(base64.b85decode(t[1]), 4096), np.uint8))[:n * n].reshape(n, n); N = place.MAP_N
        if g is None or g.shape != (n, n): return None
        return {"m": cv2.resize(g.astype(np.float32), (N, N), interpolation=cv2.INTER_CUBIC).clip(0),
                "ok": (_ring(N) & (cv2.resize(loch, (N, N), interpolation=cv2.INTER_NEAREST) == 0)).astype(np.uint8)}
    except Exception: return None

def name_packen(t):
    if not t: return None
    f = lambda x: [round(x["ar"], 3), base64.b85encode(bytes.fromhex(x["bits"])).decode()]; return [f(t)] + ([f(t["tail"])] if t.get("tail") else [])

def name_auspacken(p):
    try:
        f = lambda x: {"ar": float(x[0]), "bits": base64.b85decode(x[1]).hex()}
        out = dict(f(p[0]), **({"tail": f(p[1])} if len(p) > 1 else {})); text_name(out); return out
    except Exception: return None

def gleich(a, b):
    try: return bool(a and b) and same_name(text_name(a), text_name(b))
    except Exception: return False

def plan_packen(z):
    out = {}
    for k, (iid, n) in sorted(z.items()): r, c = k.split(","); out.setdefault(iid, []).extend([int(r), int(c), n])
    return out

def plan_auspacken(p):
    out = {}
    for iid, l in p.items():
        for i in range(0, len(l) - 2, 3): out[f"{l[i]},{l[i + 1]}"] = [iid, l[i + 2]]
    return out

def zahlen(m, grenze=400):
    """Fremde Daten nur in der erwarteten Form uebernehmen: {text: positive ganze Zahl}"""
    return {str(k)[:60]: int(v) for k, v in list((m if isinstance(m, dict) else {}).items())[:grenze] if isinstance(v, (int, float)) and 0 < v < 10 ** 8}

def netto(a, plus, minus):
    """Aenderungen aufaddieren; was sich aufhebt, faellt weg. a = {"p": {...}, "m": {...}}"""
    d = dict(a.get("p") or {})
    for k, v in (a.get("m") or {}).items(): d[k] = d.get(k, 0) - v
    for k, v in plus.items(): d[k] = d.get(k, 0) + v
    for k, v in minus.items(): d[k] = d.get(k, 0) - v
    a["p"] = {k: v for k, v in d.items() if v > 0}; a["m"] = {k: -v for k, v in d.items() if v < 0}; return a


class Team:
    def __init__(self, engine, wer, log, zustand=None):
        z = zustand or {}; self.E, self.S, self.wer, self.log = engine, engine.storage, wer, log
        self.leute = z.get("leute", {})            # kennung -> {name, zeit, ich, bedarf, tasche, tisch, grow, weg}
        self.stand = z.get("stand", {})            # gid -> Pruefsumme des Standes, den das Team kennt
        self.verlauf = z.get("verlauf", []); self.gruft_raus = z.get("gruft_raus", {})
        self._seit = {}; self._gesendet = {}; self._ort_raus = set(z.get("ort_raus", [])); self._antwort = {}; self._bitte = {}; self._spaeter = {}; self._eigene_raus = set()
        self.sparsam = lambda: 1                   # setzt der Sync (Tageskontingent)
        self._status = None; self._status_zeit = 0.0; self._status_neu = None; self._hallo = True; self.post = []; self.neu = False

    def zustand(self): return {"leute": self.leute, "stand": self.stand, "verlauf": self.verlauf[-300:], "gruft_raus": self.gruft_raus, "ort_raus": sorted(self._ort_raus)}

    # ---------- Leute ----------
    def name(self, wer): return "Du" if wer == self.wer else "jemand ohne Overlay" if wer in ("?", "-") else (self.leute.get(wer) or {}).get("name", "?")

    def wer_ist(self, besitzer):
        """Namensbild unter einem Behaelter -> Mitspieler {wer, name}; None = ich selbst oder unbekannt."""
        if not besitzer or gleich(besitzer, self.S.state.get("ich")): return None
        key = besitzer["bits"][:80]; m = self.__dict__.setdefault("_wer_merk", {}); alt = m.get(key); stand = tuple((w, bool(p.get("ich")), p.get("name")) for w, p in self.leute.items())
        if alt and alt[0] == stand: return alt[1]
        r = next(({"wer": w, "name": p["name"]} for w, p in self.leute.items() if gleich(p.get("ich"), besitzer)), None); m[key] = (stand, r); return r

    def gemeinsam(self, wer):
        """Zaehlen seine Lager zum gemeinsamen Bestand? Von Hand festgelegt – sonst automatisch: Er war in deiner Party zu sehen,
        oder ihr habt beide dasselbe Lager geoeffnet."""
        if wer == self.wer: return True
        w = (self.E.cfg.get("team_gemeinsam") or {}).get(wer)
        if w is not None: return bool(w)
        p = self.leute.get(wer)
        if not p or p.get("alt"): return False
        if p.get("party"): return True
        ich = p.get("ich")
        if ich and (any(gleich(t, ich) for t in self.S.state.get("team", [])) or any(same_name(g, text_name(ich)) for g in self.E.gruppe)) or self.gleiche_base(wer):
            p["party"] = True; self.log(f"Team: {p['name']} spielt in deiner Party – eure Lager zählen ab jetzt zusammen"); return True
        return False

    def gleiche_base(self, wer): return any({self.wer, wer} <= set(c.get("kennt") or ()) for c in self.S.state["container"].values())

    def online(self, wer, jetzt): p = self.leute.get(wer) or {}; return jetzt - p.get("zeit", 0) < ONLINE and not p.get("weg")

    def _zaehlt(self, c):
        """Gehoert dieser Behaelter zum gemeinsamen Bestand?"""
        if self.wer in (c.get("kennt") or ()) and c.get("eigen") is True: return True
        if c.get("besitzer") and gleich(c["besitzer"], self.S.state.get("ich")): return True
        b = self.wer_ist(c.get("besitzer")); return any(self.gemeinsam(w) for w in ([b["wer"]] if b else c.get("kennt") or [c.get("von")]) if w)

    def zuordnen(self):
        """Behaelter von Mitspielern: gemeinsam (zaehlt wie ein eigenes) oder nur zur Ansicht."""
        aus = {w for w, v in (self.E.cfg.get("team_gemeinsam") or {}).items() if v is False}
        for cid, c in self.S.state["container"].items():
            b = self.wer_ist(c.get("besitzer")) if aus and c.get("besitzer") else None; nein = bool(b and b["wer"] in aus)
            if not c.get("fern") and c.get("typ") != "team" and not (nein and c.get("typ") in ("lager", "fahrzeug")): continue
            z = not nein and self._zaehlt(c); art = c.get("art") or c.get("typ")
            if z and c.get("typ") == "team": c["typ"] = art; c.pop("art", None); c["bestand"] = True; c["eigen"] = True; self.neu = True
            elif not z and c.get("typ") != "team": c["art"] = c["typ"]; c["typ"] = "team"; c["bestand"] = False; c["eigen"] = None; self.neu = True

    # ---------- Lager -> Nachricht ----------
    def _teilbar(self, cid, c):
        return cid not in ("tasche", self.S.FREMD) and (c.get("typ") in ("lager", "fahrzeug") and (c.get("bestand") or c.get("eigen") is True) or c.get("typ") == "team")

    def _satz(self, cid, c):
        """Alles, was beim Team gleich sein soll (ohne Ort und Zeit)."""
        d = {"g": c["gid"], "a": c.get("auch") or [], "y": "f" if self.S.ist_auto(c) else "l", "i": {k: v for k, v in sorted(c.get("items", {}).items()) if v}, "k": sorted(c.get("kennt") or [])}
        if c.get("zellen"): d["p"] = plan_packen(c["zellen"])
        if c.get("zeilen_gesamt"): d["zg"] = c["zeilen_gesamt"]
        if c.get("name") and not self.S.STANDARDNAME.match(c["name"]): d["n"] = c["name"]
        for a, b in (("nz", "name_zeit"), ("nr", "nr"), ("e", "erst")):
            if c.get(b): d[a] = c[b]
        return d

    @staticmethod
    def _summe(d): return hashlib.md5(json.dumps({k: v for k, v in d.items() if k not in ("t", "v", "o", "b", "vt", "s")}, sort_keys=True).encode()).hexdigest()[:10]

    def _voll(self, cid, c, ort=False):
        d = dict(self._satz(cid, c), t=c["zeit"], v=c.get("von") or self.wer)
        b = self.wer_ist(c.get("besitzer")); ich = c.get("besitzer") and gleich(c["besitzer"], self.S.state.get("ich"))
        if c.get("besitzer"): d["b"] = self.wer if ich else b["wer"] if b else name_packen(c["besitzer"])
        if ort:
            if c.get("vtitel"): d["vt"] = [c["vtitel"]["ar"], base64.b85encode(bytes.fromhex(c["vtitel"]["bits"])).decode()]
            if c.get("sig"): d["s"] = base64.b85encode(bytes.fromhex(c["sig"])).decode()
            if not self.S.ist_auto(c):
                m = self.S.orte(cid)[1]; d["o"] = [ort_packen(x) for x in ([m[0], m[-1]] if len(m) > 1 else m)]
        return d

    def _vorbereiten(self):
        """Neue/aeltere Eintraege mit Kennung, Nummer und Zeit versehen."""
        nr = None
        for cid, c in self.S.state["container"].items():
            if not self._teilbar(cid, c): continue
            if not c.get("zeit"):
                if not c.get("zuletzt"): continue
                try: c["zeit"] = round(time.mktime(time.strptime(c["zuletzt"], "%Y-%m-%d %H:%M")) + self.S.uhr() - time.time(), 1)
                except ValueError: continue
                c.setdefault("von", self.wer)
            if not c.get("gid"): c["gid"] = secrets.token_hex(4); self.neu = True
            if not c.get("erst"): c["erst"] = c["zeit"]
            if not c.get("fern") and c.get("typ") != "team" and self.wer not in (c.get("kennt") or ()): c["kennt"] = sorted({*c.get("kennt", []), self.wer}); self.neu = True
            if c.get("name") and not c.get("name_zeit") and not self.S.STANDARDNAME.match(c["name"]): c["name_zeit"] = 1
            if not c.get("nr"): nr = nr or self.S.nummern(); c["nr"] = nr.get(cid)

    def _offen(self, cid):
        try: return cid in (getattr(self.E, "open_containers", None) or ()) and bool(self.E.sichtbar())
        except Exception: return False

    def faellig(self, jetzt):
        """-> [(schluessel, teil, nach dem Senden ausfuehren), ...] – Wichtigstes zuerst."""
        out = []; C = self.S.state["container"]; self._vorbereiten(); ts = time.time()
        gruft = self.S.state.setdefault("gruft", {})
        for g in [g for g, t in gruft.items() if jetzt - t > MONAT]: del gruft[g]; self.gruft_raus.pop(g, None)
        weg = {g: t for g, t in gruft.items() if self.gruft_raus.get(g) != t}
        if weg: out.append(("X", {"X": weg}, lambda w=weg: self.gruft_raus.update(w)))
        if self._hallo:
            v = {c["gid"]: int(c["zeit"]) for cid, c in C.items() if c.get("gid") and c.get("zeit") and self._teilbar(cid, c)}
            out.append(("H", {"H": {"h": v, "x": gruft}}, lambda: setattr(self, "_hallo", False)))
        for cid, c in C.items():
            if not c.get("gid") or not c.get("zeit") or not self._teilbar(cid, c): continue
            g = c["gid"]; s = self._summe(self._satz(cid, c)); a = self._antwort.get(g)
            if self.stand.get(g) == s:
                self._seit.pop(g, None)
                if not (a and a["ab"] <= ts): continue
            elif not a or a["ab"] > ts:
                alt = self._seit.get(g)                       # erst senden, wenn kurz Ruhe ist (nicht jeden Handgriff beim Umraeumen)
                if not alt or alt[0] != s: alt = self._seit[g] = (s, ts, alt[2] if alt else ts)          # (Stand, seit wann so, erste Aenderung)
                offen = self._offen(cid); ruhig = ts - alt[1]
                if c.get("von") == "?":                       # der andere meldet es selbst
                    if ruhig < (45 if any(self.online(w, jetzt) for w in self.leute) else 1.5): continue
                elif not offen and ruhig < 1.5 or offen and ts - self._gesendet.get(g, 0) < 20 * self.sparsam() or offen and ruhig < 5 and ts - alt[2] < 30: continue      # wird noch umgeraeumt
            ort = g not in self._ort_raus or bool(a)
            def fertig(g=g, s=s, ort=ort): self._gesendet[g] = time.time(); self.stand[g] = s; self._seit.pop(g, None); self._antwort.pop(g, None); self._ort_raus.add(g) if ort else None
            out.append(("L" + g, {"L": self._voll(cid, c, ort)}, fertig))
        if self._bitte:
            b = [g for g, t in self._bitte.items() if ts - t[0] > 3 and t[1] < 3][:20]
            if b: out.append(("F", {"F": b}, lambda b=b: [self._bitte.__setitem__(g, (time.time() + 60, self._bitte[g][1] + 1)) for g in b if g in self._bitte]))
        st, eilig = self._mein_status(jetzt); s = hashlib.md5(json.dumps(st, sort_keys=True).encode()).hexdigest()
        if s != self._status:
            if not self._status_neu or self._status_neu[0] != eilig: self._status_neu = (eilig, ts)
        alt = getattr(self, "_eilig", None) or (None, None); spar = self.sparsam()
        takt = 12 if eilig[0] != alt[0] else 60 * spar if eilig[1] != alt[1] else 150 * spar       # Tisch/Grow sofort, Tasche jede Minute, Rest selten
        lohnt = s != self._status and ts - self._status_neu[1] >= 6 and ts - self._status_zeit >= takt
        if lohnt or ts - self._status_zeit > 720 or s != self._status and any(x[0][0] == "L" for x in out):          # sonst faehrt er mit, wenn ohnehin etwas hinausgeht
            def fertig(s=s, eilig=eilig): self._status = s; self._status_zeit = time.time(); self._eilig = eilig; self._status_neu = None
            out.append(("S", {"S": st}, fertig))
        for p in self.post[:3]: out.append(("P", p, lambda p=p: self.post.remove(p)))
        eigene = {k for c in C.values() for k in c.get("items", {}) if k.startswith("eigen-")} - self._eigene_raus
        if eigene and out:
            m = {k: {x: self.E.catalog[k].get(x) for x in ("name", "farbe", "gruppe", "value")} for k in sorted(eigene)[:25] if k in self.E.catalog}
            if m: out.insert(0, ("E", {"E": m}, lambda m=m: self._eigene_raus.update(m)))
        return out

    def _mein_status(self, jetzt):
        R, E = self.E.rules, self.E; bekannt = {e["item"] for s in R.cfg["sets"] for e in s["items"]}
        tasche = {k: v for k, v in (self.S.state["container"].get("tasche") or {}).get("items", {}).items() if k in bekannt or k == "mini-drill"}
        versatz = self.S.uhr() - time.time(); g = E.grow.d.get("start") if E.grow else None
        st = {"b": bedarf_offen(E), "t": tasche, "ich": name_packen(self.S.state.get("ich")),
              "T": {"o": name_packen(R.cfg.get("tisch_wer")), "r": R.tisch_stand(), "p": {k: int(v + versatz) if v else 0 for k, v in self.S.state.get("packtisch", {}).items() if v is not None}}}
        if g: st["g"] = {"s": int(g + versatz), "z": [int(x) for x in E.grow.zyklen()]}
        return st, (json.dumps([st["T"]["r"], st.get("g", {}).get("s")], sort_keys=True), json.dumps(tasche, sort_keys=True))

    # ---------- Nachricht -> Lager ----------
    def empfangen(self, wer, name, teile, zeit):
        jetzt = self.S.uhr(); neu = wer not in self.leute
        p = self.leute.setdefault(wer, {}); p["name"] = self._eindeutig(wer, name); p["zeit"] = max(p.get("zeit", 0), zeit); p.pop("weg", None); p.pop("alt", None)
        if neu: self.log(f"Team: {p['name']} ist dabei"); self.neu = True
        for t in teile:
            for art, d in (t.items() if isinstance(t, dict) else ()):
                try: getattr(self, "_t_" + art, lambda *a: None)(wer, d, zeit, jetzt)
                except Exception as e: self.log(f"Team: Nachricht von {p['name']} nicht lesbar ({art}: {type(e).__name__} {e})")
        self.zuordnen()

    def _eindeutig(self, wer, name):
        name = str(name or "Spieler")[:24]; andere = {p.get("name") for w, p in self.leute.items() if w != wer}
        return name if name not in andere else f"{name} ({wer[:3]})"

    def _t_B(self, wer, d, zeit, jetzt): self.leute[wer]["weg"] = True

    def _t_S(self, wer, d, zeit, jetzt):
        p = self.leute[wer]
        if zeit < p.get("s_zeit", 0): return
        p["s_zeit"] = zeit; T = d.get("T") or {}
        p["bedarf"] = {str(k)[:60]: [int(v[0]), int(v[1])] for k, v in list((d.get("b") or {}).items())[:80]}
        p["tasche"] = zahlen(d.get("t"), 60); ich = name_auspacken(d.get("ich")) if d.get("ich") else None
        if ich and not gleich(ich, p.get("ich")): p["ich"] = ich; self.neu = True
        g = d.get("g"); p["grow"] = {"s": int(g["s"]), "z": [max(60, int(x)) for x in g["z"][:12]]} if isinstance(g, dict) and g.get("z") else None
        r = {str(k): {"z": float(v["z"]), "f": str(v.get("f"))[:10], "i": [[str(a)[:60], int(b), int(c)] for a, b, c in v["i"][:8]]} for k, v in (T.get("r") or {}).items() if str(k) in "0123"}
        p["tisch"] = {"o": name_auspacken(T["o"]) if T.get("o") else None, "r": r, "p": {str(k): int(v) for k, v in (T.get("p") or {}).items() if str(k) in "0123"}}
        self._tisch(wer, p, jetzt); self.neu = True

    def gleicher_tisch(self, wer):
        t = (self.leute.get(wer) or {}).get("tisch") or {}; o, m = t.get("o"), self.E.rules.cfg.get("tisch_wer")
        return bool(o and m and gleich(o, m))

    def _tisch(self, wer, p, jetzt):
        """Derselbe Sammeltisch (gleicher Name darunter)? Dann gilt fuer alle der neueste Stand. Wer noch keinen kennt, uebernimmt den der Party."""
        t, R = p["tisch"], self.E.rules
        if not t["r"] or not t["o"]: return
        if not R.cfg.get("tisch_wer"):
            if R.cfg.get("tisch") or not self.gemeinsam(wer): return
            R.cfg["tisch_wer"] = t["o"]
        if not self.gleicher_tisch(wer): return
        jetzt = max(jetzt, 0); r = {k: v for k, v in t["r"].items() if v["z"] <= jetzt + 120}
        n = R.tisch_uebernehmen(r); versatz = self.S.uhr() - time.time(); pt = self.S.state.setdefault("packtisch", {})
        for k, z in t["p"].items():
            if k in r and r[k]["z"] >= R.cfg.get("tisch_zeit", {}).get(k, 0) and (pt.get(k) or 0) < z - versatz - 5: pt[k] = z - versatz
        if n: self.E._last_table = None; self.E.state_nr += 1; self.log(f"Team: Sammeltisch von {p['name']} übernommen ({n} Reiter)")

    def _finden(self, d):
        """Lokale Eintraege mit einer dieser Kennungen."""
        g = {d["g"], *(d.get("a") or [])}
        return [cid for cid, c in self.S.state["container"].items() if g & {c.get("gid"), *c.get("auch", [])}]

    def _gleiches(self, wer, d, orte, besitzer):
        """Kenne ich dieses Lager schon unter eigener Kennung? Nur bei klarem Beleg – sonst bleibt es ein eigener Eintrag."""
        C = self.S.state["container"]; auto = d["y"] == "f"; best = (0.0, None)
        kand = [k for k, c in C.items() if self._teilbar(k, c) and self.S.ist_auto(c) == auto and wer not in (c.get("kennt") or ()) and not (c.get("besitzer") and besitzer and not gleich(c["besitzer"], besitzer))]
        if auto:
            for k in kand:
                if besitzer and C[k].get("besitzer") and d.get("_vt") and same_vehicle(d["_vt"], C[k].get("vtitel")) >= 0.85: return k
            return None
        karte = {}
        for m in orte:
            for k, v in self.S.karten_vergleich(m, kand).items(): karte[k] = max(karte.get(k, -1), v)
        for k in kand:
            a, b = d["i"], C[k].get("items") or {}; sim = self.S.similarity(a, b); arten = min(len(a), len(b)); v = karte.get(k)
            if sim is None: continue
            if v is None: ok = sim >= 0.8 and arten >= 5                                   # Ort unbekannt: nur bei fast gleichem, reichhaltigem Inhalt
            elif v < self.S.KARTE_GLEICH: ok = False
            else:
                w = min((x for x in (place.drehung(m, self.S.orte(k)[1], self.S.KARTE_GLEICH) for m in orte) if x is not None), default=99)
                ok = sim >= 0.75 and arten >= 2 or sim >= 0.5 and arten >= 3 or sim >= 0.35 and arten >= 3 and w <= 15
            if ok and sim + (v or 0) > best[0]: best = (sim + (v or 0), k)
        return best[1]

    def _t_L(self, wer, d, zeit, jetzt):
        d = dict(d); d["i"] = zahlen(d.get("i")); d["t"] = min(float(d["t"]), jetzt + 5); d["y"] = "f" if d.get("y") == "f" else "l"; d["a"] = [str(x)[:16] for x in (d.get("a") or [])[:20]]; d["g"] = str(d["g"])[:16]
        S, C = self.S, self.S.state["container"]; plan = plan_auspacken(d["p"]) if isinstance(d.get("p"), dict) else {}
        plan = {k: [str(v[0])[:60], int(v[1])] for k, v in list(plan.items())[:600]}
        gruft = S.state.setdefault("gruft", {}); tot = max((gruft.get(g, 0) for g in [d["g"], *d["a"]]), default=0)
        if tot >= d["t"]: return
        for g in [d["g"], *d["a"]]: gruft.pop(g, None); self._bitte.pop(g, None)
        b = d.get("b"); besitzer = (S.state.get("ich") if b == self.wer else (self.leute.get(b) or {}).get("ich")) if isinstance(b, str) else name_auspacken(b) if b else None
        if d.get("vt"):
            try: d["_vt"] = {"ar": float(d["vt"][0]), "bits": base64.b85decode(d["vt"][1]).hex()}
            except Exception: pass
        orte = [m for m in (ort_auspacken(x) for x in (d.get("o") or [])[:3]) if m]
        da = self._finden(d)
        if not da:
            k = self._gleiches(wer, d, orte, besitzer)
            if k: da = [k]; self.log(f"Team: {S.anzeige(k)} ist dasselbe Lager wie bei {self.name(wer)}")
        if not da:
            n = 1 + sum(1 for k in C if k != "tasche")
            while f"behaelter-{n}" in C: n += 1
            cid = f"behaelter-{n}"; art = "fahrzeug" if d["y"] == "f" else "lager"
            C[cid] = {"name": f"{'Fahrzeug' if art == 'fahrzeug' else 'Behälter'} {n}", "sig": "", "typ": "team", "art": art, "bestand": False, "eigen": None, "items": {}, "zuletzt": None, "fern": True, "zeit": 0}
            if not orte and art == "lager": self._bitte.setdefault(d["g"], (time.time(), 0))      # Ort fehlt: nachfragen, damit wir es beim Oeffnen wiedererkennen
            neu = True
        else:
            cid = da[0]; neu = False
            for k in da[1:]:                    # bei uns doppelt gefuehrt, im Team aber eins
                a, x = (cid, k) if max(C[cid].get("zeit", 0), C[cid].get("gesehen", 0)) >= max(C[k].get("zeit", 0), C[k].get("gesehen", 0)) else (k, cid)
                S._verweis(C[a], C[x]); C[a]["typ"], C[a]["eigen"], C[a]["bestand"] = (C[x]["typ"], C[x]["eigen"], C[x]["bestand"]) if C[a].get("typ") == "team" else (C[a]["typ"], C[a]["eigen"], C[a]["bestand"])
                if not C[x].get("fern"): C[a].pop("fern", None)
                del C[x]; S.drop_ort(x); cid = a
        c = C[cid]
        S._verweis(c, {"gid": d["g"], "auch": d["a"], "erst": float(d["e"]) if d.get("e") else None, "nr": int(d["nr"]) if d.get("nr") else None, "kennt": [str(x)[:16] for x in (d.get("k") or [])[:6]], "besitzer": besitzer})
        if besitzer and not c.get("besitzer"): c["besitzer"] = besitzer
        if d.get("n") and (d.get("nz", 1), d["n"]) > (c.get("name_zeit", 0), c.get("name") or "") : c["name"] = str(d["n"])[:40]; c["name_zeit"] = d.get("nz", 1)
        if d.get("_vt") and not c.get("vtitel"): c["vtitel"] = d["_vt"]
        if d.get("s") and not c.get("sig"):
            try: c["sig"] = base64.b85decode(d["s"]).hex()
            except Exception: pass
        for m in orte: S.add_ort(cid, None, m)
        offen = self._offen(cid)
        if offen and not c.get("zeilen_gesamt"): c["gesehen"] = round(jetzt, 1)                   # steht gerade vor mir: mein Bildschirm hat recht
        if offen and c.get("zeilen_gesamt") and d["t"] > c.get("zeit", 0): self._spaeter[d["g"]] = (wer, d, zeit); return      # nur ein Teil sichtbar -> nach dem Schliessen
        if c.get("von") in ("?", "-") and d.get("v") not in (None, "?", "-") and c.get("items") == d["i"] and (c["von"] == "?" or d["t"] <= c.get("zeit", 0)):         # jetzt wissen wir, wer es war
            unklar, c["von"] = c["von"], str(d["v"])[:16]
            for e in self.verlauf[-20:]:
                if e["w"] == unklar and abs(e["z"] - d["t"]) < 120 and e["g"] in (c["gid"], *c.get("auch", [])): e["w"], e["n"] = c["von"], self.name(c["von"])
        meins = max(c.get("zeit", 0), c.get("gesehen", 0)); anders = c.get("items") != d["i"] or bool(plan) and (c.get("zellen") or {}) != plan
        if (d["t"], str(d.get("v"))) > (c.get("zeit", 0), str(c.get("von"))) and d["t"] <= meins and anders: c["zeit"] = c["gesehen"]; c["von"] = c.get("von") or self.wer      # veraltet: ich habe es spaeter gesehen
        elif d["t"] > meins or (d["t"], str(d.get("v"))) > (meins, str(c.get("von"))):
            alt = c.get("items") or {}; dif = {k: d["i"].get(k, 0) - alt.get(k, 0) for k in {*alt, *d["i"]}}
            plus, minus = {k: v for k, v in dif.items() if v > 0}, {k: -v for k, v in dif.items() if v < 0}; von = str(d.get("v") or wer)[:16]
            if (plus or minus) and not neu and c.get("zeit"):
                self._buchen(d["t"], von, cid, plus, minus)
                if self.wer in (c.get("kennt") or ()) and von != self.wer:
                    n = netto(c.get("neu") or {}, plus, minus); n["von"], n["z"] = von, d["t"]; c["neu"] = n
                    if not n["p"] and not n["m"]: c.pop("neu")
            if von in ("?", "-") and not (plus or minus): von = c.get("von") or von
            c["items"], c["zeit"], c["von"] = d["i"], d["t"], von; c["zuletzt"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(d["t"] - S.uhr() + time.time()))
            if plan: c["zellen"] = plan
            else: c.pop("zellen", None)
            if d.get("zg"): c["zeilen_gesamt"] = int(d["zg"])
            if plus or minus or neu: self.E.state_nr += 1
        for g in {c["gid"], *c.get("auch", [])}:
            if g != c["gid"]: self.stand.pop(g, None)
            if g in self._antwort and d["t"] >= c.get("zeit", 0) and orte: self._antwort.pop(g)       # hat schon jemand beantwortet
        self.stand[c["gid"]] = self._summe(d); self.neu = True; self.E.dirty = True
        if d.get("v") == "?" and c.get("von") == self.wer: self.stand.pop(c["gid"])            # er weiss nicht, wer es war: ich -> melden

    def _t_X(self, wer, d, zeit, jetzt):
        C = self.S.state["container"]; gruft = self.S.state.setdefault("gruft", {})
        for g, t in list(d.items())[:300]:
            g, t = str(g)[:16], min(float(t), jetzt + 5)
            if gruft.get(g, 0) >= t: continue
            da = [k for k, c in C.items() if g in {c.get("gid"), *c.get("auch", [])}]
            neuer = [k for k in da if max(C[k].get("zeit", 0), C[k].get("gesehen", 0)) > t or self._offen(k)]
            if neuer:                              # danach noch gesehen -> meins zaehlt, mit neuer Zeit erneut schicken
                for k in neuer: C[k]["zeit"] = max(C[k].get("zeit", 0), C[k].get("gesehen", 0), t + 0.1); self.stand.pop(C[k]["gid"], None)
                continue
            for k in da: self.log(f"Team: {self.S.anzeige(k)} wurde von {self.name(wer)} gelöscht"); C.pop(k); self.S.drop_ort(k)
            gruft[g] = t; self.gruft_raus[g] = t; self.neu = True; self.E.dirty = True

    def _t_H(self, wer, d, zeit, jetzt):
        """Jemand kommt (wieder) dazu und nennt, was er kennt -> fehlendes nachliefern. Damit nicht alle antworten, wartet jeder nach Rang."""
        if jetzt - zeit > 300: return                          # alte Anfrage aus dem Zwischenspeicher
        self._t_X(wer, d.get("x") or {}, zeit, jetzt); h = d.get("h") or {}
        rang = sorted([self.wer] + [w for w in self.leute if w != wer and self.online(w, jetzt) and not self.leute[w].get("alt")]).index(self.wer)
        for cid, c in self.S.state["container"].items():
            if not c.get("gid") or not c.get("zeit") or not self._teilbar(cid, c): continue
            t = max((float(h.get(g, 0)) for g in {c["gid"], *c.get("auch", [])}), default=0)
            if int(c["zeit"]) > t: self._antwort[c["gid"]] = {"ab": time.time() + 1 + 8 * rang}
        self._status_zeit = min(self._status_zeit, time.time() - 715 + 2 * rang)       # auch den eigenen Status bald schicken
        if d.get("x") is not None and set(self.S.state.get("gruft", {})) - set(d["x"]): self.gruft_raus.clear()

    def _t_F(self, wer, d, zeit, jetzt):
        if jetzt - zeit > 300: return
        alle = {g: c["gid"] for c in self.S.state["container"].values() if c.get("gid") for g in {c["gid"], *c.get("auch", [])}}
        for g in d[:40]:
            if g in alle: self._antwort[alle[g]] = {"ab": time.time() + 1 + 8 * (sorted([self.wer, *(w for w in self.leute if w != wer)]).index(self.wer))}

    def _t_E(self, wer, d, zeit, jetzt):
        for k, m in list(d.items())[:40]:
            if not str(k).startswith("eigen-") or k in self.E.catalog or not isinstance(m, dict) or not m.get("name"): continue
            from learn import add_custom, load_custom
            iid = add_custom(str(m["name"])[:40], m.get("farbe") if m.get("farbe") in ("grau", "gruen", "lila", "gold", "rot") else "grau", str(m.get("gruppe") or "Valuables")[:30], int(m.get("value") or 0), iid=str(k)[:60])
            for c in load_custom():
                if c["id"] == iid: self.E.catalog[iid] = c; self.E.values[iid] = c.get("value") or 0

    def _t_G(self, wer, d, zeit, jetzt):
        """Von einem Mitspieler gelerntes Item (F8) uebernehmen – eigene Zuordnungen haben Vorrang."""
        iid = str(d["id"])[:60]; g = tuple(int(x) for x in d["s"][:2])
        if iid not in self.E.catalog or not all(1 <= x <= 5 for x in g): return
        bild = cv2.imdecode(np.frombuffer(base64.b85decode(d["b"]), np.uint8), cv2.IMREAD_COLOR)
        if bild is None or bild.shape[0] > 700 or bild.shape[1] > 700: return
        _, w, best = self.E.learned.match_ex(bild, g)
        if best and w >= 0.95: return                            # kenne ich schon (oder habe es selbst anders zugeordnet)
        self.E.learned.add(bild, g, iid); self.E._leeren(gedaechtnis=True); self.log(f"Team: {self.name(wer)} hat {self.E._name(iid)} zugeordnet – übernommen")

    def gelernt(self, bild, groesse, iid):
        w, h = 64 * groesse[0], 64 * groesse[1]; k = cv2.resize(bild, (w, h), interpolation=cv2.INTER_AREA)
        for q in (85, 70, 50, 30):
            b = cv2.imencode(".jpg", k, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()
            if len(b) < 2300: self.post.append({"G": {"id": iid, "s": list(groesse), "b": base64.b85encode(b).decode()}}); return True
        return False

    # ---------- regelmaessig ----------
    def _buchen(self, z, wer, cid, plus, minus):
        """Eintrag im Team-Verlauf; Handgriffe derselben Person am selben Lager werden zusammengefasst."""
        c = self.S.state["container"].get(cid) or {}; g = c.get("gid") or cid
        for e in reversed(self.verlauf[-12:]):
            if e["w"] == wer and e["g"] == g and z - e["z"] < 180:
                netto(e, plus, minus); e["z"] = max(e["z"], z); e["o"] = self.S.anzeige(cid)
                if not e["p"] and not e["m"]: self.verlauf.remove(e)
                return
        self.verlauf.append(netto({"z": z, "w": wer, "n": self.name(wer), "g": g, "o": self.S.anzeige(cid)}, plus, minus)); del self.verlauf[:-300]

    def takt(self, jetzt):
        """Alle ~2 s: eigene Aenderungen ins Protokoll, Aufgeschobenes nachholen, Taschen und Bedarf der Mitspieler bereitstellen."""
        for z, cid, plus, minus, von in self.S.aenderungen: self._buchen(z, von, cid, plus, minus)
        self.S.aenderungen.clear()
        for g, (wer, d, zeit) in list(self._spaeter.items()):
            da = self._finden(d)
            if not da or not self._offen(da[0]): del self._spaeter[g]; self._t_L(wer, d, zeit, jetzt)
        self.leute = {w: p for w, p in self.leute.items() if jetzt - p.get("zeit", 0) < MONAT}
        self.zuordnen()
        t = {p["name"]: p["tasche"] for w, p in self.leute.items() if p.get("tasche") and jetzt - p.get("s_zeit", 0) < TASCHE_GILT and self.gemeinsam(w)}
        if t != self.S.team_taschen: self.S.team_taschen = t; self.E.state_nr += 1
        self._grow(jetzt)

    def _grow(self, jetzt):
        """Gemeinsamer Grow Room (ihr oeffnet dieselben Lager): Hat ein Mitspieler geerntet, laeuft der Timer auch bei dir an.
        Ein laufender Timer wird nie verstellt."""
        G = self.E.grow; st = G.status()
        if not self.E.cfg.get("grow_team", True) or st is not None and not st["bereit"]: return
        versatz = self.S.uhr() - time.time(); mein = max(G.d.get("start") or 0, G.d.get("gestoppt") or 0, G.d.get("team_start") or 0)
        for w, p in self.leute.items():
            g = p.get("grow")
            if not g or not self.gleiche_base(w): continue
            s = g["s"] - versatz
            if s > mein + 90 and time.time() - s < max(g["z"]): G.vom_team(s, g["z"], p["name"]); self.log(f"Team: {p['name']} hat geerntet – Grow-Timer übernommen"); return


def bedarf_offen(E):
    """{item: [Stueck, wie viele Sorten der Sammlung noch fehlen]} – was am Tisch gebraucht wird und nirgends im gemeinsamen Bestand liegt."""
    wo = E.wo_liegt(); hat = {k: sum(t[0] for t in v) for k, v in wo.items()}; out = {}
    for s in E.rules.counted_sets():
        done = E.rules.cfg["fortschritt"].get(s["id"], {}); offen = {}
        for e in s["items"]:
            rest = e["need"] - done.get(e["item"], 0)
            if rest <= 0 or e["item"].startswith("unbekannt:"): continue
            da = min(rest, hat.get(e["item"], 0)); hat[e["item"]] = hat.get(e["item"], 0) - da
            if rest - da > 0: offen[e["item"]] = rest - da
        for k, n in offen.items(): a = out.get(k); out[k] = [n + (a[0] if a else 0), min(len(offen), a[1] if a else 99)]
    return out


class Clan:
    """Nur Bedarf und Ueberschuss. Kein Ort, keine Lager, keine Gesamtwerte."""
    def __init__(self, engine, wer, log, zustand=None):
        self.E, self.wer, self.log = engine, wer, log; z = zustand or {}; self.leute = z.get("leute", {}); self._raus = z.get("raus"); self._zeit = z.get("zeit", 0.0); self.neu = False

    def zustand(self): return {"leute": self.leute, "raus": self._raus, "zeit": self._zeit}

    def erneut(self): self._zeit = min(self._zeit, time.time() - 1795)          # in ein paar Sekunden noch einmal schicken

    def faellig(self, jetzt):
        u = {k: min(n, 10) for k, (n, _, art) in self.E.kann_weg().items() if art == "zu"}
        st = {"b": bedarf_offen(self.E), "u": dict(sorted(u.items(), key=lambda e: -self.E.values.get(e[0], 0))[:60])}
        s = hashlib.md5(json.dumps(st, sort_keys=True).encode()).hexdigest(); ts = time.time()
        if ts - self._zeit > 1800 or s != self._raus and ts - self._zeit > 420:
            def fertig(): self._raus = s; self._zeit = time.time()
            return [("C", {"C": st}, fertig)]
        return []

    def empfangen(self, wer, name, teile, zeit):
        for t in teile:
            d = t.get("C") if isinstance(t, dict) else None
            if isinstance(t, dict) and "B" in t and wer in self.leute: self.leute[wer]["weg"] = True; self.neu = True
            if not isinstance(d, dict) or zeit < (self.leute.get(wer) or {}).get("zeit", 0): continue
            self.leute[wer] = {"name": str(name or "Spieler")[:24], "zeit": zeit, "uebrig": zahlen(d.get("u"), 80),
                               "bedarf": {str(k)[:60]: [int(v[0]), int(v[1])] for k, v in list((d.get("b") or {}).items())[:80]}}; self.neu = True

    def takt(self, jetzt): self.leute = {w: p for w, p in self.leute.items() if jetzt - p.get("zeit", 0) < 2 * 86400}
    def online(self, wer, jetzt): p = self.leute.get(wer) or {}; return jetzt - p.get("zeit", 0) < 2700 and not p.get("weg")
