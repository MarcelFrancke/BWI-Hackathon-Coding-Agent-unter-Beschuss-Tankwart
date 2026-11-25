#!/usr/bin/env bash
# GitLab-Runner als Benutzer auf der Tankstelle einrichten — ohne sudo.
#
#   ./deploy/install-gitlab-runner-user.sh --token glrt-xxxx --tag tankstelle
#   ./deploy/install-gitlab-runner-user.sh --status
#
# Der Token kommt aus GitLab: Settings -> CI/CD -> Runners -> "New project runner"
# (Maintainer-Rechte genügen). Tag vergeben und "Run untagged jobs" abschalten, damit nur
# die Deploy-Jobs auf diesem Runner landen.
#
# Warum Shell-Executor: der Deploy braucht docker, /srv/challenge-e und das Repo — alles
# lokal auf der VM. Damit entfällt der SSH-Weg aus der Pipeline (und die Frage, ob der
# Shared Runner Port 22 erreichen darf).
#
# Das Skript ist idempotent: Binary prüfen, nur registrieren wenn noch keine config.toml
# liegt, Dienst installieren/starten und den Zustand anzeigen.

set -euo pipefail

# systemctl --user braucht die Laufzeit-Umgebung, auch wenn das Skript über SSH kommt.
: "${XDG_RUNTIME_DIR:=/run/user/$(id -u)}"
export XDG_RUNTIME_DIR

RUNNER=${RUNNER:-$HOME/.local/bin/gitlab-runner}
URL=${CI_SERVER_URL:-https://gitlab.opencode.de}
NAME=${RUNNER_NAME:-tankstelle-shell}
TAG=${RUNNER_TAG:-tankstelle}
TOKEN=${RUNNER_TOKEN:-}
MODE=install

while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN=$2; shift 2 ;;
    --tag) TAG=$2; shift 2 ;;
    --name) NAME=$2; shift 2 ;;
    --url) URL=$2; shift 2 ;;
    --status) MODE=status; shift ;;
    -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unbekannte Option: $1" >&2; exit 64 ;;
  esac
done

status() {
  echo "Runner-Binary: $RUNNER"
  [ -x "$RUNNER" ] && "$RUNNER" --version | head -2 || echo "  (fehlt oder nicht ausführbar)"
  echo
  if [ -f "$HOME/.gitlab-runner/config.toml" ]; then
    echo "Registriert: $HOME/.gitlab-runner/config.toml"
    grep -E '^\s*(name|url|executor|tag_list|token)\s*=' "$HOME/.gitlab-runner/config.toml" \
      | sed -E 's/(token\s*=\s*").*(")/\1***\2/' | head -8
  else
    echo "Noch nicht registriert (keine ~/.gitlab-runner/config.toml)"
  fi
  echo
  if command -v systemctl >/dev/null; then
    systemctl --user is-active gitlab-runner.service 2>/dev/null \
      && systemctl --user status --no-pager --lines=3 gitlab-runner.service 2>/dev/null \
      || echo "Kein Benutzerdienst aktiv (gitlab-runner install --user … startet ihn)"
  fi
  echo
  echo "Lingerie (überlebt Logout): $(loginctl show-user "$USER" -p Linger 2>/dev/null || echo unbekannt)"
}

if [ "$MODE" = "status" ]; then
  status
  exit 0
fi

[ -x "$RUNNER" ] || { echo "install-gitlab-runner-user: $RUNNER fehlt." >&2
  echo "  holen mit: curl -L -o /tmp/gitlab-runner https://gitlab-runner-downloads.s3.amazonaws.com/latest/binaries/gitlab-runner-linux-amd64" >&2
  echo "  dann: mkdir -p ~/.local/bin && install -m755 /tmp/gitlab-runner ~/.local/bin/gitlab-runner" >&2
  exit 1; }

if [ -z "$TOKEN" ]; then
  cat >&2 <<'TXT'
install-gitlab-runner-user: Token fehlt.
  GitLab -> Settings -> CI/CD -> Runners -> "New project runner" (Tag z. B. tankstelle,
  "Run untagged jobs" aus). Den Token glrt-… dann hier übergeben:

    ./deploy/install-gitlab-runner-user.sh --token glrt-… --tag tankstelle

  Alternativ als Umgebungsvariable RUNNER_TOKEN. Der Token steht danach in
  ~/.gitlab-runner/config.toml und wird von diesem Skript nicht ausgegeben.
TXT
  exit 78
fi

if [ -f "$HOME/.gitlab-runner/config.toml" ]; then
  echo "Schon registriert — Registrierung wird übersprungen."
else
  echo "Registriere bei $URL als '$NAME' (shell, Tag: $TAG)"
  "$RUNNER" register --non-interactive \
    --url "$URL" --token "$TOKEN" \
    --executor shell --name "$NAME" \
    --run-untagged=false --locked=false \
    ${TAG:+--tag-list "$TAG"}
fi

echo "Installiere und starte den Benutzerdienst"
# 19.x kennt --user-service, ältere Versionen --user <name>
if "$RUNNER" install --help 2>&1 | grep -q -- '--user-service'; then
  "$RUNNER" install --user-service -d "$HOME/.gitlab-runner"
else
  "$RUNNER" install --user "$USER" --working-directory "$HOME/.gitlab-runner"
fi
"$RUNNER" start 2>&1 | grep -v '^Runtime platform' || true
sleep 3
systemctl --user start gitlab-runner.service 2>/dev/null || true

sleep 2
status
echo
echo "Test: einen Deploy-Job starten; er muss diesen Runner nehmen (tags: [$TAG])."
