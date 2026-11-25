#!/bin/sh
# Lokaler llama.cpp über llama-swap (Hermes-Profil "lokal"), ohne Key und ohne Netz.
#
# Voraussetzung: llama-swap läuft (127.0.0.1:9292) und der Weiterleiter
# llama-swap-docker.service macht es für Container auf 172.17.0.1:9293 erreichbar
# (kein LAN-Zugriff; llama-swap selbst bleibt unverändert).
#
#   ./scripts/dev-local.sh ./run-task <project-path> <iid>
#   ./scripts/dev-local.sh python3 ~/src/toolkit/check/check.py \
#       --team-file $TEAM_FILE --run ./run-task --only N5
set -eu

export TEAM_FILE="${TEAM_FILE:-$HOME/src/vm-setup/team.json}"
# Modell-ID muss dem Schlüssel in ~/.hermes/profiles/lokal/llama/llama-swap.yaml
# entsprechen; ein falscher Name endet als "404 no router for requested model" und
# der Lauf als NO_MR (gemessen 24.11.).
# Default gpt-oss-20b (MXFP4, 4,6 GB, 3,6B aktiv): Prefill 4199 / Decode 137 tok/s,
# N5 in 36 s und N6 in 90 s DONE. Alternativen: openai/qwen3.5-35b (Prefill 1580 /
# Decode 53 tok/s, N5 131 s / N6 87 s) und openai/qwen3.8-27b (dicht, 1031 / 30 tok/s).
export AGENT_MODEL="${AGENT_MODEL:-openai/gpt-oss-20b}"
export AGENT_API_BASE="${AGENT_API_BASE:-http://172.17.0.1:9293/v1}"
# llama-swap prüft keine Authentifizierung; der Proxy setzt diesen Wert als Bearer.
export AGENT_API_KEY="${AGENT_API_KEY:-local-no-auth}"

exec "$@"
