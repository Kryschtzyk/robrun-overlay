"""Format der Versionen bis 5: Wer noch nicht aktualisiert hat, sieht den Bedarf und Bestand der anderen weiterhin (und umgekehrt)."""
import base64, json, zlib

MAX_BYTES = 3900
def topic(code): return "robrun-" + code


def packen(d):
    """Eintrag -> kurzer Text. Wird er zu lang, fallen zuerst die Bestaende weg, die kein Freund braucht (kleinste Mengen)."""
    d = dict(d)
    while True:
        t = "RR1:" + base64.b64encode(zlib.compress(json.dumps(d, separators=(",", ":"), ensure_ascii=False).encode(), 9)).decode()
        if len(t) <= MAX_BYTES or not d.get("bestand"): return t
        b = sorted(d["bestand"].items(), key=lambda e: -e[1]); d["bestand"] = dict(b[:int(len(b) * .85)])


def auspacken(t):
    if not t.startswith("RR1:"): return None
    try:
        z = zlib.decompressobj(); d = json.loads(z.decompress(base64.b64decode(t[4:]), 200_000).decode())
        return d if isinstance(d, dict) and isinstance(d.get("name"), str) and isinstance(d.get("wer"), str) else None
    except Exception: return None


def sauber(d):
    """Fremde Daten nur in der erwarteten Form uebernehmen."""
    zahlen = lambda m: {str(k)[:60]: int(v) for k, v in (m if isinstance(m, dict) else {}).items() if isinstance(v, (int, float))}
    sets = [{"name": str(s.get("name", "?"))[:90], "farbe": s.get("farbe") if isinstance(s.get("farbe"), str) else None, "offen": zahlen(s.get("offen"))}
            for s in (d.get("sets") if isinstance(d.get("sets"), list) else [])[:12] if isinstance(s, dict)]
    return {"bedarf": zahlen(d.get("bedarf")), "bestand": zahlen(d.get("bestand")), "sets": sets, "grow": d.get("grow") if isinstance(d.get("grow"), dict) else None}


def eintrag(engine):
    """Eigener Stand im alten Format."""
    rules, st = engine.rules, engine.storage.state["container"]
    need = rules.need()
    have = {}
    for cid, c in st.items():
        if cid == "tasche" or c.get("bestand") or c.get("typ") in ("lager", "fahrzeug"):
            for k, v in c.get("items", {}).items(): have[k] = have.get(k, 0) + v
    sets = []
    for s in rules.counted_sets():
        done = rules.cfg["fortschritt"].get(s["id"], {})
        offen = {e["item"]: e["need"] - done.get(e["item"], 0) for e in s["items"] if e["need"] - done.get(e["item"], 0) > 0}
        if offen:
            nm = lambda i: (engine.catalog.get(i, {}).get("name_de") or engine.catalog.get(i, {}).get("name") or i)
            titel = s.get("name") or (f"${s['reward'] // 1000}k-Sammlung: " if s.get("reward") else "Sammlung: ") + ", ".join(nm(e["item"]) for e in s["items"][:3])
            sets.append({"name": titel[:90], "farbe": s.get("farbe"), "offen": offen})
    bedarf = {k: n - have.get(k, 0) for k, n in need.items() if n - have.get(k, 0) > 0}
    g = engine.grow
    return {"bedarf": bedarf, "bestand": have, "sets": sets, "grow": g.sync_info() if g else None}
