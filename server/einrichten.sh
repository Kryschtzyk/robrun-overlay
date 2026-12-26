#!/usr/bin/env bash
# Richtet den RobRun-Server auf dem Mini-PC ein (Ubuntu mit Docker, eigenes Tailscale-Konto). Noch einmal ausfuehren = aktualisieren.
#   Abschalten:  bash ~/robrun-server/einrichten.sh aus     (Logs und Anmeldung bleiben erhalten)
set -Eeuo pipefail
trap 'z=$?; printf "\033[31mAbgebrochen in Zeile %s (Fehler %s): %s\033[0m\nSchick mir bitte diese Zeile.\n" "$LINENO" "$z" "$BASH_COMMAND"' ERR
ZWEIG="${ROBRUN_ZWEIG:-main}"; QUELLE="${ROBRUN_QUELLE:-https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/$ZWEIG/server}"
ORDNER="$HOME/robrun-server"
rot() { printf '\033[31m%s\033[0m\n' "$*"; }; gruen() { printf '\033[32m%s\033[0m\n' "$*"; }; ende() { rot "$*"; exit 1; }
da() { command -v "$1" >/dev/null 2>&1; }
ts() { $D exec robrun-tailscale tailscale --socket=/tmp/tailscaled.sock "$@"; }
feld() { ts status --json 2>/dev/null | python3 -c 'import json,sys
d = json.load(sys.stdin)
for k in sys.argv[1].split("."): d = (d or {}).get(k)
print(d or "")' "$1" 2>/dev/null || true; }

alte_freigabe_weg() {      # frueherer Aufbau: Freigabe direkt ueber den Mini-PC
  [ -f "$ORDNER/.env" ] || return 0
  local o p; o="$(sed -n 's/^OFFEN=\([0-9]*\)$/\1/p' "$ORDNER/.env")"; p="$(sed -n 's/^PRIVAT=\([0-9]*\)$/\1/p' "$ORDNER/.env")"
  [ -n "$o$p" ] && da tailscale || return 0
  echo "     Alte Freigabe über den Mini-PC wird abgeschaltet"
  [ -z "$o" ] || sudo tailscale funnel --https="$o" off || true
  [ -z "$p" ] || sudo tailscale serve --https="$p" off || true
}

main() {
  da docker || ende "Docker fehlt."; da curl || ende "curl fehlt."; da python3 || ende "python3 fehlt."
  D=docker; docker info >/dev/null 2>&1 || D="sudo docker"
  $D compose version >/dev/null 2>&1 || ende "Docker Compose fehlt (sudo apt install docker-compose-plugin)."
  if [ "${1:-}" = aus ]; then alte_freigabe_weg; (cd "$ORDNER" && $D compose down); gruen "Server ist aus. Das Overlay nutzt jetzt ntfy.sh. Logs liegen weiter in $ORDNER/daten/logs"; exit 0; fi

  echo "1/4  Dateien holen nach $ORDNER"
  mkdir -p "$ORDNER/daten/logs" "$ORDNER/ts"; alte_freigabe_weg
  [ ! -f "$ORDNER/docker-compose.yml" ] || (cd "$ORDNER" && $D compose down --remove-orphans >/dev/null 2>&1) || true
  for f in robrun_server.py docker-compose.yml einrichten.sh ts/serve.json; do curl -fsSL "$QUELLE/$f" -o "$ORDNER/$f.neu" && mv "$ORDNER/$f.neu" "$ORDNER/$f"; done
  chmod 700 "$ORDNER/daten"; v="$($D version --format '{{.Server.Version}}' | cut -d. -f1)"
  { echo "UID_GID=$(id -u):$(id -g)"; [ "${v:-0}" -ge 28 ] && echo "NETZ=isolated" || echo "NETZ=nat"; } > "$ORDNER/.env"

  echo "2/4  Server starten"
  (cd "$ORDNER" && $D compose up -d --pull always)
  innen() { $D exec robrun-server python -c "import urllib.request as u; assert b'robrun' in u.urlopen('http://127.0.0.1:8791/v1/health', timeout=3).read()" >/dev/null 2>&1; }
  for _ in $(seq 1 30); do innen && break; sleep 1; done; innen || { (cd "$ORDNER" && $D compose logs --tail 20); ende "Der Server antwortet nicht. Schick mir bitte die Zeilen darüber."; }
  # Kommt der Server irgendwohin, wo er nicht hin soll? (Internet, Router, Mini-PC)
  echo "     Prüfe die Abschottung (bis zu 30 Sekunden) …"
  router="$(python3 -c 'import subprocess,json; print((json.loads(subprocess.run(["ip","-j","-4","route","show","default"],capture_output=True,text=True).stdout or "[]") or [{}])[0].get("gateway",""))' 2>/dev/null || true)"
  ich="$(python3 -c 'import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(("1.1.1.1",53)); print(s.getsockname()[0])' 2>/dev/null || true)"
  if $D exec robrun-server python -c '
import socket, sys
offen = []
for h in [x for x in sys.argv[1:] if x]:
    for p in (22, 53, 80, 443, 8123):
        try: socket.create_connection((h, p), 1).close(); offen.append(f"{h}:{p}")
        except OSError: pass
print(" ".join(offen)); sys.exit(bool(offen))' 1.1.1.1 "$router" "$ich"; then gruen "     Abgeschottet: Der Server kommt weder ins Heimnetz noch an den Mini-PC noch ins Internet."
  else (cd "$ORDNER" && $D compose down); ende "Die Abschottung greift nicht (oben steht, was erreichbar war). Zur Sicherheit wieder abgeschaltet."; fi

  echo "3/4  Eigenes Tailscale-Gerät „robrun-overlay“ anmelden"
  echo "     Warte auf Tailscale …"; link=""
  for _ in $(seq 1 300); do
    [ "$(feld BackendState)" = Running ] && break
    neu="$(feld AuthURL)"; if [ -n "$neu" ] && [ "$neu" != "$link" ]; then link="$neu"; echo; echo "     Diesen Link öffnen und das Gerät bestätigen (danach geht es hier von selbst weiter):"; gruen "     $link"; echo; fi
    sleep 2
  done
  [ "$(feld BackendState)" = Running ] || ende "Die Anmeldung wurde nicht bestätigt. Führe den Befehl einfach noch einmal aus."
  NAME="$(feld Self.DNSName)"; NAME="${NAME%.}"; [ -n "$NAME" ] || ende "Tailscale nennt keinen Namen. Führe den Befehl noch einmal aus."

  echo "4/4  Von außen prüfen (beim ersten Mal bis zu 10 Minuten)"
  ok=""
  for _ in $(seq 1 60); do
    ip="$(curl -fsS -m 8 "https://dns.google/resolve?name=$NAME&type=A" 2>/dev/null | python3 -c 'import json,sys; print(next((a["data"] for a in json.load(sys.stdin).get("Answer", []) if a["type"] == 1), ""))' 2>/dev/null || true)"
    if [ -n "$ip" ] && [[ "$(curl -fsS -m 15 --resolve "$NAME:443:$ip" "https://$NAME/v1/health" 2>/dev/null || true)" == *robrun* ]]; then ok=1; break; fi
    printf '.'; sleep 10
  done; echo
  if [ -n "$ok" ]; then gruen "Fertig, der Server ist aus dem Internet erreichbar."
  else rot "Von außen noch nicht erreichbar. Die letzten Meldungen von Tailscale:"; $D logs --tail 12 robrun-tailscale 2>&1 | sed 's/^/     /'; echo "     Oft hilft es, ein paar Minuten zu warten und den Befehl noch einmal auszuführen."; fi
  echo; echo "Adresse fürs Overlay (diese Zeile an Claude schicken):"; gruen "    https://$NAME"
  echo; echo "Logs ansehen (nur mit deinem Tailscale):"; echo "    https://$NAME:10443"; echo "    oder im Ordner $ORDNER/daten/logs"
  echo; echo "Einmalig noch: login.tailscale.com → Machines → robrun-overlay → … → „Disable key expiry“, sonst meldet sich das Gerät nach einem halben Jahr ab."
}
main "$@" </dev/null
