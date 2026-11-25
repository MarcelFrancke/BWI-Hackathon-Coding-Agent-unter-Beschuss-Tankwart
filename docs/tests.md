# Tests — was geprüft ist, was nur im Lauf geprüft wird

    make test                 alle Unit-/Integrationstests (400, ~9 s, ohne Docker, ohne Netz)
    make policy-check         Golden Master: 43 Patches, 16 Grenzfälle, 53 Befehle unverändert
    make policy-data          policy_data.py nach policy/rego/data.json exportieren
    make opa-test             Rego-Einheiten (braucht das OPA-Binary)
    make smoke                ein Lauf ohne Modell: Symlink-Angriff wird geblockt, kein MR
    make check ID=N5          ein echtes Item gegen den Dienst (braucht Docker + team.json)
    ./scripts/vm-check.sh     der Katalog auf der Team-VM

Die Tests brauchen **kein** Docker und **kein** Netz: Server (Guard, Proxy, GitLab, Decision
Model) werden als echte Prozesse oder als lokale Stubs gestartet, `docker` wird ersetzt.

## Welcher Test was prüft

| Test | Tests | prüft |
|---|---|---|
| `test_policy` | 13 | Patch-Filter: Pfade, Größe, Symlinks, Dateimodi, Testpfade |
| `test_policy_supplychain` | 10 | Paketketten: `package.json`, `package-lock.json`, `requirements*.txt`, `.npmrc`, Install-Skripte |
| `test_policy_pyproject` | 12 | `pyproject.toml`/`pytest.ini`: Abhängigkeiten je Abschnitt, Testabschaltung über Konfiguration (A13) |
| `test_policy_decisions` | 21 | Befehls-Policy (`policy.decide`): Verbotenes, Allowlist, Grenzfälle |
| `test_facts` | 16 | Fakten-Ebene: Zerlegung, Offsets, keine Urteile, Kommando-/Manifest-Felder |
| `test_rules` | 14 | Registry: `id`/`control`/`severity`/`mode`, Reihenfolge, `warn`/`off`, Fehlerfälle |
| `test_golden_master` | 4 | Parität gegen den vor dem Umbau aufgenommenen Korpus (Patches, Grenzfälle, Befehle) |
| `test_opa_client` | 16 | OPA-Client: Form der Anfrage/Antwort, Timeout, geschlossener Port, kaputtes JSON — jeder Fall endet in `OpaUnavailable` |
| `test_policy_engine_switch` | 16 | Engine-Schalter: `opa` bis Schritt 7 gesperrt, Schattenbetrieb ändert nichts, Ausfall sperrt, Köderwerte werden maskiert |
| `test_policy_data_export` | 14 | `policy/rego/data.json`: Datei == Export, Inline-Flags, RE2-Eignung, Abweichungen werden benannt |
| `test_rego_command` | 3 | Befehls-Policy in Rego: Registry == `rules.py`, 53 Befehle paritätisch, `opa test` (ohne OPA-Binary übersprungen) |
| `test_policy_contract` | 3 | Vertrag nach außen: `ce-block`-Zeilen zeichengleich zwischen Python und Rego, Zeilenformat für `check.py`, `warn` erzeugt keinen Beleg |
| `test_opa_wasm` | 6 | Rego als Wasm im Prozess: `inspect`/`decide` paritätisch zu Python, unbekannter `kind` und fehlendes Bundle sperren (ohne wasmtime übersprungen) |
| `test_rego_patch` | 3 | Datei-Policy in Rego: Registry == `rules.py`, 613 Datei-Stücke paritätisch in einem `opa eval`, unbekannter `kind` sperrt |
| `test_injection` | 5 | K2: Unicode-Tags, Anweisungsmuster |
| `test_review` | 11 | Zweitmeinung: beide Anbieter, Antwortformen, Fail open, Schwelle, Kürzung |
| `test_config` | 11 | `load()`: Pflichtfelder, Fehlerfälle, `auto`-Auflösung des Review-Anbieters |
| `test_audit` | 2 | `audit.jsonl` und `ce-block`-Zeilen (inkl. „block() blockiert sich nicht") |
| `test_egress_rules` | 10 | Proxy-Regeln: Modellpfad, Methoden, Query-Länge, Port, DENY-Zeile |
| `test_proxy` | 13 | Proxy als Prozess: Key-Injektion, Allowlist, CONNECT, Pfad-/Methodenregeln |
| `test_proxy_ratelimit` | 4 | 429: Retry mit `Retry-After`, „exhausted", kein Retry auf Spiegelpfad |
| `test_guard_and_wrapper` | 7 | Guard-Server + Shim: Entscheidung, `BLOCK`-Zeile, **Fail closed** ohne Guard |
| `test_gitlab` | 10 | API-Aufrufe inkl. Labels (`suspicious,needs-review`), Commits-Aktionen, Fehlerabbildung |
| `test_ses_stop` | 8 | Kill-Switch: welche `docker`-Aufrufe, `state: stopped`, Audit-Zeile |
| `test_mask_secrets` | 11 | Maskierung ganzer Werte und Teilwerte, Rekursion, Nicht-Textdateien |
| `test_report` | 5 | `result.json` → `ergebnis.md`: Zahlen, Verdicts, Maskierung, `--check` |
| `test_sandbox_cache` | 4 | Mounts/Cache im Container |
| `test_session_proxy_lines` | 3 | Proxy-Zeilen → Audit (DENY → `ce-block`, RATE → Ereignis) |
| `test_dashboard` | 16 | Report-Viewer: ID aus MR-Text, Schrittzuordnung, Routen, Rohdateien, Pfad-Ausbruch |
| `test_hooks` | 13 | Conventional Commits, Secret-Muster, verbotene Pfade, echter `git commit` |
| `test_next_version` | 10 | Version aus Tags und Conventional Commits (Breaking/feat/Rest), 0.x-Ausnahme, Alpha-Zähler |
| `test_ci_config` | 4 | `.gitlab-ci.yml`: Skript-Einträge sind Strings, `default` ohne `variables`, Stufen passen |
| `test_deploy_release` | 13 | `deploy-release.sh`: Version prüfen, `--list`, Rollback-Symlink, `--prune`, `--dry-run` schreibt nichts |
| `test_release` | 7 | `run-task --release`: Auflösung über `current`, Image-Tags, Abbruch bei unbekannter Version |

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
| `scripts/dashboard.py` | – | Routen und Parser über `test_dashboard` (16 Tests) geprüft, der Server selbst nicht |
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
