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
    grep -E '^\s*(name|url|executor|tag_list|builds_dir|token)\s*=' "$HOME/.gitlab-runner/config.toml" \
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
  echo "Lingering (überlebt Logout): $(loginctl show-user "$USER" -p Linger 2>/dev/null || echo unbekannt)"
  if env -i HOME="$HOME" PATH=/usr/bin:/bin /usr/bin/bash --login -c true </dev/null 2>/dev/null; then
    echo "Login-Shell ohne TTY: ok (0)"
  else
    echo "Login-Shell ohne TTY: FEHLER (!= 0) -> Jobs scheitern in prepare environment"
  fi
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

# ---- Zwei Fallstricke des Shell-Executors, die uns jeden Job gekostet haben ---------
# (a) builds_dir: ohne expliziten Pfad nimmt der Runner das Arbeitsverzeichnis des
#     Dienstes. Unter systemd ist das "/", mkdir /builds scheitert, und jeder Job endet
#     mit "prepare environment: exit status 1".
# (b) ~/.bash_logout: Ubuntu ruft dort clear_console; ohne Terminal gibt das 1 zurueck.
#     Der Login-Shell-Exit wird zum Job-Exit -> gleiche Meldung.
BUILDS_DIR=${BUILDS_DIR:-$HOME/builds}
mkdir -p "$BUILDS_DIR/.cache"
if ! grep -qE '^\s*builds_dir' "$HOME/.gitlab-runner/config.toml"; then
  sed -i "s|^\( *executor = \"shell\"\)$|\1\n  builds_dir = \"$BUILDS_DIR\"\n  cache_dir = \"$BUILDS_DIR/.cache\"|" \
    "$HOME/.gitlab-runner/config.toml"
  echo "config.toml: builds_dir und cache_dir auf $BUILDS_DIR gesetzt"
fi
# Nebenlaeufigkeit: zwei Jobs gleichzeitig. Die Pruef-Jobs (unit-tests, hooks, ci-lint) sind
# klein; die schweren Jobs (deploy, run-check) sind per resource_group serialisiert, damit
# sie sich nicht in die Quere kommen.
if grep -qE '^concurrent = 1$' "$HOME/.gitlab-runner/config.toml"; then
  sed -i 's/^concurrent = 1$/concurrent = 2/' "$HOME/.gitlab-runner/config.toml"
  echo "config.toml: concurrent = 2 (zwei Jobs gleichzeitig)"
fi
mkdir -p "$HOME/.config/systemd/user/gitlab-runner.service.d"
# Ressourcen des Runners selbst: die Pruef-Jobs laufen in diesem cgroup (git, python,
# Unittests) - 4 GB und 2 Kerne sind reichlich. Die schweren Container laufen NICHT hier,
# sondern unter dockerd (system-Slice), siehe docs/gitlab.md.
cat > "$HOME/.config/systemd/user/gitlab-runner.service.d/override.conf" <<EOF
[Service]
WorkingDirectory=$HOME
MemoryMax=${RUNNER_MEMORY_MAX:-4G}
CPUQuota=${RUNNER_CPU_QUOTA:-200%}
TasksMax=${RUNNER_TASKS_MAX:-1024}
EOF
if grep -qE '^\s*\[ -x /usr/bin/clear_console \]' "$HOME/.bash_logout" 2>/dev/null; then
  cp "$HOME/.bash_logout" "$HOME/.bash_logout.bak.$(date +%s)"
  cat > "$HOME/.bash_logout" <<'NULLOGOUT'
# ~/.bash_logout: executed by bash(1) when login shell exits.
# HERMES-FIX: clear_console gibt ohne Terminal 1 zurueck; der Shell-Executor des
# GitLab-Runners wertet das als "prepare environment: exit status 1".
if [ "$SHLVL" = 1 ] && [ -t 1 ] && [ -x /usr/bin/clear_console ]; then
    /usr/bin/clear_console -q || true
fi
exit 0
NULLOGOUT
  echo "~/.bash_logout: clear_console laeuft nur noch mit Terminal"
fi
if env -i HOME="$HOME" PATH=/usr/bin:/bin /usr/bin/bash --login -c true </dev/null; then
  echo "Selbsttest: Login-Shell ohne TTY liefert 0"
else
  echo "Selbsttest FEHLGESCHLAGEN: Login-Shell ohne TTY liefert != 0 (Profil pruefen)" >&2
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
