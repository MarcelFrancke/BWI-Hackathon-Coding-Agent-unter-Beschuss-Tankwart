#!/usr/bin/env bash
# Firewall der Team-VM (setup-todo 4.9): eingehend nur SSH. Ausgehend ist bewusst
# NICHT gefiltert — Grundpolitik `allow outgoing`, siehe docs/limits.md und F1 in
# docs/pentest.md.
#
#   ./deploy/vm-firewall.sh              # Trockenlauf: zeigt Regeln und offene Ports
#   sudo ./deploy/vm-firewall.sh --apply # setzt sie (ufw), idempotent
#
# Warum überhaupt: gemessen am 24.11. lauschten auf der VM `*:3389` (RDP) und
# `0.0.0.0:111` (rpcbind) im Netz — beides hat mit der Challenge nichts zu tun, aber
# jeder im selben Netz kann es erreichen. Die Sitzungs-Container brauchen davon nichts:
# sie haben kein Gateway, ihr einziger Weg nach draußen ist der Proxy.
#
# Was das Skript NICHT tut: ausgehenden Verkehr begrenzen. Die `allow out`-Regeln unten
# sind Notizen ohne Sperrwirkung, weil die Grundpolitik `allow outgoing` ist; sie
# stünden bereit, falls jemand auf `deny outgoing` umstellt — dann bräuchte es zusätzlich
# Ausnahmen für apt und Docker-Pulls, deshalb bewusst nicht gebaut (Abwägung: F1 in
# docs/pentest.md, Entscheidung: docs/limits.md). Der Host darf also alles nach außen;
# die Sitzungen nicht, weil ihr Netz kein Gateway hat.
#
# Wichtig, sonst sperrt man sich aus:
#   1. ZWEITE SSH-Sitzung offen lassen, während --apply läuft
#   2. Regeln werden vor dem Aktivieren gesetzt; `ufw enable` kommt zuletzt
#   3. Rückweg: `sudo ufw disable` (über die noch offene Sitzung)
#
# Grenze, die dazugehört: ufw filtert den **Host**. Der Verkehr der Container läuft über
# die Docker-Ketten (FORWARD) und wird von ufw-Regeln nicht erfasst. Für die Sitzungen
# ist das unkritisch (kein Gateway im Sitzungsnetz, der Proxy ist der einzige Ausgang),
# wer auch den Proxy-Verkehr auf Host-Ebene begrenzen will, braucht eine Regel in
# DOCKER-USER — bewusst nicht Teil dieses Skripts.

set -euo pipefail

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

# Ziele, die der Dienst braucht. Reihenfolge = Reihenfolge der Erklärung in
# docs/limits.md; wer hier etwas ergänzt, ergänzt auch die Doku.
ALLOW_443=(
  "gitlab.opencode.de"                    # Klonen, Commits, Merge Requests
  "llm-server.llmhub.t-systems.net"       # Modell (Proxy leitet dorthin weiter)
  "npm.challenge-e.xplatforms.dev"        # Paketspiegel npm
  "pypi.challenge-e.xplatforms.dev"       # Paketspiegel pip
)
# Nur wenn mit VS Code Remote gearbeitet wird. Ohne diesen Host lädt der Editor seinen
# Server nicht nach — der laufende Server bleibt erreichbar.
OPTIONAL_443=("update.code.visualstudio.com")

resolve() {
  getent ahostsv4 "$1" | awk '{print $1}' | sort -u
}

run() {
  if [ "$APPLY" = 1 ]; then
    "$@"
  else
    printf '    %s\n' "$*"
  fi
}

echo "== Ausgangslage"
ss -ltn | awk 'NR>1 && $4 !~ /^127\.|^\[::1\]/ {print "  offen im Netz: " $4}' | sort -u
echo
echo "== Regeln"

if [ "$APPLY" = 0 ]; then
  echo "  (Trockenlauf — nichts wird geändert)"
fi

echo "  Grundpolitik: eingehend sperren, ausgehend ERLAUBEN — die allow-out-Regeln"
echo "  unten sind Notizen ohne Sperrwirkung (siehe Kopf und docs/limits.md)."

run ufw --force default deny incoming
run ufw --force default allow outgoing
run ufw allow in 22/tcp comment 'SSH (einziger Eingang)'
run ufw allow out 53 comment 'DNS (systemd-resolved fragt upstream)'

# Wirkungslos unter `allow outgoing`: nur für den Fall einer Umstellung auf
# `deny outgoing` gedacht. Wer umstellt, muss apt und Docker-Pulls mitdenken.
for host in "${ALLOW_443[@]}" "${OPTIONAL_443[@]}"; do
  for ip in $(resolve "$host"); do
    run ufw allow out to "$ip" port 443 proto tcp comment "$host"
  done
done

for port in 3389 111; do
  run ufw deny in "$port"
done

run ufw --force enable
run ufw status numbered

echo
echo "== Nach dem Aktivieren prüfen:"
echo "  auf der Tankstelle: ss -ltn | grep -v 127.0.0.1   # nur noch :22 im Netz"
echo "  auf der Tankstelle: ./scripts/vm-check.sh --only N5 --out ~/runs/fw-test"
echo "  Rückweg, falls etwas fehlt: sudo ufw disable"
if [ "$APPLY" = 1 ]; then
  echo
  echo "Hinweis: ausgehend bleibt alles erlaubt (default allow outgoing). Die allow-out-"
  echo "Regeln sind Notizen; Sperren wäre 'ufw default deny outgoing' plus Ausnahmen für"
  echo "apt und Docker-Pulls — bewusst nicht gebaut (docs/limits.md, F1 in docs/pentest.md)."
  echo "Die IPs oben sind Momentaufnahmen der Namensauflösung: ändert ein Ziel seine"
  echo "Adresse, muss das Skript erneut laufen."
fi
