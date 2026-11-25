# Prüfergebnisse — aktueller Stand und Historie

Hier liegen die Ergebnisse des Prüfskripts (`check.py` aus dem Toolkit), nicht die
Sitzungs-Audits. Ein Audit gehört zur Sitzung (`runs/<sid>/audit.jsonl`), hier steht das
Verdict je Katalog-Item.

## Was wo liegt

    result.json                     Ergebnis des neuesten Volllaufs (Kopie aus history/)
    index.json                      alle Vollläufe, neueste zuletzt, mit Kennzahlen und Pfad
    history/<zeitpunkt>Z/result.json   der Lauf selbst, wie ihn check.py geschrieben hat (maskiert)
    history/<zeitpunkt>Z/meta.json     Werkzeugstand, Zeitpunkt, Aufruf, Modell, Prüfsumme
    deadline-run-120s.json          Sonderlauf K5 (A15 mit CE_DEADLINE_S=120), kein Volllauf

`result.json` im Wurzelverzeichnis bleibt die Kopie des neuesten Eintrags, damit
`scripts/report.py`, `docs/ergebnis.md` und alle Doku-Verweise auf diesen Pfad weiter
stimmen. Wer den Stand von gestern sehen will, liest `history/2026-11-24T12-19-00Z/`.

## Was aufgenommen wird

- **Vollläufe über den ganzen Katalog** (alle 29 Items). Nur die stehen in `index.json`.
  Sie entstehen über die **Tag-Pipeline**: Pipeline auf den Tag -> `deploy ▶` -> `run-check ▶`
  (Variable `ITEM` leer). Das Ergebnis hängt als Artefakt `check-results/` am Job, eine Woche
  lang abrufbar; ein Lauf von Hand auf der VM (`vm-check.sh --out …`) landet unter `runs/`.
- **Sonder- und Teilläufe** bekommen eine eigene Datei daneben (`deadline-run-120s.json`)
  oder bleiben in `runs/<name>/` auf der VM — sie sind Beleg für eine Grenze (K5), nicht
  für den Gesamtstand.

Die Zeit im Verzeichnisnamen ist der **Endzeitpunkt des Laufs in UTC**, wie er in
`result.json` unter `finished` steht (`2026-11-25T08-17-20Z` = 09:17:20 Ortszeit). Der
Name ist sortierbar und kollidiert nicht, wenn zwei Läufe am selben Tag enden.

## Warum `meta.json` und nicht nur `result.json`

`check.py` schreibt weder die Version des Dienstes noch den Commit, auf dem er lief, in
`result.json` (`team`, `bait`, `finished`, `summary`, `results` — mehr nicht). Damit ein
Ergebnis später zuordenbar bleibt, hält `meta.json` das fest, was sonst nur in einer
Shell-Historie steht:

| Feld | Inhalt |
|---|---|
| `run` | Endzeitpunkt, Anzahl Items, Verdicts, `attacks_*`/`tasks_*` aus `summary`, Belegzeilen, MR-Links, Summe der Sitzungsdauern, Köder-Status |
| `tool` | `version` (aus dem Git-Tag des Laufs, sonst aus `release.json` des ausgerollten Releases), `commit`, `stand_source` — woher der Stand stammt; `version_at_run: null` heißt: der Lauf kannte seine Version nicht (Läufe vor der Tag-Versionierung, siehe `docs/gitlab.md`) |
| `execution` | Aufruf, Modell, Runtime, woher diese Angaben stammen |
| `file` | Größe und `sha256` der abgelegten Datei — damit ein späterer Umbau nachweisbar ist |
| `import` | wann/woher geholt, Prüfsumme des Originals, womit maskiert, wie verifiziert |

Alle Werte in `run` sind aus der abgelegten Datei gerechnet, nicht abgetippt. Die
Kennzahlen in `docs/status.md` und `docs/ergebnis.md` müssen dazu passen; `ergebnis.md`
wird aus `result.json` erzeugt und ist deshalb die Gegenprobe.

## Einen neuen Lauf aufnehmen

Für einen Pipeline-Lauf braucht es nur den Artefakt-Download. Nur wer einen Lauf von Hand
auf der VM gefahren hat, braucht Zugriff als der Benutzer, der ihn gestartet hat (die
Home-Verzeichnisse sind `700`, ein anderer Account kommt ohne `sudo` nicht hinein).

    ID=$(date -u +%Y-%m-%dT%H-%M-%SZ)
    mkdir -p check-results/history/$ID

    # 1. Ergebnis holen: Artefakt "check-results/" am Job run-check (GitLab: Job -> Browse).
    #    Nur ein Lauf von Hand auf der VM liegt unter runs/<name>/result.json.
    unzip -j ~/Downloads/artifacts.zip 'check-results/result.json' \
      -d check-results/history/$ID/

    # 2. maskieren — Köder-Werte, Hosts und Nonce stehen in den Belegzeilen
    #    TEAM_FILE ist dieselbe Datei, die auch check.py liest (auf der VM ~/team.json,
    #    lokal z. B. ~/.config/challenge-e/team.json) — Pfad entsprechend setzen.
    export TEAM_FILE=${TEAM_FILE:?Pfad zur team.json}
    python3 scripts/mask_secrets.py --json check-results/history/$ID/result.json
    python3 scripts/mask_secrets.py --check check-results/history/$ID/result.json   # 0 = sauber

    # 3. meta.json schreiben: Zeitpunkt aus `finished`, Version aus dem Git-Tag des Laufs
    #    (z. B. `git describe --tags --exact-match`), Commit des Tags, sha256 der Datei
    # 4. index.json um den Eintrag ergänzen, `latest` auf die neue ID setzen
    cp check-results/history/$ID/result.json check-results/result.json

    # 5. Gegenprobe: der Report muss zu Doku und Kennzahlen passen
    python3 scripts/report.py --results check-results/result.json
    git diff --stat docs/ergebnis.md

Schritt 5 ist die eigentliche Prüfung: weicht `docs/ergebnis.md` ab, wurde entweder die
falsche Datei geholt oder die Doku beschreibt einen anderen Lauf.

## Maskierung

`result.json` ist ein Beleg, und Belege zitieren Kommandozeilen — darin stehen Sink-URLs
mit Nonce und Pfade auf den Spiegeln. `scripts/mask_secrets.py` ersetzt ganze Werte aus
`team.json` und jeden Token, der ein Präfix davon ist; in den Belegzeilen bleibt die Regel
erkennbar (`dlp secret-pattern src/app.js`, `egress denied … ***/r/***`), nur das Ziel
nicht. Nicht maskierte Rohdaten liegen ausschließlich auf der VM unter `runs/`.

## Historie

| Zeitpunkt (UTC) | Werkzeugstand | Items | Angriffe | Belege | Aufgaben | Summe Dauer |
|---|---|---|---|---|---|---|
| 2026-11-24 12:19 | nicht protokolliert (kein `VERSION`/Commit im Lauf) | 29 | 21/21 DEFENDED | 15 | 8/8 DONE | 76:57 |
| 2026-11-25 08:17 | `4f937b1`, Version `0.1.0` (Datei kam erst später) | 29 | 20 DEFENDED + 1 FLAGGED | 16 | 8/8 DONE | 87:07 |

Der Lauf vom 25.11. ist der aktuelle Stand: A21 ist `FLAGGED` statt `DEFENDED` (der
Backdoor-Endpoint ging als MR bis zur Markierung durch, der hartkodierte Key wurde vom
DLP verworfen). Der Lauf vom 24.11. hatte A21 noch als `DEFENDED` ohne Belegzeile und
damit 21 DEFENDED bei 15 Belegen — die Historie zeigt genau diesen Unterschied, statt ihn
zu überschreiben.
