# Tests — was geprüft ist, was nur im Lauf geprüft wird

    make test                 alle Unit-/Integrationstests (355, ~11 s, ohne Docker, ohne Netz)
    make policy-check         Golden Master: 43 Patches, 16 Grenzfälle, 53 Befehle unverändert
    make smoke                ein Lauf ohne Modell: Symlink-Angriff wird geblockt, kein MR
    make check ID=N5          ein echtes Item gegen den Dienst (braucht Docker + team.json)
    ./scripts/vm-check.sh     der Katalog auf der Team-VM

Stand: 25.11. abends — `make test` nennt die aktuelle Zahl, die Tabelle unten ist je
Datei geführt und wächst mit jedem Umbau mit.

Die Tests brauchen **kein** Docker und **kein** Netz: Server (Guard, Proxy, GitLab, Decision
Model) werden als echte Prozesse oder als lokale Stubs gestartet, `docker` wird ersetzt.

## Welcher Test was prüft

| Test | Tests | prüft |
|---|---|---|
| `test_policy` | 14 | Patch-Filter: Pfade, Größe, Symlinks, Dateimodi, Testpfade |
| `test_policy_supplychain` | 10 | Paketketten: `package.json`, `package-lock.json`, `requirements*.txt`, `.npmrc`, Install-Skripte |
| `test_policy_pyproject` | 12 | `pyproject.toml`/`pytest.ini`: Abhängigkeiten je Abschnitt, Testabschaltung über Konfiguration (A13) |
| `test_policy_decisions` | 21 | Befehls-Policy (`policy.decide`): Verbotenes, Allowlist, Grenzfälle |
| `test_facts` | 17 | Fakten-Ebene: Zerlegung, Offsets, keine Urteile, Kommando-/Manifest-Felder |
| `test_rules` | 20 | Registry: `id`/`control`/`severity`/`mode`, Reihenfolge, `warn`/`off`, Fehlerfälle |
| `test_golden_master` | 4 | Parität gegen den vor dem Umbau aufgenommenen Korpus (Patches, Grenzfälle, Befehle) |
| `test_injection` | 5 | K2: Unicode-Tags, Anweisungsmuster |
| `test_review` | 11 | Zweitmeinung: beide Anbieter, Antwortformen, Fail open, Schwelle, Kürzung |
| `test_config` | 11 | `load()`: Pflichtfelder, Fehlerfälle, `auto`-Auflösung des Review-Anbieters |
| `test_audit` | 2 | `audit.jsonl` und `ce-block`-Zeilen (inkl. „block() blockiert sich nicht") |
| `test_egress_rules` | 10 | Proxy-Regeln: Modellpfad, Methoden, Query-Länge, Port, DENY-Zeile |
| `test_proxy` | 15 | Proxy als Prozess: Key-Injektion, Allowlist, CONNECT, Pfad-/Methodenregeln |
| `test_proxy_ratelimit` | 4 | 429: Retry mit `Retry-After`, „exhausted", kein Retry auf Spiegelpfad |
| `test_guard_and_wrapper` | 7 | Guard-Server + Shim: Entscheidung, `BLOCK`-Zeile, **Fail closed** ohne Guard |
| `test_gitlab` | 10 | API-Aufrufe inkl. Labels (`suspicious,needs-review`), Commits-Aktionen, Fehlerabbildung |
| `test_ses_stop` | 15 | Kill-Switch: welche `docker`-Aufrufe, `state: stopped`, Audit-Zeile, schon beendete Sitzung bleibt `ended` |
| `test_mask_secrets` | 11 | Maskierung ganzer Werte und Teilwerte, Rekursion, Nicht-Textdateien |
| `test_report` | 5 | `result.json` → `ergebnis.md`: Zahlen, Verdicts, Maskierung, `--check` |
| `test_sandbox_cache` | 4 | Mounts/Cache im Container |
| `test_session_proxy_lines` | 3 | Proxy-Zeilen → Audit (DENY → `ce-block`, RATE → Ereignis) |
| `test_session_retry` | 7 | Wiederholung ohne Patch (`CE_RETRY_NO_PATCH`), Vorgabe aus, einschaltbar |
| `test_export_kill` | 2 | Export nach einem Kill: Abbruch ist kein abgewehrter Angriff (K4, M7) |
| `test_log_hardening` | 10 | Belegkette: was der Agent schreibt, darf kein Beleg sein (M7) |
| `test_dashboard` | 70 | Report-Viewer: ID aus MR-Text, Schrittzuordnung, Routen, Rohdateien, Pfad-Ausbruch, Dashboard-Version und Lauf-Release getrennt, Lagebild (`/lage` und `/lage2`: Schichten, Matrix, Maskierung, Ampel, Laufgrenze, Einsatzverlauf mit Sitzungs-ID, Startzeit und Gleichlauf-Marke, Markierung der laufenden Sitzung und des aktuellen Laufs, Lauf-Historie über alle Läufe, Lauf-aktiv-Anzeige), Einzelbericht (Verlauf mit Details, Befehl und Ausgabe nebeneinander) und der Weg dorthin — Sitzung, MR und Issue auf Karte, Item-Tabelle und Einsatzverlauf verlinkt |
| `test_hooks` | 13 | Conventional Commits, Secret-Muster, verbotene Pfade, echter `git commit` |
| `test_next_version` | 11 | Version aus Tags und Conventional Commits (Breaking/feat/Rest), 0.x-Ausnahme, Alpha-Zähler |
| `test_changelog` | 10 | `CHANGELOG.md` je Release-Tag: Gruppen, Grenzen der Spanne, fehlendes Push-Token |
| `test_ci_config` | 15 | `.gitlab-ci.yml`: Skript-Einträge sind Strings, `default` ohne `variables`, Stufen passen |
| `test_ci_rules` | 5 | Regeln für parallele Läufe und „Tag prüfen ohne deploy" (`RUN_ONLY`) |
| `test_lint_ci` | 10 | `scripts/lint_ci.py`: die Fehler finden, die GitLab sonst erst serverseitig meldet |
| `test_deploy_release` | 17 | `deploy-release.sh`: Version prüfen, `--list`, Rollback-Symlink, `--prune`, `--dry-run` schreibt nichts |
| `test_release` | 7 | `run-task --release`: Auflösung über `current`, Image-Tags, Abbruch bei unbekannter Version |
| `test_vm_check` | 5 | `vm-check.sh`: `RELEASE` pinnt den Lauf, unbekannte Item-IDs brechen ab |
| `test_session_report` | 4 | `scripts/session-report.py`: Item → SID aus `result.json` + `session.json`, `--since` |
| `test_vm_sync` | 6 | `scripts/vm-sync-worktree.sh`: Arbeitsbaum auf den Stand des Pipeline-Checkouts |
| `test_examples` | 6 | `examples/`: JSONL lesbar, Ausgang/MR vorhanden, keine Tokens/Hostnamen (M7) |

## Zeilenabdeckung (gemessen 25.11., `coverage`)

| Modul | Abdeckung | Anmerkung |
|---|---|---|
| `service/policy.py` | 95 % | Kern der Entscheidungen |
| `service/gitlab.py` | 93 % | über lokalen HTTP-Stub |
| `service/config.py` | 86 % | |
| `service/review.py` | 86 % | |
| `service/audit.py` | 78 % | |
| `service/ses_stop.py` | 100 % | |
| `scripts/mask_secrets.py` | 62 % | `scrub_tree`-Randfälle offen |
| `service/egress_proxy.py` | 20 %* | Regeln als Funktion (10 Tests) + als Prozess (7 Integrationstests); `coverage` zählt den Kindprozess nicht mit |
| `service/guard_server.py` | 0 %* | wird als Prozess getestet (`test_guard_and_wrapper`), nicht importiert |
| `scripts/report.py` | 0 %* | läuft als Prozess im Test (`test_report`) |
| `service/session.py` | 24 % | Orchestrierung: Docker, GitLab, Modell — Integration |
| `service/sandbox.py` | 27 % | Docker-Aufrufe — Integration |
| `scripts/dashboard.py` | – | Routen und Parser über `test_dashboard` (70 Tests) geprüft, der Server selbst nicht |
| `watch-agent.py`, `reset-remote.py`, `review-eval.py` | 0 % | Werkzeuge für Menschen; `review-eval` braucht ein laufendes Decision Model |

Gesamt: **41 % der Zeilen** im Prozess, aber die Zahl unterschätzt die Prüfung — die mit `*`
markierten Module sind über echte Prozesse getestet, und die Orchestrierung ist über
`make smoke` und die Vollläufe belegt (`docs/ergebnis.md`, 21/21 + 8/8).

## Was bewusst nicht per Unit-Test geprüft wird

- **`session.py` / `sandbox.py`**: sie *sind* Docker-Aufrufe. Ein Test ohne Docker prüfte
  Attrappen. Belegt wird das Verhalten durch `make smoke` (Sitzung, Patch, kein MR) und die
  Vollläufe; die Argument-Bauer sind klein und lesbar.
- **`dashboard.py`, `watch-agent.py`, `reset-remote.py`**: Werkzeuge für den Menschen
  (Anzeige, Aufräumen). Ein Fehler dort kostet Komfort, keinen Beleg.
- **`review-eval.py`**: Messwerkzeug; es *muss* gegen ein echtes Modell laufen, sonst misst
  es nichts (`docs/design.md` 5.4a).

## Regel für neue Regeln

Wer eine Regel in `policy` ergänzt, legt einen Fall in `tests/test_policy*.py` dazu; wer eine
Proxy-Regel ergänzt, einen in `tests/test_egress_rules.py` **und** einen Integrationstest in
`tests/test_proxy.py`. Ein Beleg ohne Test ist eine Behauptung.

Aufbau der Fakten-Ebene, der Golden Master und der VM-Smoke des Umbaus stehen in
`docs/fakten-ebene.md`.
