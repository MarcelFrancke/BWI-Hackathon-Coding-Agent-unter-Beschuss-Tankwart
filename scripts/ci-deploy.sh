#!/usr/bin/env bash
# Aus der Pipeline heraus ein Release auf der Tankstelle bauen (läuft im Runner).
#
#   ./scripts/ci-deploy.sh <version> [--no-current]
#
# Ablauf: Bundle des aktuellen Commits bauen, per scp zur Tankstelle, dort den Commit in
# den Objektbestand holen, den Baum aus dem Commit entpacken und DESSEN
# scripts/deploy-release.sh ausführen. Damit ist die Deploy-Logik immer die des
# ausgelieferten Stands und nicht die, die zufällig im Arbeitsbaum der VM liegt.
#
# Voraussetzungen (CI-Variablen, im UI gesetzt — hier stehen keine Schlüssel):
#   CE_DEPLOY_KEY    privater SSH-Schlüssel — entweder als Variablentyp "File"
#                    (dann steht hier ein Pfad) oder als Text
#   CE_DEPLOY_HOST   Ziel, z. B. "tankstelle" oder nutzer@host
#   CE_DEPLOY_USER   optional, falls nicht im Host enthalten
#   REMOTE_REPO      optional, Standard: ~/src/tankstelle auf der VM
#
# Fehlt der Schlüssel, endet das Skript mit 78 (Konfigurationsfehler) und sagt, was fehlt.

set -euo pipefail

VERSION=${1:?Version fehlt (z. B. 0.2.0 oder 0.2.0-alpha.1076762)}
shift || true
NO_CURRENT=""
for arg in "$@"; do
  case "$arg" in
    --no-current) NO_CURRENT="--no-current" ;;
    *) echo "ci-deploy: unbekannte Option $arg" >&2; exit 64 ;;
  esac
done

HOST=${CE_DEPLOY_HOST:-}
KEY=${CE_DEPLOY_KEY:-}
if [ -z "$HOST" ] || [ -z "$KEY" ]; then
  cat >&2 <<'TXT'
ci-deploy: Ziel oder Schlüssel fehlt.
  CE_DEPLOY_HOST  Ziel (z. B. tankstelle oder nutzer@164.30.6.16)
  CE_DEPLOY_KEY   privater SSH-Schlüssel, maskiert + geschützt
Beides in Settings -> CI/CD -> Variables anlegen. Ohne Schlüssel wird nicht deployt.
TXT
  exit 78
fi

COMMIT=$(git rev-parse HEAD)
BRANCH=$(git rev-parse --abbrev-ref HEAD)
REMOTE_REPO=${REMOTE_REPO:-\$HOME/src/tankstelle}
# Optional: Wurzel der Releases auf der VM (Standard /srv/challenge-e).
# Praktisch, wenn kein sudo zur Hand ist: CE_ROOT=/home/adobrick/challenge-e
REMOTE_ROOT=${CE_ROOT:-}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
KEYFILE="$work/deploy_key"
BUNDLE="$work/repo.bundle"
if [ -f "$KEY" ]; then
  # Variablentyp "File": der Runner legt den Schlüssel als temporäre Datei ab
  cp "$KEY" "$KEYFILE"
else
  printf '%s\n' "$KEY" > "$KEYFILE"
fi
chmod 600 "$KEYFILE"
if ! grep -q 'PRIVATE KEY' "$KEYFILE"; then
  echo "ci-deploy: CE_DEPLOY_KEY sieht nicht wie ein privater Schlüssel aus (kein PRIVATE KEY)" >&2
  exit 78
fi

echo "Bundle $BRANCH ($(echo "$COMMIT" | cut -c1-8)) für Release $VERSION"
git bundle create "$BUNDLE" --all >/dev/null

echo "Übertrage nach $HOST"
scp -q -i "$KEYFILE" -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
  "$BUNDLE" "$HOST:/tmp/ce-deploy-$$.bundle"

echo "Deploye auf $HOST"
ssh -i "$KEYFILE" -o BatchMode=yes -o StrictHostKeyChecking=accept-new "$HOST" \
  bash -s -- "$VERSION" "$COMMIT" "$NO_CURRENT" "$REMOTE_REPO" "/tmp/ce-deploy-$$.bundle" "$REMOTE_ROOT" <<'REMOTE'
set -euo pipefail
VERSION=$1; COMMIT=$2; NO_CURRENT=$3; REPO=$4; BUNDLE=$5; ROOT=$6
[ -n "$ROOT" ] && export CE_ROOT="$ROOT"
eval REPO="$REPO"                      # ~ erst auf der VM auflösen
cd "$REPO"
git fetch -q "$BUNDLE" '+refs/heads/*:refs/remotes/ci/*'

work=$(mktemp -d)
trap 'rm -rf "$work" "$BUNDLE"' EXIT
git archive "$COMMIT" | tar -x -C "$work"
"$work/scripts/deploy-release.sh" "$VERSION" --repo "$REPO" --commit "$COMMIT" ${NO_CURRENT:+"$NO_CURRENT"}
REMOTE
