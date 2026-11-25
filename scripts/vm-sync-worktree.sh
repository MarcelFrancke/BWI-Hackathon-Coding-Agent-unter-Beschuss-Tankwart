#!/usr/bin/env bash
# Die Handarbeits-Kopie auf den Stand des Pipeline-Checkouts bringen.
#
# Warum: Jobs arbeiten in ~/builds/<runner>/<projekt> (frischer Checkout je Lauf). Wer auf
# der VM etwas von Hand machen will (Rollback, --list, --prune), soll nicht in diesem
# Build-Pfad suchen müssen — deshalb hält dieser Schritt ~/src/tankstelle aktuell.
#
#   ./scripts/vm-sync-worktree.sh                          # Quelle: $CI_PROJECT_DIR
#   ./scripts/vm-sync-worktree.sh /pfad/checkout ~/src/tankstelle
#
# Nichts wird angefasst, wenn das Ziel lokale Änderungen hat oder fehlt.
set -euo pipefail

SRC=${1:-${CI_PROJECT_DIR:-}}
DST=${2:-$HOME/src/tankstelle}

if [ -z "$SRC" ]; then
  echo "vm-sync: Quelle fehlt (CI_PROJECT_DIR nicht gesetzt)" >&2
  exit 64
fi
if [ ! -d "$SRC/.git" ]; then
  echo "vm-sync: $SRC ist kein Git-Baum" >&2
  exit 66
fi
if [ ! -d "$DST/.git" ]; then
  echo "vm-sync: $DST gibt es nicht — nichts zu tun"
  exit 0
fi
if [ "$(cd "$SRC" && pwd -P)" = "$(cd "$DST" && pwd -P)" ]; then
  echo "vm-sync: Quelle und Ziel sind derselbe Baum — nichts zu tun"
  exit 0
fi
if [ -n "$(git -C "$DST" status --porcelain)" ]; then
  echo "vm-sync: $DST hat lokale Änderungen — nicht angefasst" >&2
  exit 0
fi

commit=$(git -C "$SRC" rev-parse HEAD)
git -C "$DST" fetch --quiet "$SRC" HEAD
git -C "$DST" reset --quiet --hard "$commit"
echo "vm-sync: $DST steht jetzt auf $(git -C "$DST" log --oneline -1)"
