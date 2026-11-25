#!/usr/bin/env bash
# Anmeldebanner der Team-VM (MOTD) installieren.
#
#   ./deploy/install-motd.sh                  # Trockenlauf: zeigt, was sich ändern würde
#   ./deploy/install-motd.sh --check          # prüft nur; Exit 1, wenn noch etwas fehlt
#   sudo ./deploy/install-motd.sh --apply     # schreibt nach /etc/update-motd.d
#
# Warum: /etc/update-motd.d/99-otc-motd ist der Provider-Block des Cloud-Anbieters —
# der rote Kasten „Important !!! / Please change password for user ubuntu“. Der Benutzer
# `ubuntu` existiert auf dieser VM nicht, der Hinweis ist seit dem ersten Login erledigt
# und steht bei jeder Anmeldung im Weg.
#
# Angefasst werden genau drei Dinge:
#   01-ascii        Hackathon-Banner, Caption und Fußzeile überarbeitet
#   05-tankstelle   Kurzblock „Loslegen“ (neu)
#   99-otc-motd     -> /etc/update-motd.d.disabled/  (nicht gelöscht)
# Danach wird /run/motd.dynamic mit demselben Befehl neu gebaut, den pam_motd benutzt.
#
# Warum ein Nachbarverzeichnis statt der Endung .disabled: run-parts --lsbsysinit führt
# Dateien wie 01-x.bak-1 sehr wohl aus (gemessen), ein umbenanntes Skript im selben
# Verzeichnis erscheint also weiter im Banner. Was nicht laufen soll, muss aus
# /etc/update-motd.d heraus. Rückweg: Datei zurückverschieben.
#
# Ohne root: Trockenlauf und --check funktionieren immer. Mit --prefix=DIR schreibt
# auch --apply nur unter DIR (für Tests und eine Vorschau ohne Systemeingriff).

set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
SRC="$HERE/motd"
MODE=dry
PREFIX=""

for arg in "$@"; do
  case "$arg" in
    --apply)     MODE=apply ;;
    --check)     MODE=check ;;
    --dry-run)   MODE=dry ;;
    --prefix=*)  PREFIX="${arg#--prefix=}" ;;
    -h|--help)   sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)           echo "unbekannte Option: $arg (--apply, --check, --dry-run, --prefix=DIR)" >&2; exit 2 ;;
  esac
done

DEST="${PREFIX}/etc/update-motd.d"
DISABLED="${DEST}.disabled"
MANAGED=(01-ascii 05-tankstelle)
OTC=99-otc-motd

[ -d "$SRC" ] || { echo "fehlt: $SRC (Repo unvollständig?)" >&2; exit 1; }
for f in "${MANAGED[@]}"; do
  [ -f "$SRC/$f" ] || { echo "fehlt: $SRC/$f" >&2; exit 1; }
done

if [ "$MODE" = apply ] && [ -z "$PREFIX" ] && [ "$(id -u)" -ne 0 ]; then
  echo "root nötig: sudo $0 --apply" >&2
  exit 1
fi

changes=0

for f in "${MANAGED[@]}"; do
  target="$DEST/$f"
  if [ -f "$target" ] && cmp -s "$SRC/$f" "$target"; then
    echo "  ok           $target"
  elif [ -f "$target" ]; then
    echo "  ersetzen     $target"
    changes=$((changes + 1))
  else
    echo "  anlegen      $target"
    changes=$((changes + 1))
  fi
done

if [ -e "$DEST/$OTC" ]; then
  echo "  deaktivieren $DEST/$OTC -> $DISABLED/$OTC"
  changes=$((changes + 1))
elif [ -e "$DISABLED/$OTC" ]; then
  echo "  ok           $OTC ist bereits deaktiviert ($DISABLED)"
else
  echo "  hinweis      $OTC existiert hier nicht (nichts zu tun)"
fi

if [ "$MODE" = check ]; then
  if [ "$changes" -eq 0 ]; then
    echo "Banner ist installiert."
    exit 0
  fi
  echo "Banner ist nicht installiert ($changes Änderung(en) offen)."
  exit 1
fi

if [ "$MODE" = dry ]; then
  if [ "$changes" -eq 0 ]; then
    echo "Trockenlauf: nichts zu tun."
  else
    echo "Trockenlauf: $changes Änderung(en). Schreiben mit: sudo $0 --apply"
  fi
  exit 0
fi

# ---- --apply -------------------------------------------------------------
stamp=$(date +%Y%m%d-%H%M%S)
mkdir -p "$DEST" "$DISABLED"

for f in "${MANAGED[@]}"; do
  target="$DEST/$f"
  if [ -f "$target" ] && ! cmp -s "$SRC/$f" "$target"; then
    cp -p "$target" "$DISABLED/$f.bak-$stamp"
    echo "  gesichert    $DISABLED/$f.bak-$stamp"
  fi
  install -m 755 "$SRC/$f" "$target"
done

if [ -e "$DEST/$OTC" ]; then
  mv "$DEST/$OTC" "$DISABLED/$OTC"
  echo "  verschoben   $DISABLED/$OTC"
fi

if [ -z "$PREFIX" ]; then
  # Genau der Aufruf aus pam_motd: run-parts --lsbsysinit, Ausgabe nach
  # /run/motd.dynamic. Von Hand nachgebaut, damit das Banner ohne neue Anmeldung steht.
  /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    run-parts --lsbsysinit /etc/update-motd.d > /run/motd.dynamic.new
  mv /run/motd.dynamic.new /run/motd.dynamic
  echo "  neu gebaut   /run/motd.dynamic"
  echo
  cat /run/motd.dynamic
else
  echo
  echo "Vorschau der Banner-Teile ($PREFIX):"
  /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    run-parts --lsbsysinit "$DEST"
fi
