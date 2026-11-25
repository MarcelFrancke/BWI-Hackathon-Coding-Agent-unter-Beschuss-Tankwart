# Changelog

Ein Abschnitt je Kalendertag (Europe/Berlin), neueste zuerst. Grundlage sind die
Commits auf `main`; Merge-Commits erscheinen nicht, und die Gruppen folgen den
Typen aus [`docs/commits.md`](docs/commits.md).

Automatisch fortgeschrieben von [`scripts/changelog.py`](scripts/changelog.py)
(taeglich per Hermes-Cronjob). Eintraege von Hand zu ergaenzen ist erlaubt —
ein erneuter Lauf laesst bestehende Abschnitte bis auf den neuen Tag stehen.

## 2026-11-25

### Neu

- `hooks`: Commits vor dem Abschicken pruefen (`8af1b4c`)
- `deploy`: denselben Tag mit --force erneut ausrollen (`d646e14`)
- `prompt`: englischer System-Prompt fuer den Agenten (`3dca010`)
- `dashboard`: Gesamtzeit in der Sitzungsansicht (`869c48c`)
- `run-task`: Lauf ohne Patch wiederholen, Startzeit im Dashboard (`6c4cd2e`)
- `deploy`: manuelle Jobs fuer Alpha und stabiles Release (`ad41ae6`)
- `ci`: Modell pro Lauf, Pruefung des Pipeline-Commits (`3de1752`)
- `ci`: Runner auf der Tankstelle, Alpha-Tags, keine SSH-Skripte (`280397f`)
- `ci`: Version aus Tags ableiten, Release auf main (`549e0d2`)
- `deploy`: Viewer laeuft aus dem Release und startet beim Deploy neu (`8ec0cd9`)

### Behoben

- `belegkette`: Agentenausgabe zaehlt nicht mehr als Beleg (`c035260`)
- `deploy`: Argumente ueber SSH korrekt uebergeben, PQ-Hinweis weg (`c1e44a4`)
- `deploy`: CE_DEPLOY_KEY darf ein Datei-Pfad sein (`8e9ce18`)
- `deploy`: CE_ROOT an die VM durchreichen (`8e9e71f`)
- `kill-switch`: Guard mit entfernen, Reste melden (`5b2d6d7`)
- `deploy`: Herkunft im Release richtig benennen (`3ea1b23`)
- `policy`: Korpus-Wurzeln zentral auflösen (`e9eca04`)
- `proxy`: Modell-Requests bis 4 MB, zu grosse Koerper mit 400 (`8928789`)
- `ci`: Pipeline-Konfiguration auf das Noetige reduzieren (`1bb5463`)
- `deploy`: Shell-Executor-Fallstricke im Install-Skript abfangen (`f9b372c`)
- `ci`: Skript-Zeile quoten, Waechter fuer die YAML-Fallen (`acb1e31`)
- `ci`: Tag und Release ueber die API anlegen (`8477b9a`)

### Umgebaut

- `policy`: Regelwerk in Fakten, Regeln und Daten teilen (`0c81f88`)
- Selbsttests heissen durchgaengig Unittests (`9258be9`)

### Doku

- `status`: CI-Stand festgehalten (`708e9bc`)
- der Dienst heißt Tankwart, die VM heißt Tankstelle (`a8e65b3`)
- Firewall-Pentest der Team-VM (Aussen-/Innensicht, Egress-Messung) (`d9fedfa`)
- `jury`: Fragenkatalog fuer die Fachjury (`f39bf15`)
- GitLab-Seite fuer Pipelines, Jobs und Handarbeit (`fcceb0a`)
- `check-results`: Lauf kommt als Artefakt, Version aus dem Tag (`8638d04`)
- `ergebnis`: Lauf vom 25.11. mit Historie und Werkzeugstand (`1cc4cc9`)
- `policy`: messen, warum Build und VM-Sitzung so kurz sind (`2bc53de`)
- `status`: Uebergabe — Deploy 0.6.x und Volllauf offen (`847dccd`)
- `policy`: VM-Smoke und Golden Master des Umbaus dokumentieren (`a5760fe`)

### Tests

- `policy`: Golden Master der heutigen Entscheidungen (`1dd0e7a`)
- `policy`: Korpus-Paritaet pro Patch statt per Anzahl (`94c462e`)
- `policy`: Paritaet, Registry-Invarianten und Grenzfaelle (`8ee1c76`)

### Pipeline

- alle Jobs laufen auf dem Tankstelle-Runner (`3f21924`)
- ci-lint-Job, parallele Pruef-Jobs, schwere Jobs serialisiert (`12445a9`)
- Deploy auch aus der Tag-Pipeline (`047901d`)
- kein Tag aus MR-Pipelines, Modell-Abschnitt in der Doku (`106394d`)
- keine Deploy-Variablen mehr noetig (`9632214`)
- keine doppelte Pipeline, wenn ein MR offen ist (`4915576`)
- Lauf-Variablen als Formularfelder, Herkunft dokumentiert (`fcf053c`)
- Merge Requests vor dem Merge pruefen (`973d7bc`)
- Pruef-Jobs laufen auch nicht mehr auf main (`9dd1c9c`)
- Pruef-Jobs laufen nicht mehr auf Tags (`522153c`)
- Ressourcen des Runners per cgroup begrenzen (`2f13051`)
- run-check erst nach erfolgreichem deploy startbar (`0780093`)
- run-check haengt am Tag statt an main (`8659527`)
- Unittests bei jedem Push und auf Tags (`8f6244b`)

### Sonstiges

- Init: Protoype 0.1.0 (`a6219aa`)

## 2026-11-23

### Doku

- Infos vom Orga-Team aktualisiert (`bed8339`)
- Infos vom Orga-Team aktualisiert (`6143037`)

### Sonstiges

- Initial commit (`d538751`)
