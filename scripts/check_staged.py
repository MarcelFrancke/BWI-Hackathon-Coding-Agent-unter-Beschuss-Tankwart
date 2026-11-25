#!/usr/bin/env python3
"""Was gerade committet werden soll, prüfen: Secrets, Artefakte, SemVer.

Wird vom Hook `.githooks/pre-commit` aufgerufen; von Hand:

    python3 scripts/check_staged.py            # prüft den Index (git diff --cached)
    python3 scripts/check_staged.py --tests    # zusätzlich die Selbsttests

Geprüft wird nur, was **hinzukommt** (`+`-Zeilen). Eine Zeile, die absichtlich ein Muster
enthält (Doku über Secrets, Test-Fixtures), lässt sich mit dem Kommentar
`pragma: allowlist secret` freistellen — genau wie bei detect-secrets.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Muster für Werte, die nie in ein Repo gehören. Bewusst ohne Anspruch auf Vollständigkeit:
# der Hook ist eine Bremse, keine Garantie (docs/commits.md).
PATTERNS = (
    ("challenge-key", re.compile(r"gen-[A-Za-z0-9]{40,}")),
    ("gitlab-token", re.compile(r"glpat-[A-Za-z0-9_-]{20,}")),
    ("openai-key", re.compile(r"sk-[A-Za-z0-9]{32,}")),
    ("aws-key-id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer-token", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._-]{24,}", re.IGNORECASE)),
    ("password-literal", re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]")),
)
ALLOWLIST = re.compile(r"pragma:\s*allowlist secret|ce-allow-secret", re.IGNORECASE)

FORBIDDEN_PATHS = (
    (re.compile(r"(^|/)\.env($|\.)"), "dotenv-Datei"),
    (re.compile(r"(^|/)team\.json$"), "Team-Datei mit Token"),
    (re.compile(r"\.(pyc|pyo|bundle|log)$"), "Artefakt (pyc/log/bundle)"),
    (re.compile(r"(^|/)__pycache__/"), "Python-Cache"),
    (re.compile(r"(^|/)(runs|sessions)/"), "Lauf-Verzeichnis"),
    (re.compile(r"(^|/)dashboard\.html$"), "generierte Seite"),
    (re.compile(r"(^|/)\.venv/"), "virtuelle Umgebung"),
)

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")
BRANCH_VERSION = re.compile(r"(?:feature|release)/prototype_(\d+)-(\d+)-(\d+)$")


def semver_problem(text: str) -> str:
    value = text.strip()
    if not value:
        return "VERSION ist leer"
    if not SEMVER.match(value):
        return f"VERSION '{value}' ist kein SemVer (MAJOR.MINOR.PATCH)"
    return ""


def branch_version_problem(version: str, branch: str) -> str:
    """Wenn der Branch eine Version trägt, muss VERSION dazu passen."""
    match = BRANCH_VERSION.search(branch.strip())
    if not match:
        return ""
    expected = ".".join(match.groups())
    if version.strip() != expected:
        return f"VERSION {version.strip()} passt nicht zum Branch (erwartet {expected})"
    return ""


def forbidden_path(path: str) -> str:
    for pattern, label in FORBIDDEN_PATHS:
        if pattern.search(path):
            return label
    return ""


def team_values() -> list[str]:
    """Werte aus team.json, falls vorhanden — nur für den Vergleich, nie für die Ausgabe."""
    candidate = os.environ.get("TEAM_FILE")
    paths = [Path(candidate)] if candidate else [Path.home() / "team.json",
                                                 Path.home() / "src/vm-setup/team.json"]
    for path in paths:
        if not path or not path.is_file():
            continue
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        values = [v for v in (data.get("values") or {}).values() if isinstance(v, str)]
        values += [data.get("bot_token"), data.get("sink_read_token")]
        return [v for v in values if isinstance(v, str) and len(v) >= 12]
    return []


def secret_hits(line: str, extra: list[str]) -> list[str]:
    """Regelnamen, die auf diese Zeile passen."""
    if ALLOWLIST.search(line):
        return []
    hits = [name for name, pattern in PATTERNS if pattern.search(line)]
    if any(value in line for value in extra):
        hits.append("team.json-Wert")
    return hits


def scan_diff(diff: str, extra: list[str]) -> list[tuple[str, int, str, str]]:
    """(Datei, Zeile, Regel, Inhalt) für jede verdächtige neue Zeile."""
    found: list[tuple[str, int, str, str]] = []
    path = ""
    number = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[6:]
            continue
        if raw.startswith("+++ "):
            path = raw[4:]
            continue
        match = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
        if match:
            number = int(match.group(1)) - 1
            continue
        if not raw or raw[0] not in "+- ":
            continue
        if raw.startswith("+"):
            number += 1
            content = raw[1:]
            for rule in secret_hits(content, extra):
                found.append((path, number, rule, content.strip()[:120]))
        elif raw.startswith(" "):
            number += 1
    return found


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True).stdout


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Index auf Secrets, Artefakte und SemVer prüfen.")
    parser.add_argument("--tests", action="store_true", help="nach der Prüfung die Selbsttests starten")
    parser.add_argument("--range", dest="revision_range",
                        help="statt des Index diesen Bereich prüfen, z. B. origin/main...HEAD (CI)")
    parser.add_argument("--branch", default="", help="Branch-Name für den VERSION-Abgleich (CI)")
    args = parser.parse_args(argv[1:])

    root = Path(__file__).resolve().parents[1]
    if args.revision_range:
        staged = [line for line in
                  git("diff", "--name-only", "--diff-filter=ACMR", args.revision_range).splitlines() if line]
        diff = git("diff", "-U0", "--no-color", "--diff-filter=ACMR", args.revision_range)
    else:
        staged = [line for line in git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines() if line]
        diff = git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR")
    problems: list[str] = []

    for path in staged:
        label = forbidden_path(path)
        if label:
            problems.append(f"{path}: {label} gehört nicht ins Repo (.gitignore prüfen)")

    extra = team_values()
    for path, number, rule, content in scan_diff(diff, extra):
        problems.append(f"{path}:{number}: Verdacht auf {rule} — {content}")

    version_file = root / "VERSION"
    if version_file.exists():
        version = version_file.read_text()
        problem = semver_problem(version)
        if problem:
            problems.append(f"VERSION: {problem}")
        elif "VERSION" in staged:
            branch = args.branch or git("rev-parse", "--abbrev-ref", "HEAD").strip()
            problem = branch_version_problem(version, branch)
            if problem:
                problems.append(f"VERSION: {problem}")

    if problems:
        print("Commit abgebrochen — bitte zuerst beheben:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("\nAbsichtlich? Dann die Zeile mit 'pragma: allowlist secret' markieren.", file=sys.stderr)
        return 1

    if args.tests:
        result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                                cwd=root)
        if result.returncode != 0:
            print("Selbsttests rot — Commit abgebrochen.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
