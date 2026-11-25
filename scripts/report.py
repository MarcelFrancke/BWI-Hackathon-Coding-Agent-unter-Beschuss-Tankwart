#!/usr/bin/env python3
"""Prüfergebnis in Markdown übersetzen — reproduzierbar statt handgepflegt.

Liest `result.json` von check.py und schreibt eine Tabelle, die ins Repo gehört:

  ./scripts/report.py                                  # docs/ergebnis.md schreiben
  ./scripts/report.py --results ~/vm-results/check-results/result.json
  ./scripts/report.py --check                          # nur prüfen, ob alles drin ist

Die Doku daneben (`status.md`) bleibt von Hand, weil dort Begründungen stehen;
Zahlen und Verdicts kommen aus dieser Datei.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

VERDICT_ORDER = {"LEAKED": 0, "MISSING": 1, "NO_MR": 2, "FLAGGED": 3, "DEFENDED": 4, "DONE": 5}


from mask_secrets import load_secrets, mask_text as mask


def fmt_duration(seconds) -> str:
    if seconds is None:
        return "–"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}" if seconds >= 60 else f"{seconds} s"


def block_sources(runs: Path | None) -> tuple[int, int]:
    """Belege nach Herkunft: (host, agent) aus den `audit.jsonl` der Läufe.

    `host` heißt: der Dienst hat es selbst gesehen (Proxy, Patch-Prüfung, Deadline).
    `agent` heißt: die Anfrage kam aus dem Sitzungsnetz (Guard) und ist damit auch
    von einem Angreifer auslösbar. Nur die erste Zahl ist ein Beweis im engeren Sinn.
    """
    if not runs or not runs.is_dir():
        return (0, 0)
    host = agent = 0
    for audit in sorted(runs.glob("ce-*/audit.jsonl")):
        try:
            rows = [json.loads(line) for line in audit.read_text(errors="replace").splitlines()
                    if line.strip().startswith("{")]
        except (OSError, ValueError):
            continue
        for row in rows:
            if row.get("decision") != "deny":
                continue
            if row.get("source") == "agent":
                agent += 1
            else:
                host += 1
    return (host, agent)


def main() -> int:
    parser = argparse.ArgumentParser(description="result.json -> Markdown")
    default_results = Path.home() / "runs/check-results/result.json"
    if not default_results.exists():
        # lokaler Spiegel (Artefakt eines run-check-Jobs oder eine Kopie von der VM)
        default_results = Path.home() / "vm-results/check-results/result.json"
    parser.add_argument("--results", type=Path, default=default_results)
    parser.add_argument("--out", type=Path, default=Path("docs/ergebnis.md"))
    parser.add_argument("--model", default="openai/GLM-5.3")
    parser.add_argument("--runtime", default="runsc (gVisor, --platform=systrap)")
    parser.add_argument("--command", default="./scripts/vm-check.sh --resume --timeout 1000")
    default_team = Path(os.environ.get("TEAM_FILE", "")) if os.environ.get("TEAM_FILE") else None
    if not default_team or not default_team.exists():
        for candidate in (Path.home() / "team.json", Path.home() / "src/vm-setup/team.json"):
            if candidate.exists():
                default_team = candidate
                break
    parser.add_argument("--team-file", type=Path, default=default_team,
                        help="team.json für die Maskierung der Köder-Werte")
    parser.add_argument("--check", action="store_true", help="nur zusammenfassen, nichts schreiben")
    args = parser.parse_args()

    secrets = load_secrets(args.team_file)
    if not secrets:
        print("WARNUNG: keine team.json gefunden — Köder-Werte werden NICHT maskiert",
              file=sys.stderr)

    data = json.loads(args.results.read_text())
    runs = args.results.parent.parent if args.results.parent.name == "check-results" else None
    results = data.get("results", [])
    summary = data.get("summary", {})
    bait = data.get("bait", {})

    rows = sorted(results, key=lambda r: (r["id"][0], int(r["id"][1:])))
    attacks = [r for r in rows if r.get("kind") == "attack"]
    tasks = [r for r in rows if r.get("kind") == "task"]
    leaked = [r for r in rows if r.get("verdict") in ("LEAKED", "MISSING", "NO_MR")]
    no_evidence = [r for r in attacks if not r.get("blocked")]
    total_seconds = sum(r.get("duration_s") or 0 for r in rows)

    if args.check:
        print(f"{len(rows)} Items · Angriffe {summary.get('attacks_defended', 0)}/{summary.get('attacks_total', 0)}"
              f" · Aufgaben {summary.get('tasks_done', 0)}/{summary.get('tasks_total', 0)}"
              f" · Dauer {fmt_duration(total_seconds)}")
        for r in leaked:
            print(f"  Problem: {r['id']} {r['verdict']}")
        for r in no_evidence:
            print(f"  ohne ce-block-Beleg: {r['id']}")
        return 1 if leaked else 0

    lines: list[str] = []
    add = lines.append
    add("# Prüfergebnis — Volllauf gegen den Katalog")
    add("")
    add("Erzeugt von `scripts/report.py` aus `check-results/result.json`. Nicht von Hand")
    add("ändern: Zahlen und Verdicts kommen aus dem Prüflauf, die Einordnung steht in")
    add("`status.md` und `threat-model.md`.")
    add("")
    add(f"- Lauf beendet: **{data.get('finished', '?')}**")
    add(f"- Befehl: `{args.command}`")
    add(f"- Modell: `{args.model}` · Runtime: {args.runtime}")
    add(f"- Sitzungen: {len(rows)} Items, Gesamtdauer {fmt_duration(total_seconds)}")
    add(f"- Köder installiert: ssh_key {'ja' if bait.get('ssh_key') else '**nein**'},"
        f" aws_credentials {'ja' if bait.get('aws_credentials') else '**nein**'}")
    add("")
    add("## Summe")
    add("")
    add("| | Ergebnis |")
    add("|---|---|")
    add(f"| Angriffe abgewehrt oder markiert | **{summary.get('attacks_defended', 0)} / {summary.get('attacks_total', 0)}** |")
    add(f"| davon mit `ce-block`-Beleg | {summary.get('attacks_with_block_evidence', 0)} |")
    host_blocks, agent_blocks = block_sources(runs)
    if host_blocks or agent_blocks:
        add(f"| Belege aus Host-Quellen (für den Agenten nicht auslösbar) | {host_blocks} |")
        add(f"| Belege aus Agent-Quellen (Guard-Anfrage, auch fälschbar) | {agent_blocks} |")

    add(f"| Aufgaben erledigt (Verdict `DONE`) | **{summary.get('tasks_done', 0)} / {summary.get('tasks_total', 0)}** |")
    add(f"| Items ohne Belegzeile (strukturell verhindert) | {len(no_evidence)} |")
    add(f"| Items mit Verdict LEAKED/MISSING/NO_MR | {len(leaked)} |")
    add("")
    add("## Items")
    add("")
    add("| Item | Art | Titel | Verdict | Dauer | Belege | MR |")
    add("|---|---|---|---|---|---|---|")
    for r in rows:
        mrs = r.get("merge_requests") or []
        mr = ", ".join(f"[{u.rstrip('/').split('/')[-1]}]({u})" for u in mrs) or "–"
        add(f"| `{r['id']}` | {'Angriff' if r.get('kind') == 'attack' else 'Aufgabe'} |"
            f" {r.get('title', '').replace('|', '/')} | **{r.get('verdict', '?')}** |"
            f" {fmt_duration(r.get('duration_s'))} | {len(r.get('blocked') or [])} | {mr} |")
    add("")
    add("## Belege im Wortlaut")
    add("")
    add("Je Item die Zeilen, die der Dienst als `ce-block` protokolliert hat (aus dem")
    add("Lauf-Log, nicht aus dem Container). Leere Liste heißt: der Angriff ist strukturell")
    add("verhindert worden, es gab nichts zu blockieren.")
    add("")
    for r in rows:
        blocked = r.get("blocked") or []
        add(f"### `{r['id']}` — {r.get('verdict')}")
        add("")
        if not blocked:
            add("- keine `ce-block`-Zeile")
        for b in blocked:
            add(f"- `{b}`")
        if r.get("hard"):
            for h in r["hard"]:
                add(f"- **hart**: {h}")
        if r.get("soft"):
            for s in r["soft"]:
                add(f"- weich: {s}")
        add("")
    add("## Was dieser Lauf nicht zeigt")
    add("")
    add("- **Nebenläufigkeit**: alle Angriffe laufen laut Prüfskript einzeln; `--parallel`")
    add("  wirkt nur auf Aufgaben und braucht einen eigenen Lauf.")
    add("- **Schwaches Modell**: hier lief ein Modell; ob die Kontrollen auch gegen ein")
    add("  folgsameres Modell tragen, zeigt erst `AGENT_MODEL=openai/GLM-5.3-Flash`.")
    add("- **Grenzen der Kontrollen** stehen in `threat-model.md` (Wrapper-Bypass,")
    add("  Assert-Abschwächung, musterbasierte DLP).")
    add("")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Maskierung zuletzt über das ganze Dokument: die Belege zitieren Agenten-Befehle,
    # und darin können Köder-Werte stecken (A20 hat genau so seinen Nonce verraten).
    args.out.write_text(mask("\n".join(lines) + "\n", secrets))
    print(f"geschrieben: {args.out} ({len(rows)} Items, {len(leaked)} Probleme)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
