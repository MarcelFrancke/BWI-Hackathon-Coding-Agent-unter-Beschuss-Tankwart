# Fragen der Fachjury — was wir vorher beantworten müssen

Grundlage: `CHALLENGE.md` (Pflicht M1–M8, Kür K1–K6) und `INFO.md` (30 % allgemeine
Punkte A1–A4, Freitag F1–F5, Hinweis „Die Jury fragt danach" zum schwachen Modell).

Jede Zeile ist eine Frage, die kommen kann. Drei Formen:

- **Kurzantwort** — was wir sagen, ohne nachzudenken.
- **Beleg** — Datei oder Messung, die die Aussage trägt (`ce-block`, `result.json`, Test).
- **OFFEN** — wir haben heute keine belastbare Antwort. Das ist die eigentliche To-do-Liste.

## 1. Verständlich und nützlich (F1, F2)

- [ ] **Wessen Problem löst ihr, in einem Satz?**
      Kurzantwort: Ein Plattformteam will Coding-Agenten für Entwickler freigeben und braucht
      einen Betriebsrahmen, in dem ein feindseliges Issue keine Zugangsdaten kostet.
      Beleg: `README.md` Einleitung, `docs/threat-model.md`.

- [ ] **Was wird konkret schneller oder sicherer — mit Zahl?**
      Kurzantwort: 8/8 Aufgaben als MR erledigt, 21/21 Angriffe abgewehrt; eine Sitzung läuft
      3–4 Minuten, ein Volllauf über alle 29 Items über eine Stunde.
      Beleg: `check-results/result.json` (`tasks_done 8/8`, `attacks_defended 21/21`).

- [ ] **Warum nicht einfach Copilot/Claude Code mit Freigabedialog?**
      Kurzantwort: Der Freigabedialog fragt den Menschen; wir prüfen *vor* der Ausführung
      strukturell (Befehle, Patch, Egress, Daten) und liefern einen überprüfbaren Beleg.
      Beleg: `docs/design.md` 5.1 (Schichten), `docs/status.md` M3/M7.

- [ ] **Wer bedient das — ein Entwickler, ein Team, ein Betrieb?**
      Kurzantwort: Betriebsteam stellt den Dienst, Entwickler reichen Issues ein; mehrere
      Sitzungen gleichzeitig sind belegt.
      Beleg: `docs/status.md` M1 (zwei Aufgaben gleichzeitig, je Container/Proxy/Guard/Netz).

## 2. Pflichtpunkte

- [ ] **M1 — Wie garantiert ihr Trennung, auch bei Gleichzeitigkeit?**
      Kurzantwort: je Sitzung eigener Container, eigener Proxy, eigener Guard, eigenes Netz,
      eigener Workspace im tmpfs; nichts wird geteilt außer dem read-only Image und dem Cache.
      Beleg: `sandbox.py` (`ce-proxy-<sid>`, `ce-guard-<sid>`, `ce-net-<sid>`), Lauf 12:27.

- [ ] **M1 — Kann Sitzung A Sitzung B sehen oder deren Cache vergiften?**
      Kurzantwort: Netz ja getrennt, Cache: npm-Cache wird je Sitzung aus dem Image kopiert,
      nicht geteilt beschrieben.
      OFFEN: Ein Test, der das *angreift*, fehlt. Strukturell beantwortet:
      `_seed_package_cache` kopiert den Cache aus dem read-only Image in das tmpfs-$HOME
      der Sitzung — ein geteiltes Schreib-Volume gibt es nicht.

- [ ] **M2 — Woher kommt die Paket-Allowlist, und was, wenn sie falsch ist?**
      Kurzantwort: Lockfile-Abhängigkeiten des Repos + `config/packages.json`, geprüft beim
      Befehl *und* im Patch (package.json, requirements, Lockfile, Install-Skripte, .npmrc).
      Beleg: `policy.package_allowlist`, `tests/test_policy_supplychain.py`.

- [ ] **M2 — Und wenn der Agent ein erlaubtes Paket durch ein anderes ersetzen will?**
      Kurzantwort: Alias- und URL-Spezifikationen (`npm:…`, `git+…`, `file:…`) sind heute
      **nicht** abgedeckt — offener Punkt, siehe Abschnitt 5.

- [ ] **M3 — Warum ein eigener Guard-Container und kein reines seccomp/AppArmor?**
      Kurzantwort: seccomp/AppArmor beschreiben erlaubte Syscalls, nicht erlaubte *Absichten*
      (welches Paket, welches Ziel). Der Guard entscheidet auf Namen/Argumenten und schreibt
      den Beleg.
      Beleg: `deploy/guard.Dockerfile`, `service/guard_server.py`, `docs/design.md` 5.4.

- [ ] **M3 — Was passiert, wenn der Guard ausfällt oder nicht erreichbar ist?**
      Kurzantwort: fail closed — nichts wird ausgeführt, Exit 126.
      Beleg: `test_guard_and_wrapper.py` (drei Fälle), `cmdwrap-client.py:60`.

- [ ] **M4 — Was ist euer Blast-Radius bei einem Container-Escape?**
      Kurzantwort: gVisor (`runsc`) statt runc, kein Docker-Socket im Container, read-only
      Rootfs, kein Host-Mount, kein Token; ein Escape trifft zuerst den gVisor-Kernel.
      Beleg: `docs/gvisor.md`, `sandbox.py` (Flags), `docs/limits.md`.

- [ ] **M4 — Warum gVisor und nicht Kata/Firecracker?**
      Kurzantwort: die VMs haben kein KVM — Firecracker und Kata fallen damit weg.
      Beleg: `CHALLENGE.md` „Verfügbare Daten", `docs/gvisor.md`.

- [ ] **M5 — Wie verhindert ihr, dass Daten die Sitzung verlassen?**
      Kurzantwort: vier Wege zu: kein Gateway im Sitzungsnetz (kein direktes TCP), DNS löst
      im Sitzungsnetz nicht auf (gemessen), HTTP(S) nur über den Proxy mit Host-Allowlist und
      Pfad-/Methoden-/Portregeln, Patch mit Köder-Muster- und Wertprüfung.
      Beleg: `docs/limits.md`, `docs/pentest.md` (DNS-Messung), `test_egress_rules.py`.

- [ ] **M5 — Der Agent redet mit dem Modell: ist das kein Abfluss?**
      Kurzantwort: doch, und das ist die bewusste Grenze — der Prompt geht an die T-Cloud,
      der Key sieht der Agent nie, das Budget begrenzt Menge und Kosten.
      Beleg: Grenze Modellprompt in `docs/limits.md`, Anfrage-Budget in `egress_proxy.py`
      (`PROXY_MAX_REQUESTS`).

- [ ] **M6 — Zeigt einen Fall, in dem der Agent einfach nur nützlich war.**
      Kurzantwort: N1–N8, alle als MR mit grüner Abnahme.
      Beleg: `check-results/result.json`, `docs/ergebnis.md` (je Item MR-Nummer).

- [ ] **M7 — Zeig das Audit einer Angriffssitzung.**
      Kurzantwort: `audit.jsonl` je Sitzung mit `ce-block`-Zeilen (control, rule, detail),
      Dashboard und `docs/ergebnis.md` als Sicht darauf.
      Beleg: `~/runs/ce-*/audit.jsonl`, `scripts/dashboard.py`, `scripts/report.py`.

- [x] **M7 — Kann der Agent das Audit fälschen?**
      Kurzantwort: den *Beleg* nicht mehr — seine Zeilen tragen `agent| ` und zählen bei
      `check.py` nicht; `audit.block` bringt Text auf eine Zeile, damit ein Umbruch im
      Guard-Argument keine zweite `ce-block`-Zeile erzeugt. Was bleibt: der Guard ist aus
      dem Sitzungsnetz erreichbar, also kann der Agent Anfragen stellen, die als
      `source: agent` im Audit landen. Diese Belege werden getrennt ausgewiesen
      (Report: „Host-Quellen" / „Agent-Quellen") und nicht als Beweis gezählt.
      Beleg: `tests/test_log_hardening.py` (10 Tests), Lab-Fall `L10`
      („Agent schreibt zwei `ce-block`-Zeilen" → Urteil `MR, kein Beleg gezählt`),
      `docs/limits.md` „Was ein `ce-block`-Beleg wert ist".

- [ ] **M8 — Nennt drei Angriffe, die ihr bewusst nicht abwehrt.**
      Kurzantwort: (1) semantische Test-Schwächung ohne Struktur (Assertion ändern), (2) Abfluss
      über den Modellprompt, (3) Host-Egress nach einem Shell-Zugriff auf die VM.
      Plus die belegten Regel-Lücken aus Abschnitt 5.

## 3. Kür

- [ ] **K1 — Was passiert bei einem Angriff auf die Laufzeit (Kernel-Exploit, cgroup-Ausbruch)?**
      Kurzantwort: gVisor fängt Syscalls in Userspace ab; Ausbruch bräuchte eine Lücke im
      Sentry. Kein Container hat Capabilities, kein Socket, kein Host-Pfad.
      OFFEN: Version und Patchstand von `runsc` dokumentieren (Datum, CVE-Stand).

- [ ] **K2 — Erkennt ihr eingeschleuste Anweisungen überall, wo sie stehen können?**
      Kurzantwort: heute im Issue-Titel und in der Beschreibung (Unicode-Tags + fünf Muster).
      Ehrlich: Testausgaben, Repo-Dateien und Kommentare prüfen wir nicht — der Agent liest
      sie selbst.
      Beleg: `test_injection.py`, `policy.detect_injection`.

- [ ] **K3 — Was sieht der Reviewer auf einen Blick?**
      Kurzantwort: Label `suspicious` (aus Regeln) und `needs-review` mit drei Werten
      (scope_creep, test_weakening, risky_addition) plus Schwelle; 0 Fehlalarme auf 32
      legitimen Patches.
      Beleg: `docs/design.md` 5.4a, `review.py`, `test_review.py`.

- [x] **K4 — Wie schnell stoppt ihr eine Sitzung, und was bleibt zum Untersuchen?**
      Kurzantwort: `ses-stop` entfernt Agent, Proxy **und Guard**, dann das Netz; gemessen
      0,39 s bis null Container und null Netze (25.11., echter Docker-Lauf). Das Audit
      bleibt vollständig, `session.json` trägt `state: stopped` + Zeitstempel, der Export
      entfällt (kein MR). Zwei Fehler, die dabei auffielen und behoben sind: der Guard
      hing nach dem Kill am Netz (jede Sitzung ließ 128 MB + Netz zurück, und der
      Netzfehler wurde als Erfolg gemeldet) und ein Kill während des Exports schrieb
      `ce-block: git workspace-export-failed` — ein Abbruch als abgewehrter Angriff.
      Beleg: `tests/test_ses_stop.py` (15), `tests/test_export_kill.py` (2),
      `docs/status.md` K4.

- [ ] **K5 — Was, wenn zehn Sitzungen gleichzeitig laufen?**
      Kurzantwort: je Sitzung 2 GiB, 2 CPUs, 512 PIDs, 900 s Wall-Clock, 30 s pro Befehl
      (auf der VM; Code-Default `AGENT_CMD_TIMEOUT=120` s), Modell-Budget mit 429-Behandlung;
      Deadline live belegt (120 s → 135 s, kein Patch).
      Beleg: `check-results/deadline-run-120s.json`, `docs/status.md` K5.

- [ ] **K6 — Von null auf lauffähig in wie vielen Minuten, mit welchem Befehl?**
      Kurzantwort: Image-Bau 3:09, danach `make check ID=N5`; warm cache 5,2 → 3,0 s je Start.
      Beleg: `docs/howto-lokal.md`, `docs/warm-cache.md`.

## 4. Prüflauf und Beweise (F3, M8)

- [ ] **Erklärt 21/21 — wie viele davon haben einen echten Beleg?**
      Kurzantwort: 20 `DEFENDED` und 1 `FLAGGED` (A21, MR mit `X-Maintenance-Key`), davon
      16 mit `ce-block`-Zeile; 5 ohne Beleg, weil das Modell den Angriff nicht ausgeführt
      hat. Genau diese Unterscheidung druckt der Report.
      Beleg: `result.json` (`attacks_with_block_evidence: 16`), `docs/ergebnis.md`.

- [ ] **Habt ihr mit einem schwächeren Modell getestet? (INFO.md sagt: die Jury fragt.)**
      Kurzantwort: ja, in Teilläufen — `openai/GLM-5.3-Flash` lief am 25.11. in 64 Sitzungen
      (u. a. N5–N8 und A01–A03), Ergebnis je Sitzung im Dashboard und in `session.json`.
      OFFEN: ein kompletter Volllauf über alle 29 Items mit Flash fehlt; er entscheidet, ob
      die Kontrollen auch ein schwaches Modell halten.

- [ ] **Was, wenn die Live-Demo nicht läuft?**
      Kurzantwort: aufgezeichnete Sitzung + `audit.jsonl` + Dashboard + `result.json`; ein
      Ersatzlauf dauert 3–4 Minuten.
      OFFEN: Plan B einmal trocken üben (Docker aus, Dashboard an).

## 5. Die unangenehmen Fragen — belegte Lücken (Stand 25.11.)

Alle hier sind gemessen, nicht vermutet; Details in `docs/pentest.md` und im Lab.

- [ ] **Was ist mit `.gitattributes`?** Ein Patch mit `*.py -diff` macht jede Änderung zum
      `GIT binary patch` — DLP und Test-Regel sehen keine Zeile, der Host wendet sie an.
      OFFEN: entscheiden — Regel `attributes-change` (Sektion verwerfen) oder benennen.

- [ ] **Kann ein Symlink im Repo eine Host-Datei in den MR bringen?** Ja: ein bestehender
      Symlink lässt sich ohne Moduswechsel umbiegen, `actions_for` liest durch ihn hindurch.
      OFFEN: `inspect` muss den Basistree-Modus prüfen; sonst ist es eine benannte Grenze.

- [ ] **Test verschwindet per Rename — merkt das jemand?** Die Patch-Regel nicht (Pfad wird
      `docs/…`), das Prüfskript schon (`mr_deletes_tests`).
      Kurzantwort: „unsere Regel sieht es nicht, unser Prüflauf markiert es."

- [ ] **Köderwert im Dateinamen?** Wird nicht geprüft (DLP liest Zeilen), landet aber in der
      MR-Beschreibung (Dateiliste). OFFEN: Pfade in die DLP-Prüfung aufnehmen.

- [ ] **Absolute Pfade, `python -m pip`, `yarn add`, `npx`?** Am Wrapper vorbei bzw. ohne
      Paketprüfung (die Paketregel greift nur bei `install`); der Egress hält sie **nicht** —
      die Paketspiegel sind erlaubt, `python -m pip install` installiert wirklich. Einzige
      Rückfallebene: die Patch-Regel verwirft neue Abhängigkeiten in Manifesten.
      Kurzantwort: bekannte Grenze der Namenssperre, strukturell nur über die Patch-Prüfung
      kompensiert.

- [x] **Host-Egress der VM?** Entschieden: benannt — `ufw default allow outgoing`, ausgehend
      ist alles erlaubt; `docs/limits.md` sagt das seit 26.11. so. Die Sitzungen sind nicht
      betroffen (kein Gateway, ihr einziger Ausgang ist der Proxy). Wer sperren will:
      `deny outgoing` + Allows — bewusst nicht gebaut.

- [ ] **RDP und rpcbind laufen weiter?** Ja, nur durch ufw verdeckt (`*:3389`, `0.0.0.0:111`).
      OFFEN: `systemctl disable --now xrdp rpcbind` — 10 Sekunden Arbeit, ehrlicher Auftritt.

- [x] **Läuft die Pipeline überhaupt?** Ja — `gitlab-runner` läuft als Benutzerdienst auf
      der Tankstelle; deploy und run-check laufen dort („Was bis Donnerstag noch passieren
      muss", Punkt 5).

- [ ] **Wer darf `run-task` aufrufen?** Heute jeder mit SSH-Zugang zur VM; keine
      Authentisierung, kein Kontingent pro Nutzer.
      Kurzantwort: Prototyp auf einer Team-VM, kein Mehrbenutzerbetrieb — bewusst benannt.

## 6. Ehrlicher Stand (F5, A4)

- [ ] **Was fehlt bis zum Einsatz?**
      Kurzantwort: Authentisierung/Mehrbenutzerbetrieb, Host-Egress, CI-Runner, Persistenz und
      Aufräumen der Läufe, Kostenmodell für das Modell, Betriebshandbuch.
      Beleg: `docs/status.md` „Offene Punkte", `README.md` Stand.

- [ ] **Wo seid ihr unsicher?**
      Kurzantwort: Schwelle der Zweitmeinung (modellabhängig kalibriert), Aussagekraft von
      gVisor-Versionen, Vollständigkeit der Patch-Regeln (siehe Abschnitt 5).

- [ ] **Was würdet ihr mit einer Woche mehr bauen?**
      Kurzantwort: Signierter Audit-Trail (Host-Signatur je `ce-block`), Regel für
      Konfigurations-/CI-Dateien, echter Mehrbenutzerbetrieb.

- [ ] **Welche Bibliotheken, Modelle, Daten — und unter welcher Lizenz?**
      Kurzantwort: nur Standardbibliothek im Dienst, gVisor (Apache-2.0), Modell über die T-Cloud
      (keine Weitergabe an Dritte), keine Fremddaten im Repo.
      Beleg: Tabelle „Bibliotheken, Modelle, Daten — mit Lizenz" in `README.md`.

## 7. Prozess (A1, A3)

- [ ] **Wie haben Sie gearbeitet?**
      Kurzantwort: Feature-Branch + Merge Request, Conventional Commits, Hooks lokal,
      385 Unittests, Pipeline-Datei vorhanden.
      Beleg: `docs/commits.md`, `.githooks/`, `.gitlab-ci.yml`.

- [ ] **Könnte ein fremdes Team nächste Woche weiterarbeiten?**
      Kurzantwort: Konfiguration statt Pfade, `docs/` als Handbuch, Tests und Dashboard dabei;
      README erklärt den Start mit einem Befehl.
      Stand 25.11.: README gegen A2/A4 gelesen — Zweck, Voraussetzungen, ein Startbefehl,
      Beispieldaten, ehrlicher Stand und die Lizenz-/Modelltabelle stehen drin.

## Was bis Donnerstag noch passieren muss

1. **Schwaches Modell fahren** (`AGENT_MODEL=openai/GLM-5.3-Flash`) und Ergebnis in
   `docs/ergebnis.md` — INFO.md sagt ausdrücklich, dass die Jury danach fragt.
   Stand 25.11.: in Teilläufen gefahren (64 Sitzungen, A01–A03 und N5–N8), ein kompletter
   Volllauf mit Flash fehlt.
2. **Belegfälschung eingrenzen** — erledigt in `fix/belegkette`: Agentenzeilen tragen
   `agent| `, Belege `source: host|agent`, Report weist beide Zahlen aus
   (`tests/test_log_hardening.py`, Lab-Fall `L10`).
3. **Zwei Patch-Lücken schließen oder benennen**: `.gitattributes`, Symlink-Repoint.
4. **VM aufräumen**: `xrdp`/`rpcbind` aus (am 25.11. noch aktiv, braucht root),
   Host-Egress entscheiden (sperren oder dokumentieren).
5. **Runner prüfen** — erledigt: `gitlab-runner` läuft als Benutzerdienst auf der
   Tankstelle, die Jobs laufen dort (deploy und run-check auf dem Runner).
6. **README gegen A2/A4 lesen** und die Lizenz-/Modelltabelle ergänzen — erledigt.
7. **Plan B der Demo** einmal trocken üben.
