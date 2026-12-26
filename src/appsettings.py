"""App-Einstellungen (data/settings.json)."""
import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
FILE = ROOT / "data/settings.json"
DEFAULTS = {
    "tasten_oeffnen": ["TAB", "E", "F", "I"],     # nach diesen Tasten kurz nach Inventar-Rastern suchen
    "scan_intervall_ms": 150,                       # solange ein Inventar offen ist
    "leerlauf_pruefen": True,                       # alle x ms auch ohne Taste pruefen (z. B. per Maus geoeffnete Lager)
    "leerlauf_intervall_ms": 2000,
    "anzeigen": {"behalten": True, "genug": True, "weg": True, "sammlung": True, "egal": False, "unbekannt": True, "warnung": True, "fehlt": True, "kumpel": True, "tisch": True},
    "vorrat": 1,                                    # ZU VIEL erst, wenn jede Sammlung so oft gefuellt werden kann
    "gruen_max": 10,                                # gruene Items: ZU VIEL erst ab mehr als so vielen Stueck
    "beschriftung": True,
    "hud": True,
    "monitor": 0,                                   # 0 = Hauptmonitor automatisch, sonst Windows-Nummer 1, 2, ...
    "rahmen_breite": 3,
    "taste_menue": "F11",                            # Einstellungen/Uebersicht oeffnen
    "taste_lernen": "F8", "taste_karte": "M", "karten_info": True,
    "taste_bestand": "F10",                         # Bestands-Uebersicht (2. Bildschirm) ein/aus
    "tisch_panel": True,                            # Seitenleiste: was der Sammeltisch noch braucht
    "statuspunkt": True,
    "beutewert": True,                              # Wert pro Feld + Tausch-Vorschlaege beim Pluendern
    "beutewert_lager": False,                       # Preise auch in eigenen Lagern/Autos anzeigen
    "grow_anzeige": True,
    "tasten_leiste": True,                          # Tasten-Leiste unter dem Inventar                           # Grow-Timer unten rechts
    "taste_grow": "",                               # optional: Grow-Timer von Hand starten (leer = keine Taste)                            # Punkt unten rechts: gruen aktiv / orange pausiert
    "taste_diagnose": "F6",                         # Problem festhalten (Bild + Ergebnis fuer die Fehlersuche)
    "taste_pause": "F7",                            # Overlay pausieren / fortsetzen
    "bestand_fenster": None,                        # gemerkte Position/Groesse des Bestands-Fensters                           # Lernmodus (unbekannte Items zuordnen)
    "sync_aktiv": False,                            # Team: gemeinsame Lager (ntfy.sh, gemeinsamer Code)
    "sync_code": "",
    "clan_aktiv": False, "clan_code": "",           # Clan: nur Bedarf und Ueberschuss
    "clan_marken": False,                           # Clan-Bedarf auch im Inventar markieren
    "team_gemeinsam": {},                           # {Kennung: True/False} von Hand festgelegt, sonst automatisch
    "grow_team": True,                              # Ernte eines Mitspielers im gemeinsamen Grow Room startet auch deinen Timer
    "sync_name": "",                                # Name, unter dem der Freund dich sieht (leer = Windows-Benutzername)
    "hehler_bonus_prozent": 50,
    "auto_update": True,                            # neue Versionen von GitHub laden, eingespielt beim naechsten Start
    "menue_deckkraft": 88,
    "aufnahme_schutz": True,
    "cpu_kerne": 0,                                 # 0 = automatisch (2-4 Kerne, nur beim Erkennen neuer Items); Prioritaet bleibt "niedriger als normal"
    "diagnose": True,                               # beim Oeffnen ein Vollbild nach data/letztes_bild.jpg (Fehlersuche)                        # Overlay fuer die eigene Aufnahme unsichtbar machen (bei Problemen aus)                          # Einstellungsfenster halbtransparent ueber dem Spiel                     # Verkaufsbonus beim Hehler (steht im Hehler-Fenster)
}
def load():
    d = json.loads(json.dumps(DEFAULTS))
    if FILE.exists():
        u = json.load(open(FILE, encoding="utf-8"))
        for k, v in u.items():
            if isinstance(v, dict) and isinstance(d.get(k), dict): d[k].update(v)
            else: d[k] = v
    return d
def umstellen():
    """Einmalig: neue Kennzeichnung – jedes Item sagt, ob es gebraucht wird (TISCH / BEHALTEN) oder weg kann (KANN WEG / VERKAUFEN / ZU VIEL)."""
    d = load()
    if d.get("ansicht", 0) >= 3: return
    d["anzeigen"].update(genug=True, weg=True, sammlung=True); d["ansicht"] = 3; save(d)
def save(d): json.dump(d, open(FILE, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
