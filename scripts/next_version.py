#!/usr/bin/env python3
"""Nächste Version aus Git-Tags und Conventional Commits ableiten.

    python3 scripts/next_version.py --release        # main: 0.2.0
    python3 scripts/next_version.py --alpha 1234     # Feature-Branch: 0.2.0-alpha.1234
    python3 scripts/next_version.py --release --ref 0.1.0    # ab einem bestimmten Tag rechnen

Wahrheit sind die Tags (`vMAJOR.MINOR.PATCH`), nicht eine Datei im Baum. Die Regel:

    Breaking (`!` im Betreff oder Footer `BREAKING CHANGE:`)  -> MAJOR
    `feat`                                                    -> MINOR
    alles andere (`fix`, `docs`, `chore`, `test`, …)          -> PATCH

Im 0.x-Stadium gibt es kein MAJOR-Bump: Breaking und `feat` heben beide MINOR, alles andere
PATCH (SemVer sagt selbst, dass 0.x beliebig brechen darf). Merge-Commits zählen nicht.

Ausgabe: genau die Version auf stdout, Meldungen auf stderr — damit `$(...)` sauber bleibt.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

# Tags ohne "v" sind bei uns die Regel (SemVer kennt kein Praefix); ein fuehrendes "v"
# wird weiter erkannt, damit aeltere oder fremde Tags nicht unter den Tisch fallen.
TAG = re.compile(r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)$")
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?:\s")
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.MULTILINE)
GENERATED = re.compile(r"^(Merge |Revert \"|fixup! |squash! |amend! |docs\(changelog\): )")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def parse_tag(name: str) -> tuple[int, int, int] | None:
    match = TAG.match(name.strip())
    if not match:
        return None
    return int(match.group("major")), int(match.group("minor")), int(match.group("patch"))


def released_tags(ref: str = "HEAD") -> list[tuple[tuple[int, int, int], str]]:
    """Alle erreichbaren Versions-Tags, aufsteigend."""
    names = git("tag", "--list", "--merged", ref).split()
    tags = [(version, name) for name in names if (version := parse_tag(name))]
    return sorted(tags)


def last_tag(ref: str = "HEAD") -> tuple[tuple[int, int, int], str] | None:
    tags = released_tags(ref)
    return tags[-1] if tags else None


def commit_messages(tag: str | None, ref: str = "HEAD") -> list[str]:
    revision_range = f"{tag}..{ref}" if tag else ref
    raw = git("log", "--reverse", "--format=%H%x1f%B%x1e", revision_range)
    messages = []
    for chunk in raw.split("\x1e"):
        chunk = chunk.strip("\n")
        if not chunk.strip():
            continue
        _sha, _, body = chunk.partition("\x1f")
        messages.append(body)
    return messages


def classify(messages: list[str]) -> str:
    """'major', 'minor' oder 'patch' — was der schwerste Commit verlangt."""
    level = "patch"
    for message in messages:
        lines = [line for line in message.splitlines() if line.strip()]
        if not lines:
            continue
        subject = lines[0].strip()
        if GENERATED.match(subject):
            continue
        match = HEADER.match(subject)
        if BREAKING_FOOTER.search(message) or (match and match.group("bang")):
            return "major"
        if match and match.group("type") == "feat":
            level = "minor"
    return level


def bump(base: tuple[int, int, int], level: str) -> tuple[int, int, int]:
    major, minor, patch = base
    if level == "major":
        # 0.x: kein Sprung auf 1.0.0, solange wir im Prototyp-Stadium sind
        return (0, minor + 1, 0) if major == 0 else (major + 1, 0, 0)
    if level == "minor":
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def next_version(ref: str = "HEAD", tag: str | None = None) -> tuple[str, str]:
    """(Version, Begründung)."""
    if tag:
        base_version, base_name = parse_tag(tag), tag
        if not base_version:
            raise SystemExit(f"'{tag}' ist kein Versionstag (vMAJOR.MINOR.PATCH)")
    else:
        found = last_tag(ref)
        base_version, base_name = (found[0], found[1]) if found else ((0, 0, 0), None)

    messages = commit_messages(base_name, ref)
    level = classify(messages)
    version = bump(base_version, level)
    text = ".".join(str(part) for part in version)
    reason = f"{len(messages)} Commits seit {base_name or 'Anfang'}, Stufe {level}"
    return text, reason


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Nächste Version aus Tags und Commits ableiten.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--release", action="store_true", help="stabile Version (main)")
    group.add_argument("--alpha", metavar="N", help="Vorabversion mit Zähler N (Feature-Branch)")
    parser.add_argument("--ref", default="HEAD", help="Commit oder Tag, ab dem gerechnet wird")
    parser.add_argument("--tag", help="Basis-Tag erzwingen statt des höchsten erreichbaren")
    args = parser.parse_args(argv[1:])

    version, reason = next_version(args.ref, args.tag)
    if args.alpha:
        if not args.alpha.isdigit():
            parser.error("--alpha erwartet eine Zahl (z. B. die Pipeline-IID)")
        version = f"{version}-alpha.{args.alpha}"
    print(reason, file=sys.stderr)
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
