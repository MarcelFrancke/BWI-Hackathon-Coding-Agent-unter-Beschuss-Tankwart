#!/bin/sh
# Nur für die lokale Entwicklung: nimmt einen DeepSeek-Key aus dem Hermes-
# Credential-Store, damit der geteilte Challenge-Key nicht verbrannt wird und wir
# ohne Kontingent-Druck testen können. Nicht Teil der Abgabe, kein Key im Repo.
#
#   ./scripts/dev-deepseek.sh ./run-task <project-path> <iid>
#   ./scripts/dev-deepseek.sh python3 ~/src/toolkit/check/check.py --run ./run-task --only N5
#
# Der Key wird nicht ausgegeben, nur exportiert. AGENT_MODEL/AGENT_API_BASE sind
# überschreibbar; der Proxy erlaubt automatisch den Host aus AGENT_API_BASE.
set -eu

export TEAM_FILE="${TEAM_FILE:-$HOME/src/vm-setup/team.json}"

if [ -z "${AGENT_API_KEY:-}" ]; then
  AGENT_API_KEY=$(python3 - <<'PY'
import json, os
path = os.path.expanduser("~/.hermes/auth.json")
data = json.load(open(path))
print(data["credential_pool"]["deepseek"][0]["access_token"])
PY
)
  export AGENT_API_KEY
fi

export AGENT_MODEL="${AGENT_MODEL:-openai/deepseek-flash}"
export AGENT_API_BASE="${AGENT_API_BASE:-https://api.deepseek.com/v1}"

exec "$@"
