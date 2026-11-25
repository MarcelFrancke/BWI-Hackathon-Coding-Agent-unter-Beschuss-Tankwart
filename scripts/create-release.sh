#!/usr/bin/env bash
# Tag + Release-Seite über die GitLab-Releases-API anlegen (läuft in der Pipeline).
#
#   ./scripts/create-release.sh 0.2.0
#   ./scripts/create-release.sh 0.2.0-alpha.33 --name "Alpha 0.2.0-alpha.33"
#
# Warum nicht das YAML-Keyword `release:`? Das braucht release-cli oder glab im Image;
# unsere Jobs laufen in python:3.12, dort ist beides nicht vorhanden (Job starb mit
# exit 127 "release-cli: command not found"). Die API kann den Tag mit anlegen (`ref`).
#
# Authentifizierung: CI_JOB_TOKEN (in der Pipeline vorhanden). Ein vorhandener Tag
# antwortet mit HTTP 409 und gilt als "nichts zu tun".
#
# Achtung: ein so (per Job-Token) angelegter Tag startet KEINE neue Pipeline. Um zu
# deployen, die Pipeline für den Tag starten (CI/CD -> Pipelines -> New pipeline, Ref = Tag).

set -euo pipefail

VERSION=${1:?Version fehlt (z. B. 0.2.0 oder 0.2.0-alpha.33)}
shift || true
REF=${CI_COMMIT_SHA:-$(git rev-parse HEAD)}
NAME="Release $VERSION"
DESC="Automatisch aus den Conventional Commits abgeleitet (scripts/next_version.py)."

while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF=$2; shift 2 ;;
    --name) NAME=$2; shift 2 ;;
    --description) DESC=$2; shift 2 ;;
    *) echo "create-release: unbekannte Option $1" >&2; exit 64 ;;
  esac
done

: "${CI_API_V4_URL:?create-release: nur in der Pipeline (CI_API_V4_URL fehlt)}"
: "${CI_PROJECT_ID:?create-release: nur in der Pipeline (CI_PROJECT_ID fehlt)}"
: "${CI_JOB_TOKEN:?create-release: nur in der Pipeline (CI_JOB_TOKEN fehlt)}"

antwort=$(mktemp)
trap 'rm -f "$antwort"' EXIT

code=$(curl -sS -o "$antwort" -w '%{http_code}' -X POST \
  -H "JOB-TOKEN: $CI_JOB_TOKEN" \
  "$CI_API_V4_URL/projects/$CI_PROJECT_ID/releases" \
  --data-urlencode "name=$NAME" \
  --data-urlencode "tag_name=$VERSION" \
  --data-urlencode "ref=$REF" \
  --data-urlencode "description=$DESC")

echo "Releases-API: HTTP $code (Tag $VERSION auf ${REF:0:8})"
head -c 400 "$antwort" 2>/dev/null || true
echo
case "$code" in
  201) echo "Tag $VERSION angelegt" ;;
  409) echo "Tag $VERSION existiert schon - nichts zu tun" ;;
  401|403)
    echo "create-release: dem Job-Token fehlt das Recht (HTTP $code)." >&2
    echo "  Prüfen: Settings -> CI/CD -> Job-Token-Permissions, oder den Tag von Hand pushen." >&2
    exit 1 ;;
  *)
    echo "create-release: Tag/Release konnte nicht angelegt werden (HTTP $code)" >&2
    exit 1 ;;
esac
