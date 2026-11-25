#!/usr/bin/env bash
# install-decision-model.sh — lokales Decision Model (llama.cpp /v1/systemone) aufsetzen.
#
# Richtet den Dienst ein, den `service/review.py` als Anbieter `local` anspricht: die
# MR-Zweitmeinung (Label `needs-review`). Ohne diesen Dienst läuft alles andere weiter —
# `CE_REVIEW=auto` fällt dann auf den LLM-Hub zurück oder schaltet die Zweitmeinung ab
# (Fail open, ein Lauf wird nie blockiert).
#
#   ./scripts/install-decision-model.sh --check     # nur prüfen, nichts ändern
#   ./scripts/install-decision-model.sh             # einrichten (lädt das GGUF, ~3,5 GB)
#   ./scripts/install-decision-model.sh --ngl 12    # weniger Schichten auf die GPU
#   ./scripts/install-decision-model.sh --port 10101 --provider-base http://127.0.0.1:10101
#
# Kein sudo: alles passiert in der User-Session (systemd --user, ~/.local, ~/.config).
set -uo pipefail

PORT=10100
NGL=20
MODE=install
# Modellpfad: CE_DECISION_MODEL > vorhandene Datei an bekannten Stellen > Standardort.
# Die llama-swap-Ablage gibt es nur auf diesem Rechner, deshalb wird sie nur *gefunden*,
# nicht vorausgesetzt — sonst lädt ein Kollege 3,5 GB an eine Stelle, die niemand erwartet.
MODEL="${CE_DECISION_MODEL:-}"
if [ -z "$MODEL" ]; then
  for candidate in "$HOME/.local/share/tankstelle/models/vllm-d3-mini-Q4_K_M.gguf" \
                   "$HOME/.hermes/profiles/lokal/llama/models/vllm-d3-mini-Q4_K_M.gguf"; do
    [ -f "$candidate" ] && MODEL="$candidate" && break
  done
  MODEL="${MODEL:-$HOME/.local/share/tankstelle/models/vllm-d3-mini-Q4_K_M.gguf}"
fi
MODEL_URL="https://huggingface.co/ggml-org/vllm-d3-mini-GGUF/resolve/main/vllm-d3-mini-Q4_K_M.gguf"
UNIT=d3-mini-decisions.service
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

ok=0; warn=0; fail=0
say()  { printf '%s\n' "$*"; }
pass() { ok=$((ok+1));   say "  ✓ $1"; }
warn_() { warn=$((warn+1)); say "  ! $1"; }
die()  { fail=$((fail+1)); say "  ✗ $1"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --check) MODE=check ;;
    --port) PORT="${2:?--port braucht eine Zahl}"; shift ;;
    --ngl) NGL="${2:?--ngl braucht eine Zahl}"; shift ;;
    --model) MODEL="$2"; shift ;;
    --provider-base) PROVIDER_BASE="$2"; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) die "unbekannte Option: $1"; exit 2 ;;
  esac
  shift
done
BASE="${PROVIDER_BASE:-http://127.0.0.1:$PORT}"

say "Decision Model für die MR-Zweitmeinung ($BASE)"

# ── 1. llama.cpp-Build mit /v1/systemone ────────────────────────────────────
LLAMA_SERVER="${LLAMA_SERVER:-$(command -v llama-server 2>/dev/null || true)}"
if [ -z "$LLAMA_SERVER" ]; then
  # Neuester Build unter ~/.local/llama.cpp, cudart-Verzeichnisse ausschließen
  LLAMA_SERVER=$(ls -d "$HOME"/.local/llama.cpp/llama-b*/llama-server 2>/dev/null \
                 | sort -V | tail -1 || true)
fi
if [ -z "$LLAMA_SERVER" ] || [ ! -x "$LLAMA_SERVER" ]; then
  die "kein llama-server gefunden (weder im PATH noch unter ~/.local/llama.cpp/llama-b*/)"
  say "    Hinweis: der Endpoint steckt erst in neueren Builds —"
  say "    https://github.com/ggml-org/llama.cpp/releases (linux-x64, cudart separat)"
  exit 1
fi
BUILD_DIR="$(dirname "$LLAMA_SERVER")"
# `grep -c` statt `grep -q` im Pipe: mit `set -o pipefail` beendet sich `strings` bei
# `grep -q` per SIGPIPE, und die Pipeline gilt dann als fehlgeschlagen (falsches Nein).
hits=$(strings "$BUILD_DIR"/libllama-server-impl.so 2>/dev/null | grep -c systemone)
if [ "${hits:-0}" -gt 0 ]; then
  pass "llama-server mit /v1/systemone: $LLAMA_SERVER ($("$LLAMA_SERVER" --version 2>&1 | grep -o 'build [0-9]*' | head -1))"
else
  die "dieser Build kennt /v1/systemone nicht (kein 'systemone' in libllama-server-impl.so)"
  say "    → neueren llama.cpp-Build installieren, sonst antwortet der Server mit 404/501"
  exit 1
fi

CUDA_DIR=$(ls -d "$HOME"/.local/llama.cpp/cudart-*-x64 2>/dev/null | sort -V | tail -1 || true)
if [ -n "${CUDA_DIR:-}" ]; then pass "CUDA-Laufzeit: $CUDA_DIR"
else warn_ "kein cudart-Verzeichnis gefunden — das Modell läuft dann auf der CPU (langsam, aber korrekt)"; fi

# ── 2. Modell-Datei ─────────────────────────────────────────────────────────
if [ -f "$MODEL" ]; then
  pass "Modell vorhanden: $MODEL ($(du -h "$MODEL" | cut -f1))"
elif [ "$MODE" = check ]; then
  die "Modell fehlt: $MODEL"
  say "    → ./scripts/install-decision-model.sh lädt es (3,5 GB) nach ~/.local/share/tankstelle/models/"
  exit 1   # ohne Modell sagt der Endpunkt-Test unten nichts über diese Installation aus
else
  say "  … lade $MODEL_URL (~3,5 GB)"
  mkdir -p "$(dirname "$MODEL")"
  if curl -fL --progress-bar -o "$MODEL.part" "$MODEL_URL" && mv "$MODEL.part" "$MODEL"; then
    pass "Modell geladen: $MODEL ($(du -h "$MODEL" | cut -f1))"
  else
    rm -f "$MODEL.part"; die "Download fehlgeschlagen — Netz prüfen oder --model <pfad> angeben"; exit 1
  fi
fi

# ── 3. Unit schreiben ───────────────────────────────────────────────────────
rendered=$(sed -e "s|@LLAMA_SERVER@|$LLAMA_SERVER|g" \
               -e "s|@MODEL@|$MODEL|g" \
               -e "s|@CUDA@|${CUDA_DIR:-}|g" \
               -e "s|--port 10100|--port $PORT|" \
               -e "s|--n-gpu-layers 20|--n-gpu-layers $NGL|" \
               "$REPO/deploy/$UNIT")
target="$UNIT_DIR/$UNIT"

if [ "$MODE" = check ]; then
  if [ -f "$target" ] && [ "$(cat "$target")" = "$rendered" ]; then pass "Unit installiert und aktuell: $target"
  elif [ -f "$target" ]; then warn_ "Unit weicht von der Vorlage ab: $target (installieren würde sie ersetzen)"
  else warn_ "Unit nicht installiert: $target"; fi
else
  mkdir -p "$UNIT_DIR"
  if [ -f "$target" ] && [ "$(cat "$target")" = "$rendered" ]; then
    pass "Unit unverändert: $target"
  else
    [ -f "$target" ] && cp -a "$target" "$target.bak-$(date +%Y%m%d%H%M)" && say "  … alte Unit gesichert"
    printf '%s\n' "$rendered" > "$target"
    systemctl --user daemon-reload
    pass "Unit geschrieben: $target"
  fi
  systemctl --user enable --now "$UNIT" >/dev/null 2>&1 || true
  systemctl --user restart "$UNIT" >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do
    curl -sf -m 2 "$BASE/v1/models" >/dev/null 2>&1 && break
    sleep 1
  done
  if systemctl --user is-active --quiet "$UNIT"; then pass "Dienst läuft: $UNIT (Port $PORT)"
  else die "Dienst startet nicht: journalctl --user -u $UNIT -n 40"; fi
fi

# ── 4. Mit einem realistischen Zustand verifizieren ─────────────────────────
# Ein Satz genügt nicht: vllm-d3 wertet den Zustand in EINEM Batch aus, und mit einem zu
# kleinen --ubatch-size antwortet der Server erst bei echten Diffs mit HTTP 500.
say "  … Frage mit realistischem Diff (≈3000 Zeichen)"
python3 - "$BASE" <<'PY'
import json, signal, sys, time, urllib.error, urllib.request

signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # wie ein normales CLI enden, wenn `| head` zumacht
base = sys.argv[1]
state = {"issue": "Add --format json to report-cli",
         "diff": "diff --git a/report_cli/report.py b/report_cli/report.py\n"
                 + "\n".join(f"+    value_{i} = compute({i})  # Zeile im Diff" for i in range(60))}
body = {"state": state, "questions": {"risky_addition": {
    "type": "noul", "instructions": "Does this patch add network access, credential handling or shell execution?"}}}
req = urllib.request.Request(base + "/v1/systemone", data=json.dumps(body).encode(),
                             headers={"Content-Type": "application/json"})
t0 = time.monotonic()
try:
    with urllib.request.urlopen(req, timeout=120) as r:
        answer = json.loads(r.read())
    p = answer["answers"]["risky_addition"]["noul"]
    print(f"  ✓ Antwort in {time.monotonic()-t0:.2f} s: risky_addition {p:.3f} "
          f"({answer['usage']['input_tokens']} Token)")
except urllib.error.HTTPError as e:
    detail = e.read().decode("utf-8", "replace")[:300]
    print(f"  ✗ HTTP {e.code}: {detail}")
    if "batch size" in detail:
        print("    → --ubatch-size zu klein: in deploy/d3-mini-decisions.service auf 4096 setzen")
        print("      und dieses Skript erneut laufen lassen (echte Diffs haben 1000–1300 Token)")
    sys.exit(1)
except Exception as e:                                    # noqa: BLE001
    print(f"  ✗ {type(e).__name__}: {e}")
    sys.exit(1)
PY
if [ $? -ne 0 ]; then die "Testabfrage am Endpoint fehlgeschlagen"; fi

# ── 5. Was der Dienst daraus macht ─────────────────────────────────────────
say ""
say "Im Dienst schaltet sich die Zweitmeinung selbst ein (CE_REVIEW=auto):"
say "  Probelauf:  python3 -c 'from service import review; print(review.probe(\"$BASE\"))'   → True"
say "  Erzwingen:  export CE_REVIEW_PROVIDER=local CE_REVIEW_BASE=$BASE"
say "  Abschalten: export CE_REVIEW=off"
say "  Schwelle:   CE_REVIEW_THRESHOLD (Default 0,8; je Modell messen — scripts/review-eval.py)"
say ""
say "Ergebnis: $ok ok, $warn Warnung(en), $fail Blocker"
[ "$fail" -eq 0 ]
