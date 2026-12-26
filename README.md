# RobRun-Overlay

Inoffizielles Helfer-Overlay für **ROB RUN** (Windows 10/11). Sobald du dein Inventar öffnest, steht an jedem Item, was du damit machen kannst:

| Schild | Bedeutung |
|---|---|
| 🟩 **NEHMEN / TISCH** | braucht der Sammeltisch gerade |
| 🟦 **BEHALTEN** | für spätere Sammlungen |
| 🟪 **FÜR MAX** | braucht ein Mitspieler, du nicht |
| 🟧 **5 ZU VIEL** | 5 Stück davon kannst du verkaufen |
| 🟥 **VERKAUFEN** | braucht keine Sammlung, bringt Geld |
| ⬜ **WEGWERFEN** | kaum etwas wert |

Dazu: Wert der Tasche, fehlende Items, Bestand aller Lager, Bohrer-Anzahl an Schlüsseln, Grow-Timer, gemeinsame Lager im Team und Tausch im Clan.

## Installieren

**PowerShell** öffnen (Startmenü → „PowerShell“ tippen), diese Zeile einfügen und Enter drücken:

```powershell
irm https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/main/install.ps1 | iex
```

- Keine Administratorrechte nötig, Python muss nicht installiert sein. Es werden etwa 150 MB geladen.
- Danach liegt **RobRun-Overlay** auf dem Desktop.
- Lager und Einstellungen aus einer früheren ZIP-Version werden übernommen.
- Funktioniert etwas nicht mehr: dieselbe Zeile noch einmal ausführen. Deine Daten bleiben erhalten.

So eine Zeile lädt ein Programm aus dem Internet und startet es. Mach das nur, wenn du der Quelle vertraust. Was sie tut, steht lesbar in [`install.ps1`](install.ps1).

## Updates

Kommen von selbst: Das Overlay sucht beim Start und alle 3 Stunden nach einer neuen Version und spielt sie beim nächsten Start ein.
Startet eine neue Version nicht, läuft automatisch die vorherige weiter. Jedes Update ist signiert und wird vor dem Einspielen geprüft.
Welche Version läuft, steht in **F11** unten links, dort lässt sich auch von Hand suchen. Abschalten: **F11 → Allgemein**.

## Benutzen

1. Im Spiel **Randloses Fenster** einstellen (nicht „Vollbild“).
2. Inventar mit **Tab** öffnen: die Schilder erscheinen.
3. Sammeltisch öffnen und jeden Reiter einmal anklicken, danach jedes eigene Lager einmal öffnen.

| Taste | Funktion |
|---|---|
| **F6** | Problem festhalten |
| **F7** | Pause |
| **F8** | Item zuordnen, wenn es falsch oder „?“ ist |
| **F10** | Bestand aller Lager |
| **F11** | Einstellungen |

Mehr dazu in der [Kurzanleitung](ANLEITUNG.txt).

## Zusammen spielen

Unter **F11 → Team & Clan**. Einer klickt „Neuer Code“ und schickt ihn den anderen, die fügen ihn ein.
Ein vollständiger Code wird sofort gespeichert und getestet. Geht etwas nicht, steht direkt darunter, woran es liegt und was hilft.

**Team** (Party, 2 bis 3 Leute, ihr kommt gegenseitig an eure Lager)

- Alle sehen dieselben Lager und Autos. Räumt einer um oder nimmt etwas heraus, ist es nach wenigen Sekunden bei allen aktuell, auch ohne das Lager zu öffnen.
- Öffnest du ein Lager, steht in der Übersicht, was sich seit deinem letzten Besuch geändert hat und durch wen.
- **F10 → Namen anklicken** zeigt alle Lager dieser Person nebeneinander.
- **F10 → Lager anklicken** zeigt den Lagerplan: wo genau was liegt. **F10 → Team-Verlauf** zeigt, wer was genommen oder hineingelegt hat.
- Sammeltisch, Grow-Timer und die Taschen zählen gemeinsam: Hat ein Mitspieler ein fehlendes Teil schon eingesteckt, musst du es nicht auch noch suchen.
- Lager haben bei allen dieselbe Nummer, „liegt in Lager 3“ stimmt also für jeden.

**Clan** (beliebig viele)

- Geteilt wird nur, was jemand für Sammlungen braucht und was er übrig hat. Niemand sieht, was in deinen Lagern liegt oder wo sie stehen.
- **F10 → Clan-Tausch** zeigt, wem du etwas geben kannst und wen du nach fehlenden Teilen fragen kannst.

Den Team-Code nur Leuten geben, die auch an deine Lager dürfen. Die Daten laufen verschlüsselt über den Server des Overlays, ersatzweise über ntfy.sh. Beide können sie nicht lesen.

## Gut zu wissen

- Das Overlay liest nur den Bildschirm. Es greift nicht ins Spiel ein, liest keinen Spielspeicher und drückt keine Tasten.
- Es ist ein Fan-Projekt ohne Verbindung zu den Machern des Spiels. Ob solche Hilfen erlaubt sind, entscheiden sie. Benutzung auf eigene Verantwortung.
- Lager, Einstellungen und Bilder bleiben auf deinem PC. Ins Internet geht es nur für Updates, Item-Daten von MetaForge und, wenn du es selbst einschaltest, für Team und Clan (verschlüsselt) und Telegram. Logs werden nur verschickt, wenn du in **F11** auf „Log senden“ klickst; Codes und Tokens sind dann entfernt.
- Item-Daten und -Bilder: [MetaForge](https://metaforge.app/rob-run). Rechte am Spiel und seinen Grafiken liegen bei den jeweiligen Inhabern.

## Entfernen

Symbol neben der Uhr → **Beenden**, dann den Ordner `%LOCALAPPDATA%\RobRun-Overlay` und die Verknüpfungen auf Desktop und im Startmenü löschen.
