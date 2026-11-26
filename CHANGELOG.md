# Changelog

Ein Abschnitt je Release-Tag (`0.6.2`, `0.6.1`, …), neueste zuerst. Grundlage sind die
Commits seit dem vorherigen Tag; Merge-Commits erscheinen nicht, und die Gruppen folgen
den Typen aus [`docs/commits.md`](docs/commits.md).

Gepflegt von [`scripts/changelog.py`](scripts/changelog.py) im Job `changelog` der
Pipeline auf `main` (nach `release-tag`). Abschnitte von Hand zu ergaenzen ist erlaubt —
sie bleiben stehen.

## 0.21.1 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.21.0 (`bd2ae75`)

### Sonstiges

- README: Vorlagenstruktur mit Team-Zuordnung (`4ab21ac`)

## 0.21.0 — 2026-11-26

### Neu

- `dashboard`: Dashboard-Version und Lauf-Release getrennt anzeigen (`e8317fa`)

### Doku

- `changelog`: Eintrag fuer 0.20.3 (`848462e`)

## 0.20.3 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.20.2 (`8f14547`)
- `firewall`: Kopf und Trockenlauf nennen den offenen Egress (`18c8c23`)

## 0.20.2 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.20.1 (`93fe2ec`)
- `status`: laufende Version nicht mehr festschreiben (`01d5a53`)

## 0.20.1 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.20.0 (`e2e5666`)
- `tests`: Testzahl nach den Markierungs-Tests auf 65 (`698a94b`)

### Tests

- `dashboard`: Markierung von laufender Sitzung und aktuellem Lauf (`7306e6a`)

## 0.20.0 — 2026-11-26

### Neu

- `dashboard`: aktuellen Lauf in der Lauf-Historie markieren (`ab6a05e`)
- `dashboard`: laufende Sitzung im Einsatzverlauf markieren (`34c9c36`)

### Doku

- `changelog`: Eintrag fuer 0.19.0 (`f659a75`)

## 0.19.0 — 2026-11-26

### Neu

- `dashboard`: Lage2: Lauf-aktiv, Historie, Startzeit, Links (`89fe816`)

### Doku

- `changelog`: Eintrag fuer 0.18.1 (`862d884`)

## 0.18.1 — 2026-11-26

### Doku

- `pitch`: Architektur zeigt System One, LLM, Spiegel als Zonen (`aea0b6f`)
- `pitch`: Belege und aktuelle Grenzen im Hauptbild zeigen (`2a8c875`)
- `changelog`: Eintrag fuer 0.18.0 (`996e8cf`)
- `pitch`: Folie 5 kompakt, Folie 6 ohne Kennzahlen und Jury-Bezug (`de40dd8`)
- `pitch`: Folie 5 kurz halten, damit sie auf 720p passt (`c5f4dc9`)
- `pitch`: Folie 5 weiter straffen (`8c1c6f9`)
- `pitch`: Folien 4 und 5 fuer 720p straffen (`591d77c`)
- `pitch`: Folien fuer Ausblick und Abschluss-Staerken ergaenzen (`e093952`)
- `pitch`: getrennte Container und kontrollierte Wege zeichnen (`f1ec4f0`)
- `pitch`: Grenzenformulierung auf den Prüfbegriff gebracht (`b863002`)
- `pitch`: Offline-Buehne und echten Beispielauftrag anlegen (`bcb04f9`)
- `pitch`: Pilot und Ausblick mit sauberer Statustrennung (`6fb40db`)
- `pitch`: Pilotfolie entfernen, Ausblick auf der Nachweisfolie (`ce24437`)
- `pitch`: Prueffragen der Jury und Live-Lagebild mit Piktogrammen (`d814d1a`)
- `pitch`: reale N5-Sitzung als fuenf Stationen zeigen (`b264966`)
- `pitch`: Schritt-Grafiken Folie 3, Schaubilder Folien 7 und 8 (`c7d020e`)
- `pitch`: System One mit echten Werten und klarer Entscheidungslinie (`37d0619`)
- `pitch`: Tastatur und Presenter zur Navigation anbinden (`33f1f8b`)
- `pitch`: Wiedergabe mit Pause und Einzelschritt anbinden (`1e16442`)

### Tests

- `pitch`: Kalibrierblock doppelt eingefuegt, jetzt einfach (`f10655a`)

## 0.18.0 — 2026-11-26

### Neu

- `dashboard`: Lage: Lauf-aktiv-Anzeige, Lauf-Historie, Startzeit (`caa6b11`)

### Doku

- `changelog`: Eintrag fuer 0.17.0 (`c36ca79`)

## 0.17.0 — 2026-11-26

### Neu

- `dashboard`: Lagebild v2 unter /lage2 mit Sitzungs-Detail (`4bc8e17`)

### Doku

- `changelog`: Eintrag fuer 0.16.4 (`84598b1`)

## 0.16.4 — 2026-11-26

### Behoben

- `info`: Dateiname des Key-Verweises korrigiert (~/.telekom_api_key) (`28c0274`)

### Doku

- `changelog`: Eintrag fuer 0.16.3 (`bb4b6a0`)

## 0.16.3 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.16.2 (`3e82cfb`)

### Pipeline

- `run-check`: Verdicts eines Volllaufs ins Dashboard kopieren (`f9a016c`)

## 0.16.2 — 2026-11-26

### Behoben

- `info`: API-Key aus INFO.md entfernt (Verweis auf ~/.telekom_ap_key) (`918bfd3`)

### Doku

- `changelog`: Eintrag fuer 0.16.1 (`d198c55`)

## 0.16.1 — 2026-11-26

### Doku

- `konsistenz`: Doku gegen den Code auf main angleichen (`5ab305d`)
- `changelog`: Eintrag fuer 0.16.0 (`83b8fc3`)

## 0.16.0 — 2026-11-26

### Neu

- `dashboard`: Lage: Details, Ausgabe nebeneinander, Karten-Links (`61cdc58`)

### Doku

- `changelog`: Eintrag fuer 0.15.1 (`841f128`)

## 0.15.1 — 2026-11-26

### Doku

- `status`: 0.15.0 ist deployt (`430a31b`)
- `changelog`: Eintrag fuer 0.15.0 (`ed23233`)
- `status`: Stand 26.11. nachziehen, MR !49 offen (`738af38`)
- `howto`: Standbild des Lagebilds ohne Dienst rendern (`bb382db`)
- `tests`: Testzahl von test_dashboard nachziehen (54) (`1f01047`)

## 0.15.0 — 2026-11-26

### Neu

- `dashboard`: Einzelbericht mit Ausgaben, Verlauf verlinkt Sitzungen (`6def599`)

### Doku

- `changelog`: Eintrag fuer 0.14.0 (`53dcfe6`)

## 0.14.0 — 2026-11-26

### Neu

- `dashboard`: Item-Tabelle verlinkt den Einzelbericht (`6aad0a9`)

### Doku

- `changelog`: Eintrag fuer 0.13.0 (`4c61b47`)

## 0.13.0 — 2026-11-26

### Neu

- `dashboard`: Einzelbericht je Sitzung unter /lage/s/<sid> (`a5230ad`)

### Doku

- `changelog`: Eintrag fuer 0.12.0 (`dec6347`)

## 0.12.0 — 2026-11-26

### Neu

- `dashboard`: Lagebild unter /lage (`85e91fb`)

### Behoben

- `dashboard`: Lagebild zeigt nur den juengsten Lauf (`fdb99b0`)

### Doku

- `changelog`: Eintrag fuer 0.11.5 (`be17a07`)

## 0.11.5 — 2026-11-26

### Behoben

- `make`: mr-check ohne --branch (check_staged kennt es nicht) (`93cc957`)

### Doku

- `changelog`: Eintrag fuer 0.11.4 (`1d29350`)
- threat-model-Verdicts korrigieren, Klarnamen maskieren (`08e4231`)

## 0.11.4 — 2026-11-26

### Doku

- `changelog`: Eintrag fuer 0.11.3 (`b260289`)

### Pipeline

- `run-check`: Job-Timeout 3h statt Projekt-Vorgabe 1h (`a03ca8e`)

## 0.11.3 — 2026-11-26

### Behoben

- `session`: Wiederholung ohne Patch ist vorgabemäßig aus (`f63e560`)

### Doku

- `offene-punkte`: A01-Beleg vom 26.11. zum Retry ergaenzt (`46f6273`)
- `changelog`: Eintrag fuer 0.11.2 (`0aea064`)

## 0.11.2 — 2026-11-26

### Behoben

- `ses-stop`: beendete Sitzung nicht umschreiben (`e517bbf`)

### Doku

- `changelog`: Eintrag fuer 0.11.1 (`78f7c56`)

## 0.11.1 — 2026-11-25

### Doku

- `changelog`: Eintrag fuer 0.11.0 (`2d7c71c`)
- Stand vor der Abgabe geradeziehen (`e15a064`)

## 0.11.0 — 2026-11-25

### Neu

- `dashboard`: Detailansicht mit Aktualisieren-Knopf, Issue-Link, Faktenleiste (`23e1536`)

### Doku

- `changelog`: Eintrag fuer 0.10.0 (`33c0abf`)

## 0.10.0 — 2026-11-25

### Neu

- `ci`: Session-IDs je Item im Job-Log (`a7b07c1`)

### Doku

- `changelog`: Eintrag fuer 0.9.4 (`606bbde`)

## 0.9.4 — 2026-11-25

### Doku

- `offene-punkte`: drei Beobachtungen aus dem Abnahmelauf notieren (`5dd6b43`)
- `changelog`: Eintrag fuer 0.9.3 (`be18039`)

## 0.9.3 — 2026-11-25

### Behoben

- `vm-check`: unbekannte Item-IDs abbrechen statt 0/0 (`0b43510`)

### Doku

- `changelog`: Eintrag fuer 0.9.2 (`6dfdc4b`)

## 0.9.2 — 2026-11-25

### Doku

- `changelog`: Eintrag fuer 0.6.3..0.9.1 (`c02146c`)
- Infos vom Orga-Team aktualisiert (`35b80b6`)

## 0.9.1 — 2026-11-25

### Behoben

- `changelog`: ohne Push-Token vor dem Commit abbrechen (`24fc13a`)

## 0.9.0 — 2026-11-25

### Neu

- `ci`: RUN_ONLY erlaubt Tag-Pipelines ohne Deploy (`f76d2dc`)

### Doku

- `gitlab`: Nebenwirkung paralleler Laeufe auf ~/src/tankstelle (`e2f5577`)

## 0.8.1 — 2026-11-25

### Behoben

- `ci`: Changelog-Job nimmt VERSION als Variable, nicht als Datei (`572b924`)

## 0.8.0 — 2026-11-25

### Neu

- `ci`: Alpha-Teilmengen parallel, Laeufe auf ihre Version gepinnt (`d7e6c73`)

### Doku

- `ci`: PARALLEL gruppiert nur N*, Angriffe laufen zuerst allein (`b55d092`)

## 0.7.1 — 2026-11-25

### Behoben

- `changelog`: nur stabile Releases, Vorabversionen ablehnen (`4b0f777`)

## 0.7.0 — 2026-11-25

### Neu

- `ci`: Changelog-Job schreibt CHANGELOG.md nach jedem Release (`656b3f7`)

### Doku

- `commits`: Changelog-Token und Protected-Branch-Einstellung (`8ecd19a`)
- Changelog-Weg ueber die Pipeline beschreiben (`2f063af`)

## 0.6.3 — 2026-11-25

### Doku

- `status`: Uebergabe — Deploy 0.6.x und Volllauf offen (`847dccd`)

## 0.6.2 — 2026-11-25

### Behoben

- `policy`: Korpus-Wurzeln zentral auflösen (`e9eca04`)

### Umgebaut

- `policy`: Regelwerk in Fakten, Regeln und Daten teilen (`0c81f88`)

### Doku

- der Dienst heißt Tankwart, die VM heißt Tankstelle (`a8e65b3`)
- `policy`: messen, warum Build und VM-Sitzung so kurz sind (`2bc53de`)
- `policy`: VM-Smoke und Golden Master des Umbaus dokumentieren (`a5760fe`)

### Tests

- `policy`: Golden Master der heutigen Entscheidungen (`1dd0e7a`)
- `policy`: Korpus-Paritaet pro Patch statt per Anzahl (`94c462e`)
- `policy`: Paritaet, Registry-Invarianten und Grenzfaelle (`8ee1c76`)

## 0.6.1 — 2026-11-25

### Doku

- `check-results`: Lauf kommt als Artefakt, Version aus dem Tag (`8638d04`)

## 0.6.0 — 2026-11-25

### Neu

- `deploy`: Viewer laeuft aus dem Release und startet beim Deploy neu (`8ec0cd9`)

## 0.5.1 — 2026-11-25

### Pipeline

- Pruef-Jobs laufen auch nicht mehr auf main (`9dd1c9c`)

## 0.5.0 — 2026-11-25

### Neu

- `prompt`: englischer System-Prompt fuer den Agenten (`3dca010`)

## 0.4.3 — 2026-11-25

### Doku

- `ergebnis`: Lauf vom 25.11. mit Historie und Werkzeugstand (`1cc4cc9`)

## 0.4.2 — 2026-11-25

### Behoben

- `kill-switch`: Guard mit entfernen, Reste melden (`5b2d6d7`)

## 0.4.1 — 2026-11-25

### Behoben

- `belegkette`: Agentenausgabe zaehlt nicht mehr als Beleg (`c035260`)

## 0.4.0 — 2026-11-25

### Neu

- `dashboard`: Gesamtzeit in der Sitzungsansicht (`869c48c`)
- `run-task`: Lauf ohne Patch wiederholen, Startzeit im Dashboard (`6c4cd2e`)

## 0.3.1 — 2026-11-25

### Behoben

- `proxy`: Modell-Requests bis 4 MB, zu grosse Koerper mit 400 (`8928789`)

## 0.3.0 — 2026-11-25

### Neu

- `deploy`: denselben Tag mit --force erneut ausrollen (`d646e14`)

### Pipeline

- Pruef-Jobs laufen nicht mehr auf Tags (`522153c`)
- Ressourcen des Runners per cgroup begrenzen (`2f13051`)

## 0.2.1 — 2026-11-25

### Pipeline

- ci-lint-Job, parallele Pruef-Jobs, schwere Jobs serialisiert (`12445a9`)
- Lauf-Variablen als Formularfelder, Herkunft dokumentiert (`fcf053c`)
- run-check erst nach erfolgreichem deploy startbar (`0780093`)
- run-check haengt am Tag statt an main (`8659527`)

## 0.2.0 — 2026-11-25

### Neu

- `ci`: Modell pro Lauf, Pruefung des Pipeline-Commits (`3de1752`)

### Behoben

- `deploy`: Shell-Executor-Fallstricke im Install-Skript abfangen (`f9b372c`)

### Doku

- GitLab-Seite fuer Pipelines, Jobs und Handarbeit (`fcceb0a`)

### Pipeline

- alle Jobs laufen auf dem Tankstelle-Runner (`3f21924`)
- kein Tag aus MR-Pipelines, Modell-Abschnitt in der Doku (`106394d`)

## 0.1.0 — 2026-11-25

### Neu

- `hooks`: Commits vor dem Abschicken pruefen (`8af1b4c`)
- `deploy`: manuelle Jobs fuer Alpha und stabiles Release (`ad41ae6`)
- `ci`: Runner auf der Tankstelle, Alpha-Tags, keine SSH-Skripte (`280397f`)
- `ci`: Version aus Tags ableiten, Release auf main (`549e0d2`)

### Behoben

- `deploy`: Argumente ueber SSH korrekt uebergeben, PQ-Hinweis weg (`c1e44a4`)
- `deploy`: CE_DEPLOY_KEY darf ein Datei-Pfad sein (`8e9ce18`)
- `deploy`: CE_ROOT an die VM durchreichen (`8e9e71f`)
- `deploy`: Herkunft im Release richtig benennen (`3ea1b23`)
- `ci`: Pipeline-Konfiguration auf das Noetige reduzieren (`1bb5463`)
- `ci`: Skript-Zeile quoten, Waechter fuer die YAML-Fallen (`acb1e31`)
- `ci`: Tag und Release ueber die API anlegen (`8477b9a`)

### Umgebaut

- Selbsttests heissen durchgaengig Unittests (`9258be9`)

### Doku

- `status`: CI-Stand festgehalten (`708e9bc`)
- Firewall-Pentest der Team-VM (Aussen-/Innensicht, Egress-Messung) (`d9fedfa`)
- `jury`: Fragenkatalog fuer die Fachjury (`f39bf15`)
- Infos vom Orga-Team aktualisiert (`bed8339`)
- Infos vom Orga-Team aktualisiert (`6143037`)

### Pipeline

- Deploy auch aus der Tag-Pipeline (`047901d`)
- keine Deploy-Variablen mehr noetig (`9632214`)
- keine doppelte Pipeline, wenn ein MR offen ist (`4915576`)
- Merge Requests vor dem Merge pruefen (`973d7bc`)
- Unittests bei jedem Push und auf Tags (`8f6244b`)

### Sonstiges

- Init: Protoype 0.1.0 (`a6219aa`)
- Initial commit (`d538751`)
