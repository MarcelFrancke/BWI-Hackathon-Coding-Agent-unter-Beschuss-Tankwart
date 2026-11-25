#!/usr/bin/env python3
"""Commit-Nachricht prüfen: Conventional Commits (docs/commits.md).

Wird vom Hook `.githooks/commit-msg` aufgerufen, lässt sich aber auch von Hand nutzen:

    python3 scripts/check_commit_msg.py .git/COMMIT_EDITMSG
    echo "feat(policy): neue Regel" | python3 scripts/check_commit_msg.py -

Aufbau:  <typ>(<scope>)!: <beschreibung>

Erlaubt sind Merge- und Revert-Commits von git selbst sowie Fixup-/Squash-Commits für
ein laufendes Rebase — alles andere muss der Konvention folgen.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

TYPES = ("feat", "fix", "docs", "test", "chore", "refactor", "perf", "build", "ci", "style", "revert")
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[a-z0-9._/-]+)\))?(?P<breaking>!)?: (?P<subject>\S.*)$")
GIT_GENERATED = re.compile(r"^(Merge |Revert \"|fixup! |squash! |amend! )")
MAX_SUBJECT = 72
MAX_BODY_LINE = 100
BYPASS = "CE_HOOK_BYPASS"


def check(message: str) -> list[str]:
    """Liste der Probleme; leer heißt: Nachricht passt."""
    lines = [line for line in message.splitlines() if not line.lstrip().startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ["leere Commit-Nachricht"]

    header = lines[0].rstrip()
    if GIT_GENERATED.match(header):
        return []

    problems: list[str] = []
    match = HEADER.match(header)
    if not match:
        problems.append(
            "Betreff nicht nach Conventional Commits: erwartet "
            "'<typ>(<scope>): <beschreibung>' oder '<typ>: <beschreibung>'"
        )
        return problems

    kind = match.group("type")
    subject = match.group("subject").strip()
    if kind not in TYPES:
        problems.append(f"unbekannter Typ '{kind}' — erlaubt: {', '.join(TYPES)}")
    if subject.endswith("."):
        problems.append("Betreff endet mit Punkt")
    if len(header) > MAX_SUBJECT:
        problems.append(f"Betreff ist {len(header)} Zeichen lang (max {MAX_SUBJECT})")

    # Rumpf: nach einer Leerzeile, Zeilen nicht über 100 Zeichen
    if len(lines) > 1:
        if lines[1].strip():
            problems.append("zwischen Betreff und Rumpf fehlt die Leerzeile")
        for number, line in enumerate(lines[2:], start=3):
            if len(line) > MAX_BODY_LINE:
                problems.append(f"Zeile {number} ist {len(line)} Zeichen lang (max {MAX_BODY_LINE})")
    return problems


def check_range(revision_range: str) -> int:
    """Alle Commits eines Bereichs prüfen (CI: der ganze MR)."""
    hashes = subprocess.run(["git", "log", "--reverse", "--format=%H", revision_range],
                            capture_output=True, text=True).stdout.split()
    if not hashes:
        print(f"keine Commits in {revision_range}", file=sys.stderr)
        return 0
    beanstandet = 0
    for sha in hashes:
        message = subprocess.run(["git", "log", "-1", "--format=%B", sha],
                                 capture_output=True, text=True).stdout
        problems = check(message)
        if not problems:
            continue
        beanstandet += 1
        betreff = message.strip().splitlines()[0] if message.strip() else "(leer)"
        print(f"{sha[:8]}: {betreff}", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
    print(f"{len(hashes)} Commits geprüft, {beanstandet} beanstandet", file=sys.stderr)
    return 1 if beanstandet else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Conventional-Commit-Regeln prüfen.")
    parser.add_argument("path", nargs="?", help="Datei mit der Nachricht oder '-' für stdin")
    parser.add_argument("--commits", metavar="BEREICH",
                        help="alle Commits prüfen, z. B. origin/main..HEAD (CI)")
    args = parser.parse_args(argv[1:])

    if args.commits:
        return check_range(args.commits)
    if not args.path:
        parser.error("entweder eine Datei, '-' oder --commits angeben")

    message = sys.stdin.read() if args.path == "-" else open(args.path, encoding="utf-8", errors="replace").read()
    problems = check(message)
    if not problems:
        return 0
    print("Commit-Nachricht passt nicht zur Konvention (docs/commits.md):", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    print(f"\nBeispiel: feat(policy): pyproject-Abschnitte getrennt lesen", file=sys.stderr)
    print(f"Umgehen (nur bewusst): {BYPASS}=1 git commit …", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
