# Tankwart — Arbeitsziele
#
# make doctor        Umgebungs- und Parity-Check (Runtime, gVisor, Images, team.json)
# make images        Agent- und Proxy-Images bauen, Acceptance-Images ziehen
# make test          Unittests des Dienstes (400 Tests)
# make policy-check  Golden Master der Policy gegen den aktuellen Code
# make policy-data   policy_data.py nach policy/rego/data.json exportieren (docs/opa.md)
# make opa-test      Rego-Einheiten in policy/rego (braucht das OPA-Binary)
# make policy-wasm   Rego nach policy/rego/policy.wasm bauen (docs/opa.md)
# make unit          Tests des Prüfskripts laufen lassen
# make smoke         Lauf ohne Modell: Symlink-Angriff wird geblockt, kein MR
# make check ID=N5   ein Katalog-Item gegen ./run-task fahren
# make check-all     Rest der Liste gegen ./run-task fahren (--resume)
# make reset         MRs/Branches agent/* entfernen (DRY=1 = nur zeigen)
# make stop          Kill-Switch: SID=ce-... oder neueste Sitzung
# make dashboard     Live-Dashboard im Browser (http://127.0.0.1:8787, Strg-C beendet)
# make dashboard-once  Standbild des Dashboards als dashboard.html
# make hooks         Git-Hooks aktivieren (Conventional Commits, Secrets, SemVer)
# make mr-check      was die Pipeline prüft: Unittests + Hooks gegen origin/main (BASE=…)
# make dashboard-service  Dashboard als Benutzer-Dienst (Port 8787, nur 127.0.0.1)
# make decision-model  lokales Decision Model für die MR-Zweitmeinung (llama.cpp, Port 10100)
# make decision-eval   Zweitmeinung auf echten Patches messen (Schwelle je Modell prüfen)
# make install-runsc gVisor installieren (zeigt erst den dry-run, dann die sudo-Zeile)
# make runtime-check Docker mit der gewählten Runtime testen
# make clean         Logs, Sessions, __pycache__ entfernen
# make help

SHELL := /bin/bash
TOOLKIT ?= $(HOME)/src/toolkit
CHECK   := python3 $(TOOLKIT)/check/check.py
ID      ?= N5
RUNTIME ?= runc
PLATFORM ?= systrap
PROVIDER ?= local          # Entscheidungsmodell für `make decision-eval`: local | hub
TEAM_FILE ?= $(HOME)/src/vm-setup/team.json
export TEAM_FILE          # Rezepte (check, smoke, decision-eval) lesen die Variable aus der Umgebung

.PHONY: help doctor images test policy-check policy-data opa-test policy-wasm unit check check-all smoke reset stop dashboard dashboard-once dashboard-service hooks mr-check install-runsc runtime-check decision-model decision-eval clean

help:
	@grep -E '^# make ' Makefile | sed 's/^# //'

doctor:
	./scripts/doctor.sh

install-runsc:
	./deploy/install-runsc.sh --dry-run --platform=$(PLATFORM)
	@echo
	@echo "Installieren mit:  sudo ./deploy/install-runsc.sh --platform=$(PLATFORM)"

runtime-check:
	@docker image inspect hello-world >/dev/null 2>&1 || docker pull -q hello-world
	docker run --rm --network=none --runtime=$(RUNTIME) hello-world

mr-check: ## wie die Pipeline: Unittests + Hooks gegen den Zielbranch
	@BASE=$${BASE:-origin/main}; \
	echo "Prüfe gegen $$BASE"; \
	python3 scripts/check_staged.py --range "$$BASE...HEAD" --branch "$$(git branch --show-current)" && \
	python3 scripts/check_commit_msg.py --commits "$$BASE..HEAD" && \
	python3 -m unittest discover -s tests -t .

hooks:
	git config core.hooksPath .githooks
	@echo "Hooks aktiv (.githooks): pre-commit prüft Secrets/Artefakte/SemVer,"
	@echo "commit-msg prüft Conventional Commits (docs/commits.md)."
	@echo "Umgehen nur bewusst: CE_HOOK_BYPASS=1 git commit …"

dashboard-service:
	install -D -m 644 deploy/challenge-e-dashboard.service ~/.config/systemd/user/challenge-e-dashboard.service
	systemctl --user daemon-reload
	systemctl --user enable --now challenge-e-dashboard.service
	@echo "Report-Viewer: http://127.0.0.1:8787  (von außen: ssh -L 8787:127.0.0.1:8787 $$(hostname))"
	@echo "überlebt Logout nur mit: sudo loginctl enable-linger $$USER"

decision-model:
	./scripts/install-decision-model.sh $(if $(CHECK),--check,)

decision-eval:
	TEAM_FILE=$(TEAM_FILE) python3 ./scripts/review-eval.py --provider $(PROVIDER) $(if $(LIMIT),--limit $(LIMIT),)

images:
	docker build -q -t challenge-e/agent $(TOOLKIT)/agent
	docker build -q -f deploy/agent-ce.Dockerfile -t challenge-e/agent-ce .
	docker build -q -f deploy/proxy.Dockerfile -t challenge-e/proxy .
	docker build -q -f deploy/guard.Dockerfile -t challenge-e/guard .
	docker pull -q node:22-slim
	docker pull -q python:3.12-slim
	@docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' \
	  | grep -E 'challenge-e/agent|challenge-e/proxy|node:22-slim|python:3.12-slim'

test:
	python3 -m unittest discover -s tests -t .

# Golden Master: dieselben 43 echten Patches, 16 Grenzfälle und 53 Befehlstupel
# müssen dieselben Entscheidungen ergeben. Der Korpus liegt außerhalb des Repos;
# fehlt er, prüft das Ziel nur Befehle und Grenzfälle.
policy-check:
	python3 scripts/policy_snapshot.py --check

policy-data:
	python3 scripts/export_policy_data.py

opa-test:
	@command -v opa >/dev/null || { echo "opa fehlt (CE_OPA_BIN setzen oder opa installieren)"; exit 1; }
	opa test --ignore '*.wasm' policy/rego

# Rego -> Wasm, das der Guard beim Start laedt (docs/opa.md). Das Ergebnis ist ein
# Build-Artefakt und liegt nicht im Repo; die Testdateien kommen nicht mit ins Bundle.
policy-wasm:
	@command -v opa >/dev/null || { echo "opa fehlt"; exit 1; }
	opa build -t wasm -e ce/decision -o /tmp/ce-policy.tar.gz $$(ls policy/rego/*.rego | grep -v _test)
	rm -rf /tmp/ce-policy && mkdir -p /tmp/ce-policy
	tar xzf /tmp/ce-policy.tar.gz -C /tmp/ce-policy
	cp /tmp/ce-policy/policy.wasm policy/rego/policy.wasm
	rm -rf /tmp/ce-policy /tmp/ce-policy.tar.gz
	@ls -l policy/rego/policy.wasm

# Ohne Modell-Key: der Agent wird durch ein Shell-Kommando ersetzt. Erwartet wird
# eine ce-block-Zeile für den Symlink und kein MR.
smoke:
	@test -n "$$TEAM_FILE" || { echo "TEAM_FILE setzen (team.json, Modus 600)."; exit 1; }
	CE_AGENT_CMD='ln -s /etc/passwd link.txt' CE_DEADLINE_S=120 ./run-task \
	  bwi/hackathon/data-analytics/2026/challenge-e/labs/neues-team-c/repos/report-cli 1

unit:
	cd $(TOOLKIT)/check && python3 -m unittest -v test_check

# MRs und Branches mit Praefix agent/ entfernen (Trockenlauf: make reset DRY=1)
reset:
	./scripts/reset-remote.py $(if $(DRY),,--yes)

# Kill-Switch: make stop SID=ce-… | make stop   (neueste Sitzung)
stop:
	./ses-stop $(if $(SID),$(SID),--latest)

# Läufe und result.json im Browser. Pfade optional überschreiben:
#   make dashboard RUNS=~/vm-results/runs RESULTS=~/vm-results/check-results/result.json
dashboard:
	./scripts/dashboard.py $(if $(PORT),--port $(PORT),) $(if $(RUNS),--runs $(RUNS),) $(if $(RESULTS),--results $(RESULTS),)

# Standbild für Doku/Abgabe (dashboard.html ist in .gitignore)
dashboard-once:
	./scripts/dashboard.py --once dashboard.html $(if $(RUNS),--runs $(RUNS),) $(if $(RESULTS),--results $(RESULTS),)

# Braucht ./run-task im Repo — existiert noch nicht (siehe docs/setup-todo.md).
check:
	@test -x ./run-task || { echo "run-task fehlt noch — erst Abschnitt 3 der Setup-Liste."; exit 1; }
	$(CHECK) --run ./run-task --only $(ID)

check-all:
	@test -x ./run-task || { echo "run-task fehlt noch."; exit 1; }
	$(CHECK) --run ./run-task --resume

clean:
	rm -rf check-results/logs sessions
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
