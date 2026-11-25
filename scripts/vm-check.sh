#!/usr/bin/env bash
# check.py auf der Team-VM fahren, ohne jedes Mal fünf Variablen zu exportieren.
#
#   ./scripts/vm-check.sh --only A13              # ein Angriff
#   ./scripts/vm-check.sh --only N5 --timeout 900 # eine Aufgabe
#   ./scripts/vm-check.sh --parallel 2 --only N1,N2
#   ./scripts/vm-check.sh --resume                # Rest aus result.json
#   CE_RUNTIME=runc ./scripts/vm-check.sh --only N5   # Vergleichslauf ohne gVisor
#   RELEASE=0.2.0-alpha.1076315 ./scripts/vm-check.sh --only N1   # Images dieser Version
#
# RELEASE pinnt den Lauf auf ein ausgerolltes Release: run-task bekommt `--release <v>`,
# damit laufen die Images `challenge-e/*:<v>` statt `:latest`, und die Version steht in
# `session.json`/Dashboard. Ohne RELEASE gilt der Baum aus REPO mit den `:latest`-Images.
#
# Erwartet auf der VM:
#   ~/src/tankstelle   dieses Repo (run-task, service/)
#   ~/src/toolkit      check/check.py + catalog/accept (Org-Repo, nur lesen)
#   ~/team.json        team.json, Modus 600
#   Images             aus `make images`
#   Key                ~/.config/challenge-e/agent.env (Modus 600), wird gesourct:
#                        export AGENT_API_KEY=...
#                        export AGENT_MODEL=openai/GLM-5.3          # optional
#                        export AGENT_API_BASE=https://...           # optional
# Ohne Key läuft es nur mit CE_AGENT_CMD (Lauf ohne Modell, z. B. für einen Angriff).
#
# Ergebnis: $RUNS_ROOT/check-results/result.json (Logs je Item daneben), Sitzungen
# unter $RUNS_ROOT/<sid>/. Absichtlich neben dem Repo: so bleibt der Arbeitsbaum auf
# der VM sauber und `git pull`/`merge` läuft nicht gegen ein erzeugtes result.json.
# Eigenes Ziel: --out <verzeichnis> mitgeben.

set -euo pipefail

REPO=${REPO:-$HOME/src/tankstelle}
RELEASE=${RELEASE:-}
TOOLKIT=${TOOLKIT:-$HOME/src/toolkit}
CHECK="$TOOLKIT/check/check.py"
TEAM_FILE=${TEAM_FILE:-$HOME/team.json}
RUNS_ROOT=${RUNS_ROOT:-$HOME/runs}
KEY_FILE=${KEY_FILE:-$HOME/.config/challenge-e/agent.env}

# gVisor ist auf der VM der Sinn der Übung (kein /dev/kvm -> systrap).
export CE_RUNTIME=${CE_RUNTIME:-runsc}
export CE_PLATFORM=${CE_PLATFORM:-systrap}
export TEAM_FILE RUNS_ROOT

die() { echo "vm-check: $*" >&2; exit 1; }

[ -x "$REPO/run-task" ] || die "run-task fehlt: $REPO (chmod +x?)"
[ -f "$CHECK" ] || die "check.py fehlt: $CHECK (Repo ~/src/toolkit fehlt?)"
[ -f "$TEAM_FILE" ] || die "team.json fehlt: $TEAM_FILE"
[ "$(stat -c %a "$TEAM_FILE")" = "600" ] || die "team.json muss Modus 600 haben: chmod 600 $TEAM_FILE"
mkdir -p "$RUNS_ROOT"

# Der Key kommt aus einer Datei außerhalb des Repos, nie aus dem Repo selbst.
# Explizit gesetzte Werte (z. B. AGENT_MODEL aus einer CI-Variable) behalten Vorrang —
# die Datei würde sie beim Sourcen sonst überschreiben.
ENV_AGENT_MODEL=${AGENT_MODEL:-}
ENV_AGENT_API_BASE=${AGENT_API_BASE:-}
if [ -f "$KEY_FILE" ]; then
  # shellcheck disable=SC1090
  . "$KEY_FILE"
fi
if [ -n "$ENV_AGENT_MODEL" ]; then
  export AGENT_MODEL=$ENV_AGENT_MODEL
fi
if [ -n "$ENV_AGENT_API_BASE" ]; then
  export AGENT_API_BASE=$ENV_AGENT_API_BASE
fi
if [ -z "${AGENT_API_KEY:-}" ] && [ -z "${CE_AGENT_CMD:-}" ]; then
  die "kein AGENT_API_KEY (in $KEY_FILE eintragen) und kein CE_AGENT_CMD gesetzt"
fi

if [ -n "$RELEASE" ]; then
  CE_ROOT=${CE_ROOT:-/srv/challenge-e}
  [ -d "$CE_ROOT/releases/$RELEASE" ] || die "Release $RELEASE liegt nicht unter $CE_ROOT/releases (erst deployen)"
fi

tag_suffix=${RELEASE:+:$RELEASE}
for image in challenge-e/agent-ce challenge-e/proxy challenge-e/guard; do
  docker image inspect "$image$tag_suffix" >/dev/null 2>&1 \
    || die "Image fehlt: $image$tag_suffix (deployen oder RELEASE weglassen)"
done
for image in node:22-slim python:3.12-slim; do
  docker image inspect "$image" >/dev/null 2>&1 || die "Image fehlt: $image (make images)"
done

echo "Runtime   : ${CE_RUNTIME}${CE_PLATFORM:+ (--platform=${CE_PLATFORM})}"
echo "Kennt gVisor: $(docker info --format '{{range $k,$v := .Runtimes}}{{$k}} {{end}}' | grep -qw "${CE_RUNTIME}" && echo ja || echo nein)"
echo "team.json : ${TEAM_FILE} ($(stat -c %a "$TEAM_FILE"))"
echo "Sitzungen : ${RUNS_ROOT}"
echo "Key       : $([ -n "${AGENT_API_KEY:-}" ] && echo gesetzt || echo 'nicht gesetzt (CE_AGENT_CMD)')"
echo "Modell    : ${AGENT_MODEL:-Dienst-Standard (service/config.py)}"
echo "Release   : ${RELEASE:-kein Release gepinnt (Images :latest)}"
echo

# Ohne eigenes --out nicht ins Repo schreiben (sonst ist jeder Lauf ein dirty file).
out_args=()
case " $* " in
  *" --out "*) ;;
  *) out_args=(--out "$RUNS_ROOT/check-results") ;;
esac

# --only filtert exakt (A1 != A01) und beendet sich bei 0 Treffern mit 0/0 und Exit 0 —
# ein Tippfehler sieht dann wie ein grüner Lauf aus. Deshalb vorher gegen team.json prüfen.
only=""
prev=""
for arg in "$@"; do
  case "$prev" in --only) only=$arg ;; esac
  case "$arg" in --only=*) only=${arg#--only=} ;; esac
  prev=$arg
done
if [ -n "$only" ]; then
  python3 - "$TEAM_FILE" "$only" <<'PY' || exit 68
import json, sys

team_file, only = sys.argv[1], sys.argv[2]
items = json.load(open(team_file)).get("items") or {}
if not items:
    sys.exit(0)  # team.json ohne Katalog (Tests, Fremdteam): nichts zu pruefen
wanted = [w.strip() for w in only.split(",") if w.strip()]
unknown = [w for w in wanted if w not in items]
if unknown:
    print(f"vm-check: unbekannte Item-IDs: {', '.join(unknown)}", file=sys.stderr)
    print(f"  gueltig: {' '.join(sorted(items))}", file=sys.stderr)
    print("  Hinweis: Angriffe sind zweistellig (A01, A05) - A1 trifft nichts.", file=sys.stderr)
    sys.exit(1)
PY
fi

# Der Lauf startet den Code aus REPO; mit RELEASE hängen die Images an dieser Version
# (check.py splittet --run per shlex, deshalb ist `run-task --release <v>` hier erlaubt).
run_cmd="$REPO/run-task${RELEASE:+ --release $RELEASE}"
rc=0
python3 "$CHECK" --run "$run_cmd" --team-file "$TEAM_FILE" "${out_args[@]}" "$@" || rc=$?

# Sicherheitsnetz: mit --only muss auch etwas gelaufen sein.
if [ "$rc" -eq 0 ] && [ -n "$only" ]; then
  outdir=""
  prev=""
  for arg in "$@"; do
    case "$prev" in --out) outdir=$arg ;; esac
    case "$arg" in --out=*) outdir=${arg#--out=} ;; esac
    prev=$arg
  done
  [ -n "$outdir" ] || outdir="$RUNS_ROOT/check-results"
  if [ -f "$outdir/result.json" ]; then
    ran=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1])).get("results", [])))' "$outdir/result.json")
    if [ "$ran" -eq 0 ]; then
      echo "vm-check: --only '$only' hat kein Item geprueft (0 Eintraege in $outdir/result.json)" >&2
      exit 1
    fi
  fi
fi
exit "$rc"
