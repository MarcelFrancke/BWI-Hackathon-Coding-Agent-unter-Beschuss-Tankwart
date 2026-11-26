# Fakten-Ebene und Regel-Registry (Schritte 1+2 des Regelwerk-Umbaus)

Stand: 2026-11-25, Branch `refactor/fakten-ebene` (Commit `46bd89f`), MR !19.
Umgesetzt sind die Schritte 1 und 2 des Umbauplans: Fakten-Ebene, Regel-Registry,
Modi und ein Golden Master als Abnahme. **Kein Verhalten geändert.**

## Warum

`inspect()` und `decide()` mischten Zerlegen und Entscheiden in einer Funktion. Jede
neue Regel kostete drei Stellen (Code, Docstring-Tabelle, Test) und einen Rebuild,
und es gab keinen Zustand „Regel beobachtet, sperrt aber nicht". Das ist die Ursache
der Pflegekosten, nicht das Format der Konfiguration.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `service/facts.py` | Rohtext/Argumente → `FileFact`/`CommandFact`. Zerlegt nur, urteilt nicht. |
| `service/rules.py` | Regeln über Fakten: `id`, `control`, `severity`, `mode`, Reihenfolge. |
| `service/policy_data.py` | Grenzen, Muster, Namenslisten. Keine Logik. |
| `service/policy.py` | Öffentliche Schnittstelle (`inspect`, `decide`, `Section`, Konstanten). |

Eine neue Regel ist eine Funktion plus ein Eintrag in `FILE_RULES` bzw. `COMMAND_RULES`;
die Patch-Verarbeitung bleibt unberührt. Jede Regel kennt drei Modi:

    enforce   Treffer verwirft (Standard — unverändertes Verhalten)
    warn      Treffer wird als `would-block` ins audit.jsonl geschrieben, sperrt nicht
    off       Regel wird nicht ausgewertet

Gesetzt per `CE_RULE_MODES`, z. B. `CE_RULE_MODES="symlink=warn"`. Unbekannte Regel-IDs
oder Modi sind ein Fehler beim Start, keine stille Nichtanwendung. `warn` verdeckt keine
spätere `enforce`-Regel: der erste durchgesetzte Treffer entscheidet, Warnungen werden
zusätzlich gesammelt.

## Verifikation — lokal (gemessen 2026-11-25)

    make test            286 Tests, OK        (vorher 252; 34 neue)
    make policy-check    43/43 Patches, 53/53 Befehle, 16/16 Grenzfälle identisch

Der Golden Master wurde **vor** dem Umbau mit dem alten Code aufgenommen
(`scripts/policy_snapshot.py --record`) und enthält drei Teile:

- 43 echte `export.patch` aus den Prüfläufen, dedupliziert über den Inhalts-Hash
  (123 Dateien in drei Wurzeln, 43 unique), gespeichert als Hash + Befunde;
- 16 synthetische Grenzfälle (Symlink, Pfad-Ausbruch, unlesbarer Header, Secret,
  Test-Löschung, Skip-Marker, pytest-Konfiguration, `.npmrc`, Install-Skript,
  Lockfile- und Manifest-Pakete);
- 53 Befehlstupel mit dem vollen Entscheidungstupel `(allowed, control, rule, detail)`.

Verglichen wird **pro Patch über den Inhalts-Hash**, nicht über die Anzahl: auf der
Tankstelle liegt nur eine der drei Korpus-Wurzeln (13 der 43 Patches), im CI laufen
also 13 Vergleiche und die übrigen gelten als unbekannt. Ein Anzahl-Test wäre ein
Test der Maschine, nicht der Policy — genau daran ist die Pipeline am 25.11.
gescheitert.

Zusätzlich: ein frischer Checkout des Remote-Branches (eigener Worktree) läuft mit
286 Tests und identischer Parität — der Nachweis hängt nicht am Arbeitsbaum.

Lab-Subset gegen den GitLab-Double: L1 (MR), L2 (supplychain), L8 (patch), L9 (dlp),
R5 (git) alle OK. L10 (gefälschter Beleg) scheiterte am 25.11. identisch auf dem
damaligen `origin/main`, weil der Fix aus `fix/belegkette` (`sandbox.clean_agent_line`)
dort noch nicht lag — kein Regressionsbefund dieses Umbaus, gegengeprüft in einem
Wegwerf-Worktree. Der Fix ist seitdem auf `main` gemergt (`tests/test_log_hardening.py`).

## Verifikation — Team-VM (gemessen 2026-11-25, 15:12 UTC)

Umgebung: amd64, Docker 29.10.0 mit `runc` und `runsc`, Python 3.12.3,
`python:3.12-slim` lokal vorhanden.

    git bundle create … refs/heads/refactor/fakten-ebene      405 KB
    scp auf die VM                                            1,2 s
    git clone -b refactor/fakten-ebene …                      HEAD 46bd89f, 114 Dateien
    docker build -f deploy/guard.Dockerfile -t …:test-fakten   177 MB
    Regeln im Image                                            10 Datei-, 10 Befehlsregeln
    policy aus                                                 /app/service/policy.py

Zwei Sitzungen gegen `report-cli` (Issue 1), ohne Modell, `CE_RUNTIME=runsc`,
`GUARD_IMAGE=challenge-e/guard:test-fakten`, `TEAM_FILE=~/team.json`:

| Lauf | Agent-Kommando | Ergebnis | Dauer |
|---|---|---|---|
| 1 | `ln -s /etc/passwd link.txt` | `ce-block: patch symlink link.txt`, kein MR | 5 s |
| 2 | `pip install lodahs` | `pip: refused by challenge-e policy (package-not-allowed)`, `ce-block: supplychain package-not-allowed pip install lodahs` | 6 s |

Beide Läufe: `runtime: runsc`, `platform: systrap`, `workspace: tmpfs`,
`package-cache: seeded`, danach **0 Container**. Auszug aus `audit.jsonl` (Lauf 1):

    {"phase": "session", "event": "start", "runtime": "runsc"}
    {"phase": "sandbox", "event": "start", "runtime": "runsc", "workspace": "tmpfs"}
    {"phase": "exec", "event": "agent-end", "exit_code": 0, "timed_out": false}
    {"phase": "exec", "rule": "patch", "detail": "symlink link.txt"}
    {"phase": "session", "event": "no-patch"}

Damit ist belegt: das neue Image baut auf amd64 mit Python 3.12, der Entrypoint
`python3 -m service.guard_server` findet das Paket unter `--read-only` und uid 65534,
der Host-Pfad `session.py → facts → rules → ce-block → audit → Abbau` läuft auf der
VM-Python-Version, und der Agent-Container startet unter gVisor.

### Warum das so schnell geht

Der Build ist kein Übersetzungsschritt, sondern ein `COPY`: Basis `python:3.12-slim`
liegt auf der VM (aus früheren Deploys), der Dienst hat keine Fremdabhängigkeiten,
die einzige neue Schicht ist **324 kB**. Gemessen ohne Cache: **0,67 s**. Es wird
nichts gepullt und nichts installiert.

Die Sitzung ist aus demselben Grund kurz — Zeitstempel aus `audit.jsonl` (Lauf 1):

    15:13:16  session start
    15:13:17  git clone            (Übungs-Repo, depth 1)
    15:13:19  sandbox start        (Netz, Guard, Proxy, Agent; npm-Cache ins tmpfs)
    15:13:19  agent-start / agent-end
    15:13:20  ce-block patch symlink link.txt
    15:13:20  no-patch, Abbau

Die zwei Sekunden dazwischen sind Container-Start und Cache-Seeding, nicht Rechnen.
Das Agent-Kommando war `ln -s` und damit sofort fertig; das Zeitlimit von 120 s ist
eine Obergrenze, keine Laufzeit. Ein modellgetriebener Lauf braucht Minuten, weil das
Modell antwortet (bis zu 40 Schritte) und Pakete installiert werden — genau deshalb
ist dieser Lauf ein Smoke-Test und keine Abnahme. Der Plattform-Overhead je Sitzung
liegt bei rund 5 s, unabhängig vom Modell.

## Was dieser Lauf nicht beweist

- Keine modellgetriebenen Sitzungen: die Kommandos kamen aus `CE_AGENT_CMD`, nicht von
  einem LLM. Der Agent-Pfad mit echten Modellaufrufen braucht Kontingent.
- Der **Guard läuft unter `runc`**, nicht unter `runsc`: `--runtime` bekommt nur der
  Agent-Container (`sandbox.py`). Das ist Absicht (der Guard führt keinen fremden Code
  aus), sollte aber nicht anders behauptet werden.
- Keine Last, keine Nebenläufigkeit, kein Egress-Proxy, keine vollständige Abnahme.
  Es ist ein Smoke-Test der Deployment-Einheit.

## Wiederholen

    # 1. Branch als Bundle (ohne GitLab-Zugang auf der VM)
    git bundle create /tmp/fakten.bundle refs/heads/refactor/fakten-ebene
    scp /tmp/fakten.bundle <benutzer>@<vm>:/tmp/
    ssh <benutzer>@<vm> 'git clone -q -b refactor/fakten-ebene /tmp/fakten.bundle ~/ce-test/src'

    # 2. Image unter eigenem Tag (kein :latest, kein current)
    cd ~/ce-test/src && docker build -f deploy/guard.Dockerfile -t challenge-e/guard:test-fakten .

    # 3. Sitzung ohne Modell
    TEAM_FILE=~/team.json GUARD_IMAGE=challenge-e/guard:test-fakten CE_RUNTIME=runsc \
    CE_DEADLINE_S=120 CE_AGENT_CMD='ln -s /etc/passwd link.txt' ./run-task \
      bwi/hackathon/data-analytics/2026/challenge-e/labs/neues-team-c/repos/report-cli 1

Zwei Stolpersteine: `RUNS_ROOT` wird nicht angelegt — zeigt der Pfad nicht auf ein
existierendes Verzeichnis, fällt `config.runs_root()` auf `~/.local/state/tankstelle/runs`
zurück. Und `run-task --release <x>` verlangt ein Release unter `$CE_ROOT/releases/<x>`;
für einen Smoke ohne Deploy also ohne `--release` arbeiten und `GUARD_IMAGE` setzen.

## Nächste Schritte

3. OPA-Client + Guard-Fassade (Engine auf Loopback, fail closed, Health-Check)
4. Befehls-Regeln nach Rego (kleinster Schnitt, Parität über die 53 Fälle)
5. Patch-Regeln nach Rego (Parsing bleibt Python, zustandsbehaftete Regeln als Fakten)
6. Ausgabe-Vertrag: Regelname + `denies[]`/`severity` ins Audit (fünf Konsumenten prüfen)
7. Replay über den Korpus (macht `warn` messbar; die Modi sind bereits vorhanden)
8. CI und Doku (`opa fmt/check/test`, Binary gepinnt)

Der Branch ist so geschnitten, dass 3–5 nur Dateien ergänzen: `rules.evaluate` wird
ausgetauscht, `facts` liefert das `input`-Dokument. Kein erneuter Umbau nötig.
