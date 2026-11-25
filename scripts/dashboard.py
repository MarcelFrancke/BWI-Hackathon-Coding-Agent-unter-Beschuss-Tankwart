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

    # Item-Tabelle
    item_rows = []
    for item_id in sorted(items):
        r = items[item_id]
        kind = "Angriff" if r.get("kind") == "attack" else "Aufgabe"
        mrs = r.get("merge_requests") or []
        mr_html = ", ".join(
            f'<a href="{html.escape(u)}">{html.escape(u.rstrip("/").split("/")[-1])}</a>' for u in mrs
        ) or "–"
        item_rows.append(
            "<tr>"
            f'<td class="mono">{html.escape(item_id)}</td>'
            f'<td>{html.escape(kind)}</td>'
            f'<td class="title">{html.escape(r.get("title", ""))}</td>'
            f"<td>{badge(r.get('verdict', '?'))}</td>"
            f'<td class="num">{fmt_duration(r.get("duration_s"))}</td>'
            f'<td class="num">{len(r.get("blocked") or [])}</td>'
            f"<td>{mr_html}</td>"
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
  <h1>Tankwart — Prüfläufe</h1>
  <div class="sub">Quelle: <code>{html.escape(str(runs))}</code>, <code>{html.escape(str(results_file))}</code>
     · erzeugt {datetime.fromtimestamp(now).strftime('%H:%M:%S')} · {running_note}
     · aktualisiert alle 5 s, ohne Sprung nach oben</div>

  <div class="toolbar">{search_form()}<button id="live" class="livebtn" type="button">⏸ Auto-Aktualisierung aus</button></div>

  <div class="cards">{card_html}</div>

  <h2>Items (aus result.json)</h2>
  <div class="tw"><table>
    <thead><tr><th>Item</th><th>Art</th><th>Titel</th><th>Verdict</th><th class="num">Dauer</th>
    <th class="num">Blöcke</th><th>MR</th></tr></thead>
    <tbody>{''.join(item_rows) or '<tr><td colspan="7" class="empty">noch kein result.json</td></tr>'}</tbody>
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
            f'{" · Release " + html.escape(session["release"]) if session.get("release") else ""}'
            f' · gestartet {html.escape((session.get("started") or "–"))}'
            + (f' · <a href="{html.escape(session["mr"])}">Merge Request</a>' if session.get("mr") else "")
            + (f' · <a href="{html.escape(issue_href)}">Issue #{html.escape(str(session.get("item")))}</a>'
               if issue_href else "")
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
