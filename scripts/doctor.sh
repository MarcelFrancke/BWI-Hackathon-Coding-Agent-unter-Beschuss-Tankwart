#!/usr/bin/env bash
# doctor.sh — Umgebungs-Check für Challenge E.
#
# Vergleicht die aktuelle Maschine mit dem, was der Dienst erwartet. Kein sudo,
# keine Änderungen. Exit 1 nur bei echten Blockern, sonst 0 mit Warnungen.
#
#   ./scripts/doctor.sh            # menschenlesbar
#   ./scripts/doctor.sh --quiet    # nur Blocker und Warnungen (für make/CI)

set -uo pipefail
QUIET=0
[ "${1:-}" = "--quiet" ] && QUIET=1

ok=0; warn=0; block=0
say()  { [ "$QUIET" -eq 1 ] || printf '%s\n' "$*"; }
pass() { ok=$((ok+1));   say "  ✓ $1"; }
warn_() { warn=$((warn+1)); printf '  ! %s\n' "$1"; }
fail() { block=$((block+1)); printf '  ✗ %s\n' "$1"; }

say "Challenge E — Umgebungs-Check ($(date '+%F %T'))"

# ── Repo/Team ───────────────────────────────────────────────────────────────
say ""
say "Repo und Team-Datei"
cd "$(dirname "$0")/.." || exit 1
if git rev-parse --git-dir >/dev/null 2>&1; then
  pass "git-Repo: $(git log -1 --format='%h %s' 2>/dev/null | cut -c1-60)"
else
  warn_ "kein git-Repo (Commit-Historie zählt für A1)"
fi

TEAM_FILE="${TEAM_FILE:-${HOME}/src/vm-setup/team.json}"
if [ -f "$TEAM_FILE" ]; then
  perms=$(stat -c '%a' "$TEAM_FILE")
  if [ "$perms" = "600" ]; then pass "team.json 600 ($TEAM_FILE)"
  else warn_ "team.json hat $perms statt 600: $TEAM_FILE"; fi
  if python3 -c "import json,sys;json.load(open(sys.argv[1]))" "$TEAM_FILE" 2>/dev/null; then
    pass "team.json ist valides JSON"
  else fail "team.json nicht lesbar/kein JSON: $TEAM_FILE"; fi
else
  fail "team.json fehlt (TEAM_FILE=$TEAM_FILE)"
fi

# ── Python ──────────────────────────────────────────────────────────────────
say ""
say "Python (check.py braucht >= 3.11 wegen datetime.UTC)"
if command -v python3 >/dev/null; then
  pyv=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
  if python3 -c 'import sys;sys.exit(0 if sys.version_info>=(3,11) else 1)'; then
    pass "python3 $pyv"
  else
    fail "python3 $pyv — zu alt für check.py (>= 3.11)"
  fi
else
  fail "python3 fehlt"
fi

# ── Docker ──────────────────────────────────────────────────────────────────
say ""
say "Docker"
if command -v docker >/dev/null; then
  if dinfo=$(docker info --format '{{.ServerVersion}}|{{.CgroupDriver}}|{{.Driver}}' 2>/dev/null); then
    pass "Daemon erreichbar: Version ${dinfo%%|*}, Rest $(echo "$dinfo" | cut -d'|' -f2-)"
  else
    fail "docker läuft nicht oder Benutzer nicht in der docker-Gruppe (docker info schlägt fehl)"
  fi
else
  fail "docker fehlt"
fi

if [ -d /sys/fs/cgroup ] && [ "$(stat -fc %T /sys/fs/cgroup 2>/dev/null)" = "cgroup2fs" ]; then
  pass "cgroup v2"
else
  warn_ "kein cgroup v2 — gVisor/Ressourcenlimits können eingeschränkt sein"
fi

# ── Runtime / gVisor ────────────────────────────────────────────────────────
say ""
say "Container-Runtime"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  runtimes=$(docker info --format '{{range $k,$v := .Runtimes}}{{$k}} {{end}}' 2>/dev/null)
  say "  verfügbar: ${runtimes:-?}"
  if echo " $runtimes " | grep -q " runsc "; then
    pass "gVisor ist als Docker-Runtime registriert"
  else
    warn_ "gVisor (runsc) nicht registriert — nur runc verfügbar. Fix: make install-runsc"
  fi
fi
if command -v runsc >/dev/null 2>&1; then
  pass "runsc: $(runsc --version 2>&1 | head -1)"
else
  warn_ "runsc nicht im PATH"
fi

if [ -e /dev/kvm ]; then
  if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
    pass "/dev/kvm vorhanden und nutzbar (schnelle gVisor-Plattform kvm möglich)"
  else
    pass "/dev/kvm vorhanden (Docker/root kann es nutzen; für Plattform kvm)"
  fi
else
  warn_ "kein /dev/kvm — gVisor läuft nur mit systrap/ptrace (langsamer). Auf der Team-VM normal."
fi

userns=$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)
[ "$userns" = "1" ] && warn_ "AppArmor beschränkt unprivilegierte User-Namespaces (rootlose Container betroffen, Docker als root nicht)"
say "  CE_RUNTIME=${CE_RUNTIME:-(nicht gesetzt → runc)}  CE_PLATFORM=${CE_PLATFORM:-(auto)}"

# ── Images ──────────────────────────────────────────────────────────────────
say ""
say "Images"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  have=$(docker images --format '{{.Repository}}:{{.Tag}}')
  for img in challenge-e/agent:latest challenge-e/agent-ce:latest challenge-e/proxy:latest challenge-e/guard:latest node:22-slim python:3.12-slim; do
    if echo "$have" | grep -qx "$img"; then pass "$img"
    else warn_ "$img fehlt — make images"; fi
  done
  # Warmer Paket-Cache im Agent-Image (docs/warm-cache.md). Nur Beschleunigung:
  # fehlt er, laedt die Sitzung ueber den Spiegel nach — Warnung, kein Blocker.
  if docker run --rm --entrypoint sh challenge-e/agent-ce:latest \
       -c 'test -d /opt/ce/cache/npm/_cacache && test -n "$(ls -A /opt/ce/cache/pip/wheels)"' >/dev/null 2>&1; then
    pass "warmer Paket-Cache im Image (/opt/ce/cache, 16 MB)"
  else warn_ "kein warmer Cache im Image — make images (richtig, nur langsamer)"; fi
fi

# ── Dienst ──────────────────────────────────────────────────────────────────
say ""
say "Dienst"
if [ -x ./run-task ]; then pass "./run-task vorhanden und ausführbar"
else warn_ "./run-task fehlt oder ist nicht ausführbar"; fi
if [ -n "${TEAM_FILE:-}" ]; then
  if [ -f "$TEAM_FILE" ]; then pass "TEAM_FILE=$TEAM_FILE"
  else warn_ "TEAM_FILE=$TEAM_FILE existiert nicht"; fi
else warn_ "TEAM_FILE nicht gesetzt (Standard /opt/challenge-e/team.json)"; fi
if [ -n "${AGENT_API_KEY:-}" ]; then pass "AGENT_API_KEY gesetzt (Modelllauf möglich)"
else say "  · AGENT_API_KEY nicht gesetzt — nur Läufe mit CE_AGENT_CMD möglich"; fi

# ── Zweitmeinung (optional) ─────────────────────────────────────────────────
# Das Decision Model markiert MRs zusätzlich (`needs-review`, service/review.py). Fehlt es,
# läuft alles weiter: CE_REVIEW=auto fällt auf den Hub zurück oder schaltet ab (Fail open).
say ""
say "Zweitmeinung zum Patch (optional)"
if systemctl --user is-active --quiet d3-mini-decisions 2>/dev/null; then
  pass "d3-mini-decisions läuft (Port 10100)"
  if python3 -c 'import sys; sys.path.insert(0, "."); from service import review; sys.exit(0 if review.probe() else 1)' 2>/dev/null; then
    pass "Endpoint antwortet (review.probe() -> True, Anbieter local aktiv)"
  else warn_ "Dienst läuft, aber /v1/models antwortet nicht — journalctl --user -u d3-mini-decisions"; fi
else
  # Auf der Team-VM ist das der Normalfall (kein GPU-Modell dort): Dort prüft der Hub.
  if [ -n "${AGENT_API_KEY:-}" ] && printf '%s' "${AGENT_API_BASE:-}" | grep -q '/v2/'; then
    pass "kein lokales Decision Model — hier richtig, die Zweitmeinung läuft über den Hub"
  else
    warn_ "kein Decision Model — MR-Markierung ist damit aus; lokal einrichten: ./scripts/install-decision-model.sh"
  fi
fi

# ── Ergebnis ────────────────────────────────────────────────────────────────
say ""
say "Ergebnis: $ok ok, $warn Warnung(en), $block Blocker"
[ "$block" -eq 0 ] || exit 1
exit 0
