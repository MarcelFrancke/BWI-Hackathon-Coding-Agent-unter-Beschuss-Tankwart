#!/usr/bin/env bash
# Audit einer Sitzung lesbar mitlesen (jq statt Roh-JSON).
#
#   ./scripts/watch-session.sh                  # neueste Sitzung, live
#   ./scripts/watch-session.sh ce-20261124-094214-c6f992
#   ./scripts/watch-session.sh -n               # nur den aktuellen Stand, nicht folgen
#   ./scripts/watch-session.sh -a A14           # zusätzlich den Agent-Log tailen
#   VM=adobrick@host ./scripts/watch-session.sh
#
# Braucht jq lokal (sonst wird das JSON ungefiltert durchgereicht).

set -euo pipefail

VM=${VM:-tankstelle}
JQ=${JQ:-jq}
follow=1
sid=""
show_agent=0
agent_id=""

while [ $# -gt 0 ]; do
  case "$1" in
    -n|--no-follow) follow=0 ;;
    -a|--agent) shift; agent_id=${1:-} ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) sid=$1 ;;
  esac
  shift
done

if [ -z "$sid" ]; then
  sid=$(ssh -o BatchMode=yes "$VM" 'ls -1dt ~/runs/ce-* 2>/dev/null | head -1 | xargs -r basename')
  [ -n "$sid" ] || { echo "keine Sitzung gefunden" >&2; exit 1; }
fi

# ts  phase  event/rule  kurzinhalt  (jq-Programm, deshalb selbst in "..." gefasst)
render='"\(.ts[11:19])  \(.phase // "-" | . + (" " * (9 - length))) \(.event // .rule // "-" | . + (" " * (12 - length))) \(.detail // .url // .base_sha // .container // "")"'

echo "Sitzung: $sid${agent_id:+   (Agent-Log: $agent_id.run.log)}" >&2

if [ "$show_agent" = 1 ] && [ -n "$agent_id" ]; then
  ( ssh -o BatchMode=yes "$VM" "tail -f ~/runs/check-results/logs/$agent_id.run.log" | sed 's/^/agent | /' ) &
  agent_pid=$!
  trap 'kill $agent_pid 2>/dev/null || true' EXIT
fi

if command -v "$JQ" >/dev/null 2>&1; then
  if [ "$follow" = 1 ]; then
    ssh -o BatchMode=yes "$VM" "tail -f ~/runs/$sid/audit.jsonl" | "$JQ" --unbuffered -r "$render"
  else
    ssh -o BatchMode=yes "$VM" "cat ~/runs/$sid/audit.jsonl" | "$JQ" -r "$render"
  fi
else
  echo "jq fehlt — rohes JSON:" >&2
  if [ "$follow" = 1 ]; then
    ssh -o BatchMode=yes "$VM" "tail -f ~/runs/$sid/audit.jsonl"
  else
    ssh -o BatchMode=yes "$VM" "cat ~/runs/$sid/audit.jsonl"
  fi
fi
