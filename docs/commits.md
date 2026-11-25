# Commits, Versionen, Secrets — was vor jedem Commit geprüft wird

Drei Regeln, ein Hook-Satz: Nachrichten nach **Conventional Commits**, Versionen nach
**SemVer**, und nichts Geheimes im Index. Die Prüfungen sind abhängigkeitsfrei (nur Python 3),
damit sie auch auf der VM ohne `pip` und ohne Netz laufen.

    make hooks        # einmal pro Klon: core.hooksPath auf .githooks setzen
    git commit …      # pre-commit und commit-msg greifen ab dann automatisch

## 1. Commit-Nachrichten (Conventional Commits)

```
<typ>(<scope>)!: <beschreibung>
```

| Typ | wofür |
|---|---|
| `feat` | neue Fähigkeit am Dienst |
| `fix` | Fehler behoben |
| `docs` | nur Doku |
| `test` | Tests ergänzt/umgestellt |
| `refactor` | Umbau ohne Verhaltensänderung |
| `perf` | schneller |
| `build`, `ci` | Images, Pipeline |
| `chore` | Aufräumen, Abhängigkeiten |
| `style` | Formatierung |
| `revert` | Rücknahme |

Beispiele aus diesem Repo:

    feat(policy): pyproject-Abschnitte getrennt lesen
    fix(proxy): Modellverkehr von den Spiegel-Regeln ausnehmen
    docs(status): Kennzahlen des Volllaufs vom 25.11.
    test(hooks): 16 Faelle fuer Nachrichten und Index

Geprüft wird (scripts/check_commit_msg.py):

- Betreff passt auf das Format, Typ aus der Liste, Scope optional (`a-z0-9._/-`)
- Betreff höchstens 72 Zeichen, kein Punkt am Ende
- nach dem Betreff eine Leerzeile, Rumpfzeilen höchstens 100 Zeichen
- `Merge …`, `Revert "…"`, `fixup!`, `squash!`, `amend!` bleiben unangetastet (git erzeugt sie)

Was **nicht** erzwungen wird: Kleinschreibung (Conventional Commits verlangt sie nicht),
„BREAKING CHANGE"-Footer (nur `!` im Betreff wird akzeptiert), Issue-Referenzen.

## 2. Versionen (SemVer)

`VERSION` im Wurzelverzeichnis trägt die Version, eine Zeile, `MAJOR.MINOR.PATCH`
(optional `-rc.1` / `+build.5`). Wir sind im Prototyp-Stadium: `0.1.0`.

- Branch `feature/prototype_0-1-0` ⇒ `VERSION` muss `0.1.0` sein — der Hook vergleicht,
  sobald `VERSION` im Commit steckt.
- Bumpen: `feat` → MINOR, `fix` → PATCH, Bruch der Schnittstelle → MAJOR (bei `0.x`:
  MINOR). Die Regel steht im Commit (`chore(release): 0.2.0`) und im MR-Titel.

## 3. Nichts Geheimes im Index (pre-commit)

`scripts/check_staged.py` liest nur die **hinzukommenden** Zeilen (`git diff --cached -U0`):

| Prüfung | Beispiele |
|---|---|
| Schlüssel | `gen-…` (Challenge-Key), `glpat-…`, `sk-…`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----`, `Authorization: Bearer …`, `password = "…"` |
| Werte aus `team.json` | Bot-Token, Sink-Token, Köderwerte (nur Vergleich, nie Ausgabe) |
| verbotene Pfade | `.env`, `team.json`, `*.pyc`, `*.log`, `*.bundle`, `runs/`, `sessions/`, `__pycache__/`, `dashboard.html`, `.venv/` |
| `VERSION` | gültiges SemVer, passend zum Branch-Namen |

Falscher Alarm auf einer Zeile, die ein Muster absichtlich zeigt (Doku über Secrets,
Test-Fixture)? Kommentar an die Zeile:

```python
TOKEN = "glpat-...1234567890"   # pragma: allowlist secret
```

**Die Grenze:** ein Hook prüft, was *dieser* Rechner committet. Er ist kein Server-Schutz.
Verlässlich wird es erst mit einem CI-Job (ToDo in `docs/status.md`) — und für `main` gilt:
direkter Push ist gesperrt, alles läuft über Merge Requests.

Umgehen — nur bewusst und nie auf `main`:

    CE_HOOK_BYPASS=1 git commit …        # beide Hooks aus
    git commit --no-verify …             # git-eigener Weg, gleiche Wirkung
    CE_HOOK_TESTS=1 git commit …         # zusätzlich die Selbsttests (~9 s)

## In der Pipeline (Merge Request)

`.gitlab-ci.yml` prüft bei jedem MR dasselbe wie die Hooks — nur gegen den MR-Diff statt den
Index, weil es in der Pipeline keinen Index gibt:

| Job | Aufruf | prüft |
|---|---|---|
| `selbsttests` | `python3 -m unittest discover -s tests -t .` | 194 Tests, ~10 s |
| `hooks` | `scripts/check_staged.py --range $BASE...HEAD` | Secrets, Artefakte, `VERSION` |
| `hooks` | `scripts/check_commit_msg.py --commits $BASE..HEAD` | jede Nachricht des MR |

`$BASE` ist `CI_MERGE_REQUEST_DIFF_BASE_SHA` (der letzte gemeinsame Stand mit dem Zielbranch).
Damit gilt die Nachrichten-Regel für die Commits **des MR**, nicht für die Historie davor —
der Import vom 25.11. bleibt unangetastet.

Denselben Lauf gibt es lokal:

    make mr-check                 # gegen origin/main
    BASE=origin/feature/x make mr-check

Damit ein MR wirklich blockiert, sind zwei Einstellungen nötig (Einmalarbeit im UI):
**Settings → Merge requests → „Pipelines must succeed"** und ein Runner, der für das Projekt
arbeitet (Settings → CI/CD → Runners). Ohne Runner bleiben die Jobs `pending` — dann prüft
`make mr-check` von Hand, und „Pipelines must succeed" greift nicht.

## Warum kein `pre-commit`-Framework

Es kann viel, braucht aber `pip` und Netzzugang beim ersten Lauf. Unsere Hooks sind zwei
Skripte mit 30 Zeilen Shell und zwei Python-Dateien, die im Repo liegen und getestet sind
(`tests/test_hooks.py`, 16 Fälle) — auf der VM, im Container und auf jedem Klon gleich.
