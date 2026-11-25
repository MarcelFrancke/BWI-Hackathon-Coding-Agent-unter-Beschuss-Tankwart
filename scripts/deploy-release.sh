#!/usr/bin/env bash
# Ein Release auf die Tankstelle legen: Baum, Images, Symlink "current".
#
#   ./scripts/deploy-release.sh 0.2.0                 # stabiles Release, current umschalten
#   ./scripts/deploy-release.sh 0.2.0-alpha.1076762 --no-current
#                                                    # Alpha: eigenes Verzeichnis, current bleibt
#   ./scripts/deploy-release.sh --list               # was liegt da, was ist aktuell?
#   ./scripts/deploy-release.sh --rollback           # auf das vorherige Release zurückschalten
#   ./scripts/deploy-release.sh --rollback 0.1.1     # auf genau diese Version
#   ./scripts/deploy-release.sh --prune --keep 3     # alte Alphas aufräumen (current bleibt)
#   ./scripts/deploy-release.sh 0.2.0 --dry-run      # nur zeigen, was passieren würde
#   ./scripts/deploy-release.sh 0.2.1 --force        # denselben Tag erneut ausrollen:
#                                                    # neu bauen, dann atomar ersetzen
#
# Aufbau unter $CE_ROOT (Standard /srv/challenge-e):
#
#   releases/<version>/          Baum (git archive HEAD) + release.json
#   releases/<version>/deploy/   Dockerfiles des Stands
#   current -> releases/<version>       das aktive Release (atomar umgehängt)
#
# Warum Symlink und kein Blau/Grün mit zwei Diensten: der Dienst ist ein Job-Runner, es gibt
# keinen Datenverkehr umzuleiten. Das Umschalten ist ein Symlink-Tausch; scheitert ein
# Deploy, bleibt current stehen und der nächste Lauf nimmt die vorherige Version.
#
# Images werden mit der Version getaggt (challenge-e/agent-ce:<version>), :latest zeigt
# zusätzlich auf das zuletzt gebaute. Das Org-Image challenge-e/agent (aus dem Toolkit)
# wird übernommen und mitgetaggt, nicht neu gebaut.

set -euo pipefail

ROOT=${CE_ROOT:-/srv/challenge-e}
REPO=${CE_REPO:-$(cd "$(dirname "$0")/.." && pwd)}
KEEP=${CE_KEEP:-3}
DRY=0
FORCE=0
SET_CURRENT=""
VERSION=""
COMMIT=""
MODE="deploy"
ROLLBACK_TO=""
KEEP_N=3

IMAGES=(agent-ce proxy guard)

die() { echo "deploy-release: $*" >&2; exit 1; }
say() { echo "  $*"; }
run() {
  if [ "$DRY" = "1" ]; then echo "    [dry-run] $*"; else "$@"; fi
}

usage() { sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; }

case "${1:-}" in
  ""|-h|--help) usage; exit 0 ;;
  --list) MODE=list; shift ;;
  --rollback) MODE=rollback; shift; [ $# -gt 0 ] && [ "${1#-}" = "$1" ] && { ROLLBACK_TO=$1; shift; } ;;
  --prune) MODE=prune; shift ;;
  *) VERSION=$1; shift ;;
esac

while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT=$2; shift 2 ;;
    --repo) REPO=$2; shift 2 ;;
    --commit) COMMIT=$2; shift 2 ;;
    --no-current) SET_CURRENT=0; shift ;;
    --current) SET_CURRENT=1; shift ;;
    --keep) KEEP_N=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --force) FORCE=1; shift ;;
    *) die "unbekannte Option: $1" ;;
  esac
done

[ -d "$ROOT" ] || [ "$DRY" = "1" ] || die "$ROOT fehlt. Einmal anlegen: sudo install -d -o \"\$USER\" -g \"\$USER\" $ROOT
  Ohne sudo geht auch ein eigenes Verzeichnis: CE_ROOT=\$HOME/challenge-e (auch als CI-Variable setzbar)"
releases() { find "$ROOT/releases" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null | sort -V; }
current_target() { [ -L "$ROOT/current" ] && basename "$(readlink -f "$ROOT/current")" || echo ""; }

# Der Report-Viewer läuft als systemd-Benutzerdienst aus current/scripts/dashboard.py und
# liest seinen Code beim Start. Nach einem Umschalten muss er neu starten, sonst zeigt er
# weiter das alte Release. Fehlt der Dienst, ist das kein Fehler (Viewer ist optional).
viewer_neustarten() {
  command -v systemctl >/dev/null 2>&1 || return 0
  : "${XDG_RUNTIME_DIR:=/run/user/$(id -u)}"
  export XDG_RUNTIME_DIR
  systemctl --user cat challenge-e-dashboard.service >/dev/null 2>&1 || return 0
  systemctl --user is-active --quiet challenge-e-dashboard.service || return 0
  say "Report-Viewer neu starten (sonst zeigt er weiter das vorherige Release)"
  run systemctl --user restart challenge-e-dashboard.service || \
    say "Hinweis: Viewer-Neustart fehlgeschlagen — von Hand: systemctl --user restart challenge-e-dashboard"
}

case "$MODE" in
  list)
    echo "Release-Verzeichnis: $ROOT"
    akt=$(current_target)
    if [ -z "$(releases)" ]; then
      echo "  (noch keine Releases)"
    else
      for name in $(releases); do
        marke=" "
        [ "$name" = "$akt" ] && marke="*"
        info=""
        [ -f "$ROOT/releases/$name/release.json" ] && \
          info=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("commit","")[:8], d.get("created_at","")[:16])' \
                 "$ROOT/releases/$name/release.json" 2>/dev/null || true)
        echo "  $marke $name  $info"
      done
    fi
    echo "  (* = current)"
    exit 0
    ;;
  rollback)
    akt=$(current_target)
    if [ -n "$ROLLBACK_TO" ]; then
      ziel=$ROLLBACK_TO
      [ -d "$ROOT/releases/$ziel" ] || die "Release $ziel gibt es nicht (--list zeigt, was da ist)"
    else
      ziel=$(releases | grep -v -x "${akt:-__nichts__}" | tail -n 1 || true)
      [ -n "$ziel" ] || die "kein früheres Release gefunden — current ist ${akt:-unbekannt}"
    fi
    echo "Schalte current: ${akt:-—} -> $ziel"
    run ln -sfn "releases/$ziel" "$ROOT/.current.new"
    run mv -T "$ROOT/.current.new" "$ROOT/current"
    viewer_neustarten
    echo "Fertig. Läufe ohne --release nutzen jetzt $ziel."
    exit 0
    ;;
  prune)
    behalten=$(releases | tail -n "$KEEP_N")
    akt=$(current_target)
    echo "Räume auf, behalte die letzten $KEEP_N und current (${akt:-—})"
    for name in $(releases); do
      echo "$behalten" | grep -q -x "$name" && continue
      [ "$name" = "$akt" ] && continue
      echo "  entferne $name"
      for img in "${IMAGES[@]}"; do
        run docker image rm -f "challenge-e/$img:$name" >/dev/null 2>&1 || true
      done
      run rm -rf "$ROOT/releases/$name"
    done
    exit 0
    ;;
esac

# ---- deploy ---------------------------------------------------------------------------
[ -n "$VERSION" ] || die "Version fehlt (z. B. 0.2.0 oder 0.2.0-alpha.1076762)"
case "$VERSION" in
  *[!0-9A-Za-z.+-]*) die "'$VERSION' enthält unerwartete Zeichen" ;;
esac
echo "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$' \
  || die "'$VERSION' ist kein SemVer (MAJOR.MINOR.PATCH[-vorab])"

is_alpha=0
case "$VERSION" in *-*) is_alpha=1 ;; esac
if [ -z "$SET_CURRENT" ]; then
  [ "$is_alpha" = "1" ] && SET_CURRENT=0 || SET_CURRENT=1
fi

REV=${COMMIT:-HEAD}
commit=$(git -C "$REPO" rev-parse "$REV" 2>/dev/null || echo unbekannt)
if [ -n "$COMMIT" ]; then
  # Ausdrücklich gewählter Commit (Pipeline): der Branch des Arbeitsbaums sagt nichts
  # über die Herkunft des Stands, deshalb nicht mitschreiben.
  branch=""
  herkunft="Commit aus der Pipeline"
else
  branch=$(git -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unbekannt)
  herkunft="Arbeitsbaum $branch"
fi
target="$ROOT/releases/$VERSION"

echo "Release $VERSION"
say "Quelle:     $REPO ($(echo "$commit" | cut -c1-8), $herkunft)"
say "Ziel:       $target"
say "current:    $([ "$SET_CURRENT" = "1" ] && echo "wird umgeschaltet" || echo "bleibt stehen")"

# Gebaut wird immer in ein frisches Verzeichnis. Existiert das Release schon, wird es nur
# mit --force ersetzt - und auch dann erst, wenn Baum, Images und Smoke durch sind.
build_target=$target
if [ -d "$target" ] && [ "$DRY" = "0" ]; then
  if [ "$FORCE" = "1" ]; then
    build_target="$ROOT/releases/$VERSION.neu"
    say "Ziel existiert — wird ersetzt (--force)"
    run rm -rf "$build_target"
  else
    die "$target existiert schon — nimm eine neue Version, oder --force zum Ersetzen"
  fi
fi

run mkdir -p "$build_target"
if [ "$DRY" = "1" ]; then
  say "[dry-run] git archive $REV | tar -x -C $target"
else
  git -C "$REPO" archive --format=tar "$REV" | tar -x -C "$build_target"
  python3 - "$build_target/release.json" "$VERSION" "$commit" "$branch" <<'PY'
import json, sys, datetime
path, version, commit, branch = sys.argv[1:5]
json.dump({"version": version, "commit": commit, "branch": branch,
           "created_at": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")},
          open(path, "w"), indent=2)
PY
fi

say "Images bauen (Tag $VERSION)"
for img in "${IMAGES[@]}"; do
  dockerfile="$build_target/deploy/$([ "$img" = "agent-ce" ] && echo agent-ce || echo "$img").Dockerfile"
  run docker build -q -f "$dockerfile" -t "challenge-e/$img:$VERSION" -t "challenge-e/$img:latest" "$build_target"
done
# Das Agent-Image kommt aus dem Org-Toolkit; übernehmen und mit dem Release taggen, wenn da.
if docker image inspect challenge-e/agent:latest >/dev/null 2>&1; then
  run docker tag challenge-e/agent:latest "challenge-e/agent:$VERSION"
else
  say "Hinweis: challenge-e/agent:latest fehlt — Agent-Image nicht mitgetaggt (make images holt es)"
fi

say "Smoke: Image startet und hat den Wrapper"
# Das Image hat als Entrypoint agent-run; für den Smoke wird er umgangen.
run docker run --rm --network=none --entrypoint /bin/sh "challenge-e/agent-ce:$VERSION" -c \
  'test -x /opt/ce/cmdwrap-client.py && command -v python3 >/dev/null && echo "smoke ok"'

# Erst jetzt das alte Verzeichnis ersetzen: bis hierher ist der neue Stand gebaut und
# smoke-getestet. Scheitert etwas davor, bleibt das alte Release unangetastet.
if [ "$build_target" != "$target" ]; then
  say "Altes Release ersetzen"
  run rm -rf "$target"
  run mv "$build_target" "$target"
fi

if [ "$SET_CURRENT" = "1" ]; then
  say "current umschalten"
  run ln -sfn "releases/$VERSION" "$ROOT/.current.new"
  run mv -T "$ROOT/.current.new" "$ROOT/current"
  viewer_neustarten
else
  say "current bleibt auf $(current_target || echo '—')"
fi

echo
if [ "$SET_CURRENT" = "1" ]; then
  echo "Aktiv: $VERSION (Läufe ohne --release nutzen es)"
else
  echo "Bereitgestellt: $VERSION"
  echo "Lauf damit:     ./run-task --release $VERSION <repo> <issue>"
fi
echo "Zurückrollen:   ./scripts/deploy-release.sh --rollback"
echo "Aufräumen:      ./scripts/deploy-release.sh --prune --keep $KEEP_N"
