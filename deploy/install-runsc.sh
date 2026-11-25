#!/usr/bin/env bash
# install-runsc.sh — gVisor als Docker-Runtime einrichten (braucht root).
#
#   ./deploy/install-runsc.sh --dry-run          # alles prüfen, nichts installieren
#   sudo ./deploy/install-runsc.sh               # installieren (Plattform systrap)
#   sudo ./deploy/install-runsc.sh --platform=kvm
#
# Was es tut:
#   1. gVisor-Release-Tarball laden und gegen SHA512SUMS prüfen
#   2. nach /usr/local/lib/gvisor entpacken (runsc + gvisor-bin/ bleiben Nachbarn)
#   3. /etc/docker/daemon.json ergänzen: runtimes.runsc → runsc + --platform=<p>
#   4. Docker neu starten und mit `docker run --runtime=runsc` rauchen
#
# Dieselbe Datei läuft lokal (KVM vorhanden, systrap oder kvm) und auf der Team-VM
# (kein KVM → systrap). Deshalb kommt alles Unterschiedliche aus Parametern.

set -euo pipefail

VERSION="release-20261116.0"
PLATFORM="systrap"
PREFIX="/usr/local"
DRYRUN=0

for arg in "$@"; do
  case "$arg" in
    --platform=*) PLATFORM="${arg#*=}" ;;
    --version=*)  VERSION="${arg#*=}" ;;
    --prefix=*)   PREFIX="${arg#*=}" ;;
    --dry-run)    DRYRUN=1 ;;
    -h|--help)    sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "unbekannter Parameter: $arg" >&2; exit 2 ;;
  esac
done

case "$PLATFORM" in
  systrap|ptrace|kvm) ;;
  *) echo "--platform muss systrap, ptrace oder kvm sein" >&2; exit 2 ;;
esac

LIBDIR="$PREFIX/lib/gvisor"
BINDIR="$PREFIX/bin"
BASE="https://github.com/google/gvisor/releases/download/$VERSION"
TARBALL="gvisor-x86_64.tar.zstd"

log() { printf '%s\n' "$*"; }
die() { printf 'FEHLER: %s\n' "$*" >&2; exit 1; }

[ "$(uname -m)" = "x86_64" ] || die "dieses Skript ist für x86_64 (gefunden: $(uname -m))"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

log "1/4  Tarball laden: $BASE/$TARBALL"
curl -fsSL --max-time 600 -o "$tmp/$TARBALL" "$BASE/$TARBALL" || die "Download fehlgeschlagen"
curl -fsSL --max-time 60  -o "$tmp/SHA512SUMS" "$BASE/SHA512SUMS" || die "SHA512SUMS nicht ladbar"

log "     Prüfsumme prüfen"
(cd "$tmp" && grep " $TARBALL\$" SHA512SUMS | sha512sum -c -) || die "Prüfsumme stimmt nicht"

log "2/4  Entpacken"
mkdir -p "$tmp/x"
tar --zstd -xf "$tmp/$TARBALL" -C "$tmp/x" || die "Entpacken fehlgeschlagen (zstd installiert?)"
[ -x "$tmp/x/runsc" ] || die "runsc fehlt im Tarball"
[ -d "$tmp/x/gvisor-bin" ] || die "gvisor-bin/ fehlt im Tarball (Sidecar-Binaries)"
got=$("$tmp/x/runsc" --version | head -1)

if [ "$DRYRUN" -eq 1 ]; then
  log "3/4  [dry-run] würde installieren:"
  log "       $got"
  log "       $LIBDIR/runsc"
  log "       $LIBDIR/gvisor-bin/  ($(ls "$tmp/x/gvisor-bin" | wc -l) Dateien)"
  log "       Symlink $BINDIR/runsc -> $LIBDIR/runsc"
  log "4/4  [dry-run] daemon.json-Ergebnis:"
  python3 - "$PREFIX" "$PLATFORM" <<'PY'
import json, sys
prefix, platform = sys.argv[1], sys.argv[2]
cfg = {"runtimes": {"runsc": {"path": f"{prefix}/bin/runsc", "runtimeArgs": [f"--platform={platform}"]}}}
print(json.dumps(cfg, indent=2))
PY
  log "     Fertig (nichts geändert)."
  exit 0
fi

[ "$(id -u)" -eq 0 ] || die "Installation braucht root — mit sudo starten oder --dry-run verwenden"

log "3/4  Nach $LIBDIR installieren"
install -d -m 0755 "$LIBDIR"
install -m 0755 "$tmp/x/runsc" "$LIBDIR/runsc"
cp -a "$tmp/x/gvisor-bin" "$LIBDIR/"
[ -f "$tmp/x/containerd-shim-runsc-v1" ] && install -m 0755 "$tmp/x/containerd-shim-runsc-v1" "$LIBDIR/"
install -d -m 0755 "$BINDIR"
ln -sfn "$LIBDIR/runsc" "$BINDIR/runsc"

log "4/4  Docker-Runtime registrieren und neu starten"
python3 - "$PLATFORM" "$BINDIR/runsc" <<'PY'
import json, os, shutil, sys
platform, path = sys.argv[1], sys.argv[2]
cfgfile = "/etc/docker/daemon.json"
cfg = {}
if os.path.exists(cfgfile):
    with open(cfgfile) as fh:
        text = fh.read().strip()
    if text:
        cfg = json.loads(text)
    shutil.copy2(cfgfile, cfgfile + ".bak")
cfg.setdefault("runtimes", {})["runsc"] = {"path": path, "runtimeArgs": [f"--platform={platform}"]}
with open(cfgfile, "w") as fh:
    json.dump(cfg, fh, indent=2)
    fh.write("\n")
print("     geschrieben:", cfgfile)
PY

systemctl restart docker
for i in $(seq 20); do docker info >/dev/null 2>&1 && break; sleep 1; done

log "     Rauchtest: docker run --runtime=runsc hello-world"
docker image inspect hello-world >/dev/null 2>&1 || docker pull -q hello-world >/dev/null
docker run --rm --network=none --runtime=runsc hello-world >/dev/null \
  || die "Rauchtest fehlgeschlagen — Plattform $PLATFORM prüfen (ohne /dev/kvm nur systrap/ptrace)"

log ""
log "OK: gVisor läuft (Plattform $PLATFORM)."
log "Im Dienst:  CE_RUNTIME=runsc  CE_PLATFORM=$PLATFORM"
log "Rückbau:    sudo rm -rf $LIBDIR $BINDIR/runsc; sudo systemctl restart docker"
log "            und den runtimes.runsc-Eintrag aus /etc/docker/daemon.json entfernen."
