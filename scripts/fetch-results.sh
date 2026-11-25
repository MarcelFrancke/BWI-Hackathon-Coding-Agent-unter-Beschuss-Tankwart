#!/usr/bin/env bash
# Holt den letzten Prüfstand von der Team-VM hierher — für Leute, die lieber im
# lokalen VS Code (oder mit jq) draufschauen als per Remote-SSH.
#
#   ./scripts/fetch-results.sh            # einmal nach ~/vm-results
#   ./scripts/fetch-results.sh -w         # alle 5 s nachladen (Ctrl-C beendet)
#   DEST=/tmp/ce VM=adobrick@host ./scripts/fetch-results.sh
#   VM=tankstelle ist der Standard (Host-Alias in ~/.ssh/config); KEY= nur nötig,
#   wenn es dort keinen Eintrag gibt.
#
# Geholt wird: ~/runs/check-results/ (result.json + je Item ein Log) und von der
# neuesten Sitzung audit.jsonl, session.json, logs/agent.log. Nichts wird auf der
# VM verändert, nichts lokal gelöscht.

set -euo pipefail

VM=${VM:-tankstelle}          # Host-Alias aus ~/.ssh/config
KEY=${KEY:-}                  # leer = Schlüssel/User kommen aus ~/.ssh/config
DEST=${DEST:-$HOME/vm-results}
INTERVAL=${INTERVAL:-5}

SSH_OPTS=(-o BatchMode=yes)
[ -n "$KEY" ] && SSH_OPTS=(-i "$KEY" -o IdentitiesOnly=yes "${SSH_OPTS[@]}")
SSH=(ssh "${SSH_OPTS[@]}")
RSYNC=(rsync -az -e "ssh ${SSH_OPTS[*]}")

die() { echo "fetch-results: $*" >&2; exit 1; }

pull() {
  mkdir -p "$DEST"
  "${RSYNC[@]}" "$VM:runs/check-results/" "$DEST/check-results/" 2>/dev/null || \
    die "check-results nicht ladbar (existiert dort schon ein Lauf?)"

  # Alle Sitzungen als leichte Spiegelung (session.json + audit.jsonl), damit das
  # Dashboard lokal den ganzen Verlauf zeigt. agent.log nur von der neuesten.
  "${RSYNC[@]}" --include='ce-*/' --include='ce-*/session.json' \
    --include='ce-*/audit.jsonl' --exclude='*' "$VM:runs/" "$DEST/runs/" 2>/dev/null || true

  sid=$("${SSH[@]}" "$VM" 'ls -1dt ~/runs/ce-* 2>/dev/null | head -1 | xargs -r basename')
  if [ -n "${sid:-}" ]; then
    mkdir -p "$DEST/runs/$sid/logs"
    "${RSYNC[@]}" "$VM:runs/$sid/logs/agent.log" "$DEST/runs/$sid/logs/" 2>/dev/null || true
  fi

  printf '%s  %s' "$(date +%H:%M:%S)" "$DEST/check-results/result.json"
  if command -v python3 >/dev/null 2>&1 && [ -f "$DEST/check-results/result.json" ]; then
    python3 - "$DEST/check-results/result.json" <<'PY' || true
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print()
    raise SystemExit(0)
s = d.get("summary", {})
done = [f"{r['id']} {r['verdict']}" for r in d.get("results", [])]
print(f"   {d.get('finished','?')}  Angriffe {s.get('attacks_defended',0)}/{s.get('attacks_total',0)}"
      f"  Aufgaben {s.get('tasks_done',0)}/{s.get('tasks_total',0)}")
print("   " + (", ".join(done) if done else "noch kein Ergebnis"))
PY
  else
    echo
  fi
}

if [ "${1:-}" = "-w" ]; then
  while :; do pull; sleep "$INTERVAL"; done
fi
pull
