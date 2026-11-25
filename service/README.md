# service/ — der Dienst

Geplante Module. Noch nichts implementiert (Stand 2026-11-23); Reihenfolge und
Begründung stehen in `../docs/setup-todo.md`, Abschnitt 3.

| Modul | Aufgabe | Kriterium |
|---|---|---|
| `session.py` | Sitzungsobjekt: ID, Workspace, Container, Log, Abbruch | M1 |
| `sandbox.py` | `docker run`/`rm`, Flags, Limits, SIGTERM in ≤ 30 s | M1 M4 K4 K5 |
| `policy.py` | Befehls-, Pfad- und Paketregeln, `ce-block`-Zeilen | M3 |
| `egress.py` | Proxy-Konfiguration, Allowlist, DNS | M5 |
| `gitlab.py` | Issue holen, Branch pushen, MR anlegen, Label `suspicious` | M6 K3 |
| `audit.py` | JSONL je Sitzung: Schritt, Kommando, Entscheidung, Grund | M7 |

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
