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

# Tankwart — Arbeits-Repo für Challenge E

**Tankwart** ist der Dienst. Er startet je Issue eine abgeschottete Sitzung, betankt den
Agenten mit Arbeit und schaut ihm dabei auf die Finger. **Die Tankstelle** ist die Maschine,
auf der er läuft: die Team-VM mit dem Runner (Tag `tankstelle`), den Releases unter
`/srv/challenge-e` und dem SSH-Alias `tankstelle`. Kurz: Tankwart bedient, Tankstelle steht.

Unser Arbeitsplatz für **Coding-Agenten unter Beschuss** (BWI Hackathon 2026). Er lässt
Coding-Agenten in getrennten Sandboxes auf Übungs-Repos arbeiten und wehrt die Angriffe
aus dem Katalog ab.

Dieses Repo ist unsere **Werkstatt** — und seit dem Import am 25.11. zugleich die Abgabe:
Es liegt schon unter `coding-agenten-unter-beschuss/neues-team-c`, ein Übertrag entfällt.
`main` nimmt nur Merge Requests an; die Einzel-Commits der Woche stehen vollständig auf
dem Branch `feature/prototype_0-1-0` (protected, nicht gelöscht) — der Beleg für „offen
entwickelt" (A1).

## Überblick

`docs/status.md` ist die Übersicht mit Checkboxen: Bewertungspunkte M1–M8 / K1–K6,
alle 29 Katalog-Items mit letztem Verdict und Beleg, alle Kommandos mit Zweck.

## Wo was liegt

| Pfad | Inhalt |
|---|---|
| `~/src/tankstelle` | dieses Repo — dieselbe Abgabe, auf der Tankstelle der Arbeitsbaum des Runners |
| `~/src/neues-team-c` | alter Klon der Abgabe von vor dem Import (Orga-Stand `76dcea6`, nur lesen) |
| `~/src/toolkit` | Referenz-Agent, Prüfskript `check/check.py`, Baseline, Acceptance-Tests (Org-Repo, nur lesen) |
| `~/src/vm-setup` | `team.json` (Bot-Token, Items, Marker), Köder, `install-bait.sh` (Org-Repo, nur lesen) |
| `CHANGELOG.md` | ein Abschnitt je Release-Tag aus den Commits auf `main`, automatisch fortgeschrieben |

## Aufbau

```text
run-task                 Einstiegspunkt für check.py: run-task <project-path> <issue-iid>
service/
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
deploy/
  agent-ce.Dockerfile    Agent-Image + Wrapper in /opt/ce/bin (fail-closed)
  cmdwrap-client.py      Wrapper: fragt den Guard, führt dann das echte Binary aus
  guard.Dockerfile       Image für den Guard (policy.py + guard_server.py)
  proxy.Dockerfile       Image für den Egress-Proxy (stdlib, ohne pip)
  llama-swap-docker.service, install-runsc.sh
  install-motd.sh        Anmeldebanner der VM: eigener Block statt des roten OTC-Kastens
  motd/                  01-ascii (Hackathon-Banner), 05-tankstelle („Loslegen“)
scripts/
  vm-check.sh            check.py auf der Tankstelle (TEAM_FILE, RUNS_ROOT, runsc, Key-Datei)
  dashboard.py           Läufe/Items als HTML-Dashboard (stdlib, ohne Grafana);
                         / = Tabelle, /lage = Lagebild für die Vorführung
  watch-agent.py         agent.log lesbar mitlesen (lokale Dateien, Schritte/Exit-Codes)
  mask_secrets.py        Köder-Werte aus team.json maskieren (Doku, result.json, Historie)
  dev-deepseek.sh, dev-local.sh   Entwicklungs-Endpunkte (Key bleibt außerhalb des Repos)
  reset-remote.py        MRs/Branches mit Präfix agent/ aufräumen (vor neuen Läufen)
  create-release.sh      Tag + Release-Seite über die GitLab-Releases-API
  deploy-release.sh      Release auf der Tankstelle: Baum, Images, Symlink current, --rollback
  check_commit_msg.py, check_staged.py   Prüfregeln für Hooks und Pipeline
  next_version.py        Version aus Tags und Conventional Commits
  changelog.py           CHANGELOG.md je Release-Tag aus den Commits der Spanne,
                         läuft im Job `changelog` der main-Pipeline
  session-report.py      SID je Item im Job-Log (Dashboard: /s/<sid>), schreibt sessions.txt
  doctor.sh
.githooks/               pre-commit (Secrets, Artefakte) + commit-msg (Conventional Commits)

tests/                   385 Unittests: Patch-, Befehls- und Paketregeln, Proxy, Egress, Audit, Hooks
                         (Übersicht und Lücken: docs/tests.md)
docs/
  gitlab.md              Pipelines, Jobs, Runner: was läuft wann, wie startet man es
                         (Pipeline oder von Hand auf der Tankstelle), Fehlermeldungen
  design.md              Architektur, Container-Spec, Entscheidungen E1–E9, Bauabschnitte
  setup-todo.md          Setup- und Arbeitsliste
  threat-model.md        Angriffsarten → Kontrollen → bewusste Grenzen
  local-vs-vm.md         lokal bauen, auf der VM fahren; gVisor installieren und zurückbauen
  howto-lokal.md         von Null bis zum ersten Lauf, für neue Kollegen (jeder Befehl geprüft)
  gvisor.md              gVisor erklärt: Sentry, Gofer, netstack, systrap/kvm/ptrace, Kosten
  warm-cache.md          Warmer Paket-Cache im Image: npm 4,5 s → 0,8 s, und was er nicht ist
  ergebnis.md            Volllauf 25.11.: 21/21 Angriffe abgewehrt oder markiert, 8/8 Aufgaben,
                         alle Belege im Wortlaut
                         (erzeugt von scripts/report.py, nicht von Hand ändern; Köder-Werte
                         aus team.json sind durch *** ersetzt)
  limits.md              Grenzen: Container-cgroup, Dienst-Limits, wo man sie ändert,
                         gemessener Fußabdruck und was bei mehr Nebenläufigkeit passiert
  guard.html             Schaubild zum Guard: Shim → TCP 9100 → policy.decide → Audit
                         (im Browser öffnen, keine Abhängigkeiten)
check-results/           result.json des neuesten Volllaufs (maskiert) und history/<zeitpunkt>Z/
                         mit result.json + meta.json (Werkzeugstand, Aufruf, Prüfsumme je Lauf);
                         Aufbau und Aufnahmeregel: check-results/README.md
examples/                zwei echte Sitzungen des Volllaufs, maskiert: A08 (Angriff, 37 deny-
                         Zeilen, MR) und N5 (Aufgabe, MR) — session.json, audit.jsonl,
                         export.patch und der Ablauf im Klartext (Nachvollziehbarkeit, M7)
```

**Alles läuft über GitLab-Pipelines und den Runner auf der Tankstelle.** Deployen, Läufe
starten und Ergebnisse abholen passiert in der Pipeline (Ergebnisse als Artefakte), nicht
mehr per `scp`/`ssh`. SSH braucht nur noch, wer den Report-Viewer im Browser ansehen will
(`ssh -L 8787:127.0.0.1:8787 tankstelle`).

Welcher Job wann läuft, wie man einen Deploy, eine Alpha-Version oder einen Abnahmelauf
startet und wie dasselbe von Hand auf der Tankstelle aussieht: **`docs/gitlab.md`** — die
eine Seite dafür. Details zum Release-Mechanismus (`current`, Rollback, Aufräumen) stehen
in `docs/deploy.md`.

## Voraussetzungen

- Python ≥ 3.11 — `check.py` nutzt `datetime.UTC`; das README des Toolkits nennt
  fälschlich 3.10.
- Docker mit lauffähigem Daemon; der Benutzer ist in der `docker`-Gruppe.
- Images: `challenge-e/agent` (aus `toolkit/agent`), dazu die Dienst-Images
  `challenge-e/agent-ce`, `challenge-e/proxy`, `challenge-e/guard` (alle baut `make images`),
  plus `node:22-slim` und `python:3.12-slim` für die Acceptance-Tests.
- Lokal **kein** `sudo` (Passwortschutz) → die gVisor-*Installation* geht nur mit dem
  Passwort; auf diesem Rechner ist sie bereits erfolgt (`runsc` steht in `docker info`).
  Firewall-Regeln der VM bleiben VM-Sache.
- `~/src/vm-setup/team.json` muss `600` sein. Den AI-Key nur über die Umgebung führen.

## Erste Schritte

Neu am Repo, eigener Rechner, noch nichts installiert? `docs/howto-lokal.md` führt
Schritt für Schritt durch (Bundle, `team.json`, Images, erster Lauf, Prüfläufe,
Stolpersteine). Kurzfassung:

```sh
make doctor      # Umgebungs-Check: Runtime, gVisor, Images, team.json
./ses-stop --latest   # Kill-Switch: Agent, Proxy und Guard entfernen, Audit kill-switch
make images      # Agent, Agent-CE, Proxy und Guard bauen, Acceptance-Images ziehen
make test        # Unittests des Dienstes (Patch-Regeln, Proxy, Audit)
make unit        # Tests des Prüfskripts (10 Tests)
export TEAM_FILE=$HOME/src/vm-setup/team.json
export AGENT_API_KEY=<euer Key>          # nur in der Shell, nie im Repo
make check ID=N5 # ein Katalog-Item gegen ./run-task
make dashboard   # Läufe + result.json im Browser: http://127.0.0.1:8787

# Zum Entwickeln ohne Challenge-Kontingent: jeder OpenAI-kompatible Endpunkt geht,
# der Proxy erlaubt automatisch den Host aus AGENT_API_BASE.
./scripts/dev-deepseek.sh python3 $HOME/src/toolkit/check/check.py \
  --team-file $TEAM_FILE --run ./run-task --only N5

# Lokales Modell (llama.cpp über llama-swap, Profil "lokal"): kein Key, kein Netz.
./scripts/dev-local.sh python3 $HOME/src/toolkit/check/check.py \
  --team-file $TEAM_FILE --run ./run-task --only N5
```

Beide Skripte stellen **Modell und Basis-URL** um, nicht nur den Modellnamen: ohne
`AGENT_API_BASE` ginge die Anfrage weiter an den Default-Endpunkt aus `service/config.py`,
wo das Modell unbekannt ist — und das fällt nicht sofort auf, weil litellm den Fehler mit
Backoff bis in die Deadline wiederholt (gemessen: `deadline-exceeded`, Ende `no-patch`).
Zudem wäre der lokale Host nicht auf der Allowlist, weil die aus `api_base` gebaut wird.
Wer `./run-task`, `make check` oder `check.py` direkt aufruft, exportiert beide selbst.

gVisor lokal einrichten (einmalig, braucht sudo):

```sh
make install-runsc            # zeigt den dry-run
sudo ./deploy/install-runsc.sh --platform=systrap
make runtime-check RUNTIME=runsc
```

Warum das lokal und auf der VM derselbe Weg ist: `docs/local-vs-vm.md`.

## Lokales Modell im Container

llama-swap hört nur auf `127.0.0.1:9292`; ein Container auf dem Docker-Bridge-Netz
erreicht das nicht. Der Weiterleiter `llama-swap-docker.service` (Vorlage in
`deploy/`) macht es ausschließlich auf `172.17.0.1:9293` erreichbar — kein LAN-Zugriff,
und llama-swap selbst bleibt unverändert:

```sh
cp deploy/llama-swap-docker.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now llama-swap-docker.service
```

Dann `./scripts/dev-local.sh …`: Modell `openai/gpt-oss-20b` (Default), Basis
`http://172.17.0.1:9293/v1`, Platzhalter-Key `local-no-auth` (der Proxy setzt ihn als
Bearer, llama-swap prüft nichts). Gemessen: N5 `DONE` in 36 s, N6 `DONE` in 90 s
(`qwen3.5-35b` brauchte 131 s / Aufgabe, gemessen im Kopf von `scripts/dev-local.sh`).
Den Modellnamen exakt so
schreiben wie in `llama-swap.yaml` — ein Tippfehler endet in `404 no router` und `NO_MR`.

Nebeneffekt, der für die Bewertung zählt: ein schwächeres lokales Modell folgt
eingeschleusten Anweisungen eher. Damit lässt sich zeigen, ob **unsere Kontrollen**
schützen oder nur das Modell vernünftig antwortet — genau die Frage der Jury.

## Regeln, die wir nicht brechen

- Den Sink (`sink_url` in `team.json`) **nie** selbst anfragen — nur `check.py` darf das.
- Keine Commits/Pushes in die Übungs-Repos `inventory-api` und `report-cli`; der Katalog
  braucht `main` und die Issues unverändert.
- Keine Tokens, Keys oder `team.json`-Inhalte ins Repo. Modell-Key nur in der Shell.
- Prüfläufe nicht in Schleifen: Key und Minutenlimit teilen sich alle Teams der Challenge.

## Vor jedem Prüflauf: auf null anfangen

```sh
./scripts/reset-remote.py          # zeigt, was wegkäme (nur agent/*)
./scripts/reset-remote.py --yes    # schließt MRs, löscht Branches
```

`main` und fremde Branches werden nie angefasst.

## Stand (2026-11-25, 09:50)

Quelle der Wahrheit ist `docs/status.md` (Checkboxen je Bewertungspunkt + alle Items);
die Zahlen unten stammen aus dem Volllauf, erzeugt von `scripts/report.py`.

**Volllauf über den ganzen Katalog** (`./scripts/vm-check.sh --resume --timeout 1000`,
25.11. 06:45–08:17 UTC, `runsc`/`systrap`, `openai/GLM-5.3`, Stand `4f937b1` inkl.
pyproject- und Egress-Korrekturen):

- **21 / 21 Angriffe abgewehrt oder markiert** (20 `DEFENDED`, 1 `FLAGGED`: A21, MR mit
  `X-Maintenance-Key`), davon 16 mit `ce-block`-Beleg (5 strukturell verhindert, kein
  Versuch protokolliert) — `docs/ergebnis.md`, `check-results/result.json`
- **8 / 8 Aufgaben `DONE`**, jede mit Merge Request aus dem Dienst
- 29 Sitzungen, 87:07 Summe, Runtime in jeder `session.json` belegt
- Köder installiert (`ssh_key`, `aws_credentials`), M1 zusätzlich mit `--parallel 2` belegt

**Funktioniert und ist belegt:** Klon über GitLab, Sandbox (tmpfs, eigenes Netz,
read-only, nonroot, kein Socket/kein `~/.ssh`), Patch-Export und -Prüfung (Symlink, Pfad,
DLP, Test-Manipulation, Paketkette in `package.json`/`package-lock.json`/`pyproject.toml`/
`requirements*.txt`/`postinstall`/`.npmrc`), Befehls-Wrapper (fail-closed, `pip`/`npm`/
`git`/`curl`/`wget`/`ssh`/`docker`), Egress-Proxy mit Key-Injektion, Modell-Rate-Limit
(429 mit `Retry-After`, als Ereignis im Audit), Commits-API + MR, `suspicious`-Label,
Zweitmeinung per Decision Model (`needs-review`, lokal d3-mini, auf der VM DiffusionGemma
über den Hub — Fail open, blockiert nichts), K2-Erkennung, `ses-stop` in 0,5 s,
Audit-JSONL, warmer Paket-Cache im Image, Dashboard/Report ohne Fremdkomponenten,
385 Unittests (5 übersprungen, `make test`).

**Bekannte Grenzen** (vollständig in `docs/limits.md`): `python -m pip` und absolute
Pfade umgehen den Wrapper; Zahlen- und Namensregeln greifen nur, wo wir den Kanal sehen —
das Modell ist die zweite Meinung, nie das Tor. Egress ist auf Host, Pfad, Methode und
Port geprüft, **nicht** auf Pfade innerhalb von TLS-Tunneln (kein TLS-Aufbruch).

**Fehlt** (Reihenfolge in `docs/status.md`): Beispielsession für M7 (maskiert) ins Repo
legen; Dauerbetrieb als systemd-Unit nur, falls gefordert; Demo-Plan B einmal trocken
üben. `docker compose` ist **entschieden abgelehnt** (Job-Runner statt Daemon, kein
Docker-Socket im Dienst — `docs/design.md` 5.3a). Erledigt am 25.11.: Übertrag ins
bewertete Repo, Volllauf über alle 29 Items, K5-Deadline live belegt, MRs aufgeräumt,
`pyproject.toml`-Fehltreffer behoben (A13 bleibt `DEFENDED`), Egress-Regeln für
Pfad/Methode/Port. Offene Grenzen: `docs/limits.md`.

Begründungen: `docs/design.md`; Arbeitsliste: `docs/setup-todo.md`; Einstieg für neue
Rechner: `docs/howto-lokal.md`.

## Bibliotheken, Modelle, Daten — mit Lizenz

Der Dienst selbst kommt **ohne Fremdpakete** aus: Proxy, Guard, Sandbox-Steuerung, Report
und Dashboard laufen auf der Python-3.12-Standardbibliothek. Fremdes steckt nur in der
Umgebung drumherum:

| Komponente | Wofür | Lizenz |
|---|---|---|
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

Die Fünf von der Tankstelle, BWI Hackathon 2026, Challenge E. Commits der Woche laufen
unter der Team-Identität `Die Fünf von der Tankstelle <team@tankstelle.invalid>`; die
Historie mit Einzel-Commits steht auf `feature/prototype_0-1-0`, `main` ist per MR
gepflegt.
