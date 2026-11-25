#!/usr/bin/env bash
# Report-Viewer als systemd-Benutzerdienst — damit er mit dem Release läuft, nicht mit dem
# Arbeitsbaum. Ohne sudo, ohne Container.
#
#   ./deploy/install-dashboard-user.sh                 # einrichten und starten
#   ./deploy/install-dashboard-user.sh --status        # nur zeigen, was läuft
#   ./deploy/install-dashboard-user.sh --port 8788     # anderer Port
#   ./deploy/install-dashboard-user.sh --remove        # Dienst wieder entfernen
#
# Der Dienst startet <root>/current/scripts/dashboard.py, also genau den Stand, den
# `scripts/deploy-release.sh` zuletzt aktiviert hat. Nach dem Umschalten von `current`
# startet `deploy-release.sh` ihn neu — sonst würde der Viewer weiter den alten Code
# ausliefern (Python liest die Datei beim Start, nicht bei jedem Aufruf).
#
# Erreichbar ist er nur lokal: 127.0.0.1, Zugriff über
#   ssh -L 8787:127.0.0.1:8787 tankstelle
# und dann http://127.0.0.1:8787 im Browser.

set -euo pipefail

: "${XDG_RUNTIME_DIR:=/run/user/$(id -u)}"
export XDG_RUNTIME_DIR

ROOT=${CE_ROOT:-/srv/challenge-e}
PORT=${CE_PORT:-8787}
BIND=${CE_BIND:-127.0.0.1}
PYTHON=${CE_PYTHON:-/usr/bin/python3}
UNIT=challenge-e-dashboard.service
UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
UNIT_PATH=$UNIT_DIR/$UNIT
MODE=install

die() { echo "Fehler: $*" >&2; exit 1; }
say() { echo "== $*"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --status) MODE=status; shift ;;
    --remove) MODE=remove; shift ;;
    --root) ROOT=$2; shift 2 ;;
    --port) PORT=$2; shift 2 ;;
    --bind) BIND=$2; shift 2 ;;
    -h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unbekannte Option: $1" ;;
  esac
done

zustand() {
  say "Dienst:  $UNIT"
  systemctl --user is-enabled "$UNIT" 2>/dev/null || echo "  (nicht eingerichtet)"
  systemctl --user is-active "$UNIT" 2>/dev/null || true
  if ss -ltn 2>/dev/null | grep -q ":$PORT "; then
    say "Port $PORT: belegt"
  else
    say "Port $PORT: frei"
  fi
  if [ -x "$ROOT/current/scripts/dashboard.py" ]; then
    say "Code:    $ROOT/current/scripts/dashboard.py (Release $(basename "$(readlink -f "$ROOT/current")"))"
  else
    say "Code:    fehlt — erst ./scripts/deploy-release.sh <version> laufen lassen"
  fi
}

case "$MODE" in
  status)
    zustand
    exit 0
    ;;
  remove)
    systemctl --user disable --now "$UNIT" 2>/dev/null || true
    rm -f "$UNIT_PATH"
    systemctl --user daemon-reload
    say "entfernt: $UNIT_PATH"
    exit 0
    ;;
esac

[ -x "$ROOT/current/scripts/dashboard.py" ] || \
  die "$ROOT/current/scripts/dashboard.py fehlt. Erst ein Release ausrollen: ./scripts/deploy-release.sh <version>"

mkdir -p "$UNIT_DIR"
cat > "$UNIT_PATH" <<EOF
[Unit]
Description=Challenge E Report-Viewer (aus $ROOT/current)
Documentation=file://$ROOT/current/docs/deploy.md
After=default.target

[Service]
Type=simple
WorkingDirectory=$ROOT/current
ExecStart=$PYTHON scripts/dashboard.py --bind $BIND --port $PORT
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
EOF

say "geschrieben: $UNIT_PATH"
systemctl --user daemon-reload
systemctl --user enable --now "$UNIT"
sleep 1
zustand
