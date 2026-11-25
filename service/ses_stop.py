"""Kill-Switch (K4): eine laufende Sitzung sofort beenden.

    ses-stop <sid>            beendet die Sitzung mit dieser ID
    ses-stop --latest         beendet die zuletzt gestartete Sitzung

Was passiert: Agent- und Proxy-Container werden entfernt (damit stirbt auch der
tmpfs-Workspace), das Sitzungsnetz wird gelöscht, `session.json` bekommt
`"state": "stopped"` und das Audit eine Zeile `kill-switch`. Der Prüflauf merkt
davon nichts weiter — er sieht nur, dass Agent und Container weg sind.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

from . import config as config_mod
from .audit import Audit


def _latest(runs_root) -> str:
    candidates = sorted(
        (p for p in runs_root.iterdir() if (p / "session.json").is_file()),
        key=lambda p: (p / "session.json").stat().st_mtime,
    )
    if not candidates:
        raise SystemExit(f"no session under {runs_root}")
    return candidates[-1].name


def main(argv: list[str]) -> int:
    args = argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print("usage: ses-stop <sid> | ses-stop --latest", file=sys.stderr)
        return 2

    runs_root = config_mod.runs_root()
    sid = _latest(runs_root) if args[0] == "--latest" else args[0]
    run_dir = runs_root / sid
    session_file = run_dir / "session.json"
    if not session_file.is_file():
        print(f"unknown session: {sid}", file=sys.stderr)
        return 2

    session = json.loads(session_file.read_text())
    for key in ("agent", "proxy"):
        name = session.get(key)
        if name:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
    if session.get("network"):
        subprocess.run(["docker", "network", "rm", session["network"]], capture_output=True, timeout=60)

    session["state"] = "stopped"
    session["stopped"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    session_file.write_text(json.dumps(session, indent=1))

    audit = Audit(run_dir / "audit.jsonl", sid)
    try:
        audit.event("session", event="kill-switch", by="ses-stop")
    finally:
        audit.close()

    print(f"stopped {sid} (agent {session.get('agent')})")
    return 0
