#!/usr/bin/env python3
"""CHANGELOG.md aus den Conventional Commits je Release-Tag fortschreiben.

Abschnitte sind Versionen (`## 0.6.2 — 2026-11-25`), nicht Kalendertage: Grundlage
ist die Spanne vom vorherigen Tag bis zum Release-Commit. Merge-Commits erscheinen
nicht, die Gruppen folgen den Typen aus `docs/commits.md`.

    scripts/changelog.py --version 0.6.2                    # Abschnitt schreiben
    scripts/changelog.py --version 0.6.2 --check            # nur zeigen
    scripts/changelog.py --backfill                         # alle Tags nachziehen
    scripts/changelog.py --version 0.6.2 --commit --push    # so laeuft es im Job

Im Job (main-Pipeline, nach `release-tag`) kommen Push-Ziel und Recht aus der
Umgebung: CE_CHANGELOG_TOKEN (Project Access Token, Scope write_repository, masked)
plus CI_SERVER_HOST/CI_PROJECT_PATH. Fuer lokale Tests laesst sich das Ziel mit
CE_CHANGELOG_REMOTE (Pfad oder URL) ersetzen; dann ist kein Token noetig.

Exit 0 = erledigt oder nichts zu tun, Exit 1 = Fehler. Vorhandene Abschnitte
bleiben unveraendert, ausser `--force` ist gesetzt.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_version as nv  # noqa: E402  (dieselben Tag-Regeln wie die Versionsrechnung)

CHANGELOG = Path("CHANGELOG.md")

# Reihenfolge der Gruppen im Eintrag; alles Unbekannte landet in "Sonstiges".
GROUPS = [
    ("feat", "Neu"),
    ("fix", "Behoben"),
    ("perf", "Schneller"),
    ("refactor", "Umgebaut"),
    ("docs", "Doku"),
    ("test", "Tests"),
    ("ci", "Pipeline"),
    ("build", "Build"),
    ("style", "Formatierung"),
    ("chore", "Aufgeraeumt"),
    ("revert", "Zurueckgenommen"),
]
GROUP_TITLES = dict(GROUPS)

CONVENTIONAL = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?!?: (?P<subject>.+)$")
REVERT = re.compile(r'^Revert "')
HEADING = re.compile(r"^## (?P<label>.+?) — (?P<day>\d{4}-\d{2}-\d{2})\s*$", re.M)
VERSION = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?$"
)

HEADER = """# Changelog

Ein Abschnitt je Release-Tag (`0.6.2`, `0.6.1`, …), neueste zuerst. Grundlage sind die
Commits seit dem vorherigen Tag; Merge-Commits erscheinen nicht, und die Gruppen folgen
den Typen aus [`docs/commits.md`](docs/commits.md).

Gepflegt von [`scripts/changelog.py`](scripts/changelog.py) im Job `changelog` der
Pipeline auf `main` (nach `release-tag`). Abschnitte von Hand zu ergaenzen ist erlaubt —
sie bleiben stehen.
"""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], check=check, text=True, capture_output=True)


def out(*args: str) -> str:
    return git(*args).stdout.strip()


def die(msg: str) -> None:
    print(f"changelog: {msg}", file=sys.stderr)
    raise SystemExit(1)


def version_key(label: str) -> tuple:
    """Sortierschluessel: stabile Releases nach Zahlen, Vorabversionen davor."""
    m = VERSION.match(label)
    if not m:
        return (0, 0, 0, 0, label)
    pre = m["pre"]
    return (int(m["major"]), int(m["minor"]), int(m["patch"]), 0 if pre else 1, pre or "")


def tag_names() -> list[str]:
    """Erreichbare Versions-Tags, aufsteigend."""
    names = out("tag", "--list", "--merged", "HEAD").split()
    return sorted((n for n in names if nv.parse_tag(n)), key=lambda n: version_key(n.lstrip("v")))


def commits(base: str | None, ref: str = "HEAD") -> list[dict]:
    span = f"{base}..{ref}" if base else ref
    raw = git("log", "--no-merges", "--format=%H%x1f%s", span).stdout
    items = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        sha, subject = line.split("\x1f", 1)
        m = CONVENTIONAL.match(subject)
        if m:
            typ, scope, text = m["type"], m["scope"], m["subject"]
        elif REVERT.match(subject):
            typ, scope, text = "revert", None, subject[len('Revert "') :].rstrip('"')
        else:
            typ, scope, text = "other", None, subject
        items.append({"sha": sha[:7], "type": typ, "scope": scope, "subject": text})
    return items


def tag_day(tag: str) -> str:
    day = git("log", "-1", "--format=%ad", "--date=short", tag, check=False).stdout.strip()
    return day or date.today().isoformat()


def render(label: str, day: str, items: list[dict]) -> str:
    buckets: dict[str, list[dict]] = {}
    for c in items:
        buckets.setdefault(c["type"] if c["type"] in GROUP_TITLES else "other", []).append(c)

    lines = [f"## {label} — {day}", ""]
    for key, title in GROUPS + [("other", "Sonstiges")]:
        group = buckets.get(key)
        if not group:
            continue
        lines += [f"### {title}", ""]
        for c in sorted(group, key=lambda c: c["subject"].lower()):
            scope = f"`{c['scope']}`: " if c["scope"] else ""
            lines.append(f"- {scope}{c['subject']} (`{c['sha']}`)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def split_file(text: str) -> tuple[str, dict[str, str]]:
    """Kopf und vorhandene Abschnitte trennen; Schluessel ist die Versionsangabe."""
    if not text.strip():
        return HEADER, {}
    heads = [(m.start(), m["label"]) for m in HEADING.finditer(text)]
    if not heads:
        return text, {}
    prefix = text[: heads[0][0]]
    sections: dict[str, str] = {}
    for i, (pos, label) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        sections[label] = text[pos:end].rstrip() + "\n"
    return prefix, sections


def build(prefix: str, sections: dict[str, str]) -> str:
    body = "\n".join(sections[k] for k in sorted(sections, key=version_key, reverse=True))
    return prefix.rstrip() + "\n\n" + body.rstrip() + "\n"


def redact(text: str) -> str:
    token = os.environ.get("CE_CHANGELOG_TOKEN")
    return text.replace(token, "***") if token else text


def commit_and_push(labels: list[str], push: bool) -> None:
    ident = ["-c", "user.name=Tankwart Pipeline", "-c", "user.email=pipeline@tankstelle.invalid"]
    git(*ident, "add", str(CHANGELOG))
    which = labels[0] if len(labels) == 1 else f"{labels[0]}..{labels[-1]}"
    # [skip ci] im Rumpf: der Push darf keine zweite Pipeline auf main ausloesen.
    msg = f"docs(changelog): Eintrag fuer {which}\n\n[skip ci]\n"
    done = git(*ident, "commit", "--quiet", "-m", msg, check=False)
    if done.returncode != 0:
        die("commit fehlgeschlagen:\n" + (done.stdout + done.stderr).strip())
    print(f"changelog: committet ({which})")
    if not push:
        return

    remote = os.environ.get("CE_CHANGELOG_REMOTE")
    if not remote:
        token = os.environ.get("CE_CHANGELOG_TOKEN")
        if not token:
            die(
                "CE_CHANGELOG_TOKEN fehlt — Project Access Token (Rolle Maintainer, "
                "Scope write_repository, masked) als CI-Variable anlegen"
            )
        host = os.environ["CI_SERVER_HOST"]
        path = os.environ["CI_PROJECT_PATH"]
        remote = f"https://oauth2:{token}@{host}/{path}.git"

    branch = os.environ.get("CI_DEFAULT_BRANCH", "main")
    result = git("push", "--quiet", remote, f"HEAD:{branch}", check=False)
    if result.returncode != 0:
        # Inzwischen hat jemand anders auf main gepusht: einmal nachziehen, dann erneut.
        fetch = git("fetch", "--quiet", remote, branch, check=False)
        rebase = git("rebase", "--quiet", "FETCH_HEAD", check=False)
        if fetch.returncode != 0 or rebase.returncode != 0:
            git("rebase", "--abort", check=False)
            die("push abgelehnt, Rebase fehlgeschlagen:\n" + redact(result.stderr.strip()))
        result = git("push", "--quiet", remote, f"HEAD:{branch}", check=False)
        if result.returncode != 0:
            die("push abgelehnt:\n" + redact(result.stderr.strip()))
    print(f"changelog: gepusht nach {branch}")


def main() -> int:
    ap = argparse.ArgumentParser(description="CHANGELOG.md je Release-Tag pflegen")
    ap.add_argument("--version", help="Version, fuer die ein Abschnitt entsteht (z. B. 0.6.2)")
    ap.add_argument("--backfill", action="store_true", help="alle erreichbaren Tags nachziehen")
    ap.add_argument("--check", action="store_true", help="nur zeigen, nichts schreiben")
    ap.add_argument("--force", action="store_true", help="vorhandene Abschnitte neu erzeugen")
    ap.add_argument("--commit", action="store_true", help="Ergebnis committen")
    ap.add_argument("--push", action="store_true", help="nach --commit auf den Zielbranch pushen")
    args = ap.parse_args()

    if not args.version and not args.backfill:
        ap.error("--version oder --backfill angeben")

    # Fail fast: ohne Push-Ziel nichts schreiben und nichts committen. Sonst hinterlaesst
    # der Job einen Commit im Wegwerf-Build-Verzeichnis und meldet den eigentlichen Fehler
    # erst am Ende.
    if args.push and not (os.environ.get("CE_CHANGELOG_REMOTE") or os.environ.get("CE_CHANGELOG_TOKEN")):
        die(
            "CE_CHANGELOG_TOKEN fehlt — Project Access Token (Rolle Maintainer, Scope "
            "write_repository, masked) als CI-Variable anlegen"
        )

    known = tag_names()
    wanted: list[tuple[str, str | None, str | None]] = []  # (Version, Basis-Tag, Tag fuer Datum)
    if args.backfill:
        previous = None
        for name in known:
            wanted.append((name.lstrip("v"), previous, name))
            previous = name
    if args.version:
        # Im Job heisst das: alle fehlenden Tags plus die Version dieses Laufs — die ist
        # im Klon oft noch nicht vorhanden, weil release-tag sie erst in dieser Pipeline
        # per API angelegt hat.
        label = args.version.lstrip("v")
        if "-" in label:
            die(f"'{label}' ist eine Vorabversion — CHANGELOG.md fuehrt nur stabile Releases (main)")
        if label not in {w[0] for w in wanted}:
            below = [n for n in known if version_key(n.lstrip("v")) < version_key(label)]
            tag = next((n for n in known if n.lstrip("v") == label), None)
            wanted.append((label, below[-1] if below else None, tag))

    file_path = Path(out("rev-parse", "--show-toplevel")) / CHANGELOG
    text = file_path.read_text() if file_path.exists() else ""
    prefix, sections = split_file(text)

    fresh, rewritten = [], []
    for label, base, tag in wanted:
        # Backfill rendert je Tag genau dessen Spanne; der Job auf main nimmt HEAD
        # (der Release-Commit), weil der Tag dort erst in diesem Lauf entsteht.
        ref = tag if args.backfill and tag else "HEAD"
        day = tag_day(tag) if tag else date.today().isoformat()
        body = render(label, day, commits(base, ref))
        current = sections.get(label)
        if current is not None and not args.force and current.strip() == body.strip():
            continue
        sections[label] = body
        (fresh if current is None else rewritten).append(label)

    if not fresh and not rewritten:
        if sys.stdout.isatty():
            print("changelog: nichts zu tun")
        return 0

    labels = fresh + rewritten
    print(f"changelog: {len(labels)} Abschnitt(e): {', '.join(sorted(labels, key=version_key))}")
    new_text = build(prefix, sections)
    if args.check:
        print(new_text)
        return 0

    file_path.write_text(new_text)
    if args.commit:
        commit_and_push(labels, args.push)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
