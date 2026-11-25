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
    # Der Guard gehört zur Sitzung: bleibt er am Netz hängen, scheitert `network rm`
    # und jede gekillte Sitzung lässt 128 MB plus ein Netz zurück (gemessen 25.11.).
    # Namen sind deterministisch, deshalb funktioniert der Fallback auch für
    # session.json aus der Zeit vor diesem Fix.
    names = {
        "agent": session.get("agent") or f"ce-agent-{sid}",
        "proxy": session.get("proxy") or f"ce-proxy-{sid}",
        "guard": session.get("guard") or f"ce-guard-{sid}",
    }
    for key in ("agent", "proxy", "guard"):
        proc = subprocess.run(["docker", "rm", "-f", names[key]], capture_output=True, timeout=60)
        if proc.returncode != 0:
            text = (proc.stderr or b"").decode(errors="replace")
            if "No such container" not in text:
                print(f"warnung: {key} {names[key]} nicht entfernt: {text.strip()[:120]}", file=sys.stderr)

    leftover: list[str] = []
    if session.get("network"):
        proc = subprocess.run(["docker", "network", "rm", session["network"]], capture_output=True, timeout=60)
        if proc.returncode != 0:
            text = (proc.stderr or b"").decode(errors="replace")
            if "No such network" not in text:
                leftover.append(session["network"])
                print(f"warnung: Netz {session['network']} bleibt: {text.strip()[:160]}", file=sys.stderr)

    session["state"] = "stopped"
    session["stopped"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    session_file.write_text(json.dumps(session, indent=1))

    audit = Audit(run_dir / "audit.jsonl", sid)
    try:
        audit.event("session", event="kill-switch", by="ses-stop")
    finally:
        audit.close()

    if leftover:
        print(f"stopped {sid}, aber nicht sauber: {', '.join(leftover)} — Reste prüfen "
              f"(docker ps --filter name=ce-)", file=sys.stderr)
        return 1
    print(f"stopped {sid} (agent {names['agent']}, guard {names['guard']})")
    return 0
