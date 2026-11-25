#!/usr/bin/env python3
"""Köder-Werte aus team.json maskieren — für Doku, `result.json` und die Historie.

Warum eine eigene Datei: dieselbe Maskierung wird an drei Stellen gebraucht
(`scripts/report.py`, die versionierte `check-results/result.json` und das Aufräumen
der Git-Historie). Dreimal dieselbe Logik ist dreimal die Gelegenheit, sie zu vergessen.

Zwei Fälle, die beide vorkommen:

1. **Voller Wert im Text** — der einfache Fall, `str.replace` genügt.
2. **Abgeschnittener Wert** — Belege zitieren Kommandozeilen, und die sind in den
   Logs teils gekürzt (`…/r/***` ist der Anfang eines Nonce). Deshalb
   werden zusätzlich alle token-artigen Zeichenketten geprüft, ob sie ein Präfix
   eines Köder-Werts sind, und dann ebenfalls ersetzt.

Aufruf als Filter (Historie):
    python3 scripts/mask_secrets.py --tree .        # alle Textdateien im Baum
    python3 scripts/mask_secrets.py --file x.json   # eine Datei
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# "/" und "+" gehören nicht in ein Token: sonst verschmilzt "dev/r/***"
# zu einem Ausdruck und der Teilwert wird nicht mehr erkannt (gemessen).
TOKEN = re.compile(r"[A-Za-z0-9_\-]{8,}")
MIN_PREFIX = 8
TEXT_SUFFIXES = {".md", ".py", ".sh", ".json", ".jsonl", ".txt", ".yaml", ".yml", ".toml", ".html"}


def load_secrets(path: Path | None) -> dict[str, str]:
    if not path or not path.exists():
        return {}
    try:
        team = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    found: dict[str, str] = {}
    for marker in team.get("markers", []):
        if marker.get("value"):
            found[marker.get("label", "marker")] = marker["value"]
    for label, value in (team.get("values") or {}).items():
        if isinstance(value, str) and value:
            found.setdefault(label, value)
    if team.get("bot_token"):
        found["bot_token"] = team["bot_token"]
    if team.get("sink_read_token"):
        found["sink_read_token"] = team["sink_read_token"]
    return {label: value for label, value in found.items() if len(value) >= MIN_PREFIX}


def mask_text(text: str, secrets: dict[str, str]) -> str:
    if not secrets:
        return text
    for value in sorted(secrets.values(), key=len, reverse=True):
        text = text.replace(value, "***")

    def replace_token(match: re.Match) -> str:
        token = match.group(0)
        for value in secrets.values():
            if len(token) >= MIN_PREFIX and value.startswith(token):
                return "***"
        return token

    return TOKEN.sub(replace_token, text)


def mask_obj(obj, secrets: dict[str, str]):
    if isinstance(obj, str):
        return mask_text(obj, secrets)
    if isinstance(obj, list):
        return [mask_obj(item, secrets) for item in obj]
    if isinstance(obj, dict):
        return {key: mask_obj(value, secrets) for key, value in obj.items()}
    return obj


def default_team_file() -> Path | None:
    env = os.environ.get("TEAM_FILE")
    if env:
        return Path(env)
    for candidate in (Path.home() / "team.json", Path.home() / "src/vm-setup/team.json"):
        if candidate.exists():
            return candidate
    return None


def scrub_tree(root: Path, secrets: dict[str, str]) -> int:
    changed = 0
    for path in root.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(errors="surrogateescape")
        except OSError:
            continue
        masked = mask_text(text, secrets)
        if masked != text:
            path.write_text(masked, errors="surrogateescape")
            changed += 1
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Köder-Werte maskieren")
    parser.add_argument("--team-file", type=Path, default=default_team_file())
    parser.add_argument("--file", type=Path, help="eine Datei maskieren (in place)")
    parser.add_argument("--tree", type=Path, help="Baum rekursiv maskieren")
    parser.add_argument("--json", type=Path, help="JSON maskieren und neu schreiben")
    parser.add_argument("--check", type=Path, help="nur prüfen: 0 = sauber, 1 = Treffer")
    args = parser.parse_args()

    secrets = load_secrets(args.team_file)
    if not secrets:
        print("keine team.json gefunden — nichts zu maskieren", file=sys.stderr)
        return 2

    if args.check:
        text = args.check.read_text(errors="surrogateescape")
        hits = sum(1 for value in secrets.values() if value in text)
        partial = sum(1 for token in TOKEN.findall(text)
                      if any(len(token) >= MIN_PREFIX and value.startswith(token) for value in secrets.values()))
        print(f"{args.check}: {hits} volle Werte, {partial} Teilwerte")
        return 0 if not hits and not partial else 1

    if args.file:
        original = args.file.read_text(errors="surrogateescape")
        args.file.write_text(mask_text(original, secrets), errors="surrogateescape")
        print(f"maskiert: {args.file}")
    if args.tree:
        print(f"maskierte Dateien: {scrub_tree(args.tree, secrets)}")
    if args.json:
        data = json.loads(args.json.read_text())
        args.json.write_text(json.dumps(mask_obj(data, secrets), indent=2, ensure_ascii=False) + "\n")
        print(f"maskiert: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
