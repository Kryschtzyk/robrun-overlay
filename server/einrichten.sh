#!/usr/bin/env bash
# Richtet den RobRun-Server auf dem Mini-PC ein (Ubuntu mit Docker und Tailscale). Noch einmal ausfuehren = aktualisieren.
#   Abschalten:  bash ~/robrun-server/einrichten.sh aus     (Logs bleiben liegen)
set -euo pipefail
ZWEIG="${ROBRUN_ZWEIG:-main}"; QUELLE="${ROBRUN_QUELLE:-https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/$ZWEIG/server}"
ORDNER="$HOME/robrun-server"
P_OFFEN=""; P_PRIVAT=""; OFFEN=""; PRIVAT=""          # werden gesucht und in .env gemerkt: Anschluesse hier und bei Tailscale
rot() { printf '\033[31m%s\033[0m\n' "$*"; }; gruen() { printf '\033[32m%s\033[0m\n' "$*"; }; ende() { rot "$*"; exit 1; }
da() { command -v "$1" >/dev/null 2>&1; }

belegt() {  # lauscht auf diesem Rechner schon etwas auf dem Anschluss (Tailscales eigene Adressen zaehlen nicht)?
  ss -ltnH 2>/dev/null | awk '{print $4}' | grep -vE '^100\.|^\[fd7a:' | grep -qE "[:.]$1\$" || $D ps --format '{{.Ports}}' 2>/dev/null | grep -qE "[:.]$1->"
}
bei_tailscale() {  # zeigt Tailscale auf diesem Anschluss schon etwas anderes als unseren Server?
  $T serve status --json 2>/dev/null | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except ValueError: d = {}
p, eigene = sys.argv[1], tuple(":" + x for x in sys.argv[2:] if x)
for hp, w in (d.get("Web") or {}).items():
    if hp.rsplit(":", 1)[-1] == p and not all(h.get("Proxy", "").endswith(eigene or ("-",)) for h in (w.get("Handlers") or {}).values()): sys.exit(0)
if p in (d.get("TCP") or {}) and not any(hp.endswith(":" + p) for hp in (d.get("Web") or {})): sys.exit(0)
sys.exit(1)' "$1" "$P_OFFEN" "$P_PRIVAT"
}
frei() { for x in "$@"; do belegt "$x" || { echo "$x"; return; }; done; return 1; }
frei_ts() { for x in "$@"; do belegt "$x" || bei_tailscale "$x" || { echo "$x"; return; }; done; return 1; }

main() {
  da docker || ende "Docker fehlt."; da tailscale || ende "Tailscale fehlt."; da curl || ende "curl fehlt."; da python3 || ende "python3 fehlt."
  D=docker; docker info >/dev/null 2>&1 || D="sudo docker"
  $D compose version >/dev/null 2>&1 || ende "Docker Compose fehlt (sudo apt install docker-compose-plugin)."
  T="sudo tailscale"
  if [ -f "$ORDNER/.env" ]; then for z in P_OFFEN P_PRIVAT OFFEN PRIVAT; do printf -v "$z" '%s' "$(sed -n "s/^$z=\([0-9]*\)$/\1/p" "$ORDNER/.env")"; done; fi
  if [ "${1:-}" = aus ]; then
    [ -z "$OFFEN" ] || $T funnel --https="$OFFEN" off || true; [ -z "$PRIVAT" ] || $T serve --https="$PRIVAT" off || true; (cd "$ORDNER" && $D compose down); gruen "Server ist aus. Das Overlay nutzt jetzt wieder ntfy.sh. Logs liegen weiter in $ORDNER/daten/logs"; exit 0
  fi

  echo "1/4  Dateien holen nach $ORDNER"
  mkdir -p "$ORDNER/daten/logs"; for f in robrun_server.py docker-compose.yml einrichten.sh; do curl -fsSL "$QUELLE/$f" -o "$ORDNER/$f.neu" && mv "$ORDNER/$f.neu" "$ORDNER/$f"; done
  chmod 700 "$ORDNER/daten"; echo "UID_GID=$(id -u):$(id -g)" > "$ORDNER/.env.neu"
  (cd "$ORDNER" && $D compose down >/dev/null 2>&1) || true                       # unser eigener alter Stand soll nicht als belegt gelten
  P_OFFEN="$(frei $P_OFFEN 8791 18791 28791 38791)" || ende "Kein freier Anschluss gefunden."
  P_PRIVAT="$(frei $P_PRIVAT 8792 18792 28792 38792)" || ende "Kein freier Anschluss gefunden."
  OFFEN="$(frei_ts $OFFEN 8443 10000)" || ende "Die Anschlüsse 8443 und 10000 sind schon für etwas anderes in Benutzung. Es wurde nichts freigegeben."      # Funnel erlaubt nur 443, 8443, 10000
  PRIVAT="$(frei_ts $PRIVAT 10443 20443 30443)" || ende "Kein freier Anschluss für die private Seite gefunden."
  printf 'P_OFFEN=%s\nP_PRIVAT=%s\nOFFEN=%s\nPRIVAT=%s\n' "$P_OFFEN" "$P_PRIVAT" "$OFFEN" "$PRIVAT" >> "$ORDNER/.env.neu"; mv "$ORDNER/.env.neu" "$ORDNER/.env"
  echo "     Anschlüsse: $P_OFFEN und $P_PRIVAT (nur hier), $OFFEN (Internet), $PRIVAT (nur dein Tailscale)"

  echo "2/4  Server starten"
  (cd "$ORDNER" && $D compose up -d --force-recreate)
  for _ in $(seq 1 30); do curl -fsS -m 3 http://127.0.0.1:$P_OFFEN/v1/health 2>/dev/null | grep -q '"robrun"' && break; sleep 1; done
  curl -fsS -m 3 http://127.0.0.1:$P_OFFEN/v1/health 2>/dev/null | grep -q '"robrun"' || { (cd "$ORDNER" && $D compose logs --tail 20); ende "Der Server antwortet nicht. Schick mir bitte die Zeilen darüber."; }

  echo "3/4  Erreichbar machen (Tailscale)"
  echo "     Erscheint gleich ein Link, öffne ihn einmal und erlaube dort „Funnel“. Danach geht es hier von selbst weiter."
  $T funnel --bg --https=$OFFEN http://127.0.0.1:$P_OFFEN
  $T serve --bg --https=$PRIVAT http://127.0.0.1:$P_PRIVAT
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
