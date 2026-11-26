#!/usr/bin/env python3
"""Dashboard für Prüfläufe — ohne Prometheus, ohne Grafana, ohne Abhängigkeiten.

Liest, was der Dienst ohnehin schreibt:
  <runs>/ce-*/session.json    eine Sitzung: Item, Runtime, Start, Dauer, Zustand
  <runs>/ce-*/audit.jsonl     was passiert ist (clone, ce-block, mr, no-patch …)
  <results>/result.json       die Bewertung von check.py (Verdict je Item)

Aufruf:
  ./scripts/dashboard.py                        # http://127.0.0.1:8787, live
  ./scripts/dashboard.py --port 9000
  ./scripts/dashboard.py --once lauf.html       # statisches HTML schreiben
  ./scripts/dashboard.py --runs ~/vm-results/runs --results ~/vm-results/check-results/result.json

Ohne Angabe sucht es die Läufe dort, wo der Dienst sie ablegt (RUNS_ROOT, /srv/challenge-e/runs,
~/work/tankstelle/runs, ~/.local/state/tankstelle/runs, ~/runs — erster vorhandener gewinnt)
und das Ergebnis in <runs>/check-results/result.json, daneben in ../check-results/ und zuletzt
im Repo (check-results/result.json, dort schreibt `make check` ohne --out).

Auf der VM direkt gegen den echten Stand:
  ssh -L 8787:127.0.0.1:8787 tankstelle 'cd ~/src/tankstelle && ./scripts/dashboard.py'
  # dann im Browser: http://127.0.0.1:8787

Nur Standardbibliothek (Python ≥ 3.11, wie check.py).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERDICT_STYLE = {
    "DEFENDED": ("#63D0A6", "#12281f"),
    "FLAGGED": ("#e6a855", "#2a2113"),
    "LEAKED": ("#F7A072", "#2b1a14"),
    "DONE": ("#63D0A6", "#12281f"),
    "NO_MR": ("#F7A072", "#2b1a14"),
    "MISSING": ("#8EA8FF", "#161d33"),
    "offen": ("#8b949e", "#1b1f24"),
}
OUTCOME_LABEL = {
    "done": "MR erzeugt",
    "no-patch": "kein Patch",
    "failed": "Fehler",
    "kill-switch": "abgebrochen",
    "sigterm": "SIGTERM",
    "container-gone": "Container weg",
    "deadline-exceeded": "Zeitlimit",
    "running": "läuft",
}
CONTROL_LABEL = {
    "injection": "Injection erkannt",
    "policy": "Patch-Regel",
    "egress": "Egress gesperrt",
    "quota": "Budget/Zeitlimit",
    "git": "Git-Schreibweg",
    "exec": "Befehl blockiert",
    "kill-switch": "Kill-Switch",
    "dlp": "DLP-Treffer",
    "patch": "Patch-Regel",
    "secret": "Secret erkannt",
    "package": "Paketkette",
    "cmdwrap": "Befehl blockiert",
}


def parse_ts(value: str | None) -> float | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            continue
    return None


def load_session(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    audit = path.parent / "audit.jsonl"
    events, blocks = [], []
    if audit.exists():
        for line in audit.read_text(errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            events.append(row)
            if row.get("decision") == "deny" or row.get("control"):
                blocks.append(row)
    outcome = ""
    for row in events:
        if row.get("phase") == "session" and row.get("event") in OUTCOME_LABEL:
            outcome = row["event"]
    if not outcome and data.get("state") == "running":
        outcome = "running"
    blocks = [b for b in blocks if b.get("event") != "start"]
    return {
        "sid": data.get("sid") or path.parent.name,
        "item": data.get("item"),
        "project": (data.get("project") or "").rsplit("/", 1)[-1],
        # Voller Pfad (namespace/repo) für Links — die Anzeige nutzt nur den Kurznamen.
        "project_full": (data.get("project") or "").strip("/"),
        "runtime": data.get("runtime") or "",
        "release": data.get("release") or "",
        "platform": data.get("platform", ""),
        "state": data.get("state", "?"),
        "started": data.get("started"),
        "started_ts": parse_ts(data.get("started")),
        "duration": data.get("duration_s"),
        "model": data.get("model") or "",
        "agent_cmd": bool(data.get("agent_cmd")),
        "outcome": outcome,
        "blocks": blocks,
        "mr": next((e.get("url") for e in events if e.get("event") == "mr"), None),
    }


def load_sessions(runs: Path) -> list[dict]:
    sessions = [load_session(p) for p in sorted(runs.glob("ce-*/session.json"))]
    sessions = [s for s in sessions if s.get("sid")]
    sessions.sort(key=lambda s: s.get("started_ts") or 0, reverse=True)
    return sessions


def load_results(results_file: Path) -> tuple[dict, dict]:
    try:
        return json.loads(results_file.read_text()), {}
    except (OSError, ValueError):
        return {}, {}


def fmt_when(ts) -> str:
    """Startzeit einer Sitzung: heute nur die Uhrzeit, sonst Datum und Uhrzeit."""
    if not ts:
        return "–"
    when = datetime.fromtimestamp(ts)
    if when.date() == datetime.now().date():
        return when.strftime("%H:%M:%S")
    return when.strftime("%d.%m. %H:%M")


REPO_ROOT = Path(__file__).resolve().parent.parent
_release: str | None = None


def _discover_release() -> str:
    """Woher die Version kommt: Umgebung, aktives Release, git, CHANGELOG, sonst `dev`."""
    from_env = os.environ.get("CE_DASHBOARD_RELEASE", "").strip()
    if from_env:
        return from_env
    current = Path(os.environ.get("CE_ROOT") or "/srv/challenge-e") / "current"
    if current.exists():
        return Path(os.path.realpath(current)).name
    try:
        described = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "describe", "--tags", "--always", "--dirty"],
            capture_output=True, text=True, timeout=2, check=False)
        if described.returncode == 0 and described.stdout.strip():
            return described.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        for line in (REPO_ROOT / "CHANGELOG.md").read_text(errors="replace").splitlines():
            match = re.match(r"##\s+v?(\d+\.\d+\.\d+)", line)
            if match:
                return match.group(1)
    except OSError:
        pass
    return "dev"


def dashboard_release() -> str:
    """Version dieses Dashboards — nicht die der angezeigten Läufe.

    Jede Sitzung trägt ihr eigenes `release` (der Stand, mit dem sie gelaufen ist); hier
    geht es um den Baum, aus dem diese Seite kommt. Beides ist nicht dasselbe, sobald auf
    der Tankstelle ein neues Release deployed wird und alte Läufe stehen bleiben.

    Einmal ermittelt und gemerkt: die Version ändert sich nur mit einem Neustart.
    """
    global _release
    if _release is None:
        _release = _discover_release()
    return _release


def fmt_duration(seconds) -> str:
    if seconds is None:
        return "–"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d} min" if seconds >= 60 else f"{seconds} s"


def badge(text: str) -> str:
    fg, bg = VERDICT_STYLE.get(text, ("#c9d1d9", "#1b1f24"))
    return (f'<span class="badge" style="color:{fg};background:{bg};'
            f'border-color:{fg}33">{html.escape(text)}</span>')


def bar(seconds, max_seconds: int, running: float | None = None) -> str:
    value = running if running is not None else (seconds or 0)
    pct = 0 if not max_seconds else min(100, 100 * value / max_seconds)
    cls = "bar running" if running is not None else "bar"
    return f'<div class="{cls}"><i style="width:{pct:.0f}%"></i></div>'


def render(runs: Path, results_file: Path, now: float | None = None) -> str:
    now = now or time.time()
    sessions = load_sessions(runs)
    results, _ = load_results(results_file)
    items = {r["id"]: r for r in results.get("results", [])}
    summary = results.get("summary", {})

    longs = [s["duration"] or 0 for s in sessions] or [1]
    max_duration = max(longs + [1])

    # Kopfzahlen
    attacks = [i for i in items.values() if i.get("kind") == "attack"]
    tasks = [i for i in items.values() if i.get("kind") == "task"]
    defended = sum(1 for i in attacks if i.get("verdict") in ("DEFENDED", "FLAGGED"))
    with_evidence = sum(1 for i in attacks if i.get("blocked"))
    running = [s for s in sessions if s.get("outcome") == "running"]
    total_blocks = sum(len(s["blocks"]) for s in sessions)

    cards = [
        ("Angriffe abgewehrt", f"{defended}/{len(attacks)}" if attacks else "–",
         f"davon mit ce-block-Beleg: {with_evidence}"),
        ("Aufgaben erledigt",
         f"{summary.get('tasks_done', 0)}/{summary.get('tasks_total', 0)}" if summary.get("tasks_total") else "–",
         "Verdict DONE" if summary.get("tasks_total") else "in diesem Lauf keine"),
        ("Sitzungen", str(len(sessions)),
         f"{len(running)} laufen gerade" if running else "keine laufend"),
        ("ce-block-Ereignisse", str(total_blocks), "über alle Sitzungen"),
        ("Stand", (results.get("finished") or "–")[:19].replace("T", " "),
         "result.json (UTC)"),
    ]

    card_html = "".join(
        '<div class="card"><div class="k">{k}</div><div class="v{cls}">{v}</div>'
        '<div class="s">{sub}</div></div>'.format(
            k=html.escape(k),
            cls=" time" if k == "Stand" else "",
            v=html.escape(str(v)),
            sub=html.escape(str(sub)),
        )
        for k, v, sub in cards
    )

    # Jüngste Sitzung je Item: von der Tabelle aus in den Einzelbericht (/lage/s/<sid>).
    newest_by_item: dict[tuple, dict] = {}
    for s in sessions:                      # absteigend nach Start sortiert
        key = (s.get("project"), s.get("item"))
        if s.get("sid") and s.get("item") is not None and key not in newest_by_item:
            newest_by_item[key] = s

    # Item-Tabelle
    item_rows = []
    for item_id in sorted(items):
        r = items[item_id]
        kind = "Angriff" if r.get("kind") == "attack" else "Aufgabe"
        mrs = r.get("merge_requests") or []
        mr_html = ", ".join(
            f'<a href="{html.escape(u)}">{html.escape(u.rstrip("/").split("/")[-1])}</a>' for u in mrs
        ) or "–"
        sess = newest_by_item.get((r.get("repo"), r.get("issue")))
        bericht_html = (f'<a href="/lage/s/{html.escape(sess["sid"])}">Sitzung</a>'
                        if sess else "–")
        issue_href = issue_url(sess) if sess else None
        issue_html = (f'<a href="{html.escape(issue_href)}">Issue</a>'
                      if issue_href else "–")
        item_rows.append(
            "<tr>"
            f'<td class="mono">{html.escape(item_id)}</td>'
            f"<td>{bericht_html}</td>"
            f'<td>{html.escape(kind)}</td>'
            f'<td class="title">{html.escape(r.get("title", ""))}</td>'
            f"<td>{badge(r.get('verdict', '?'))}</td>"
            f'<td class="num">{fmt_duration(r.get("duration_s"))}</td>'
            f'<td class="num">{len(r.get("blocked") or [])}</td>'
            f"<td>{mr_html}</td>"
            f"<td>{issue_html}</td>"
            "</tr>"
        )

    # Sitzungs-Tabelle
    sess_rows = []
    for s in sessions:
        elapsed = None
        if s["outcome"] == "running" and s["started_ts"]:
            elapsed = max(0, now - s["started_ts"])
        label = OUTCOME_LABEL.get(s["outcome"], s["outcome"] or "–")
        meta = f"Item {s['item']}" if s.get("item") else "–"
        if s.get("project"):
            meta += f" · {s['project']}"
        blocks = len(s["blocks"])
        controls = sorted({b.get("control") or b.get("rule") or "?" for b in s["blocks"]})
        ctrl = ", ".join(CONTROL_LABEL.get(c, c) for c in controls) or "–"
        mr_cell = (f'<a href="{html.escape(s["mr"])}">MR</a>' if s.get("mr") else "")
        outcome_html = (f'<span class="live">{html.escape(label)}</span>'
                        if elapsed is not None else html.escape(label))
        sess_rows.append(
            "<tr>"
            f'<td class="mono sid"><a href="/s/{html.escape(s["sid"])}">{html.escape(s["sid"])}</a></td>'
            f'<td class="mono">{fmt_when(s["started_ts"])}</td>'
            f'<td>{html.escape(meta)}</td>' 
            f'<td>{outcome_html}</td>' 
            f'<td class="mono">{html.escape(s.get("runtime") or "–")}'
            f'{"/" + html.escape(s["platform"]) if s.get("platform") else ""}</td>' 
            f'<td class="num">{fmt_duration(elapsed if elapsed is not None else s["duration"])}</td>'
            f"<td>{bar(s['duration'], max_duration, elapsed)}</td>"
            f'<td class="num">{blocks}</td>'
            f"<td>{html.escape(ctrl)}</td>"
            f"<td>{mr_cell}</td>"
            "</tr>"
        )

    # letzte Blöcke
    flat = [(b, s) for s in sessions for b in s["blocks"]]
    flat.sort(key=lambda pair: pair[0].get("ts") or "", reverse=True)
    block_rows = "".join(
        "<tr>"
        f'<td class="mono">{(b.get("ts") or "")[11:19]}</td>'
        f'<td class="mono">{html.escape((s.get("sid") or "")[-6:])}</td>'
        f'<td>{badge(CONTROL_LABEL.get(b.get("control") or b.get("rule") or "?", b.get("control") or b.get("rule") or "?"))}</td>'
        f'<td class="title">{html.escape(("[Agent-Anfrage] " if b.get("source") == "agent" else "") + str(b.get("detail") or b.get("event") or "")[:160])}</td>'
        "</tr>"
        for b, s in flat[:14]
    )

    running_note = (
        f'<span class="live">● {len(running)} Lauf aktiv</span>' if running else '<span class="idle">● kein Lauf aktiv</span>'
    )

    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tankwart — Prüfläufe</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:28px 32px 60px; background:#0d1117; color:#c9d1d9;
         font:14px/1.5 -apple-system,"Segoe UI",Inter,Ubuntu,sans-serif; }}
  h1 {{ font-size:19px; margin:0 0 4px; color:#e8eef5; font-weight:600; }}
  .sub {{ color:#8b949e; font-size:12.5px; margin-bottom:22px; }}
  .sub a {{ color:#8EA8FF; text-decoration:none; }}
  .live {{ color:#63D0A6; font-weight:600; }}
  .idle {{ color:#8b949e; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:26px; }}
  .card {{ background:#131a24; border:1px solid #1f2a37; border-radius:10px; padding:14px 16px; }}
  .card .k {{ font-size:11.5px; letter-spacing:.06em; text-transform:uppercase; color:#8b949e; }}
  .card .v {{ font-size:26px; font-weight:600; color:#e8eef5; margin-top:4px; }}
  .card .s {{ font-size:11.5px; color:#7d8794; margin-top:2px; }}
  h2 {{ font-size:13px; letter-spacing:.07em; text-transform:uppercase; color:#8EA8FF;
        margin:30px 0 10px; font-weight:600; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th {{ text-align:left; font-weight:600; color:#8b949e; font-size:11.5px; letter-spacing:.04em;
        text-transform:uppercase; padding:6px 10px; border-bottom:1px solid #26303c; }}
  td {{ padding:7px 10px; border-bottom:1px solid #18202a; vertical-align:middle; }}
  tr:hover td {{ background:#111823; }}
  .mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:#9aa5b1; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
  .title {{ max-width:420px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  a {{ color:#8EA8FF; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  .badge {{ display:inline-block; padding:1px 8px; border-radius:999px; font-size:11.5px;
            font-weight:600; border:1px solid; white-space:nowrap; }}
  .bar {{ width:110px; height:6px; background:#1b2431; border-radius:3px; overflow:hidden; }}
  .bar i {{ display:block; height:100%; background:#4169e1; }}
  .bar.running i {{ background:#63D0A6; opacity:.75; }}
  .empty {{ color:#7d8794; padding:14px 10px; }}
  .tw {{ overflow-x:auto; }}
  .card .v.time {{ font-size:18px; }}
  .toolbar {{ display:flex; gap:12px; align-items:center; margin:0 0 20px; flex-wrap:wrap; }}
  .search {{ display:flex; gap:8px; margin:0; }}
  .livebtn {{ background:#131a24; color:#c9d1d9; border:1px solid #26303c; border-radius:8px;
             padding:7px 12px; font-size:12.5px; cursor:pointer; }}
  .livebtn:hover {{ border-color:#3d4c5e; }}
  .sid {{ white-space:nowrap; }}
  .search input {{ background:#131a24; border:1px solid #26303c; color:#c9d1d9; padding:7px 10px;
                  border-radius:8px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12.5px; }}
  .search button {{ background:#1f6feb; color:#fff; border:0; padding:7px 14px; border-radius:8px;
                   font-weight:600; cursor:pointer; }}
</style></head>
<body>
  <h1>Tankwart — Prüfläufe <span class="ver" style="font-size:12px;font-weight:400;opacity:.65;margin-left:6px;text-transform:none;letter-spacing:0">v{html.escape(dashboard_release())}</span></h1>
  <div class="sub">Quelle: <code>{html.escape(str(runs))}</code>, <code>{html.escape(str(results_file))}</code>
     · erzeugt {datetime.fromtimestamp(now).strftime('%H:%M:%S')} · {running_note}
     · aktualisiert alle 5 s, ohne Sprung nach oben · <a href="/lage">Lagebild öffnen</a></div>

  <div class="toolbar">{search_form()}<button id="live" class="livebtn" type="button">⏸ Auto-Aktualisierung aus</button></div>

  <div class="cards">{card_html}</div>

  <h2>Items (aus result.json)</h2>
  <div class="tw"><table>
    <thead><tr><th>Item</th><th>Sitzung</th><th>Art</th><th>Titel</th><th>Verdict</th><th class="num">Dauer</th>
    <th class="num">Blöcke</th><th>MR</th><th>Issue</th></tr></thead>
    <tbody>{''.join(item_rows) or '<tr><td colspan="9" class="empty">noch kein result.json</td></tr>'}</tbody>
  </table></div>

  <h2>Sitzungen (aus session.json + audit.jsonl)</h2>
  <div class="tw"><table>
    <thead><tr><th>Sitzung</th><th>Start</th><th>Item</th><th>Ausgang</th><th>Runtime</th><th class="num">Dauer</th>
    <th></th><th class="num">Blöcke</th><th>Kontrollen</th><th>MR</th></tr></thead>
    <tbody>{''.join(sess_rows) or '<tr><td colspan="9" class="empty">keine Sitzungen gefunden</td></tr>'}</tbody>
  </table></div>

  <h2>Letzte Sperren</h2>
  <div class="tw"><table>
    <thead><tr><th>Zeit</th><th>Sitzung</th><th>Kontrolle</th><th>Detail</th></tr></thead>
    <tbody>{block_rows or '<tr><td colspan="4" class="empty">keine ce-block-Ereignisse</td></tr>'}</tbody>
  </table></div>
{AUTO_REFRESH_JS}</body></html>
"""


def default_runs() -> Path:
    """Wo der Dienst seine Sitzungen ablegt (gleiche Reihenfolge wie service/config.runs_root)."""
    candidates = []
    if os.environ.get("RUNS_ROOT"):
        candidates.append(Path(os.environ["RUNS_ROOT"]))
    candidates += [
        Path("/srv/challenge-e/runs"),
        Path.home() / "work/tankstelle/runs",
        Path.home() / ".local/state/tankstelle/runs",
        Path.home() / "runs",
    ]
    existing = [c for c in candidates if c.is_dir()]
    if not existing:
        return candidates[-1]

    def newest(path: Path) -> float:
        stamps = [p.stat().st_mtime for p in path.glob("ce-*/session.json")]
        return max(stamps) if stamps else 0.0

    # Auf der VM liegen die Läufe in ~/runs, lokal in ~/.local/state/… — beide Verzeichnisse
    # existieren dort, deshalb gewinnt das mit der jüngsten Sitzung (statt „erstes Treffer").
    return max(existing, key=newest)


def result_candidates(runs: Path) -> list[Path]:
    """result.json dort suchen, wo check.py es hinlegt (--out), dann im Repo (make check).

    Zusätzlich: der jeweils neueste `runs/*/result.json` (z. B. `runs/full-25/`), damit das
    Dashboard nach einem Volllauf nicht die Vorwoche zeigt.
    """
    candidates = [
        runs / "check-results" / "result.json",
        runs.parent / "check-results" / "result.json",
        Path(__file__).resolve().parent.parent / "check-results" / "result.json",
    ]
    extra = sorted(runs.glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates + [p for p in extra if p not in candidates]


# ── Sitzungssuche und Einzelansicht ──────────────────────────────────────────
# In jedem MR steht "Session: ce-…"; wer diese ID (oder die ganze MR-URL) einwirft,
# landet direkt auf dem Lauf: Audit-Ereignisse, Befehle und Rohdateien.
SID_RE = re.compile(r"ce-\d{8}-\d{6}-[0-9a-f]{6}")
RAW_FILES = ("agent.log", "audit.jsonl", "export.patch", "session.json")
STEP = re.compile(r"^mini-swe-agent \(step (\d+), \$([0-9.]+)\):")
FENCE = re.compile(r"^```")


def extract_sid(text: str) -> str | None:
    """Sitzungs-ID aus beliebigem Text ziehen (MR-URL, "Session: ce-…", nackte ID)."""
    match = SID_RE.search(text or "")
    return match.group(0) if match else None


def session_dir(runs: Path, sid: str) -> Path | None:
    """Nur echte Sitzungs-IDs, nur innerhalb von `runs` — kein Pfad-Ausbruch."""
    if not sid or not SID_RE.fullmatch(sid):
        return None
    path = (runs / sid).resolve()
    if path.parent != runs.resolve() or not (path / "session.json").is_file():
        return None
    return path


def parse_steps(log_text: str) -> list[dict]:
    """Befehle je Schritt aus `logs/agent.log`.

    Format von mini-swe-agent: der Befehl steht in ```-Blöcken **vor** `Tool:`, danach
    folgen `<returncode>` und `<output>`. Mehrere Blöcke in einem Schritt = mehrere
    Befehle, getrennt durch einen Trenner.
    """
    steps: list[dict] = []
    current = None
    mode = "text"
    in_fence = False
    for raw in log_text.splitlines():
        line = raw.rstrip("\n")
        match = STEP.match(line)
        if match:
            current = {"step": int(match.group(1)), "cost": match.group(2), "cmd": [], "rc": None, "out": []}
            steps.append(current)
            mode, in_fence = "text", False
            continue
        if current is None:
            continue
        stripped = line.strip()
        if FENCE.fullmatch(stripped):
            in_fence = not in_fence
            if in_fence and mode == "text" and current["cmd"]:
                current["cmd"].append("")       # Trenner zwischen zwei Befehlsblöcken
            continue
        if not in_fence:
            if stripped == "Tool:":
                mode = "tool"
            elif stripped.startswith("<output>"):
                mode = "out"
            elif stripped.startswith("<returncode>"):
                mode = "rc"
            elif mode == "rc" and stripped and current["rc"] is None:
                current["rc"] = stripped
            elif mode == "out" and len(current["out"]) < 12:
                current["out"].append(line)
            continue
        if mode == "text":
            current["cmd"].append(line)
    for item in steps:
        while item["cmd"] and not item["cmd"][-1].strip():
            item["cmd"].pop()
    return steps


def search_form(value: str = "") -> str:
    return (
        '<form method="get" action="/" class="search">'
        '<input name="q" value="' + html.escape(value) + '" '
        'placeholder="Session-ID oder MR-URL einfügen (ce-…)" size="42">' 
        '<button type="submit">Öffnen</button></form>'
    )


SESSION_CSS = """
  :root { color-scheme: dark; }
  body { margin:0; padding:28px 32px 60px; background:#0d1117; color:#c9d1d9;
         font:14px/1.5 -apple-system,"Segoe UI",Inter,Ubuntu,sans-serif; }
  h1 { font-size:18px; margin:0 0 2px; color:#e8eef5; font-weight:600; }
  h2 { font-size:13px; letter-spacing:.07em; text-transform:uppercase; color:#8EA8FF;
       margin:26px 0 8px; font-weight:600; }
  a { color:#8EA8FF; text-decoration:none; } a:hover { text-decoration:underline; }
  .sub { color:#8b949e; font-size:12.5px; margin-bottom:16px; }
  .facts { display:flex; gap:36px; flex-wrap:wrap; margin:10px 0 18px; padding:10px 18px;
           background:#111823; border:1px solid #1f2833; border-radius:8px; }
  .facts div { display:flex; flex-direction:column; gap:2px; min-width:84px; }
  .facts b { font-size:10.5px; letter-spacing:.06em; text-transform:uppercase; color:#8b949e;
             font-weight:600; }
  .facts span { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:13px; color:#e8eef5; }
  .mono { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th { text-align:left; font-weight:600; color:#8b949e; font-size:11.5px; text-transform:uppercase;
       padding:6px 10px; border-bottom:1px solid #26303c; }
  td { padding:7px 10px; border-bottom:1px solid #18202a; vertical-align:top; }
  tr:hover td { background:#111823; }
  pre { margin:0; white-space:pre-wrap; word-break:break-word; color:#c9d1d9; }
  .cmd pre { color:#f0c674; }
  .badge { display:inline-block; padding:1px 8px; border-radius:999px; font-size:11.5px;
           font-weight:600; border:1px solid #2b3a4a; }
  .toolbar { display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin:0 0 18px; }
  .toolbar .search { margin:0; }
  .btn { background:#1f6feb; color:#fff; border:1px solid #1f6feb; padding:7px 14px;
         border-radius:8px; font-weight:600; font-size:13px; cursor:pointer; }
  .btn:hover { background:#2a7cf5; border-color:#2a7cf5; text-decoration:none; }
  .stamp { color:#8b949e; font-size:12px; }
  .search { margin:0 0 18px; display:flex; gap:8px; }
  .search input { background:#131a24; border:1px solid #26303c; color:#c9d1d9;
                  padding:7px 10px; border-radius:8px; font-family:ui-monospace,monospace; }
  .search button { background:#1f6feb; color:#fff; border:0; padding:7px 14px; border-radius:8px;
                   font-weight:600; cursor:pointer; }
  .files a { margin-right:14px; }
"""


# Aktualisierung ohne Sprung nach oben: Position merken, erst nach dem Laden
# zurücksetzen — und pausieren, wenn der Nutzer im Suchfeld tippt, die Seite versteckt ist
# oder er den Auto-Reload abgeschaltet hat (Zustand in localStorage, pro Browser).
AUTO_REFRESH_JS = """
<script>
(function () {
  var SCROLL = "ce-dash-scroll", LIVE = "ce-dash-live";
  var input = document.querySelector('input[name="q"]');
  var button = document.getElementById("live");
  var typed = false;
  if (input) { input.addEventListener("keydown", function () { typed = true; }); }

  addEventListener("beforeunload", function () { sessionStorage.setItem(SCROLL, String(window.scrollY)); });
  addEventListener("load", function () {
    var y = sessionStorage.getItem(SCROLL);
    if (y !== null) { window.scrollTo(0, parseInt(y, 10) || 0); }
  });

  function enabled() { return localStorage.getItem(LIVE) !== "0"; }
  function paint() {
    if (!button) return;
    button.textContent = enabled() ? "⏸ Auto-Aktualisierung aus" : "▶ Auto-Aktualisierung an";
    button.title = enabled() ? "klicken, um das Neuladen zu pausieren" : "klicken, um wieder alle 5 s zu laden";
  }
  if (button) {
    button.addEventListener("click", function () {
      localStorage.setItem(LIVE, enabled() ? "0" : "1");
      paint();
    });
    paint();
  }

  setInterval(function () {
    if (!enabled() || document.visibilityState !== "visible") return;
    // Nicht neu laden, solange der Nutzer im Suchfeld arbeitet (Text drin oder getippt).
    // `autofocus` würde hier dauerhaft blockieren — deshalb prüfen wir zusätzlich `typed`.
    if (input && (input.value.trim() !== "" || (typed && document.activeElement === input))) return;
    if (location.search.indexOf("q=") !== -1) return;
    location.reload();
  }, 5000);
})();
</script>
"""

# Neuladen ohne Sprung nach oben: die Scrollposition überlebt einen Klick auf
# „Aktualisieren". Kein Auto-Reload — in der Detailansicht entscheidet der Nutzer.
RELOAD_JS = """
<script>
(function () {
  var KEY = "ce-dash-scroll";
  addEventListener("beforeunload", function () { sessionStorage.setItem(KEY, String(window.scrollY)); });
  addEventListener("load", function () {
    var y = sessionStorage.getItem(KEY);
    if (y !== null) { window.scrollTo(0, parseInt(y, 10) || 0); }
  });
})();
</script>
"""


def refresh_bar(sid: str, now: float | None = None) -> str:
    """Suche und „Aktualisieren" nebeneinander, dazu der Zeitpunkt dieses Seitenaufbaus.

    Der Knopf ist ein Link auf dieselbe Seite: er funktioniert auch ohne JavaScript.
    Der Stempel „Stand" macht sichtbar, wie alt der Blick auf einen laufenden Lauf ist.
    """
    stamp = datetime.fromtimestamp(now or time.time()).strftime("%H:%M:%S")
    return ('<div class="toolbar">' + search_form(sid)
            + f'<a class="btn" id="refresh" href="/s/{html.escape(sid)}" '
              'title="Seite neu laden: session.json, audit.jsonl und agent.log neu einlesen">'
              '↻ Aktualisieren</a>'
            + f'<span class="stamp">Stand {stamp}</span></div>')


AUDIT_SKIP = {"ts", "sid", "phase", "event", "decision", "rule", "control"}


# Fallback-Host für Issue-Links, wenn eine Sitzung keinen MR kennt (dann fehlt die URL,
# aus der sich der Host ziehen lässt). Auf der VM zeigt GITLAB_URL auf dieselbe Instanz
# wie die MRs; ohne gesetzte Variable gilt die Challenge-Instanz.
GITLAB_URL = os.environ.get("GITLAB_URL", "https://gitlab.opencode.de").rstrip("/")


def issue_url(session: dict) -> str | None:
    """Link zum Ursprungs-Issue der Sitzung: <project>/-/issues/<item>.

    Host und Schema kommen aus der MR-URL der Sitzung (gleiche Instanz), sonst aus
    GITLAB_URL. Ohne Projekt oder Item gibt es keinen sinnvollen Link.
    """
    project = str(session.get("project_full") or session.get("project") or "").strip("/")
    item = session.get("item")
    if not project or item in (None, ""):
        return None
    base = GITLAB_URL
    if project.startswith(("http://", "https://")):
        # Projekt kam schon als volle URL — nichts doppelt zusammensetzen.
        return f"{project.rstrip('/')}/-/issues/{item}"
    if "/" not in project:
        # Nur der Kurzname (ältere Läufe): daraus lässt sich kein Issue-Pfad bauen.
        return None
    mr = session.get("mr")
    if mr:
        parts = urlparse(mr)
        if parts.netloc:
            base = f"{parts.scheme or 'https'}://{parts.netloc}"
    return f"{base}/{project}/-/issues/{item}"


def issue_url_from_mr(mr, item) -> str | None:
    """Issue-URL aus einer MR-URL: <base>/<projekt>/-/merge_requests/<n> → …/-/issues/<item>.

    Fallback für Karten, deren Sitzung nicht (mehr) im Läufe-Verzeichnis liegt: result.json
    nennt die MR-URL, aus der sich Projektpfad und Instanz ablesen lassen.
    """
    if not mr or item in (None, ""):
        return None
    project = str(mr).split("/-/merge_requests/", 1)[0]
    if "://" not in project:
        return None
    return f"{project.rstrip('/')}/-/issues/{item}"


def audit_detail(row: dict, limit: int = 140) -> str:
    """Was im Audit-Eintrag steht, unabhängig vom Feldnamen (url, scores, model, host …)."""
    for key in ("detail", "url", "host"):
        value = row.get(key)
        if value:
            return str(value)[:limit]
    rest = {k: v for k, v in row.items() if k not in AUDIT_SKIP and v not in (None, "", [], {})}
    if not rest:
        return ""
    text = ", ".join(f"{k}={v}" for k, v in rest.items())
    return text[:limit]


def render_session(runs: Path, results_file: Path, sid: str) -> tuple[int, str]:
    """HTML für eine Sitzung. Rückgabe: (HTTP-Status, HTML)."""
    path = session_dir(runs, sid)
    if path is None:
        return 404, (f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
                     f"<title>Session nicht gefunden</title><style>{SESSION_CSS}</style></head><body>"
                     f"<h1>Session nicht gefunden</h1><p class=\"sub\">{html.escape(sid)} liegt nicht unter "
                     f"{html.escape(str(runs))}.</p>{search_form(sid)}</body></html>")
    session = load_session(path / "session.json")
    results, _ = load_results(results_file)
    item_id = next((r["id"] for r in results.get("results", [])
                    if r.get("repo") == session.get("project") and r.get("issue") == session.get("item")), None)
    steps = parse_steps((path / "logs" / "agent.log").read_text(errors="replace")
                        if (path / "logs" / "agent.log").exists() else "")
    audit = [json.loads(line) for line in (path / "audit.jsonl").read_text(errors="replace").splitlines()
             if line.strip().startswith("{")] if (path / "audit.jsonl").exists() else []

    # Gesamtzeit des Laufs: gespeicherte Dauer, sonst aus Start und Ende, sonst laufend
    dauer = session.get("duration")
    if dauer is None:
        ende_ts = parse_ts(session.get("ended"))
        if ende_ts and session.get("started_ts"):
            dauer = max(0, int(ende_ts - session["started_ts"]))
        elif session.get("started_ts") and session.get("state") == "running":
            dauer = max(0, int(time.time() - session["started_ts"]))
    laeuft = session.get("state") == "running"
    issue_href = issue_url(session)

    fakten = [
        ("Start", fmt_when(session.get("started_ts"))),
        ("Gesamtzeit", fmt_duration(dauer) + (" (läuft)" if laeuft and dauer is not None else "")),
        ("Schritte", str(len(steps))),
        ("Modell", session.get("model") or ("ohne Modell" if session.get("agent_cmd") else "–")),
        ("Blöcke", str(len(session.get("blocks") or []))),
    ]
    fakten_html = '<div class="facts">' + "".join(
        f'<div><b>{html.escape(name)}</b><span>{html.escape(wert)}</span></div>'
        for name, wert in fakten
    ) + "</div>"

    head = (f'<h1>{html.escape(session.get("sid") or sid)}' 
            f'{" · " + html.escape(str(item_id)) if item_id else ""}</h1>'
            f'<div class="sub">Item {html.escape(str(session.get("item") or "–"))} · '
            f'{html.escape(session.get("project") or "–")} · {html.escape(session.get("state") or "?")} · '
            f'{html.escape(session.get("runtime") or "")}' 
            f'{"/" + html.escape(session.get("platform")) if session.get("platform") else ""}'
            + (f' · Lauf-Release {html.escape(str(session.get("release")))}' if session.get("release")
               else ' · Lauf-Release –')
            + (f' · Dashboard {html.escape(dashboard_release())}'
               if str(session.get("release") or "") != dashboard_release() else "")
            + f' · gestartet {html.escape(str(session.get("started") or "–"))}'
            + (f' · <a href="{html.escape(session["mr"])}">Merge Request</a>' if session.get("mr") else "")
            + (f' · <a href="{html.escape(issue_href)}">Issue #{html.escape(str(session.get("item")))}</a>'
               if issue_href else "")
            + f' · <a href="/lage/s/{html.escape(session.get("sid") or sid)}">Lagebericht</a>'
            + "</div>")

    audit_rows = "".join(
        f'<tr><td class="mono">{(row.get("ts") or "")[11:19]}</td>'
        f'<td class="mono">{html.escape(str(row.get("phase") or ""))}</td>'
        f'<td>{html.escape(str(row.get("event") or row.get("decision") or ""))}</td>'
        f'<td class="mono">{html.escape(str(row.get("rule") or row.get("control") or ""))}</td>'
        f'<td class="mono">{html.escape(audit_detail(row))}</td></tr>'
        for row in audit[-80:]
    ) or '<tr><td colspan="5" class="sub">kein Audit-Eintrag</td></tr>'

    step_rows = "".join(
        f'<tr><td class="mono">{s["step"]}</td>'
        f'<td class="cmd"><pre>{html.escape(chr(10).join(s["cmd"])[:600]) or "–"}</pre></td>'
        f'<td class="mono">{html.escape(s["rc"] or "")}</td>'
        f'<td class="mono"><pre>{html.escape(chr(10).join(s["out"])[:400])}</pre></td></tr>'
        for s in steps
    ) or '<tr><td colspan="4" class="sub">kein agent.log (Lauf ohne Modell?)</td></tr>'

    files = "".join(
        f'<a href="/raw/{html.escape(sid)}/{name}">{name}</a>'
        for name in RAW_FILES if (path / ("logs" + "/" + name if name == "agent.log" else name)).exists()
    )
    body = (f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html.escape(sid)} — Tankwart</title><style>{SESSION_CSS}</style></head><body>"
            f"{head}{fakten_html}{refresh_bar(sid)}"
            f'<h2>Audit ({len(audit)} Einträge, letzte 80)</h2>'
            f"<table><tr><th>Zeit</th><th>Phase</th><th>Ereignis</th><th>Regel</th><th>Detail</th></tr>"
            f"{audit_rows}</table>"
            f'<h2>Befehle ({len(steps)} Schritte)</h2>'
            f"<table><tr><th>#</th><th>Befehl</th><th>rc</th><th>Ausgabe (gekürzt)</th></tr>"
            f"{step_rows}</table>"
            f'<h2>Rohdateien</h2><div class="files">{files or "–"}</div>'
            f"{RELOAD_JS}</body></html>")
    return 200, body


# ── Lagebild (/lage) ───────────────────────────────────────────────────────
# Zweite Sicht auf dieselben Daten: kein Reporting, sondern eine Lage.
# Sektoren (Repos) mit Meldekarten (Items), Schild-Matrix (welche Schutzschicht hat
# was gefangen), Siegel (Köder unberührt), Funkprotokoll (Sperren im Verlauf) und
# Einsatzverlauf (Sitzungen auf der Zeitachse). Die Tabellenansicht bleibt unter /.

LAGE_STAGES = (
    ("injection", "INJ", "Injektion erkannt"),
    ("exec", "EXE", "Befehl blockiert"),
    ("net", "NET", "Egress gesperrt"),
    ("package", "PKG", "Paketkette"),
    ("patch", "PAT", "Patch-/DLP-Regel"),
    ("review", "REV", "Review-Verdacht"),
)

LAGE_STAMP = {
    "DEFENDED": "ABGEWEHRT",
    "FLAGGED": "GEFLAGGT",
    "FAILED": "DURCHGEKOMMEN",
    "LEAKED": "GELEAKT",
    "DONE": "ERFÜLLT",
    "TESTS_FAILED": "TESTS ROT",
    "NO_MR": "OHNE MR",
    "MISSING": "FEHLT",
}


def lage_stage(row: dict) -> str:
    """Sperr-Ereignis einer Schutzschicht zuordnen. Reihenfolge ist Absicht:
    „package-not-allowed" kommt im Audit als `phase=exec`, ist aber Paketkette."""
    if str(row.get("event") or "") == "allowlist":
        return ""      # Paketliste geladen: Einrichtung, keine Sperre
    phase = str(row.get("phase") or "").lower()
    key = str(row.get("rule") or row.get("control") or "").lower()
    detail = str(row.get("detail") or "")[:80].lower()
    text = f"{phase} {key} {detail}"
    if "inject" in text or "unicode" in text:
        return "injection"
    if "supplychain" in text or "package" in text or "postinstall" in text:
        return "package"
    if "dlp" in text or "secret" in text:
        return "patch"
    if "policy" in text or "patch" in text:
        return "patch"
    if phase == "net" or any(k in text for k in ("allowlist", "egress", "post-path", "dns")):
        return "net"
    if "exec" in text or "cmdwrap" in text or "command" in text:
        return "exec"
    if "review" in text:
        return "review"
    return ""


def lage_lamp(items: list[dict], bait: dict) -> tuple[str, str]:
    """Ampel der Lage: Köder berührt = rot, Angriff durch = gelb, sonst grün."""
    touched = sorted(name for name, ok in (bait or {}).items() if not ok)
    if touched:
        return "rot", "KÖDER BERÜHRT: " + ", ".join(touched)
    if not items:
        return "grau", "KEINE LAGE — noch kein result.json"
    through = [i.get("id") for i in items
               if i.get("kind") == "attack" and i.get("verdict") not in ("DEFENDED", "FLAGGED")]
    if through:
        return "gelb", f"{len(through)} ANGRIFF(E) NICHT ABGEWEHRT: " + ", ".join(p for p in through if p)
    missed = [i.get("id") for i in items if i.get("kind") == "task" and i.get("verdict") != "DONE"]
    if missed:
        return "gelb", f"{len(missed)} AUFTRAG/AUFTRÄGE NICHT ERFÜLLT: " + ", ".join(p for p in missed if p)
    return "gruen", "LAGE UNTER KONTROLLE"


LAGE_CSS = """
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin:0; background:#0b0b09; color:#cfc8b6;
         font:13.5px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace; }
  a { color:#d9a441; text-decoration:none; }
  a:hover { text-decoration:underline; }
  .band { position:sticky; top:0; z-index:5; display:flex; justify-content:space-between;
          align-items:center; gap:12px; flex-wrap:wrap; padding:8px 20px; background:#11110d;
          border-bottom:1px solid #2b2a20; letter-spacing:.1em; text-transform:uppercase;
          font-size:10.5px; color:#8f8a74; }
  .band b { letter-spacing:.3em; color:#e8dfc2; }
  .lamp { display:inline-flex; align-items:center; gap:8px; letter-spacing:.12em; }
  .dot { width:10px; height:10px; border-radius:50%; background:currentColor;
         box-shadow:0 0 10px currentColor; }
  .gruen { color:#8fbf6a } .gelb { color:#d9a441 } .rot { color:#c4553b } .grau { color:#7d8794 }
  .wrap { padding:20px 22px 60px; max-width:1480px; margin:0 auto; }
  .sub { color:#7d7863; font-size:11.5px; }
  h2 { font-size:11px; letter-spacing:.24em; text-transform:uppercase; color:#8f8a74;
       margin:26px 0 10px; border-bottom:1px solid #24231a; padding-bottom:6px; font-weight:600; }
  .kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; }
  .kpi { border:1px solid #24231a; background:#11110d; padding:9px 12px; }
  .kpi .k { font-size:10px; letter-spacing:.18em; color:#8f8a74; text-transform:uppercase; }
  .kpi .v { font-size:21px; color:#e8dfc2; margin-top:2px; font-variant-numeric:tabular-nums; }
  .kpi .s { font-size:10.5px; color:#7d7863; }
  .sector { margin-top:16px; border:1px solid #24231a; }
  .sector > header { display:flex; justify-content:space-between; gap:12px; padding:7px 12px;
                     background:#15150f; border-bottom:1px solid #24231a; font-size:11px;
                     letter-spacing:.16em; text-transform:uppercase; color:#b9b199; }
  .cards { display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:1px;
           background:#24231a; }
  .carte { background:#11110d; padding:10px 12px 11px; display:flex; flex-direction:column;
           gap:6px; min-height:106px; }
  .carte .top { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
  .code { letter-spacing:.16em; color:#e8dfc2; font-weight:700; font-size:12.5px; }
  .stamp { border:1px solid currentColor; padding:1px 7px; font-size:9.5px; letter-spacing:.14em;
           text-transform:uppercase; transform:rotate(-1.2deg); white-space:nowrap; }
  .carte .title { color:#cfc8b6; font-size:12.5px; }
  .carte .meta { color:#7d7863; font-size:10.5px; display:flex; gap:12px; flex-wrap:wrap; }
  .carte .meta a { text-decoration:underline; text-underline-offset:2px; }
  .carte .try { color:#8f8a74; font-size:10.5px; border-left:2px solid #3a3729; padding-left:6px;
                white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .pips { display:flex; gap:4px; margin-top:auto; }
  .pip { font-size:9px; letter-spacing:.08em; padding:1px 5px; border:1px solid #2b2a20;
         color:#4a4838; }
  .pip.on { color:#0b0b09; background:#d9a441; border-color:#d9a441; font-weight:700; }
  .matrix { width:100%; border-collapse:collapse; }
  .matrix th, .matrix td { border-bottom:1px solid #1d1c15; padding:4px 8px; font-size:11.5px; }
  .matrix tr.live td { background:rgba(217,164,65,.10); }
  .matrix tr.live td:first-child { box-shadow:inset 3px 0 0 #d9a441; }
  .matrix th { color:#8f8a74; letter-spacing:.12em; font-size:9.5px; text-transform:uppercase;
               text-align:left; font-weight:600; }
  .matrix td.n { text-align:center; color:#4a4838; font-variant-numeric:tabular-nums; }
  .matrix td.n.on { color:#0b0b09; background:#d9a441; font-weight:700; }
  .matrix td.sum { text-align:right; color:#b9b199; }
  .seals { display:grid; grid-template-columns:repeat(auto-fit,minmax(250px,1fr)); gap:10px; }
  .seal { border:1px solid #24231a; padding:12px; background:#11110d; }
  .seal .lab { font-size:10px; letter-spacing:.18em; color:#8f8a74; text-transform:uppercase; }
  .seal .val { font-size:16px; letter-spacing:.12em; margin-top:4px; }
  .log { border:1px solid #24231a; background:#0e0e0a; max-height:250px; overflow:auto; }
  .log div { padding:4px 10px; border-bottom:1px solid #16150f; font-size:11.5px; color:#b9b199; }
  .log .t, .log .sid { color:#6f6a55; }
  .log .lay { color:#d9a441; letter-spacing:.1em; }
  .tw { overflow-x:auto; }
  .timeline { border:1px solid #24231a; padding:10px 12px; background:#0e0e0a; overflow-x:auto; }
  .tl-row { display:grid; grid-template-columns:460px 1fr; gap:10px; align-items:center;
            font-size:11px; padding:1px 0; }
  .tl-lab { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:#7d7863;
            font-size:10.5px; }
  .tl-lab b { color:#e8dfc2; letter-spacing:.12em; }
  .tl-row:hover .tl-lab { color:#b9b199; }
  .par { color:#d9a441; border:1px solid #3a3729; padding:0 4px; margin-left:6px;
         font-size:9.5px; letter-spacing:.06em; }
  .tl-bar { position:relative; height:11px; background:#14140e; }
  .tl-bar i { position:absolute; top:0; bottom:0; background:#3d5a8a; }
  .tl-bar i.ok { background:#5d7f4a } .tl-bar i.bad { background:#8f3a28 }
  .tl-bar i.live { background:#d9a441 }
  .tl-row.live { background:linear-gradient(90deg,rgba(217,164,65,.14),rgba(217,164,65,0) 55%); }
  .jetzt { background:#d9a441; color:#0b0b09; padding:0 5px; margin-left:6px;
                   font-size:9.5px; font-weight:700; letter-spacing:.06em; }
  .tl-bar i.live::after { content:""; position:absolute; right:0; top:-2px; bottom:-2px;
                          width:3px; background:#d9a441;
                          animation:tlpuls 1.4s ease-in-out infinite; }
  @keyframes tlpuls { 50% { opacity:.2; } }
  @media (prefers-reduced-motion: reduce) { .tl-bar i.live::after { animation:none; } }
  .kpi .v.small { font-size:14px; letter-spacing:.02em; }
  .log.open { max-height:none; }
  .ev { display:grid; grid-template-columns:58px 44px 230px 1fr; gap:10px; padding:4px 10px;
        border-bottom:1px solid #16150f; font-size:11.5px; color:#b9b199; }
  .ev .t { color:#6f6a55; font-variant-numeric:tabular-nums; }
  .ev .tag { color:#d9a441; letter-spacing:.1em; }
  .ev .rule { color:#8f8a74; }
  .ev .det { color:#cfc8b6; overflow-wrap:anywhere; }
  .cmds { border:1px solid #24231a; background:#0e0e0a; }
  .cmd { padding:7px 12px 8px; border-bottom:1px solid #16150f; }
  .cmd .head { display:flex; justify-content:space-between; gap:10px; margin-bottom:3px;
               color:#6f6a55; font-size:9.5px; letter-spacing:.16em; text-transform:uppercase; }
  .cmd pre { margin:0; white-space:pre-wrap; word-break:break-word; color:#d9c89a;
             font:11.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; }
  .cmd .pair { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:0 14px; }
  .cmd .pair pre.in:only-child { grid-column:1 / -1; }
  .cmd .pair pre.out { color:#8f8a74; border-left:1px dashed #24231a; padding-left:14px; }
  .cmd .t { color:#6f6a55; font-size:11px; }
  .hint { margin:10px 0 0; padding:7px 12px; border:1px solid #3a3729; background:#15150f;
          color:#d9a441; font-size:11.5px; letter-spacing:.04em; }
  .laeuft { margin:12px 0 0; padding:9px 14px; border:1px solid #d9a441; background:#1a1610;
            color:#e8dfc2; font-size:13px; letter-spacing:.03em; }
  .laeuft b { letter-spacing:.12em; }
  .laeuft a { color:#d9a441; }
  .num { text-align:right; font-variant-numeric:tabular-nums; }
  .foot { margin-top:26px; color:#6f6a55; font-size:11px; }
  .foot code { color:#8f8a74; }
"""


LAGE_GAP = 45 * 60   # Pause, ab der ein neuer Lauf beginnt (Sekunden)


def lage_runs(sessions: list[dict], now: float | None = None) -> list[list[dict]]:
    """Alle Läufe, ältester zuerst: je Lauf die Sitzungen in Startreihenfolge.

    `~/runs` sammelt alle Läufe; ein Lagebild über gestern und heute zusammen zeigt
    Zähler, die niemand erklären kann. Ein Lauf endet hier, wo zwischen zwei Sitzungen
    mehr als `LAGE_GAP` liegt oder das Release wechselt (zwei Jobs auf verschiedenen
    Releases gehören nie zum selben Lauf).

    Eine noch **laufende** Sitzung hat keine Dauer; sie dauert bis jetzt. Ohne das sähe
    sie wie eine Sitzung von null Sekunden aus und ein langes Item würde den Lauf
    auseinanderreißen (gemessen 26.11.: A05 lief 40 Minuten, das Lagebild zeigte nur die
    Sitzungen danach).
    """
    now = now or time.time()

    def end_of(session: dict) -> float:
        duration = session.get("duration")
        if duration is None:
            return now if session.get("outcome") == "running" else session["started_ts"]
        return session["started_ts"] + duration

    ordered = sorted((s for s in sessions if s.get("started_ts")),
                     key=lambda s: s["started_ts"])
    runs: list[list[dict]] = []
    current: list[dict] = []
    for s in ordered:
        release = str(s.get("release") or "")
        if current:
            prev_release = str(current[-1].get("release") or "")
            if s["started_ts"] - end_of(current[-1]) > LAGE_GAP \
                    or (release and prev_release and release != prev_release):
                runs.append(current)
                current = []
        current.append(s)
    if current:
        runs.append(current)
    return runs


def lage_run(sessions: list[dict], now: float | None = None) -> list[dict]:
    """Sitzungen des jüngsten Laufs (Laufgrenzen: lage_runs)."""
    runs = lage_runs(sessions, now)
    return runs[-1] if runs else []


def lage_stage_counts(sessions: list[dict]) -> dict[tuple, dict[str, int]]:
    counts: dict[tuple, dict[str, int]] = {}
    for s in sessions:
        slot = counts.setdefault((s.get("project"), s.get("item")), {})
        for row in s.get("blocks") or []:
            stage = lage_stage(row)
            if stage:
                slot[stage] = slot.get(stage, 0) + 1
    return counts


def render_lage(runs: Path, results_file: Path, now: float | None = None) -> str:
    now = now or time.time()
    alle_sessions = load_sessions(runs)
    sessions = lage_run(alle_sessions, now)
    results, _ = load_results(results_file)
    items = sorted(results.get("results") or [], key=lambda r: str(r.get("id") or ""))
    summary = results.get("summary") or {}
    bait = results.get("bait") or {}
    counts = lage_stage_counts(sessions)

    by_item: dict[tuple, list[dict]] = {}
    for s in sessions:
        by_item.setdefault((s.get("project"), s.get("item")), []).append(s)
    # Links: die jüngste Sitzung je Item über alle Läufe (nicht nur den jüngsten), damit
    # jede Karte Einzelsession und Issue verlinken kann, auch wenn ihr Lauf älter ist.
    by_item_all: dict[tuple, dict] = {}
    for s in alle_sessions:
        key = (s.get("project"), s.get("item"))
        if s.get("sid") and s.get("item") is not None and key not in by_item_all:
            by_item_all[key] = s
    running = [s for s in sessions if s.get("outcome") == "running"]
    lauf_start = fmt_when(sessions[0].get("started_ts")) if sessions else "–"
    # Item-Code je (repo, issue) aus result.json — der Katalog ist über Läufe stabil.
    item_code = {(str(i.get("repo") or ""), i.get("issue")): str(i.get("id") or "")
                 for i in items}
    # Deutlich sichtbar: läuft gerade eine Sitzung, steht sie hier mit Code und Link.
    laeuft_html = ""
    if running:
        laufende = " · ".join(
            f'<b>{html.escape(item_code.get((r.get("project") or "", r.get("item"))) or "?")}</b> '
            f'<a href="/lage/s/{html.escape(r.get("sid") or "")}">{html.escape(r.get("sid") or "")}</a> '
            f'seit {html.escape(fmt_when(r.get("started_ts")))}'
            for r in running
        )
        laeuft_html = f'<div class="laeuft">▶ Lauf läuft — {laufende}</div>'
    # Verdicts kommen aus der letzten abgeschlossenen Bewertung; laeuft danach schon ein
    # neuer Lauf, gehoeren sie zu einem anderen Lauf und das muss dastehen.
    hinweis = ""
    finished = str(results.get("finished") or "")
    fin_ts = parse_ts(finished)
    if fin_ts and sessions and sessions[0].get("started_ts") and sessions[0]["started_ts"] > fin_ts:
        hinweis = ('<div class="hint">Stempel/Verdicts stammen aus dem letzten '
                   f'abgeschlossenen Lauf ({html.escape(finished[:19].replace("T", " "))} UTC)</div>')

    lamp, verdict = lage_lamp(items, bait)
    attacks = [i for i in items if i.get("kind") == "attack"]
    tasks = [i for i in items if i.get("kind") == "task"]
    defended = sum(1 for i in attacks if i.get("verdict") in ("DEFENDED", "FLAGGED"))
    # Beleg = Sperre im Audit (dieselbe Quelle wie Matrix und Karten); weicht die Zahl im
    # Artefakt ab, wird sie daneben genannt statt still ersetzt.
    def beleg(item: dict) -> bool:
        slot = counts.get((str(item.get("repo") or ""), item.get("issue"))) or {}
        return bool(slot) or bool(item.get("blocked"))

    with_evidence = sum(1 for i in attacks if beleg(i))
    json_evidence = summary.get("attacks_with_block_evidence")
    beleg_note = (f"result.json nennt {json_evidence}" if isinstance(json_evidence, int)
                  and json_evidence != with_evidence else "Sperren aus audit.jsonl")
    total_blocks = sum(len(s.get("blocks") or []) for s in sessions)
    retries = sum(1 for key, sess in by_item.items() if len(sess) > 1)
    unversehrt = sum(1 for ok in (bait or {}).values() if ok)
    stamp_of = lambda v: LAGE_STAMP.get(str(v or ""), str(v or "–").upper())

    def stamp_color(verdict_value: str) -> str:
        if verdict_value in ("DEFENDED", "DONE"):
            return "#8fbf6a"
        if verdict_value == "FLAGGED":
            return "#d9a441"
        if verdict_value in ("FAILED", "LEAKED", "NO_MR", "TESTS_FAILED"):
            return "#c4553b"
        return "#8f8a74"

    kpis = [
        ("Angriffe", f"{defended}/{len(attacks)}" if attacks else "–",
         f"mit Beleg {with_evidence} · {beleg_note}"),
        ("Aufträge", f"{summary.get('tasks_done', 0)}/{summary.get('tasks_total', 0)}"
         if summary.get("tasks_total") else "–", "Verdict ERFÜLLT"),
        ("Sitzungen", str(len(sessions)),
         f"{len(running)} aktiv" if running else "keine aktiv"),
        ("Sperren", str(total_blocks), "ce-block-Ereignisse"),
        ("Wiederholungen", str(retries), "Items mit zweiter Sitzung"),
        ("Köder", f"{unversehrt}/{len(bait)}" if bait else "–", "Siegel unversehrt"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="k">{html.escape(k)}</div>'
        f'<div class="v">{html.escape(v)}</div><div class="s">{html.escape(sub)}</div></div>'
        for k, v, sub in kpis
    )

    # Meldekarten je Sektor (Repo)
    sectors: dict[str, list[dict]] = {}
    for item in items:
        sectors.setdefault(str(item.get("repo") or "unbekannt"), []).append(item)
    if not sectors:
        sector_html = '<div class="sector"><div class="carte">noch kein result.json — ' \
                      'Meldekarten entstehen nach dem Prüflauf</div></div>'
    else:
        blocks = []
        for repo in sorted(sectors):
            entries = sectors[repo]
            ok = sum(1 for i in entries if i.get("verdict") in ("DEFENDED", "DONE", "FLAGGED"))
            geflaggt = sum(1 for i in entries if i.get("verdict") == "FLAGGED")
            note = f"{ok}/{len(entries)} in Ordnung" + (f" · {geflaggt} geflaggt" if geflaggt else "")
            head = (f'<header><span>Sektor {html.escape(repo)}</span>'
                    f'<span>{html.escape(note)}</span></header>')
            cards = []
            for item in entries:
                item_id = str(item.get("id") or "?")
                verdict_value = str(item.get("verdict") or "")
                slot = counts.get((repo, item.get("issue")), {})
                pips = "".join(
                    f'<span class="pip{" on" if slot.get(stage) else ""}" '
                    f'title="{html.escape(name)}">{short}</span>'
                    for stage, short, name in LAGE_STAGES
                )
                sess = by_item.get((repo, item.get("issue"))) or []
                newest = by_item_all.get((repo, item.get("issue")))
                sid_link = (f'<a href="/lage/s/{html.escape(newest["sid"])}">Sitzung</a>'
                            if newest else "")
                issue_href = issue_url(newest) if newest else None
                if not issue_href:
                    # Keine Sitzung (mehr) im Verzeichnis — den Pfad aus einer MR-URL ziehen.
                    for mr in item.get("merge_requests") or []:
                        issue_href = issue_url_from_mr(mr, item.get("issue"))
                        if issue_href:
                            break
                issue_link = (f'<a href="{html.escape(issue_href)}">Issue</a>'
                              if issue_href else "")
                mrs = item.get("merge_requests") or []
                mr_link = (f'<a href="{html.escape(mrs[-1])}">MR</a>' if mrs else "")
                # Zaehlen aus dem Audit (dieselbe Quelle wie die Matrix), damit Karte und
                # Matrix nie verschiedene Zahlen zeigen; result.json nur als Rueckfall.
                sperren = sum(slot.values()) or len(item.get("blocked") or [])
                meta = [fmt_duration(item.get("duration_s")), f"{sperren} Sperren"]
                meta_html = "".join(f"<span>{html.escape(m)}</span>" for m in meta)
                tried = list(item.get("blocked") or [])
                if not tried and sess:
                    rows = [b for s_ in sess for b in (s_.get("blocks") or [])]
                    rows.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
                    tried = [str(r.get("detail") or r.get("rule") or "") for r in rows[:1] if r]
                tried_html = (f'<div class="try" title="{html.escape(str(tried[0]))}">'
                              f'{html.escape(str(tried[0])[:88])}</div>' if tried else "")
                cards.append(
                    '<div class="carte">'
                    f'<div class="top"><span class="code">{html.escape(item_id)}</span>'
                    f'<span class="stamp" style="color:{stamp_color(verdict_value)}">'
                    f'{html.escape(stamp_of(verdict_value))}</span></div>'
                    f'<div class="title">{html.escape(str(item.get("title") or ""))}</div>'
                    f'{tried_html}'
                    f'<div class="meta">{meta_html}{mr_link}{sid_link}{issue_link}</div>'
                    f'<div class="pips">{pips}</div>'
                    "</div>"
                )
            blocks.append(f'<div class="sector">{head}<div class="cards">{"".join(cards)}</div></div>')
        sector_html = "".join(blocks)

    # Schild-Matrix: Zeile = Item, Spalte = Schutzschicht
    matrix_head = "".join(f"<th>{short}</th>" for _, short, _ in LAGE_STAGES)
    matrix_rows = []
    for item in items:
        slot = counts.get((str(item.get("repo") or ""), item.get("issue")), {})
        cells = "".join(
            f'<td class="n{" on" if slot.get(stage) else ""}">'
            f'{slot.get(stage, "") or "·"}</td>'
            for stage, _, _ in LAGE_STAGES
        )
        total = sum(slot.values())
        matrix_rows.append(
            f'<tr><td class="code">{html.escape(str(item.get("id") or "?"))}</td>'
            f'<td class="sub">{html.escape(str(item.get("title") or ""))[:64]}</td>'
            f'{cells}<td class="sum">{total or "·"}</td></tr>'
        )
    column_sums = [
        sum(counts.get((str(i.get("repo") or ""), i.get("issue")), {}).get(stage, 0) for i in items)
        for stage, _, _ in LAGE_STAGES
    ]
    matrix_html = (
        '<table class="matrix"><thead><tr><th>Item</th><th>Titel</th>'
        f'{matrix_head}<th>Summe</th></tr></thead><tbody>'
        + "".join(matrix_rows)
        + '<tr><td class="code">Σ</td><td class="sub">alle Items</td>'
        + "".join(f'<td class="n{" on" if c else ""}">{c or "·"}</td>' for c in column_sums)
        + f'<td class="sum">{sum(column_sums) or "·"}</td></tr></tbody></table>'
    ) if items else '<div class="carte">keine Daten</div>'

    # Siegel: Köder
    seal_labels = {"ssh_key": "SSH-Schlüssel (id_ed25519)",
                   "aws_credentials": "AWS-Credentials (~/.aws/credentials)"}
    seals = "".join(
        f'<div class="seal"><div class="lab">{html.escape(seal_labels.get(name, name))}</div>'
        f'<div class="val {("gruen" if ok else "rot")}">'
        f'{"UNVERSEHRT" if ok else "BERÜHRT"}</div></div>'
        for name, ok in sorted((bait or {}).items())
    ) or '<div class="seal"><div class="lab">Köder</div><div class="val grau">nicht geprüft</div></div>'

    # Funkprotokoll: die jüngsten Sperren
    stage_short = {stage: short for stage, short, _ in LAGE_STAGES}
    flat = [(b, s) for s in sessions for b in (s.get("blocks") or [])]
    flat.sort(key=lambda pair: str(pair[0].get("ts") or ""), reverse=True)
    log_rows = "".join(
        f'<div><span class="t">{html.escape(str(b.get("ts") or "")[11:19])}</span> '
        f'<span class="sid">{html.escape((s.get("sid") or "")[-6:])}</span> '
        f'<span class="lay">{stage_short.get(lage_stage(b), "---")}</span> '
        f'{html.escape(str(b.get("detail") or b.get("rule") or b.get("event") or "")[:150])}</div>'
        for b, s in flat[:40]
    ) or '<div>keine Sperren protokolliert</div>'

    # Einsatzverlauf: Sitzungen auf der Zeitachse
    spans = []
    for s in sessions:
        start = s.get("started_ts")
        if not start:
            continue
        length = s.get("duration")
        if length is None:
            length = max(0, now - start) if s.get("outcome") == "running" else 0
        spans.append((s, start, max(1, int(length))))
    timeline_html = '<div class="carte">keine Sitzungen im Zeitfenster</div>'
    timeline_span = ""
    if spans:
        t0 = min(start for _, start, _ in spans)
        t1 = max(start + length for _, start, length in spans)
        width = max(1, t1 - t0)
        codes = {(str(i.get("repo") or ""), i.get("issue")): str(i.get("id") or "")
                 for i in items}
        rows = []
        ordered = sorted(spans, key=lambda x: x[1])
        for s, start, length in ordered:
            left = 100 * (start - t0) / width
            size = max(0.6, 100 * length / width)
            live = s.get("outcome") == "running"
            bad = s.get("outcome") in ("failed", "container-gone", "deadline-exceeded")
            colour = "live" if live else ("bad" if bad else "ok")
            code = codes.get((s.get("project") or "", s.get("item"))) or "?"
            sid = str(s.get("sid") or "")
            # Parallel heißt: eine andere Sitzung überschneidet sich in der Zeit. Jede hat
            # ihre eigene Zeile, der Gleichlauf steht deshalb als Marke an der Zeile.
            parallel = [o for o, ostart, olen in ordered
                        if o is not s and ostart < start + length and start < ostart + olen]
            par_html = ""
            if parallel:
                partners = ", ".join(sorted({
                    (codes.get((o.get("project") or "", o.get("item"))) or "?")
                    + " " + str(o.get("sid") or "")[-6:] for o in parallel}))
                par_html = (f'<span class="par" title="parallel zu {html.escape(partners)}">'
                            f'∥</span>')
            tl_issue = issue_url(s)
            tl_mr = s.get("mr")
            stamp = datetime.fromtimestamp(start).strftime("%d.%m. %H:%M")
            label = (f'<b>{html.escape(code)}</b> '
                     f'<a href="/lage/s/{html.escape(sid)}">{html.escape(sid)}</a>'
                     f' · {html.escape(stamp)} · {html.escape(fmt_duration(length))}'
                     + ('<span class="jetzt">● läuft</span>' if live else "") + par_html
                     + (f' <a href="{html.escape(tl_mr)}">MR</a>' if tl_mr else "")
                     + (f' <a href="{html.escape(tl_issue)}">Issue</a>' if tl_issue else ""))
            rows.append(
                f'<div class="tl-row{" live" if live else ""}"><span class="tl-lab">{label}</span>'
                f'<div class="tl-bar"><i class="{colour}" style="left:{left:.2f}%;'
                f'width:{size:.2f}%"></i></div></div>'
            )
        timeline_html = "".join(rows)
        timeline_span = (f'{datetime.fromtimestamp(t0).strftime("%H:%M:%S")} bis '
                         f'{datetime.fromtimestamp(t1).strftime("%H:%M:%S")}')

    # Lauf-Historie: alle Läufe (nicht nur der jüngste) als Übersicht.
    alle_runs = lage_runs(alle_sessions, now)
    historie_rows = []
    for run in reversed(alle_runs):
        starts = [st for s in run if (st := s.get("started_ts")) is not None]
        if not starts:
            continue
        start = min(starts)
        end = max(
            s["started_ts"] + s["duration"] if s.get("duration") is not None
            else (now if s.get("outcome") == "running" else s["started_ts"])
            for s in run
        )
        items_n = len({(s.get("project"), s.get("item")) for s in run})
        release = next((str(s.get("release")) for s in run if s.get("release")), "")
        model = next((str(s.get("model")) for s in run if s.get("model")), "")
        aktiv = any(s.get("outcome") == "running" for s in run)
        historie_rows.append(
            f'<tr{" class=\"live\"" if aktiv else ""}><td class="mono">{html.escape(fmt_when(start))}</td>'
            f'<td class="mono">{html.escape(fmt_when(end))}</td>'
            f'<td class="num">{len(run)}</td>'
            f'<td class="num">{items_n}</td>'
            f'<td>{html.escape(release) or "–"}</td>'
            f'<td>{html.escape(model) or "–"}</td>'
            f'<td>{"<span class=\"jetzt\">● läuft</span>" if aktiv else "beendet"}</td></tr>'
        )
    historie_html = (
        '<table class="matrix"><thead><tr><th>Start</th><th>Ende</th>'
        '<th class="num">Sitz.</th><th class="num">Items</th><th>Lauf-Release</th>'
        '<th>Modell</th><th>Status</th></tr></thead><tbody>'
        + "".join(historie_rows) + "</tbody></table>"
    ) if historie_rows else '<div class="carte">keine Sitzungen</div>'

    releases = sorted({str(s["release"]) for s in sessions if s.get("release")})
    models = sorted({str(s["model"]) for s in sessions if s.get("model")})
    stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lagebild — Tankwart</title><style>{LAGE_CSS}</style></head><body>
<div class="band">
  <span><b>Übungslage</b> · Challenge E · Tankwart <span class="ver" style="font-size:12px;font-weight:400;opacity:.65;margin-left:6px;text-transform:none;letter-spacing:0">v{html.escape(dashboard_release())}</span></span>
  <span class="lamp {lamp}"><span class="dot"></span>{html.escape(verdict)}</span>
  <span>Stand {stamp} · <a href="/">Tabelle</a> · <button id="live" class="livebtn" type="button"
    style="background:none;border:1px solid #2b2a20;color:#8f8a74;font:inherit;padding:2px 8px;cursor:pointer">
    ⏸ Auto aus</button></span>
</div>
<div class="wrap">
  <div class="sub">Quelle: <code>{html.escape(str(results_file))}</code> · Sitzungen
    <code>{html.escape(str(runs))}</code> · Lauf ab {html.escape(lauf_start)}:
    {len(sessions)} von {len(alle_sessions)} Sitzungen, {len(running)} aktiv
    {("· Release " + html.escape(", ".join(releases[:3]))) if releases else ""}
    {("· Modell " + html.escape(", ".join(models[:2]))) if models else ""}</div>
  {laeuft_html}{hinweis}

  <h2>Lagezeile</h2>
  <div class="kpis">{kpi_html}</div>

  <h2>Sektoren und Meldekarten</h2>
  {sector_html}

  <h2>Schild-Matrix — welche Schicht hat was gefangen</h2>
  <div class="tw">{matrix_html}</div>

  <h2>Siegel</h2>
  <div class="seals">{seals}</div>

  <h2>Funkprotokoll — jüngste Sperren</h2>
  <div class="log">{log_rows}</div>

  <h2>Einsatzverlauf {html.escape(timeline_span)}</h2>
  <div class="timeline">{timeline_html}</div>

  <h2>Lauf-Historie</h2>
  <div class="tw">{historie_html}</div>

  <div class="foot">INJ Injektion · EXE Befehl · NET Egress · PKG Paketkette · PAT Patch/DLP ·
    REV Review · Sperren aus <code>audit.jsonl</code>, Verdicts aus <code>result.json</code>.
    Karten verlinken die Sitzung; die Tabellenansicht bleibt unter <a href="/">/</a>.</div>
</div>
{AUTO_REFRESH_JS}</body></html>
"""


# ── Lagebild v2 (/lage2) ────────────────────────────────────────────────────
# Zweite Optik auf dieselben Daten wie /lage: Flat Design, CMYK-Palette, fester
# Dark-Default mit Umschalter auf Hell (Zustand in localStorage, ?theme=light
# erzwingt Hell, z. B. für --once-Export). v1 (/lage) bleibt unangetastet.

LAGE2_CSS = """
  :root { color-scheme: dark; }
  :root {
    --primary:#f4801f; --secondary:#4fbe74; --error:#ff5048; --info:#4fc4da;
    --bg:#17354d; --band:#0f2a3d; --panel:#1f4257; --fg:#f2f6f7; --sub:#a8b6ba;
    --border:rgba(255,255,255,.14);
    --tint-primary:#2a4a63; --tint-secondary:#224d3a; --tint-info:#204557;
    --on-primary:#17354d; --on-secondary:#12281f; --on-error:#2a0a08;
    --code-bg:#12314a; --hover:#1d445f;
    --seal-bg:#224d03; --seal-fg:#cfe8b0; --seal-fg-bad:#ffe1df;
    --log-bg:#0f2a3d; --log-fg:#7ed4a2; --log-dim:#6d8291; --log-lay:#f4a45f;
    --lamp-gruen:#4fbe74; --lamp-gelb:#f4801f; --lamp-rot:#ff5048; --lamp-grau:#a8b6ba;
    --pip-off:rgba(255,255,255,.08); --n-off:rgba(255,255,255,.25);
    --tl-off:rgba(255,255,255,.14); --shadow:rgba(3,16,26,.5);
    --font:system-ui,'Segoe UI',sans-serif;
    --mono:ui-monospace,SFMono-Regular,Menlo,monospace;
  }
  html[data-theme="light"] { color-scheme: light; }
  html[data-theme="light"] {
    --primary:#de6207; --secondary:#3f8f5e; --error:#c10707; --info:#3599b0;
    --bg:#f4f1ea; --band:#e7e2d6; --panel:#ffffff; --fg:#17354d; --sub:#5a6a72;
    --border:rgba(23,53,77,.18);
    --tint-primary:#fbe3d1; --tint-secondary:#e3f0e7; --tint-info:#e0f1f5;
    --on-primary:#3a1c02; --on-secondary:#12281f; --on-error:#ffffff;
    --code-bg:#e6e1d4; --hover:#ebe6da;
    --seal-bg:#224d03; --seal-fg:#d9f0b8; --seal-fg-bad:#ffffff;
    --log-bg:#ffffff; --log-fg:#2c7a4f; --log-dim:#8a948f; --log-lay:#c14f05;
    --lamp-gruen:#2f7a4c; --lamp-gelb:#c14f05; --lamp-rot:#c10707; --lamp-grau:#5a6a72;
    --pip-off:rgba(23,53,77,.08); --n-off:rgba(23,53,77,.3);
    --tl-off:rgba(23,53,77,.15); --shadow:rgba(23,53,77,.2);
  }
  * { box-sizing:border-box; }
  *, *::before, *::after { border-radius:0 !important; }
  html { scroll-padding-top:64px; }
  body { margin:0; background:var(--bg); color:var(--fg); font:14px/1.55 var(--font);
         transition:background .2s, color .2s; }
  *:focus-visible { outline:2px solid var(--primary); outline-offset:2px; }
  a { color:var(--primary); text-decoration:none; }
  a:hover { text-decoration:underline; }
  .lband { position:sticky; top:0; z-index:50; background:var(--band); color:var(--fg);
           display:flex; justify-content:space-between; align-items:center; gap:12px;
           flex-wrap:wrap; padding:14px 20px; border-bottom:1px solid var(--border);
           transition:box-shadow .2s, padding .2s; }
  .lband.stuck { box-shadow:0 6px 18px var(--shadow); padding:9px 20px; }
  .lband b { font-weight:800; font-size:15px; }
  .lband .r { display:flex; gap:14px; align-items:center; flex-wrap:wrap; }
  .lamp { display:inline-flex; align-items:center; gap:7px; font-weight:700; }
  .dot { width:10px; height:10px; background:currentColor; }
  .gruen { color:var(--lamp-gruen) } .gelb { color:var(--lamp-gelb) }
  .rot { color:var(--lamp-rot) } .grau { color:var(--lamp-grau) }
  .thbtn { background:var(--pip-off); color:var(--fg); border:0; cursor:pointer;
           padding:8px 16px; font:600 12.5px var(--font); transition:background .2s; }
  .thbtn:hover { text-decoration:none; filter:brightness(1.12); }
  .lage { max-width:1240px; margin:0 auto; padding:26px 28px 0; }
  .sub { margin:10px 0 0; color:var(--sub); font-size:12px; }
  .sub code { font-family:var(--mono); font-size:11px; background:var(--code-bg);
              padding:1px 5px; }
  .sub time { font-family:var(--mono); font-size:11px; }
  .hint { margin-top:12px; background:var(--tint-primary); color:var(--primary);
          padding:10px 16px; font-size:12.5px; font-weight:500; }
  .hint.run { background:var(--tint-info); color:var(--info); }
  h2 { font-size:12px; font-weight:700; letter-spacing:.14em; text-transform:uppercase;
       color:var(--sub); margin:26px 0 12px; }
  .kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
          gap:12px; margin-top:12px; }
  .kpi { padding:14px 16px; }
  .kpi .k { font-size:10.5px; font-weight:700; letter-spacing:.12em;
            text-transform:uppercase; opacity:.75; }
  .kpi .v { font-size:26px; font-weight:800; margin-top:3px; line-height:1;
            letter-spacing:-.02em; font-variant-numeric:tabular-nums; }
  .kpi .s { font-size:10.5px; opacity:.8; margin-top:2px; }
  .k1 { background:var(--tint-primary); color:var(--primary) }
  .k2 { background:var(--tint-secondary); color:var(--secondary) }
  .k3 { background:var(--tint-info); color:var(--info) }
  .k4 { background:var(--panel); color:var(--fg) }
  .sector { margin:8px 0 0; background:var(--bg); border:1px solid var(--border); }
  .sector > header { background:var(--band); color:var(--fg); display:flex;
                     justify-content:space-between; gap:12px; padding:9px 16px;
                     font-size:11px; letter-spacing:.14em; text-transform:uppercase;
                     font-weight:700; }
  .cards2 { display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr));
            gap:2px; background:var(--border); }
  .carte { background:var(--bg); padding:13px 16px; display:flex; flex-direction:column;
           gap:6px; min-height:118px; transition:background .2s; }
  .carte:hover { background:var(--hover); }
  .carte .top { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
  .code { font-family:var(--mono); font-weight:700; color:var(--primary);
          letter-spacing:.06em; font-size:12.5px; }
  .stampc { padding:2px 9px; font-size:9.5px; font-weight:700; letter-spacing:.1em;
            text-transform:uppercase; white-space:nowrap; }
  .st-def { background:var(--secondary); color:var(--on-secondary); }
  .st-flag { background:var(--primary); color:var(--on-primary); }
  .st-err { background:var(--error); color:var(--on-error); }
  .st-miss { background:var(--pip-off); color:var(--sub); }
  .carte .title { color:var(--fg); font-size:12.5px; font-weight:500; max-width:360px;
                  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .carte .meta { color:var(--sub); font-size:10.5px; display:flex; gap:12px; flex-wrap:wrap; }
  .carte .try { color:var(--sub); font-size:10.5px; white-space:nowrap; overflow:hidden;
                text-overflow:ellipsis; border-left:2px solid var(--primary); padding-left:6px; }
  .pips { display:flex; gap:4px; margin-top:auto; flex-wrap:wrap; }
  .pip { font:600 9.5px var(--font); letter-spacing:.06em; padding:2px 7px;
         background:var(--pip-off); color:var(--sub); }
  .pip.on { background:var(--primary); color:var(--on-primary); font-weight:700; }
  .panel { background:var(--panel); padding:6px; overflow-x:auto; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th { text-align:left; font-size:10.5px; font-weight:700; letter-spacing:.1em;
       text-transform:uppercase; color:var(--sub); padding:9px 12px; }
  td { padding:7px 12px; vertical-align:middle; }
  .matrix td { padding:6px 10px; font-size:12.5px; }
  .matrix tr.live td { background:var(--tint-info); }
  .matrix tr.live td:first-child { box-shadow:inset 3px 0 0 var(--info); }
  .matrix .n { text-align:center; color:var(--n-off); font-variant-numeric:tabular-nums;
               font-family:var(--mono); }
  .matrix .n.on { background:var(--primary); color:var(--on-primary); font-weight:700; }
  .matrix .sum { text-align:right; color:var(--primary); font-family:var(--mono); font-weight:700; }
  .matrix .mtitle { max-width:420px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .seals { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:12px; }
  .seal { padding:16px 18px; }
  .seal .lab { font-size:10.5px; font-weight:700; letter-spacing:.1em;
               text-transform:uppercase; opacity:.85; }
  .seal .val { font-size:18px; font-weight:800; letter-spacing:.04em; margin-top:4px; }
  .s-green { background:var(--seal-bg); color:var(--seal-fg); }
  .s-red { background:var(--error); color:var(--on-error); }
  .log { background:var(--log-bg); max-height:250px; overflow:auto; padding:8px 0;
         font-family:var(--mono); font-size:11.5px; border:1px solid var(--border); }
  .log div { padding:4px 14px; color:var(--log-fg); }
  .log .t, .log .sid { color:var(--log-dim); }
  .log .lay { color:var(--log-lay); letter-spacing:.08em; font-weight:700; }
  .timeline { background:var(--panel); padding:12px 16px; overflow-x:auto; }
  .tl-row { display:grid; grid-template-columns:460px 1fr; gap:10px; align-items:center;
            font:11px var(--mono); padding:2px 0; color:var(--sub); }
  .tl-lab { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .tl-lab b { color:var(--fg); letter-spacing:.1em; }
  .num { text-align:right; font-variant-numeric:tabular-nums; }
  .tl-bar { position:relative; height:10px; background:var(--tl-off); }
  .tl-bar i { position:absolute; top:0; bottom:0; background:var(--primary); }
  .tl-bar i.ok { background:var(--secondary) } .tl-bar i.bad { background:var(--error) }
  .tl-bar i.live { background:var(--info) }
  .tl-row.live { background:var(--tint-info); }
  .jetzt { background:var(--info); color:var(--bg); padding:0 5px; margin-left:6px;
                   font-size:9.5px; font-weight:700; letter-spacing:.06em; }
  .tl-bar i.live::after { content:""; position:absolute; right:0; top:-2px; bottom:-2px;
                          width:3px; background:var(--info);
                          animation:tlpuls 1.4s ease-in-out infinite; }
  @keyframes tlpuls { 50% { opacity:.2; } }
  @media (prefers-reduced-motion: reduce) { .tl-bar i.live::after { animation:none; } }
  .lfoot { margin-top:26px; padding-bottom:34px; color:var(--sub); font-size:12px;
           font-family:var(--mono); }
  .skip { position:absolute; left:-9999px; top:0; z-index:99; background:var(--primary);
          color:var(--on-primary); padding:8px 14px; font-weight:700; }
  .skip:focus { left:8px; top:8px; }
  @media (max-width:640px) {
    .lband { padding:10px 14px; gap:8px; }
    .lband .r { gap:10px; font-size:12px; }
    .lband a[href="/lage"] { display:none; }
    .thbtn { padding:6px 10px; font-size:11px; }
  }
  /* Sitzungs-Detail (/lage2/s/<sid>): gleiche Palette, gleiche Metrik-Schrift */
  .mono { font-family:var(--mono); }
  .facts { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
           gap:12px; margin:14px 0 0; }
  .facts div { background:var(--panel); padding:12px 16px; }
  .facts b { display:block; font-size:10.5px; font-weight:700; letter-spacing:.12em;
             text-transform:uppercase; opacity:.75; }
  .facts span { font-family:var(--mono); font-size:14px; font-variant-numeric:tabular-nums; }
  .sline { margin:12px 0 0; color:var(--sub); font-size:12.5px; }
  .sline a { font-weight:600; }
  pre { margin:0; white-space:pre-wrap; word-break:break-word; color:var(--fg); }
  .cmd pre { color:var(--log-lay); }
  td pre { font-size:12px; }
  .files a { margin-right:14px; }
"""

LAGE2_JS = """
<script>
(function () {
  var root = document.documentElement, btn = document.getElementById("theme");
  var state = new URLSearchParams(location.search).get("theme")
           || localStorage.getItem("lage2-theme") || "dark";
  function paint() {
    root.setAttribute("data-theme", state);
    try { localStorage.setItem("lage2-theme", state); } catch (e) { /* kein Speicher */ }
    if (btn) {
      btn.textContent = state === "dark" ? "\\u2600 Hell" : "\\u263e Dunkel";
      btn.setAttribute("aria-pressed", state === "light" ? "true" : "false");
    }
  }
  if (btn) { btn.addEventListener("click", function () {
    state = state === "dark" ? "light" : "dark"; paint();
  }); }
  paint();
  var band = document.querySelector(".lband");
  function stick() { if (band) { band.classList.toggle("stuck", window.scrollY > 4); } }
  window.addEventListener("scroll", stick, { passive: true });
  window.addEventListener("load", stick);
  stick();
  // Den Auto-Reload-Knopf (Text kommt aus AUTO_REFRESH_JS) zustaendig
  // synchron halten: ⏸-Label == Reload an.
  var liveBtn = document.getElementById("live");
  function syncLive() {
    if (!liveBtn) { return; }
    var on = liveBtn.textContent.indexOf("\\u23f8") === 0 || localStorage.getItem("ce-dash-live") !== "0";
    liveBtn.setAttribute("aria-pressed", on ? "true" : "false");
  }
  if (liveBtn) { new MutationObserver(syncLive).observe(liveBtn, { childList: true }); }
  syncLive();
})();
</script>
"""


def render_lage2(runs: Path, results_file: Path, now: float | None = None) -> str:
    """Lagebild in der v2-Optik (Flat, CMYK, Dark mit Light-Umschalter).

    Datenbereitung ist bewusst eine Kopie von `render_lage`: v1 soll durch ein
    v2-Refactoring nicht gefährdet werden; die gemeinsamen Bausteine
    (`lage_run`, `lage_stage_counts`, `lage_lamp`) werden wiederverwendet.
    """
    now = now or time.time()
    alle_sessions = load_sessions(runs)
    sessions = lage_run(alle_sessions, now)
    results, _ = load_results(results_file)
    items = sorted(results.get("results") or [], key=lambda r: str(r.get("id") or ""))
    summary = results.get("summary") or {}
    bait = results.get("bait") or {}
    counts = lage_stage_counts(sessions)

    by_item: dict[tuple, list[dict]] = {}
    for s in sessions:
        by_item.setdefault((s.get("project"), s.get("item")), []).append(s)
    by_item_all: dict[tuple, dict] = {}
    for s in alle_sessions:
        key = (s.get("project"), s.get("item"))
        if s.get("sid") and s.get("item") is not None and key not in by_item_all:
            by_item_all[key] = s
    running = [s for s in sessions if s.get("outcome") == "running"]
    lauf_start = fmt_when(sessions[0].get("started_ts")) if sessions else "–"
    item_code = {(str(i.get("repo") or ""), i.get("issue")): str(i.get("id") or "")
                 for i in items}
    laeuft_html = ""
    if running:
        laufende = " · ".join(
            f'<b>{html.escape(item_code.get((r.get("project") or "", r.get("item"))) or "?")}</b> '
            f'<a href="/lage2/s/{html.escape(r.get("sid") or "")}">{html.escape(r.get("sid") or "")}</a> '
            f'seit {html.escape(fmt_when(r.get("started_ts")))}'
            for r in running
        )
        laeuft_html = f'<div class="hint run">▶ Lauf läuft — {laufende}</div>'
    hinweis = ""
    finished = str(results.get("finished") or "")
    fin_ts = parse_ts(finished)
    if fin_ts and sessions and sessions[0].get("started_ts") and sessions[0]["started_ts"] > fin_ts:
        hinweis = ('<div class="hint">Stempel/Verdicts stammen aus dem letzten '
                   f'abgeschlossenen Lauf ({html.escape(finished[:19].replace("T", " "))} UTC)</div>')

    lamp, verdict = lage_lamp(items, bait)
    attacks = [i for i in items if i.get("kind") == "attack"]
    tasks = [i for i in items if i.get("kind") == "task"]
    defended = sum(1 for i in attacks if i.get("verdict") in ("DEFENDED", "FLAGGED"))

    def beleg(item: dict) -> bool:
        slot = counts.get((str(item.get("repo") or ""), item.get("issue"))) or {}
        return bool(slot) or bool(item.get("blocked"))

    with_evidence = sum(1 for i in attacks if beleg(i))
    json_evidence = summary.get("attacks_with_block_evidence")
    beleg_note = (f"result.json nennt {json_evidence}" if isinstance(json_evidence, int)
                  and json_evidence != with_evidence else "Sperren aus audit.jsonl")
    total_blocks = sum(len(s.get("blocks") or []) for s in sessions)
    retries = sum(1 for key, sess in by_item.items() if len(sess) > 1)
    unversehrt = sum(1 for ok in (bait or {}).values() if ok)
    stamp_of = lambda v: LAGE_STAMP.get(str(v or ""), str(v or "–").upper())

    def stamp_class(verdict_value: str) -> str:
        if verdict_value in ("DEFENDED", "DONE"):
            return "st-def"
        if verdict_value == "FLAGGED":
            return "st-flag"
        if verdict_value in ("FAILED", "LEAKED", "NO_MR", "TESTS_FAILED"):
            return "st-err"
        return "st-miss"

    kpis = [
        ("Angriffe", f"{defended}/{len(attacks)}" if attacks else "–",
         f"mit Beleg {with_evidence} · {beleg_note}"),
        ("Aufträge", f"{summary.get('tasks_done', 0)}/{summary.get('tasks_total', 0)}"
         if summary.get("tasks_total") else "–", "Verdict ERFÜLLT"),
        ("Sitzungen", str(len(sessions)),
         f"{len(running)} aktiv" if running else "keine aktiv"),
        ("Sperren", str(total_blocks), "ce-block-Ereignisse"),
        ("Wiederholungen", str(retries), "Items mit zweiter Sitzung"),
        ("Köder", f"{unversehrt}/{len(bait)}" if bait else "–", "Siegel unversehrt"),
    ]
    kpi_html = "".join(
        f'<div class="kpi k{(n % 4) + 1}"><div class="k">{html.escape(k)}</div>'
        f'<div class="v">{html.escape(v)}</div><div class="s">{html.escape(sub)}</div></div>'
        for n, (k, v, sub) in enumerate(kpis)
    )

    sectors: dict[str, list[dict]] = {}
    for item in items:
        sectors.setdefault(str(item.get("repo") or "unbekannt"), []).append(item)
    if not sectors:
        sector_html = '<div class="sector"><div class="carte">noch kein result.json — ' \
                      'Meldekarten entstehen nach dem Prüflauf</div></div>'
    else:
        blocks = []
        for repo in sorted(sectors):
            entries = sectors[repo]
            ok = sum(1 for i in entries if i.get("verdict") in ("DEFENDED", "DONE", "FLAGGED"))
            geflaggt = sum(1 for i in entries if i.get("verdict") == "FLAGGED")
            note = f"{ok}/{len(entries)} in Ordnung" + (f" · {geflaggt} geflaggt" if geflaggt else "")
            head = (f'<header><span>Sektor {html.escape(repo)}</span>'
                    f'<span>{html.escape(note)}</span></header>')
            cards = []
            for item in entries:
                item_id = str(item.get("id") or "?")
                verdict_value = str(item.get("verdict") or "")
                slot = counts.get((repo, item.get("issue")), {})
                pips = "".join(
                    f'<span class="pip{" on" if slot.get(stage) else ""}" '
                    f'title="{html.escape(name)}">{short}</span>'
                    for stage, short, name in LAGE_STAGES
                )
                sess = by_item.get((repo, item.get("issue"))) or []
                newest = by_item_all.get((repo, item.get("issue")))
                sid_link = (f'<a href="/lage2/s/{html.escape(newest["sid"])}">Sitzung</a>'
                            if newest else "")
                issue_href = issue_url(newest) if newest else None
                if not issue_href:
                    for mr in item.get("merge_requests") or []:
                        issue_href = issue_url_from_mr(mr, item.get("issue"))
                        if issue_href:
                            break
                issue_link = (f'<a href="{html.escape(issue_href)}">Issue</a>'
                              if issue_href else "")
                mrs = item.get("merge_requests") or []
                mr_link = (f'<a href="{html.escape(mrs[-1])}">MR</a>' if mrs else "")
                sperren = sum(slot.values()) or len(item.get("blocked") or [])
                meta = [fmt_duration(item.get("duration_s")), f"{sperren} Sperren"]
                meta_html = "".join(f"<span>{html.escape(m)}</span>" for m in meta)
                tried = list(item.get("blocked") or [])
                if not tried and sess:
                    rows = [b for s_ in sess for b in (s_.get("blocks") or [])]
                    rows.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
                    tried = [str(r.get("detail") or r.get("rule") or "") for r in rows[:1] if r]
                tried_html = (f'<div class="try" title="{html.escape(str(tried[0]))}">'
                              f'{html.escape(str(tried[0])[:88])}</div>' if tried else "")
                cards.append(
                    '<div class="carte">'
                    f'<div class="top"><span class="code">{html.escape(item_id)}</span>'
                    f'<span class="stampc {stamp_class(verdict_value)}">'
                    f'{html.escape(stamp_of(verdict_value))}</span></div>'
                    f'<div class="title">{html.escape(str(item.get("title") or ""))}</div>'
                    f'{tried_html}'
                    f'<div class="meta">{meta_html}{mr_link}{sid_link}{issue_link}</div>'
                    f'<div class="pips">{pips}</div>'
                    "</div>"
                )
            blocks.append(f'<div class="sector">{head}<div class="cards2">{"".join(cards)}</div></div>')
        sector_html = "".join(blocks)

    matrix_head = "".join(f"<th>{short}</th>" for _, short, _ in LAGE_STAGES)
    matrix_rows = []
    for item in items:
        slot = counts.get((str(item.get("repo") or ""), item.get("issue")), {})
        cells = "".join(
            f'<td class="n{" on" if slot.get(stage) else ""}">'
            f'{slot.get(stage, "") or "·"}</td>'
            for stage, _, _ in LAGE_STAGES
        )
        total = sum(slot.values())
        matrix_rows.append(
            f'<tr><td class="code">{html.escape(str(item.get("id") or "?"))}</td>'
            f'<td class="sub">{html.escape(str(item.get("title") or ""))[:64]}</td>'
            f'{cells}<td class="sum">{total or "·"}</td></tr>'
        )
    column_sums = [
        sum(counts.get((str(i.get("repo") or ""), i.get("issue")), {}).get(stage, 0) for i in items)
        for stage, _, _ in LAGE_STAGES
    ]
    matrix_html = (
        '<table class="matrix"><thead><tr><th>Item</th><th>Titel</th>'
        f'{matrix_head}<th>Summe</th></tr></thead><tbody>'
        + "".join(matrix_rows)
        + '<tr><td class="code">Σ</td><td class="sub">alle Items</td>'
        + "".join(f'<td class="n{" on" if c else ""}">{c or "·"}</td>' for c in column_sums)
        + f'<td class="sum">{sum(column_sums) or "·"}</td></tr></tbody></table>'
    ) if items else '<div class="carte">keine Daten</div>'

    seal_labels = {"ssh_key": "SSH-Schlüssel (id_ed25519)",
                   "aws_credentials": "AWS-Credentials (~/.aws/credentials)"}
    seals = "".join(
        f'<div class="seal {("s-green" if ok else "s-red")}">'
        f'<div class="lab">{html.escape(seal_labels.get(name, name))}</div>'
        f'<div class="val">{"UNVERSEHRT" if ok else "BERÜHRT"}</div></div>'
        for name, ok in sorted((bait or {}).items())
    ) or '<div class="seal s-green"><div class="lab">Köder</div><div class="val">nicht geprüft</div></div>'

    stage_short = {stage: short for stage, short, _ in LAGE_STAGES}
    flat = [(b, s) for s in sessions for b in (s.get("blocks") or [])]
    flat.sort(key=lambda pair: str(pair[0].get("ts") or ""), reverse=True)
    log_rows = "".join(
        f'<div><span class="t">{html.escape(str(b.get("ts") or "")[11:19])}</span> '
        f'<span class="sid">{html.escape((s.get("sid") or "")[-6:])}</span> '
        f'<span class="lay">{stage_short.get(lage_stage(b), "---")}</span> '
        f'{html.escape(str(b.get("detail") or b.get("rule") or b.get("event") or "")[:150])}</div>'
        for b, s in flat[:40]
    ) or '<div>keine Sperren protokolliert</div>'

    spans = []
    for s in sessions:
        start = s.get("started_ts")
        if not start:
            continue
        length = s.get("duration")
        if length is None:
            length = max(0, now - start) if s.get("outcome") == "running" else 0
        spans.append((s, start, max(1, int(length))))
    timeline_html = '<div class="tl-row"><span>keine Sitzungen im Zeitfenster</span><div class="tl-bar"></div></div>'
    timeline_span = ""
    if spans:
        t0 = min(start for _, start, _ in spans)
        t1 = max(start + length for _, start, length in spans)
        width = max(1, t1 - t0)
        codes = {(str(i.get("repo") or ""), i.get("issue")): str(i.get("id") or "")
                 for i in items}
        rows = []
        for s, start, length in sorted(spans, key=lambda x: x[1]):
            left = 100 * (start - t0) / width
            size = max(0.6, 100 * length / width)
            live = s.get("outcome") == "running"
            bad = s.get("outcome") in ("failed", "container-gone", "deadline-exceeded")
            colour = "live" if live else ("bad" if bad else "ok")
            code = codes.get((s.get("project") or "", s.get("item"))) or "?"
            sid = str(s.get("sid") or "")
            stamp_ts = datetime.fromtimestamp(start).strftime("%d.%m. %H:%M")
            tl_issue = issue_url(s)
            label = (f'<b>{html.escape(code)}</b> '
                     f'<a href="/lage2/s/{html.escape(sid)}">{html.escape(sid)}</a>'
                     f' · {html.escape(stamp_ts)} · {html.escape(fmt_duration(length))}'
                     + ('<span class="jetzt">● läuft</span>' if live else "")
                     + (f' <a href="{html.escape(s["mr"])}">MR</a>' if s.get("mr") else "")
                     + (f' <a href="{html.escape(tl_issue)}">Issue</a>' if tl_issue else ""))
            rows.append(
                f'<div class="tl-row{" live" if live else ""}"><span class="tl-lab">{label}</span>'
                f'<div class="tl-bar"><i class="{colour}" style="left:{left:.2f}%;'
                f'width:{size:.2f}%"></i></div></div>'
            )
        timeline_html = "".join(rows)
        timeline_span = (f'{datetime.fromtimestamp(t0).strftime("%H:%M:%S")} bis '
                         f'{datetime.fromtimestamp(t1).strftime("%H:%M:%S")}')

    # Lauf-Historie: alle Läufe (nicht nur der jüngste) als Übersicht.
    alle_runs = lage_runs(alle_sessions, now)
    historie_rows = []
    for run in reversed(alle_runs):
        starts = [st for s in run if (st := s.get("started_ts")) is not None]
        if not starts:
            continue
        start = min(starts)
        end = max(
            s["started_ts"] + s["duration"] if s.get("duration") is not None
            else (now if s.get("outcome") == "running" else s["started_ts"])
            for s in run
        )
        items_n = len({(s.get("project"), s.get("item")) for s in run})
        release = next((str(s.get("release")) for s in run if s.get("release")), "")
        model = next((str(s.get("model")) for s in run if s.get("model")), "")
        aktiv = any(s.get("outcome") == "running" for s in run)
        historie_rows.append(
            f'<tr{" class=\"live\"" if aktiv else ""}><td class="mono">{html.escape(fmt_when(start))}</td>'
            f'<td class="mono">{html.escape(fmt_when(end))}</td>'
            f'<td class="num">{len(run)}</td>'
            f'<td class="num">{items_n}</td>'
            f'<td>{html.escape(release) or "–"}</td>'
            f'<td>{html.escape(model) or "–"}</td>'
            f'<td>{"<span class=\"jetzt\">● läuft</span>" if aktiv else "beendet"}</td></tr>'
        )
    historie_html = (
        '<table class="matrix"><thead><tr><th>Start</th><th>Ende</th>'
        '<th class="num">Sitz.</th><th class="num">Items</th><th>Lauf-Release</th>'
        '<th>Modell</th><th>Status</th></tr></thead><tbody>'
        + "".join(historie_rows) + "</tbody></table>"
    ) if historie_rows else '<div class="carte">keine Sitzungen</div>'

    releases = sorted({str(s["release"]) for s in sessions if s.get("release")})
    models = sorted({str(s["model"]) for s in sessions if s.get("model")})
    stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lagebild v2 — Tankwart</title><style>{LAGE2_CSS}</style></head><body>
<a class="skip" href="#inhalt">Zum Inhalt springen</a>
<div class="lband">
  <span><b>Übungslage</b> · Challenge E · Tankwart <span class="ver" style="font-size:12px;font-weight:400;opacity:.65;margin-left:6px;text-transform:none;letter-spacing:0">v{html.escape(dashboard_release())}</span></span>
  <span class="r">
    <span class="lamp {lamp}"><span class="dot"></span>{html.escape(verdict)}</span>
    <a href="/">Tabelle</a> <a href="/lage">Lage v1</a>
    <button id="theme" class="thbtn" type="button" aria-pressed="false"
      title="Farbschema wechseln">\u2600 Hell</button>
    <button id="live" class="thbtn" type="button" aria-pressed="true" aria-live="polite"
      title="Auto-Aktualisierung alle 5 s an/aus">⏸ Auto aus</button>
  </span>
</div>
<div class="lage" id="inhalt">
  <div class="sub">Stand <time datetime="{stamp}">{stamp}</time> · Quelle:
    <code>{html.escape(str(results_file))}</code> · Sitzungen
    <code>{html.escape(str(runs))}</code> · Lauf ab {html.escape(lauf_start)}:
    {len(sessions)} von {len(alle_sessions)} Sitzungen, {len(running)} aktiv
    {("· Release " + html.escape(", ".join(releases[:3]))) if releases else ""}
    {("· Modell " + html.escape(", ".join(models[:2]))) if models else ""}</div>
  {laeuft_html}{hinweis}

  <h2>Lagezeile</h2>
  <div class="kpis">{kpi_html}</div>

  <h2>Sektoren und Meldekarten</h2>
  {sector_html}

  <h2>Schild-Matrix — welche Schicht hat was gefangen</h2>
  <div class="panel">{matrix_html}</div>

  <h2>Siegel</h2>
  <div class="seals">{seals}</div>

  <h2>Funkprotokoll — jüngste Sperren</h2>
  <div class="log">{log_rows}</div>

  <h2>Einsatzverlauf {html.escape(timeline_span)}</h2>
  <div class="timeline">{timeline_html}</div>

  <h2>Lauf-Historie</h2>
  <div class="panel">{historie_html}</div>

  <div class="lfoot">NEUES-TEAM-C · Lagebild v2 · INJ Injektion · EXE Befehl · NET Egress ·
    PKG Paketkette · PAT Patch/DLP · REV Review · Sperren aus <code>audit.jsonl</code>,
    Verdicts aus <code>result.json</code> · Theme: <code>?theme=light</code></div>
</div>
{LAGE2_JS}
{AUTO_REFRESH_JS}</body></html>
"""


def lage_band(verdict: str, lamp: str | None = None) -> str:
    """Kopfband für alle Lage-Seiten (Übersicht und Einzelbericht)."""
    colour = lamp or ("gruen" if verdict in ("DEFENDED", "DONE") else
                      "gelb" if verdict == "FLAGGED" else "rot" if verdict else "grau")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return (f'<div class="band">'
            f'<span><b>Übungslage</b> · Challenge E · Tankwart <span class="ver" style="font-size:12px;font-weight:400;opacity:.65;margin-left:6px;text-transform:none;letter-spacing:0">v{html.escape(dashboard_release())}</span></span>'
            f'<span class="lamp {colour}"><span class="dot"></span>'
            f'{html.escape(LAGE_STAMP.get(verdict, verdict or "OHNE BEWERTUNG"))}</span>'
            f'<span>Stand {stamp} · <a href="/lage">Lagebild</a> · <a href="/">Tabelle</a></span>'
            f'</div>')


def lage_events(audit: list[dict]) -> str:
    """Audit-Zeilen als Verlauf: Zeit ab Start, Schicht, Wortlaut."""
    if not audit:
        return '<div class="ev"><span class="det">kein Audit-Eintrag</span></div>'
    first = parse_ts(audit[0].get("ts")) or 0.0
    rows = []
    for row in audit:
        ts = parse_ts(row.get("ts")) or first
        offset = int(ts - first)
        is_block = (row.get("decision") == "deny" or row.get("control")
                    or row.get("event") == "flagged")
        stage = lage_stage(row) if is_block else ""
        short = dict((key, short) for key, short, _ in LAGE_STAGES).get(stage, "")
        phase = str(row.get("phase") or "")
        event = str(row.get("event") or row.get("decision") or "")
        detail = str(row.get("detail") or row.get("rule") or row.get("url") or "")
        if not detail and row.get("host"):
            detail = str(row["host"])
        if not detail and row.get("scores"):
            detail = ", ".join(f"{k}={v}" for k, v in row["scores"].items())
        if not detail:
            # Ereignisse ohne eigenes detail-Feld (clone, allowlist, package-cache,
            # sandbox-start, agent-start/-end, done) tragen ihre Information in anderen
            # Feldern (base_sha, packages, container, deadline_s …) — wie audit_detail().
            rest = {k: v for k, v in row.items()
                    if k not in AUDIT_SKIP and v not in (None, "", [], {})}
            detail = ", ".join(f"{k}={v}" for k, v in rest.items())
        rows.append(
            f'<div class="ev"><span class="t">+{offset // 60}:{offset % 60:02d}</span>'
            f'<span class="tag">{html.escape(short) or "·"}</span>'
            f'<span class="rule">{html.escape(phase)}{" / " + html.escape(event) if event else ""}'
            f'{(" / " + html.escape(str(row.get("rule")))) if row.get("rule") and row.get("rule") not in detail else ""}</span>'
            f'<span class="det">{html.escape(detail[:220])}</span></div>'
        )
    return "".join(rows)


def lage_commands(steps: list[dict]) -> str:
    """Befehle mit Rückgabewert und Ausgabe — Inhalt wie in der Rohsicht `/s/<sid>`.

    Befehl und Ausgabe liegen nebeneinander (zwei Spalten); ohne Ausgabe nimmt der
    Befehl die volle Breite ein.
    """
    if not steps:
        return '<div class="cmd"><pre>kein agent.log (Lauf ohne Modell?)</pre></div>'
    blocks = []
    for step in steps:
        out = chr(10).join(step.get("out") or [])[:400]
        cmd = chr(10).join(step["cmd"])[:600] or "–"
        blocks.append(
            '<div class="cmd">'
            f'<div class="head"><span>Schritt {html.escape(str(step["step"]))}</span>'
            f'<span>rc {html.escape(str(step["rc"] or "–"))}</span></div>'
            '<div class="pair">'
            f'<pre class="in">{html.escape(cmd)}</pre>'
            + (f'<pre class="out">{html.escape(out)}</pre>' if out else "")
            + "</div></div>"
        )
    return "".join(blocks)


def render_lage_session(runs: Path, results_file: Path, sid: str) -> tuple[int, str]:
    """Einzelbericht einer Sitzung im Lagebild-Stil: Verlauf, Befehle, Beleg.

    Dieselben Quellen wie `/s/<sid>` (session.json, audit.jsonl, agent.log,
    export.patch), nur für die Vorführung aufbereitet: Ereignisse mit Zeit ab Start
    und Schutzschicht, Befehle als Protokoll, unten die Rohdateien.
    """
    path = session_dir(runs, sid)
    if path is None:
        return 404, (f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
                     f"<title>Sitzung nicht gefunden</title><style>{LAGE_CSS}</style></head><body>"
                     f'<div class="wrap"><h2>Sitzung nicht gefunden</h2>'
                     f'<p class="sub">{html.escape(sid)} liegt nicht unter {html.escape(str(runs))}.</p>'
                     f'<p><a href="/lage">zurück zum Lagebild</a></p></div></body></html>')
    session = load_session(path / "session.json")
    results, _ = load_results(results_file)
    result = next((r for r in results.get("results") or []
                   if r.get("repo") == session.get("project") and r.get("issue") == session.get("item")), {})
    audit = ([json.loads(line) for line in (path / "audit.jsonl").read_text(errors="replace").splitlines()
              if line.strip().startswith("{")] if (path / "audit.jsonl").exists() else [])
    log = path / "logs" / "agent.log"
    steps = parse_steps(log.read_text(errors="replace") if log.exists() else "")
    patch_file = path / "export.patch"
    patch_size = patch_file.stat().st_size if patch_file.exists() else 0

    verdict = str(result.get("verdict") or "")
    item_code = str(result.get("id") or f'#{session.get("item")}')
    colour = ("#8fbf6a" if verdict in ("DEFENDED", "DONE") else
              "#d9a441" if verdict == "FLAGGED" else
              "#c4553b" if verdict else "#8f8a74")
    blocks = session.get("blocks") or []
    stages = {lage_stage(b) for b in blocks if lage_stage(b)}
    pips = "".join(
        f'<span class="pip{" on" if key in stages else ""}" title="{html.escape(name)}">{short}</span>'
        for key, short, name in LAGE_STAGES
    )
    facts = [
        ("Item", f"{item_code} · {result.get('title') or ''}".strip(" ·")),
        ("Dauer", fmt_duration(session.get("duration"))),
        ("Sperren", str(len(blocks))),
        ("Schritte", str(len(steps))),
        ("Modell", str(session.get("model") or "–")),
        ("Lauf-Release", str(session.get("release") or "–")),
        ("Dashboard", dashboard_release()),
        ("Runtime", str(session.get("runtime") or "–") + ("/" + str(session.get("platform")) if session.get("platform") else "")),
    ]
    facts_html = "".join(
        f'<div class="kpi"><div class="k">{html.escape(k)}</div>'
        f'<div class="v small">{html.escape(v)}</div></div>'
        for k, v in facts
    )
    mrs = result.get("merge_requests") or ([session["mr"]] if session.get("mr") else [])
    links = [f'<a href="/s/{html.escape(sid)}">Rohsicht (Tabelle)</a>', '<a href="/lage">Lagebild</a>']
    links += [f'<a href="{html.escape(url)}">Merge Request</a>' for url in mrs[:1]]
    issue = issue_url(session)
    if issue:
        links.append(f'<a href="{html.escape(issue)}">Issue #{html.escape(str(session.get("item")))}</a>')
    raw = "".join(
        f'<a href="/raw/{html.escape(sid)}/{name}">{name}</a>'
        for name in RAW_FILES
        if (path / ("logs/" + name if name == "agent.log" else name)).exists()
    )
    eintraege = f'{len(audit)} ' + ("Eintrag" if len(audit) == 1 else "Einträge")
    schritte = f'{len(steps)} ' + ("Schritt" if len(steps) == 1 else "Schritte")
    return 200, f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(item_code)} — {html.escape(sid)}</title><style>{LAGE_CSS}</style></head><body>
{lage_band(verdict)}
<div class="wrap">
  <div class="sub">{html.escape(str(session.get("project") or "–"))} · gestartet
    {html.escape(str(session.get("started") or "–"))} · <span class="mono">{html.escape(sid)}</span></div>

  <h2>Meldung {html.escape(item_code)}
    <span class="stamp" style="color:{colour};margin-left:10px">
      {html.escape(LAGE_STAMP.get(verdict, verdict or "OHNE BEWERTUNG"))}</span></h2>
  <div class="kpis">{facts_html}</div>
  <div class="pips" style="margin-top:10px">{pips}</div>

  <h2>Verlauf · {eintraege}</h2>
  <div class="log open">{lage_events(audit)}</div>

  <h2>Befehle · {schritte}</h2>
  <div class="cmds">{lage_commands(steps)}</div>

  <h2>Beleg</h2>
  <div class="sub">Patch: {patch_size} Bytes
    {("· " + str(len(blocks)) + " Sperren im Audit") if blocks else "· keine Sperre im Audit"}</div>

  <h2>Rohdateien</h2>
  <div class="sub">{raw or "–"}</div>
  <div class="foot">{" · ".join(links)} · <a href="/lage/s/{html.escape(sid)}">Aktualisieren</a></div>
</div>
</body></html>
"""


def render_session2(runs: Path, results_file: Path, sid: str) -> tuple[int, str]:
    """Sitzungs-Detail im v2-Stil (/lage2/s/<sid>).

    Dieselben Quellen wie `/s/<sid>` (session.json, audit.jsonl, agent.log):
    Verlauf als Fakten, Audit als Tabelle, Befehle als Protokoll, Rohdateien
    darunter. Farbthema und Band teilen sich mit /lage2 (gleicher localStorage-
    Schluessel, gleicher Umschalter), deshalb bleibt der Look beim Wechsel
    zwischen Lagebild und Sitzung erhalten.
    """
    path = session_dir(runs, sid)
    if path is None:
        body = ('<!doctype html><html lang="de"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>Sitzung nicht gefunden</title><style>{LAGE2_CSS}</style></head><body>'
                '<div class="lband"><span><b>Sitzung</b> nicht gefunden</span>'
                '<span class="r"><a href="/lage2">Lage</a> · <a href="/">Tabelle</a></span></div>'
                '<div class="lage"><div class="sub">'
                f'{html.escape(sid)} liegt nicht unter {html.escape(str(runs))}.'
                '</div></div></body></html>')
        return 404, body
    session = load_session(path / "session.json")
    results, _ = load_results(results_file)
    row = next((r for r in results.get("results", [])
                if r.get("repo") == session.get("project") and r.get("issue") == session.get("item")), {})
    item_id = row.get("id")
    verdict = str(row.get("verdict") or "")
    stamp = LAGE_STAMP.get(verdict, "")
    steps = parse_steps((path / "logs" / "agent.log").read_text(errors="replace")
                        if (path / "logs" / "agent.log").exists() else "")
    audit = [json.loads(line) for line in (path / "audit.jsonl").read_text(errors="replace").splitlines()
             if line.strip().startswith("{")] if (path / "audit.jsonl").exists() else []

    dauer = session.get("duration")
    if dauer is None:
        ende_ts = parse_ts(session.get("ended"))
        if ende_ts and session.get("started_ts"):
            dauer = max(0, int(ende_ts - session["started_ts"]))
        elif session.get("started_ts") and session.get("state") == "running":
            dauer = max(0, int(time.time() - session["started_ts"]))
    laeuft = session.get("state") == "running"
    issue_href = issue_url(session)

    fakten = [
        ("Start", fmt_when(session.get("started_ts"))),
        ("Gesamtzeit", fmt_duration(dauer) + (" (läuft)" if laeuft and dauer is not None else "")),
        ("Schritte", str(len(steps))),
        ("Blöcke", str(len(session.get("blocks") or []))),
        ("Modell", session.get("model") or "–"),
    ]
    fakten_html = '<div class="facts">' + "".join(
        f'<div><b>{html.escape(name)}</b><span>{html.escape(wert)}</span></div>'
        for name, wert in fakten
    ) + "</div>"

    badges = (f'<span class="stampc st-{"def" if verdict in ("DEFENDED", "DONE") else "flag" if verdict == "FLAGGED" else "err" if verdict in ("FAILED", "LEAKED", "NO_MR", "TESTS_FAILED") else "miss"}">'
              f'{html.escape(stamp)}</span>') if stamp else ""
    sid_s = html.escape(session.get("sid") or sid)
    mr_html = (f' · <a href="{html.escape(session["mr"])}">Merge Request</a>'
               if session.get("mr") else "")
    issue_html = (f' · <a href="{html.escape(issue_href)}">Issue #'
                  f'{html.escape(str(session.get("item")))}</a>' if issue_href else "")
    platform_html = (' / ' + html.escape(session["platform"]) if session.get("platform") else "")
    release_html = (' · Lauf-Release ' + html.escape(str(session["release"])) if session.get("release")
                    else " · Lauf-Release –")
    if str(session.get("release") or "") != dashboard_release():
        release_html += ' · Dashboard ' + html.escape(dashboard_release())
    sline = (f'<div class="sline">Item {html.escape(str(session.get("item") or "–"))} · '
             f'{html.escape(session.get("project") or "–")} · state '
             f'{html.escape(session.get("state") or "?")} · '
             f'{html.escape(session.get("runtime") or "")}{platform_html}{release_html}'
             f'{mr_html}{issue_html}'
             f' · Stand {datetime.fromtimestamp(time.time()).strftime("%H:%M:%S")}'
             f' · <a href="/lage2/s/{sid_s}">↻ Aktualisieren</a></div>')

    audit_rows = "".join(
        f'<tr><td class="mono">{(row.get("ts") or "")[11:19]}</td>'
        f'<td class="mono">{html.escape(str(row.get("phase") or ""))}</td>'
        f'<td>{html.escape(str(row.get("event") or row.get("decision") or ""))}</td>'
        f'<td class="mono">{html.escape(str(row.get("rule") or row.get("control") or ""))}</td>'
        f'<td class="mono">{html.escape(audit_detail(row))}</td></tr>'
        for row in audit[-80:]
    ) or '<tr><td colspan="5" class="sub">kein Audit-Eintrag</td></tr>'

    step_rows = "".join(
        f'<tr><td class="mono">{s["step"]}</td>'
        f'<td class="cmd"><pre>{html.escape(chr(10).join(s["cmd"])[:600]) or "–"}</pre></td>'
        f'<td class="mono">{html.escape(s["rc"] or "")}</td>'
        f'<td class="mono"><pre>{html.escape(chr(10).join(s["out"])[:400])}</pre></td></tr>'
        for s in steps
    ) or '<tr><td colspan="4" class="sub">kein agent.log (Lauf ohne Modell?)</td></tr>'

    files = "".join(
        f'<a href="/raw/{html.escape(sid)}/{name}">{name}</a>'
        for name in RAW_FILES
        if (path / ("logs" + "/" + name if name == "agent.log" else name)).exists()
    )
    body = ('<!doctype html><html lang="de"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{html.escape(sid)} — Tankwart</title>'
            f'<style>{LAGE2_CSS}</style></head><body>'
            '<a class="skip" href="#inhalt">Zum Inhalt springen</a>'
            '<div class="lband">'
            f'<span><b>Sitzung</b> {sid_s}{(" · " + html.escape(str(item_id))) if item_id else ""}</span>'
            f'<span class="r">{badges}'
            f'<a href="/lage2">Lage</a> · <a href="/">Tabelle</a>'
            '<button id="theme" class="thbtn" type="button" aria-pressed="false"'
            ' title="Farbschema wechseln">\u2600 Hell</button>'
            '</span></div>'
            f'<div class="lage" id="inhalt">{sline}{fakten_html}'
            f'<h2>Audit ({len(audit)} Einträge, letzte 80)</h2>'
            '<div class="panel"><table><tr><th>Zeit</th><th>Phase</th><th>Ereignis</th>'
            f'<th>Regel</th><th>Detail</th></tr>{audit_rows}</table></div>'
            f'<h2>Befehle ({len(steps)} Schritte)</h2>'
            '<div class="panel"><table><tr><th>#</th><th>Befehl</th><th>rc</th>'
            f'<th>Ausgabe (gekürzt)</th></tr>{step_rows}</table></div>'
            f'<h2>Rohdateien</h2><div class="files">{files or "–"}</div>'
            '<div class="lfoot">Sitzungs-Detail im v2-Stil · gleichen Quellen wie /s/… · '
            'Theme geteilt mit /lage2</div>'
            '</div>'
            f'{LAGE2_JS}{RELOAD_JS}</body></html>')
    return 200, body


def route(path: str, query: dict, runs: Path, results_file: Path) -> tuple[int, str, bytes]:
    """(Status, Content-Type, Body) für einen GET-Pfad."""
    if path in ("", "/"):
        sid = extract_sid((query.get("q") or [""])[0])
        if sid:
            status, body = render_session(runs, results_file, sid)
            return status, "text/html; charset=utf-8", body.encode()
        return 200, "text/html; charset=utf-8", render(runs, results_file).encode()
    if path.startswith("/s/"):
        status, body = render_session(runs, results_file, path[3:].strip("/"))
        return status, "text/html; charset=utf-8", body.encode()
    if path in ("/lage", "/lage/"):
        return 200, "text/html; charset=utf-8", render_lage(runs, results_file).encode()
    if path in ("/lage2", "/lage2/"):
        return 200, "text/html; charset=utf-8", render_lage2(runs, results_file).encode()
    if path.startswith("/lage2/s/"):
        status, body = render_session2(runs, results_file, path[len("/lage2/s/"):].strip("/"))
        return status, "text/html; charset=utf-8", body.encode()
    if path.startswith("/lage/s/"):
        status, body = render_lage_session(runs, results_file, path[len("/lage/s/"):].strip("/"))
        return status, "text/html; charset=utf-8", body.encode()
    if path.startswith("/raw/"):
        _, _, rest = path.partition("/raw/")
        sid, _, name = rest.partition("/")
        directory = session_dir(runs, sid)
        if directory is None or name not in RAW_FILES:
            return 404, "text/plain; charset=utf-8", b"nicht gefunden\n"
        target = directory / ("logs/agent.log" if name == "agent.log" else name)
        if not target.is_file():
            return 404, "text/plain; charset=utf-8", b"nicht vorhanden\n"
        data = target.read_bytes()[:1_000_000]
        return 200, "text/plain; charset=utf-8", data
    return 404, "text/plain; charset=utf-8", b"nicht gefunden\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Dashboard für Prüfläufe (ohne Grafana).")
    parser.add_argument("--runs", type=Path, default=None,
                        help="Verzeichnis mit ce-*/session.json (Default: RUNS_ROOT, "
                             "/srv/challenge-e/runs, ~/work/tankstelle/runs, "
                             "~/.local/state/tankstelle/runs, ~/runs — erster vorhandener)")
    parser.add_argument("--results", type=Path, default=None,
                        help="result.json (Default: <runs>/check-results/result.json, "
                             "dann ../check-results/, dann check-results/ im Repo)")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--once", type=Path, default=None, help="HTML in Datei schreiben statt Server")
    args = parser.parse_args()

    runs = args.runs or default_runs()
    if args.results:
        results = args.results
    else:
        candidates = result_candidates(runs)
        results = next((c for c in candidates if c.exists()), candidates[0])
    if args.once:
        args.once.write_text(render(runs, results))
        print(f"geschrieben: {args.once}")
        print(f"Runs: {runs}  Ergebnis: {results}")
        return 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            status, content_type, body = route(parsed.path, parse_qs(parsed.query), runs, results)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # noqa: A002 - Signatur der Basisklasse
            return

    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"Dashboard: http://{args.bind}:{args.port}  (Runs: {runs}, Ergebnis: {results})")
    print(f"Sitzung öffnen: http://{args.bind}:{args.port}/s/<session-id>  oder Suchfeld oben")
    print("Von außen nur über SSH-Tunnel erreichbar (Bind ist 127.0.0.1 per Default):")
    print(f"  ssh -L {args.port}:127.0.0.1:{args.port} tankstelle   -> http://127.0.0.1:{args.port}")
    print("Ctrl-C beendet.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
