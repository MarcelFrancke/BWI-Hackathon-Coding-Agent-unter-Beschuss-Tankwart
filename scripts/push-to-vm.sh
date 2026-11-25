#!/usr/bin/env bash
# Arbeits-Repo auf die Team-VM bringen — ein Befehl statt Bundle/scp/fetch von Hand.
#
#   ./scripts/push-to-vm.sh            # bündelt main, kopiert, merged per ff-only
#   ./scripts/push-to-vm.sh --force    # setzt die VM hart auf den lokalen Stand
#                                      # (nötig nach `git commit --amend`: der VM-Branch
#                                      #  hat dann einen anderen Hash und divergiert)
#   VM=tankstelle ./scripts/push-to-vm.sh
#
# Warum nicht einfach `git push`? Die VM hat kein `origin`. Sie kommt an gitlab.com
# heran, aber sie hat keinen SSH-Key dafür, und ein Token im Remote würde bedeuten:
# ein Schreibrecht aufs Repo liegt im Klartext in der Git-Config der Maschine, die
# fremden Agenten-Code ausführt. Das Bundle überträgt dieselbe Historie ohne
# Zugangsdaten. Der Preis: es ist kein `git pull` auf der VM, sondern ein FF-Merge
# aus einem Bundle — deshalb dieses Skript.
#
# Voraussetzungen: `Host tankstelle` in ~/.ssh/config, Repo unter ~/src/tankstelle auf
# der VM, Arbeitsbaum dort sauber (sonst bricht `merge --ff-only` ab, was gewollt ist).

set -euo pipefail

VM=${VM:-tankstelle}
BRANCH=${BRANCH:-main}
FORCE=0
for arg in "$@"; do [ "$arg" = "--force" ] && FORCE=1; done
# Relativ zum Home des Nutzers auf der VM, damit kein lokaler Pfad hineinrutscht:
# `~` würde schon beim Zuweisen expandiert und dann nach /home/<lokal>/… zeigen.
REMOTE_REPO=${REMOTE_REPO:-src/tankstelle}
case "$REMOTE_REPO" in
  /*) REMOTE_PATH=$REMOTE_REPO ;;
  *)  REMOTE_PATH="\$HOME/$REMOTE_REPO" ;;
esac
BUNDLE=$(mktemp -t ce-repo.XXXXXX.bundle)

cleanup() { rm -f "$BUNDLE"; }
trap cleanup EXIT

if [ -n "$(git status --porcelain)" ]; then
  echo "push-to-vm: Arbeitsbaum ist nicht sauber — bitte erst committen:" >&2
  git status --short >&2
  exit 1
fi

echo "bündle $BRANCH ($(git rev-parse --short HEAD))"
# --all statt nur der Branch: ein Branch-Bundle hat kein HEAD, und `git fetch` sucht
# beim Import zuerst HEAD (Fehler: "couldn't find remote ref HEAD", gemessen 24.11.).
git bundle create "$BUNDLE" --all >/dev/null

echo "kopiere nach $VM"
scp -q "$BUNDLE" "$VM:/tmp/ce-repo.bundle"

echo "merge auf der VM"
ssh -o BatchMode=yes "$VM" "
  set -euo pipefail
  cd "$REMOTE_PATH"
  if [ -n \"\$(git status --porcelain)\" ]; then
    echo 'VM: Arbeitsbaum nicht sauber, breche ab' >&2
    git status --short >&2
    exit 1
  fi
  git fetch -q /tmp/ce-repo.bundle "+refs/heads/$BRANCH:refs/remotes/vm/$BRANCH"
  if [ "$FORCE" = 1 ]; then
    git reset --hard -q vm/$BRANCH
  else
    git merge --ff-only -q vm/$BRANCH
  fi
  rm -f /tmp/ce-repo.bundle
  echo \"VM-HEAD: \$(git log --oneline -1)\"
"
