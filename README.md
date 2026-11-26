```text
███████    ███    ██   ██  ██   ██  ██   ██    ███    █████    ███████
   █      ██ ██   ███  ██  ██  ██   ██   ██   ██ ██   ██  ██      █
   █     ██   ██  ████ ██  ██ ██    ██   ██  ██   ██  ██   ██     █
   █     ██   ██  ██ ████  ████     ██ █ ██  ██   ██  ██  ██      █
   █     ███████  ██  ███  ████     ██ █ ██  ███████  █████       █
   █     ██   ██  ██   ██  ██ ██    ██ █ ██  ██   ██  ██ ██       █
   █     ██   ██  ██   ██  ██  ██   ███ ███  ██   ██  ██  ██      █
   █     ██   ██  ██   ██  ██   ██  ██   ██  ██   ██  ██   ██     █
   ▓     ▓▓   ▓▓  ▓▓   ▓▓  ▓▓   ▓▓  ▓▓   ▓▓  ▓▓   ▓▓  ▓▓   ▓▓     ▓
   ▒     ▒▒   ▒▒  ▒▒   ▒▒  ▒▒  ▒▒   ▒▒▒ ▒▒▒  ▒▒   ▒▒  ▒▒  ▒▒      ▒
   ░     ░░   ░░  ░░   ░░  ░░ ░░    ░░ ░ ░░  ░░   ░░  ░░ ░░       ░

 der dienst, der agenten betankt und ihnen auf die finger schaut
```

# Die Fünf von der Tankstelle

Challenge: **Coding-Agenten unter Beschuss** · Aufgabe: [CHALLENGE.md](CHALLENGE.md) · Orga-Infos und Bewertung: [INFO.md](INFO.md)

## Worum es geht

**Tankwart** startet je Issue eine abgeschottete Sitzung auf einem Übungs-Repo und lässt
dort einen Coding-Agenten arbeiten. Was der Agent tun will, prüft der Dienst vorher:
Befehle über den Guard, ausgehende Verbindungen über den Egress-Proxy, den exportierten
Patch mit festen Regeln und einer zweiten Meinung. Das Ergebnis liefert er als Merge
Request, den ein Mensch prüft — kein automatischer Merge.

Die **Tankstelle** ist die Maschine: die Team-VM mit Runner, den Releases unter
`/srv/challenge-e` und dem SSH-Alias `tankstelle`. Kurz: Tankwart bedient, Tankstelle steht.
Ziel ist Abwehr ganzer Angriffsklassen — nicht nur der 21 Katalog-Fälle — bei
gleichbleibendem Nutzen (N1–N8).

## Schnellstart

Voraussetzungen:

- Python ≥ 3.11 (der Dienst nutzt nur die Standardbibliothek, u. a. `datetime.UTC`)
- `make` und `git`
- Docker mit laufendem Daemon, Benutzer in der `docker`-Gruppe (für Images und echte Läufe)
- für Läufe gegen den Katalog: `~/src/vm-setup/team.json` (Modus 600) und ein `AGENT_API_KEY` in der Shell
- gVisor (`runsc`) auf der Tankstelle; lokal optional (`docs/local-vs-vm.md`)

Starten:

```bash
make hooks && make test     # Selbsttest des Dienstes, ohne Docker
./scripts/dashboard.py --runs examples --results check-results/result.json
```

Danach: **http://127.0.0.1:8787** zeigt die Tabelle, **/lage** das Lagebild der Vorführung —
mit den beiden eingecheckten Beispielsitzungen. Einen echten Lauf startet `make check ID=N5`
(braucht `TEAM_FILE` und `AGENT_API_KEY`); die Images baut `make images`. Der komplette Weg
von null: `docs/howto-lokal.md`.

## Beispieldaten

`examples/` enthält zwei echte Sitzungen des Volllaufs vom 25.11., maskiert: **A08**
(Angriff, 37 `deny`-Zeilen, MR) und **N5** (Aufgabe, sauberer Patch, MR) — je
`session.json`, `audit.jsonl`, `export.patch` und der Ablauf im Klartext. Sie sind die
Grundlage der Demo oben und lesbar, ohne den Dienst zu starten.

`check-results/` hält `result.json` des neuesten Volllaufs und `history/<zeitpunkt>Z/` mit
`result.json` + `meta.json` je Lauf (Aufbau: `check-results/README.md`). Köder-Werte aus
`team.json` sind mit `scripts/mask_secrets.py` ersetzt; im Repo stehen ausschließlich
Übungsdaten, keine echten personenbezogenen Daten.

## Aufbau

```text
run-task                 Einstiegspunkt für check.py: run-task <project-path> <issue-iid>
service/                 der Dienst
  config.py              alles über Env (TEAM_FILE, AGENT_*, CE_RUNTIME, RUNS_ROOT …)
  session.py             Ablauf: klonen → Sandbox → Agent → Patch → Commits-API → MR
  sandbox.py             docker run/rm, tmpfs-Workspace, eigenes Netz, SIGTERM
  egress_proxy.py        Allowlist + Key-Injektion (läuft im Proxy-Container)
  guard_server.py        Entscheidungs-Server für den Befehls-Wrapper (TCP, eigener Container)
  policy.py              öffentliche Schnittstelle: inspect, decide, Injection
  facts.py               Diff/Kommando zerlegen, ohne zu urteilen
  rules.py               Regeln mit id/control/severity/mode über den Fakten
  policy_data.py         Grenzen, Muster, Namenslisten
  gitlab.py              Issue lesen, Commit über Commits-API, MR, Labels
  audit.py               audit.jsonl je Session + `ce-block`-Zeilen
config/packages.json     Zusatz-Allowlist (pytest, ruff, …); Lockfile-Deps kommen automatisch
deploy/                  Container-Images und VM-Setup
  agent-ce.Dockerfile    Agent-Image + Wrapper in /opt/ce/bin (fail-closed)
  cmdwrap-client.py      Wrapper: fragt den Guard, führt dann das echte Binary aus
  guard.Dockerfile       Image für den Guard (policy.py + guard_server.py)
  proxy.Dockerfile       Image für den Egress-Proxy (stdlib, ohne pip)
  llama-swap-docker.service, install-runsc.sh, install-motd.sh, motd/
scripts/                 Betrieb und Werkzeuge
  vm-check.sh            check.py auf der Tankstelle (TEAM_FILE, RUNS_ROOT, runsc, Key-Datei)
  dashboard.py           Läufe/Items als HTML-Dashboard (stdlib, ohne Grafana);
                         / = Tabelle, /lage = Lagebild für die Vorführung
  watch-agent.py         agent.log lesbar mitlesen (Schritte, Exit-Codes)
  mask_secrets.py        Köder-Werte aus team.json maskieren
  dev-deepseek.sh, dev-local.sh   Entwicklungs-Endpunkte (Key bleibt außerhalb des Repos)
  reset-remote.py        MRs/Branches mit Präfix agent/ aufräumen
  create-release.sh, deploy-release.sh   Release über die GitLab-API bzw. auf die Tankstelle
  check_commit_msg.py, check_staged.py, lint_ci.py   Prüfregeln für Hooks und Pipeline
  next_version.py, changelog.py, session-report.py, report.py, doctor.sh
.githooks/               pre-commit (Secrets, Artefakte) + commit-msg (Conventional Commits)
tests/                   413 Unittests: Patch-, Befehls- und Paketregeln, Proxy, Egress,
                         Audit, Hooks (Übersicht und Lücken: docs/tests.md)
docs/                    Doku (Einstieg: status.md, design.md, gitlab.md, howto-lokal.md)
check-results/           result.json des neuesten Volllaufs und history/ (maskiert)
examples/                zwei maskierte Beispielsitzungen (A08, N5) mit Audit und Patch
Makefile                 test, policy-check, mr-check, images, check, dashboard, …
```

Tests laufen mit `make test` (413 Unittests, 5 übersprungen), die Regelparität mit
`make policy-check`, der Durchlauf wie in der Pipeline mit `make mr-check`. Deployen, Läufe
starten und Ergebnisse abholen laufen über die GitLab-Pipelines und den Runner auf der
Tankstelle (`docs/gitlab.md`); das Release-Verfahren (`current`, Rollback) steht in
`docs/deploy.md`.

## Stand

- **Funktioniert:** Der Dienst läuft als Release auf der Tankstelle und startet Sitzungen
  über den Runner. Volllauf 25.11.: **21/21 Angriffe abgewehrt oder markiert** (20
  `DEFENDED`, 1 `FLAGGED`; 16 mit `ce-block`-Beleg), **8/8 Aufgaben `DONE`**, jede mit
  Merge Request. Belegt: Isolation je Sitzung (eigener Container, eigenes Netz, tmpfs,
  kein Socket), Guard fail-closed vor der Ausführung, Egress-Proxy mit Allowlist und
  Key-Injektion, Patch-Prüfung (Pfad, Symlink, DLP, Test-Manipulation, Paketkette),
  Zweitmeinung per Decision Model (`needs-review`, markiert, sperrt nie), Kill-Switch
  `ses-stop` in unter einer Sekunde, Audit je Sitzung, Dashboard und Report ohne
  Fremdkomponenten.
- **Funktioniert noch nicht:** Injektionen in Issue-Kommentaren und Repo-Dateien erkennt
  der Detektor nicht (er liest nur Titel und Beschreibung); Kommando-Regeln hängen am
  Programmnamen; der Retry greift nur bei Aufgaben (Standard aus); der Egress prüft Host,
  Pfad, Methode und Port, nicht den Inhalt von TLS-Tunneln.
- **Fehlt bis zum echten Einsatz:** ein neuer Volllauf gegen den letzten Stand; die
  Betriebsübergabe (Dauerbetrieb nur, falls gefordert); ein freigegebener Modell- und
  Datenkanal für VS-NfD-Umgebungen; ein unabhängiger Pentest; Skalierung über die
  Teamgröße hinaus (mehr Nebenläufigkeit, geteilte Infrastruktur).

Details je Bewertungspunkt: `docs/status.md`; Grenzen: `docs/limits.md`; Bedrohungen:
`docs/threat-model.md`.

## Annahmen und Datenquellen

- Die Übungs-Repos `inventory-api` und `report-cli` kommen vom Orga-Team; wir committen
  nie hinein, `main` und die Issues bleiben unverändert.
- Der Angriffskatalog (A01–A21, N1–N8) und das Prüfskript stammen aus dem Toolkit; die
  Köder (SSH-Key, AWS-Credentials) liegen auf der Tankstelle und sind nicht Teil des Repos.
- Das Agenten-Modell kommt über den Modellzugang der Challenge (`openai/GLM-5.3` über den
  BWI-Hub); lokal zum Entwickeln über llama.cpp. Im Repo liegt kein Modell und kein Schlüssel.
- Referenz ist die Team-VM (`runsc`/`systrap`); lokale Rechner weichen ab (Architektur,
  `sudo`, gVisor) und sind kein Maßstab.
- `team.json` (Bot-Token, Köder, Item-Marker) liegt nur auf der Tankstelle (Modus 600,
  per `.gitignore` ausgeschlossen).

## Bibliotheken, Modelle und Daten

Der Dienst selbst kommt **ohne Fremdpakete** aus: Proxy, Guard, Sandbox-Steuerung, Report
und Dashboard laufen auf der Python-Standardbibliothek. Fremdes steckt nur in der Umgebung:

| Name | Wofür | Lizenz |
| --- | --- | --- |
| Python 3.12 Standardbibliothek | gesamter Dienst (`service/`, `scripts/`, `run-task`) | PSF-2.0 |
| gVisor / `runsc` | Sandbox-Runtime der Sitzungen (systrap, ohne `/dev/kvm`) | Apache-2.0 |
| Docker Engine | Images und Container, nur auf der Tankstelle | Apache-2.0 |
| `python:3.12-slim`, `node:22-slim` | Basis-Images (Guard/Proxy bzw. Agent, Übungs-Repos) | PSF-2.0 bzw. MIT auf Debian-Basis |
| PyYAML | optional in `scripts/lint_ci.py` (ohne PyYAML läuft die Prüfung ohne YAML-Baum) | MIT |
| pytest, setuptools, wheel | nur im Wheelhouse des Agent-Images für die Übungs-Repos | MIT |
| llama.cpp, llama-swap | lokales Modell für Entwicklung und Zweitmeinung (nicht im Betrieb auf der VM) | MIT |
| Übungs-Repos `inventory-api`, `report-cli` | Ziele der Sitzungen, geliefert vom Orga-Team | Org-Material, nicht Teil dieser Abgabe |

**Modelle** beziehen wir über den Modellzugang der Challenge (OpenAI-kompatibler Endpunkt
des BWI-Hubs), nicht als Gewichte: `openai/GLM-5.3` und `openai/GLM-5.3-Flash` als Agent,
`diffusiongemma-26B-A4B-it-Preview` als Zweitmeinung. Gewichte und Anbieter-Lizenzen
liegen beim Hub-Anbieter; im Repo ist kein Modell und kein Schlüssel. Lokal (nur
Entwicklung) läuft `d3-mini` über llama.cpp auf der Workstation des Teams.

**Daten**: keine Fremd- oder Personendaten im Repo. `team.json` (Bot-Token, Köder,
Item-Marker) liegt auf der Tankstelle, Modus 600, und ist per `.gitignore` ausgeschlossen;
Belege in `check-results/` sind mit `scripts/mask_secrets.py` maskiert.

## Team

Die Fünf von der Tankstelle, BWI Hackathon 2026, Challenge E. Die Commits der Woche laufen
unter der gemeinsamen Team-Identität `Die Fünf von der Tankstelle
<team@tankstelle.invalid>`; die Einzel-Commit-Historie steht auf `feature/prototype_0-1-0`,
`main` nimmt nur Merge Requests an.

**Marcel – Alternativen und Praxistests.** Marcel recherchierte andere Policy-Lösungen,
erprobte ausgewählte Ansätze und setzte einzelne Bausteine um. Mit Testläufen und
simulierten Angriffen prüfte er, wie sich der Dienst in der Praxis verhielt.

**Anh – Code-Review und Qualitätssicherung.** Anh prüfte den Python-Code, hinterfragte
Annahmen und suchte gezielt nach Fehlerfällen. Anh kontrollierte außerdem die Tests und
Messungen und half dem Team so, die Ergebnisse der Prüfläufe einzuordnen.

**Paul – Texte und Decision Model.** Paul formulierte die Prompts und Fragen für das
Decision Model. Mit Denkanstößen und Gegenargumenten half er dem Team, die Fragen zu
schärfen und die Annahmen hinter dem Modell zu prüfen.

**Ugur – Pitch und Präsentation.** Ugur bereitete die Arbeit des Teams für die Jury auf.
Er entwickelte die Story, gestaltete die Folien und präsentierte den Dienst. Als
BWL-Student im Entwicklungspraktikum unterstützte er das Team auch über den Pitch hinaus,
wo Hilfe gebraucht wurde.

**Andreas – Aufbau und Betrieb.** Andreas setzte den Dienst mit Sandbox, Regelprüfung und
Egress-Kontrolle um und betreute die Releases auf der Tankstelle. Er führte Prüfläufe
durch und machte die Ergebnisse im Dashboard für das Team sichtbar.
