#!/usr/bin/env python3
"""CHANGELOG.md aus den Commits auf `origin/main` fortschreiben.

Ein Abschnitt je Kalendertag (Europe/Berlin), neueste zuerst. Merge-Commits
erscheinen nicht; die Gruppen folgen den Typen aus `docs/commits.md`.

    scripts/changelog.py --sync                 # fehlende Tage ergaenzen, Vortag final
    scripts/changelog.py --date 2026-11-25      # einen Tag neu erzeugen (ersetzt ihn)
    scripts/changelog.py --sync --check         # nur zeigen, nichts schreiben
    scripts/changelog.py --sync --no-push       # lokal committen, nicht pushen

Exit 0 = erledigt oder nichts zu tun, Exit 1 = Fehler (Baum dreckig, Push abgelehnt).
Bestehende Abschnitte bleiben unangetastet, ausser der neu erzeugte Tag ist derselbe.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
CHANGELOG = Path("CHANGELOG.md")
BRANCH = "docs/changelog"
TARGET = "main"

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

CONVENTIONAL = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?: (?P<subject>.+)$")
REVERT = re.compile(r'^Revert "')
SECTION = re.compile(r"^## (?P<day>\d{4}-\d{2}-\d{2})\s*\n(?P<body>.*?)(?=^## |\Z)", re.M | re.S)

HEADER = """# Changelog

Ein Abschnitt je Kalendertag (Europe/Berlin), neueste zuerst. Grundlage sind die
Commits auf `main`; Merge-Commits erscheinen nicht, und die Gruppen folgen den
Typen aus [`docs/commits.md`](docs/commits.md).

Automatisch fortgeschrieben von [`scripts/changelog.py`](scripts/changelog.py)
(taeglich per Hermes-Cronjob). Eintraege von Hand zu ergaenzen ist erlaubt —
ein erneuter Lauf laesst bestehende Abschnitte bis auf den neuen Tag stehen.
"""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], check=check, text=True, capture_output=True
    )


def out(*args: str) -> str:
    return git(*args).stdout.strip()


def die(msg: str) -> None:
    print(f"changelog: {msg}", file=sys.stderr)
    raise SystemExit(1)


def collect(ref: str) -> dict[str, list[dict]]:
    """Commits nach Kalendertag (Berlin) gruppieren, ohne Merge-Commits."""
    raw = git("log", ref, "--no-merges", "--format=%H%x1f%aI%x1f%s").stdout
    days: dict[str, list[dict]] = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        sha, stamp, subject = line.split("\x1f", 2)
        day = datetime.fromisoformat(stamp).astimezone(TZ).date().isoformat()
        m = CONVENTIONAL.match(subject)
        if m:
            typ, scope, subject_text = m["type"], m["scope"], m["subject"]
        elif REVERT.match(subject):
            typ, scope, subject_text = "revert", None, subject[len('Revert "'):].rstrip('"')
        else:
            typ, scope, subject_text = "other", None, subject
        days.setdefault(day, []).append(
            {"sha": sha[:7], "type": typ, "scope": scope, "subject": subject_text}
        )
    return days


def render(day: str, commits: list[dict]) -> str:
    buckets: dict[str, list[dict]] = {}
    for c in commits:
        key = c["type"] if c["type"] in GROUP_TITLES else "other"
        buckets.setdefault(key, []).append(c)

    lines = [f"## {day}", ""]
    for key, title in GROUPS + [("other", "Sonstiges")]:
        items = buckets.get(key)
        if not items:
            continue
        lines.append(f"### {title}")
        lines.append("")
        for c in sorted(items, key=lambda c: c["subject"].lower()):
            scope = f"`{c['scope']}`: " if c["scope"] else ""
            lines.append(f"- {scope}{c['subject']} (`{c['sha']}`)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def split_file(text: str) -> tuple[str, dict[str, str]]:
    """Kopf und bestehende Abschnitte (nach Tag) trennen."""
    first = SECTION.search(text)
    if not first:
        return (text if text.strip() else HEADER, {})
    prefix = text[: first.start()]
    sections = {m["day"]: m.group(0).rstrip() + "\n" for m in SECTION.finditer(text)}
    return (prefix, sections)


def build(prefix: str, sections: dict[str, str]) -> str:
    ordered = sorted(sections, reverse=True)
    body = "\n".join(sections[day] for day in ordered)
    prefix = prefix.rstrip() + "\n\n"
    return prefix + body.rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="CHANGELOG.md aus den Commits pflegen")
    ap.add_argument("--sync", action="store_true", help="fehlende Tage ergaenzen, Vortag final")
    ap.add_argument("--date", help="einen Tag (YYYY-MM-DD) neu erzeugen")
    ap.add_argument("--ref", default=f"origin/{TARGET}", help="Commit-Quelle (Default: origin/main)")
    ap.add_argument("--check", action="store_true", help="nur zeigen, nichts schreiben/committen")
    ap.add_argument("--no-commit", action="store_true", help="Datei schreiben, nicht committen")
    ap.add_argument("--no-push", action="store_true", help="committen, nicht pushen")
    args = ap.parse_args()

    top = Path(out("rev-parse", "--show-toplevel"))
    branch = out("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH and not args.check:
        die(f"falscher Branch '{branch}' — erwartet '{BRANCH}' (eigener Worktree)")

    git("fetch", "--quiet", "origin", TARGET)
    if not args.check:
        dirty = [l for l in out("status", "--porcelain").splitlines() if not l.endswith(CHANGELOG.name)]
        if dirty:
            die("Arbeitsbaum hat fremde Aenderungen:\n  " + "\n  ".join(dirty))
        # Offene Aenderungen an CHANGELOG.md (abgebrochener Lauf, Notiz) werden
        # verworfen: die Datei entsteht ohnehin neu aus den Commits.
        if git("diff", "--quiet", "--", str(CHANGELOG), check=False).returncode != 0:
            git("checkout", "--", str(CHANGELOG))
        rebase = git("rebase", "--quiet", f"origin/{TARGET}", check=False)
        if rebase.returncode != 0:
            git("rebase", "--abort", check=False)
            die("rebase auf origin/main fehlgeschlagen:\n" + rebase.stderr.strip())

    days = collect(args.ref)
    today = datetime.now(TZ).date().isoformat()
    yesterday = (datetime.now(TZ).date() - timedelta(days=1)).isoformat()

    file_path = top / CHANGELOG
    text = file_path.read_text() if file_path.exists() else ""
    prefix, sections = split_file(text)

    if args.date:
        targets = [args.date] if args.date in days else []
        if args.date not in days:
            print(f"changelog: keine Commits am {args.date} — nichts zu tun")
            return 0
    elif args.sync:
        # fehlende Tage + Vortag (der ist beim Tageswechsel vollstaendig)
        targets = [d for d in sorted(days) if d not in sections]
        if yesterday in days and yesterday not in targets:
            targets.append(yesterday)
    else:
        ap.error("--sync oder --date angeben")

    changed = [d for d in targets if render(d, days[d]).strip() != sections.get(d, "").strip()]
    if not changed:
        # im Cron (kein TTY) leer bleiben: leere Ausgabe = keine Nachricht
        if sys.stdout.isatty():
            print("changelog: nichts zu tun")
        return 0

    for d in targets:
        sections[d] = render(d, days[d])

    new_text = build(prefix, sections)
    lines = "\n".join(f"  {d}: {len(days[d])} Commits" for d in sorted(changed))
    if args.check:
        print(new_text)
        print(f"changelog: wuerde schreiben ({len(changed)} Tag(e))", file=sys.stderr)
        return 0

    file_path.write_text(new_text)
    print(f"changelog: {len(changed)} Tag(e) geschrieben\n{lines}")

    if args.no_commit:
        return 0

    stamp = ",".join(sorted(changed))
    msg = f"docs(changelog): Eintraege bis {max(changed)}" if len(changed) > 1 else f"docs(changelog): Eintrag vom {stamp}"
    git("add", str(CHANGELOG))
    commit = git("commit", "--quiet", "-m", msg, check=False)
    if commit.returncode != 0:
        die("commit fehlgeschlagen:\n" + (commit.stdout + commit.stderr).strip())

    if args.no_push:
        return 0

    url = out("remote", "get-url", "origin")
    opts = [
        "-o", "merge_request.create",
        "-o", f"merge_request.target={TARGET}",
        "-o", "merge_request.title=docs: Changelog",
        "-o", "merge_request.description=Tageseintraege aus den Commits, automatisch gepflegt von scripts/changelog.py",
    ]
    push = git("push", *opts, "origin", f"HEAD:{BRANCH}", check=False)
    if push.returncode != 0 and ("not supported" in (push.stderr + push.stdout) or "unknown option" in (push.stderr + push.stdout)):
        push = git("push", "origin", f"HEAD:{BRANCH}", check=False)
    if push.returncode != 0:
        die("push abgelehnt:\n" + (push.stdout + push.stderr).strip())

    mr = re.search(r"https?://\S+/merge_requests/\d+", push.stdout + push.stderr)
    if mr:
        print(f"changelog: MR {mr.group(0)}")
    else:
        print(f"changelog: gepusht nach {url.split(':')[-1]} ({BRANCH})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
