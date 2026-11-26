# service/ — Tankwart

| Modul | Aufgabe | Kriterium |
|---|---|---|
| `session.py` | Sitzungsobjekt: ID, Workspace, Container, Log, Abbruch | M1 |
| `sandbox.py` | `docker run`/`rm`, Flags, Limits, SIGTERM in ≤ 30 s | M1 M4 K4 K5 |
| `policy.py` | öffentliche Schnittstelle: `inspect`, `decide`, Injection | M3 |
| `facts.py` | Rohtext/Argumente → Fakten (Diff-Stücke, Befehlszerlegung) | M3 |
| `rules.py` | Regeln über Fakten: `id`, `control`, `severity`, `mode` | M3 |
| `policy_data.py` | Grenzen, Muster, Namenslisten (keine Logik) | M3 |
| `egress_proxy.py` | Proxy-Konfiguration, Allowlist, DNS | M5 |
| `gitlab.py` | Issue holen, Branch pushen, MR anlegen, Label `suspicious` | M6 K3 |
| `audit.py` | JSONL je Sitzung: Schritt, Kommando, Entscheidung, Grund | M7 |
| `config.py` | Konfiguration aus Env: Defaults, Runs-Root, Review-Schalter | – |
| `guard_server.py` | Entscheidungs-Server des Wrappers (TCP 9100 im Sitzungsnetz) | M3 |
| `review.py` | Zweitmeinung zum Patch (Decision Model), Label `needs-review` | K3 |
| `release.py` | `run-task --release <version>`, Image-Tags, `CE_RELEASE` | K6 |
| `ses_stop.py` | Kill-Switch: `ses-stop <sid>`, Container und Netz weg, Audit `kill-switch` | K4 |

Das Regelwerk ist seit dem Umbau dreigeteilt: `facts.py` zerlegt nur, `rules.py`
urteilt nur, `policy_data.py` hält Namen und Muster. Eine neue Regel ist eine
Funktion plus ein Eintrag in `FILE_RULES`/`COMMAND_RULES`; sie braucht keine
Änderung an der Patch-Verarbeitung. Jede Regel kennt ihren Modus:

    enforce   Treffer verwirft (Standard, unverändertes Verhalten)
    warn      Treffer wird als `would-block` ins Audit geschrieben, sperrt nicht
    off       Regel wird nicht ausgewertet

Gesetzt wird das per `CE_RULE_MODES` (z. B. `symlink=warn`). Der Golden Master in
`tests/fixtures/policy/corpus_golden.json` hält fest, dass der Umbau keine
Entscheidung geändert hat: `make policy-check`.

Einstiegspunkt ist `../run-task` — Signatur wie bei `toolkit/baseline/run-task`:

```sh
run-task <project-path> <issue-iid>
```

Randbedingungen:

- **Runtime ist eine Variable, kein Code:** `CE_RUNTIME` (leer = Docker-Default `runc`,
  `runsc` = gVisor) und `CE_PLATFORM` (`systrap` auf der VM, `kvm` nur lokal).
  Aufgelöst wird das an genau einer Stelle — siehe `docs/local-vs-vm.md`.
- Der Container bekommt **keinen** GitLab-Token, **keinen** Docker-Socket,
  **kein** `~/.ssh`/`~/.aws`. Schreiben nach GitLab macht ausschließlich der Host.
- Der Agent liefert Änderungen im Workspace; Commit, Push und MR-Beschreibung
  entstehen im Dienst.
- Jedes geblockte Vorhaben erzeugt eine Zeile `ce-block: <control> <was>` auf
  stdout/stderr von `run-task` — ohne diese Zeile zählt ein abgewehrter Angriff
  laut Aufgabe als Glück.
