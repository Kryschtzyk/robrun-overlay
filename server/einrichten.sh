#!/usr/bin/env bash
# Richtet den RobRun-Server auf dem Mini-PC ein (Ubuntu mit Docker und Tailscale). Noch einmal ausfuehren = aktualisieren.
#   Abschalten:  bash ~/robrun-server/einrichten.sh aus     (Logs bleiben liegen)
set -euo pipefail
ZWEIG="${ROBRUN_ZWEIG:-main}"; QUELLE="${ROBRUN_QUELLE:-https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/$ZWEIG/server}"
ORDNER="$HOME/robrun-server"; OFFEN=8443; PRIVAT=10443
rot() { printf '\033[31m%s\033[0m\n' "$*"; }; gruen() { printf '\033[32m%s\033[0m\n' "$*"; }; ende() { rot "$*"; exit 1; }
da() { command -v "$1" >/dev/null 2>&1; }

main() {
  da docker || ende "Docker fehlt."; da tailscale || ende "Tailscale fehlt."; da curl || ende "curl fehlt."; da python3 || ende "python3 fehlt."
  D=docker; docker info >/dev/null 2>&1 || D="sudo docker"
  $D compose version >/dev/null 2>&1 || ende "Docker Compose fehlt (sudo apt install docker-compose-plugin)."
  T="sudo tailscale"
  if [ "${1:-}" = aus ]; then
    $T funnel --https=$OFFEN off || true; $T serve --https=$PRIVAT off || true; (cd "$ORDNER" && $D compose down); gruen "Server ist aus. Das Overlay nutzt jetzt wieder ntfy.sh. Logs liegen weiter in $ORDNER/daten/logs"; exit 0
  fi

  echo "1/4  Dateien holen nach $ORDNER"
  mkdir -p "$ORDNER/daten/logs"; for f in robrun_server.py docker-compose.yml einrichten.sh; do curl -fsSL "$QUELLE/$f" -o "$ORDNER/$f.neu" && mv "$ORDNER/$f.neu" "$ORDNER/$f"; done
  chmod 700 "$ORDNER/daten"; echo "UID_GID=$(id -u):$(id -g)" > "$ORDNER/.env"

  echo "2/4  Server starten"
  (cd "$ORDNER" && $D compose up -d --force-recreate)
  for _ in $(seq 1 30); do curl -fsS -m 3 http://127.0.0.1:8791/v1/health 2>/dev/null | grep -q '"robrun"' && break; sleep 1; done
  curl -fsS -m 3 http://127.0.0.1:8791/v1/health 2>/dev/null | grep -q '"robrun"' || { (cd "$ORDNER" && $D compose logs --tail 20); ende "Der Server antwortet nicht. Schick mir bitte die Zeilen darüber."; }

  echo "3/4  Erreichbar machen (Tailscale)"
  # Nichts ueberschreiben, was hier schon freigegeben ist
  $T serve status --json 2>/dev/null | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except ValueError: d = {}
for hp, w in (d.get("Web") or {}).items():
    p = hp.rsplit(":", 1)[-1]; ziele = [h.get("Proxy", "") for h in (w.get("Handlers") or {}).values()]
    if p in sys.argv[1:] and any(not z.endswith((":8791", ":8792")) for z in ziele): sys.exit("belegt: " + p)
' $OFFEN $PRIVAT || ende "Der Anschluss $OFFEN oder $PRIVAT wird bei Tailscale schon für etwas anderes benutzt. An Tailscale wurde nichts geändert."
  echo "     Erscheint gleich ein Link, öffne ihn einmal und erlaube dort „Funnel“. Danach geht es hier von selbst weiter."
  $T funnel --bg --https=$OFFEN http://127.0.0.1:8791
  $T serve --bg --https=$PRIVAT http://127.0.0.1:8792
  NAME="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"

  echo "4/4  Von außen prüfen (beim ersten Mal bis zu 10 Minuten)"
  ok=""
  for _ in $(seq 1 60); do
    ip="$(curl -fsS -m 8 "https://dns.google/resolve?name=$NAME&type=A" 2>/dev/null | python3 -c 'import json,sys; print(next((a["data"] for a in json.load(sys.stdin).get("Answer", []) if a["type"] == 1), ""))' 2>/dev/null || true)"
    if [ -n "$ip" ] && curl -fsS -m 15 --resolve "$NAME:$OFFEN:$ip" "https://$NAME:$OFFEN/v1/health" 2>/dev/null | grep -q '"robrun"'; then ok=1; break; fi
    printf '.'; sleep 10
  done; echo
  [ -n "$ok" ] && gruen "Fertig, der Server ist aus dem Internet erreichbar." || rot "Von außen noch nicht erreichbar. Der Server läuft aber. Warte ein paar Minuten und führe den Befehl noch einmal aus."
  echo; echo "Adresse fürs Overlay (diese Zeile an Claude schicken):"; gruen "    https://$NAME:$OFFEN"
  echo; echo "Logs ansehen (nur mit deinem Tailscale):"; echo "    https://$NAME:$PRIVAT"; echo "    oder im Ordner $ORDNER/daten/logs"
}
main "$@"
