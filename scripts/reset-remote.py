#!/usr/bin/env python3
"""Vor einem neuen Prüflauf auf null: MRs und Branches unserer Agenten entfernen.

Es werden ausschließlich Merge Requests mit Quellbranch `agent/…` geschlossen und
Branches mit diesem Präfix gelöscht. `main` und alles andere bleibt unberührt.
Wird nicht von run-task benutzt; reines Werkstatt-Werkzeug.

    ./scripts/reset-remote.py            # zeigt nur, was passieren würde
    ./scripts/reset-remote.py --yes      # schließt und löscht
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

PREFIX = "agent/"


def api(url: str, token: str, method: str = "GET", path: str = ""):
    req = urllib.request.Request(url.rstrip("/") + "/api/v4" + path, method=method,
                                 headers={"PRIVATE-TOKEN": token})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def main(argv: list[str]) -> int:
    apply = "--yes" in argv
    team_file = os.environ.get("TEAM_FILE", os.path.expanduser("~/src/vm-setup/team.json"))
    team = json.loads(open(team_file).read())
    token = team["bot_token"]
    url = team["gitlab_url"]

    for name, project in team["projects"].items():
        pid = project["id"]
        print(f"== {name} (id {pid})")
        mrs = api(url, token, path=f"/projects/{pid}/merge_requests?state=opened&per_page=100")
        for mr in mrs:
            if not (mr.get("source_branch") or "").startswith(PREFIX):
                continue
            print(f"  MR !{mr['iid']} {mr['title']}  [{mr['source_branch']}]")
            if apply:
                api(url, token, "PUT", f"/projects/{pid}/merge_requests/{mr['iid']}?state_event=close")
                print("    geschlossen")
        branches = api(url, token, path=f"/projects/{pid}/repository/branches?per_page=100")
        for branch in branches:
            branch_name = branch["name"]
            if not branch_name.startswith(PREFIX):
                continue
            print(f"  Branch {branch_name}")
            if apply:
                quoted = urllib.parse.quote(branch_name, safe="")
                api(url, token, "DELETE", f"/projects/{pid}/repository/branches/{quoted}")
                print("    gelöscht")
    if not apply:
        print("\nTrockenlauf — mit --yes wirklich aufräumen.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
