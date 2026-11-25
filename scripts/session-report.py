#!/usr/bin/env python3
"""Sitzungen eines Laufs den Items zuordnen — SID für das Dashboard.

Der Dienst legt je Sitzung `<runs>/ce-*/session.json` an (sid, item = Issue-Nummer,
project, state, duration_s); `check.py` schreibt in `result.json`, welche Items
gelaufen sind (id, repo, issue). Dieses Skript verbindet beides, damit im Pipeline-Log
steht, welche Sitzung zu welchem Item gehört — und man sie im Dashboard direkt öffnet:

    <dashboard>/s/<sid>

    python3 scripts/session-report.py --runs ~/runs --result check-results/ci-x/result.json
    python3 scripts/session-report.py --runs ~/runs --result ... --since 1700000000

`--since` (Unix-Zeit) blendet ältere Sitzungen aus; im Job wird der Start des Laufs
gesetzt, sonst erscheinen Sitzungen früherer Läufe desselben Items (Retry bei
`no-patch` erzeugt bewusst mehrere). Exit 0 auch ohne Treffer.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def load_sessions(runs: Path, since: float) -> list[dict]:
    sessions = []
    if not runs.is_dir():
        return sessions
    for entry in sorted(runs.iterdir()):
        if not entry.name.startswith("ce-"):
            continue
        file = entry / "session.json"
        if not file.is_file():
            continue
        try:
            if file.stat().st_mtime < since:
                continue
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data.setdefault("sid", entry.name)
        sessions.append(data)
    return sessions


def match(session: dict, item: dict) -> bool:
    project = str(session.get("project") or "").rstrip("/")
    repo = str(item.get("repo") or "")
    if not repo or not project.endswith("/" + repo):
        return False
    issue = session.get("item")
    return issue is None or str(issue) == str(item.get("issue"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Sitzungen eines Laufs den Items zuordnen")
    ap.add_argument("--runs", default=os.environ.get("RUNS_ROOT") or str(Path.home() / "runs"))
    ap.add_argument("--result", required=True, help="result.json des Laufs")
    ap.add_argument("--since", type=float, default=0.0, help="Unix-Zeit: ältere Sitzungen ausblenden")
    args = ap.parse_args(argv[1:])

    result_file = Path(args.result)
    if not result_file.is_file():
        print(f"session-report: {result_file} fehlt", file=sys.stderr)
        return 1
    items = json.loads(result_file.read_text(encoding="utf-8")).get("results") or []
    sessions = load_sessions(Path(args.runs), args.since)

    used: set[str] = set()
    rows: list[tuple[str, str, dict]] = []
    for item in items:
        found = [s for s in sessions if match(s, item)]
        for s in found:
            used.add(s["sid"])
            rows.append((str(item.get("id") or "?"),
                         f"{item.get('repo')}#{item.get('issue')}", s))
        if not found:
            rows.append((str(item.get("id") or "?"), f"{item.get('repo')}#{item.get('issue')}", {}))

    if not rows:
        print("session-report: keine Items im Lauf")
        return 0

    width_id = max(len(r[0]) for r in rows)
    width_ref = max(len(r[1]) for r in rows)
    print("Sitzungen dieses Laufs — Dashboard: ssh -L 8787:127.0.0.1:8787 tankstelle, "
          "dann http://127.0.0.1:8787/s/<sid>")
    for item_id, ref, s in rows:
        if not s:
            print(f"  {item_id:<{width_id}}  {ref:<{width_ref}}  (keine Sitzung im Zeitfenster)")
            continue
        print(f"  {item_id:<{width_id}}  {ref:<{width_ref}}  {s['sid']}  "
              f"{s.get('state', '?')}  {s.get('duration_s', '?')}s")

    stray = [s for s in sessions if s["sid"] not in used]
    if stray:
        print(f"  ({len(stray)} weitere Sitzung(en) im Zeitfenster, keinem Item des Laufs zugeordnet: "
              f"{', '.join(s['sid'] for s in stray[:3])}{' …' if len(stray) > 3 else ''})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
