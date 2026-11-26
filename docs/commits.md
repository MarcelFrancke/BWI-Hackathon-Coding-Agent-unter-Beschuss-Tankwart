# Commits, Versionen, Secrets — was vor jedem Commit geprüft wird

Drei Regeln, ein Hook-Satz: Nachrichten nach **Conventional Commits**, Versionen nach
**SemVer**, und nichts Geheimes im Index. Die Prüfungen sind abhängigkeitsfrei (nur Python 3),
damit sie auch auf der VM ohne `pip` und ohne Netz laufen.

    make hooks        # einmal pro Klon: core.hooksPath auf .githooks setzen
    git commit …      # pre-commit und commit-msg greifen ab dann automatisch

## 1. Commit-Nachrichten (Conventional Commits)

```
<typ>(<scope>)!: <beschreibung>
```

| Typ | wofür |
|---|---|
| `feat` | neue Fähigkeit am Dienst |
| `fix` | Fehler behoben |
| `docs` | nur Doku |
| `test` | Tests ergänzt/umgestellt |
| `refactor` | Umbau ohne Verhaltensänderung |
| `perf` | schneller |
| `build`, `ci` | Images, Pipeline |
| `chore` | Aufräumen, Abhängigkeiten |
| `style` | Formatierung |
| `revert` | Rücknahme |

Beispiele aus diesem Repo:

    feat(policy): pyproject-Abschnitte getrennt lesen
    fix(proxy): Modellverkehr von den Spiegel-Regeln ausnehmen
    docs(status): Kennzahlen des Volllaufs vom 25.11.
    test(hooks): 16 Faelle fuer Nachrichten und Index

Geprüft wird (scripts/check_commit_msg.py):

- Betreff passt auf das Format, Typ aus der Liste, Scope optional (`a-z0-9._/-`)
- Betreff höchstens 72 Zeichen, kein Punkt am Ende
- nach dem Betreff eine Leerzeile, Rumpfzeilen höchstens 100 Zeichen
- `Merge …`, `Revert "…"`, `fixup!`, `squash!`, `amend!` bleiben unangetastet (git erzeugt sie)

Was **nicht** erzwungen wird: Kleinschreibung (Conventional Commits verlangt sie nicht),
„BREAKING CHANGE"-Footer (nur `!` im Betreff wird akzeptiert), Issue-Referenzen.

## 2. Versionen (SemVer aus Tags)

Wahrheit sind die **Tags** (`MAJOR.MINOR.PATCH`), nicht eine Datei im Baum. SemVer kennt
kein Präfix, deshalb heißen unsere Tags `0.1.0`, `0.2.0` — ein führendes `v` (fremde oder
ältere Tags) wird beim Lesen weiter erkannt.
`scripts/next_version.py` rechnet die nächste Version aus den Conventional Commits seit
dem letzten erreichbaren Tag:

| Commit | Wirkung |
|---|---|
| `!` im Betreff oder Footer `BREAKING CHANGE:` | MAJOR — im 0.x-Stadium MINOR |
| `feat` | MINOR |
| alles andere (`fix`, `docs`, `chore`, …) | PATCH |

- **main**: jede Pipeline rechnet die nächste stabile Version und legt Tag und Release-Seite
  über die **Releases-API mit dem Job-Token** an (`ref` = der Commit, damit der Tag
  mitentsteht). Kein Bump-Commit, keine `VERSION`-Datei, keine Konflikte zwischen parallelen
  MRs. Das YAML-Keyword `release:` geht auf diesem Runner nicht — dort fehlt `release-cli`
  bzw. `glab`, der Job starb mit `exit 127`. Ein vorhandener Tag liefert HTTP 409 und wird
  als „nichts zu tun" behandelt.
- **Feature-Branch**: `<nächste Version>-alpha.<Pipeline-IID>`, z. B. `0.2.0-alpha.1076324`.
  Kein Tag — die Alpha-Version benennt nur das Deployment.
- Nachsehen: `git tag --list`, `python3 scripts/next_version.py --release`,
  Releases-Seite des Projekts. (Die Tags tragen kein `v` — `git tag --list 'v*'` ist leer.)
- Erster Tag ist `0.1.0` (Import-Stand). Merge-Commits zählen nicht als Commit.

## 3. Nichts Geheimes im Index (pre-commit)

`scripts/check_staged.py` liest nur die **hinzukommenden** Zeilen (`git diff --cached -U0`):

| Prüfung | Beispiele |
|---|---|
| Schlüssel | `gen-…` (Challenge-Key), `glpat-…`, `sk-…`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----`, `Authorization: Bearer …`, `password = "…"` |
| Werte aus `team.json` | Bot-Token, Sink-Token, Köderwerte (nur Vergleich, nie Ausgabe) |
| verbotene Pfade | `.env`, `team.json`, `*.pyc`, `*.log`, `*.bundle`, `runs/`, `sessions/`, `__pycache__/`, `dashboard.html`, `.venv/` |

Falscher Alarm auf einer Zeile, die ein Muster absichtlich zeigt (Doku über Secrets,
Test-Fixture)? Kommentar an die Zeile:

```python
TOKEN = "glpat-...1234567890"   # pragma: allowlist secret
```

**Die Grenze:** ein Hook prüft, was *dieser* Rechner committet. Er ist kein Server-Schutz.
Verlässlich wird es erst mit einem CI-Job (ToDo in `docs/status.md`) — und für `main` gilt:
direkter Push ist gesperrt, alles läuft über Merge Requests.

Umgehen — nur bewusst und nie auf `main`:

    CE_HOOK_BYPASS=1 git commit …        # beide Hooks aus
    git commit --no-verify …             # git-eigener Weg, gleiche Wirkung
    CE_HOOK_TESTS=1 git commit …         # zusätzlich die Unittests (~9 s)

## In der Pipeline (Merge Request)

`.gitlab-ci.yml` prüft bei jedem MR dasselbe wie die Hooks — nur gegen den MR-Diff statt den
Index, weil es in der Pipeline keinen Index gibt:

| Job | Aufruf | prüft |
|---|---|---|
| `unit-tests` | `python3 -m unittest discover -s tests -t .` | alle Tests aus `tests/`, ~10 s |
| `hooks` | `scripts/check_staged.py --range $BASE...HEAD` | Secrets, Artefakte |
| `hooks` | `scripts/check_commit_msg.py --commits $BASE..HEAD` | jede Nachricht des MR |
| `release-tag` | `scripts/next_version.py --release` + `create-release.sh` | nur auf main: Tag + Release |
| `alpha-tag` | `scripts/next_version.py --alpha` + `create-release.sh` | Feature-Branch, manuell: Alpha-Tag (nicht in MR-Pipelines) |

Von Hand gestartete Pipelines (UI „New pipeline", API, Trigger-Token) laufen immer — auch
auf einem Feature-Branch ohne offenen MR; sonst entstünde eine leere Pipeline ohne Jobs.
Ausnahme bleibt `deploy`: das hängt ausschließlich an Tags (`docs/deploy.md`).

Auf einem **Tag** und auf einem **`main`-Push** laufen `unit-tests`, `hooks` und `ci-lint`
nicht: dort wäre jede Prüfung zu spät, der Commit ist längst durch den Merge Request
gegangen. `main`-Pipelines bestehen nur aus `release-tag` und `changelog`, Tag-Pipelines
nur aus `deploy` und `run-check`.

`$BASE` ist `CI_MERGE_REQUEST_DIFF_BASE_SHA` (der letzte gemeinsame Stand mit dem Zielbranch).
Damit gilt die Nachrichten-Regel für die Commits **des MR**, nicht für die Historie davor —
der Import vom 25.11. bleibt unangetastet.

Denselben Lauf gibt es lokal:

    make mr-check                 # gegen origin/main
    BASE=origin/feature/x make mr-check

Damit ein MR wirklich blockiert, sind zwei Einstellungen nötig (Einmalarbeit im UI):
**Settings → Merge requests → „Pipelines must succeed"** und ein Runner, der für das Projekt
arbeitet (Settings → CI/CD → Runners). Der Projekt-Runner der Tankstelle übernimmt alle Jobs
(`tags: [tankstelle]`); Zustand und Dienst: `docs/gitlab.md`. Fällt er aus, bleiben die Jobs
`pending` — dann prüft `make mr-check` von Hand, und „Pipelines must succeed" greift nicht.

## 4. Changelog (`CHANGELOG.md`)

Ein Abschnitt je Release-Tag (`## 0.6.2 — 2026-11-25`), neueste zuerst. Grundlage ist die
Spanne vom vorherigen Tag bis zum Release-Commit (`<letzter Tag>..HEAD`, ohne Merge-Commits);
die Gruppen folgen den Typen aus Abschnitt 1. Geschrieben wird das in der **Pipeline**:

| Wo | Was |
|---|---|
| Job `changelog` (main-Pipeline, nach `release-tag`) | `scripts/changelog.py --version "$VERSION" --backfill --commit --push` |
| Commit | `docs(changelog): Eintrag fuer 0.6.2`, `[skip ci]` im Rumpf |
| Push | direkt auf `main` mit `CE_CHANGELOG_TOKEN` — Project Access Token, Rolle Maintainer, Scope `write_repository`, als CI-Variable **maskiert** (CI_JOB_TOKEN darf nicht schreiben, main nimmt nur MRs an) |

`$VERSION` kommt aus dem dotenv-Artefakt von `release-tag` — **nicht** als Datei: GitLab
entfernt `version.env` beim Auschecken und reicht nur die Variablen durch. Ein
`test -f version.env` im Job scheitert deshalb immer; die Variable mit
`${VERSION:?…}` prüfen. `--backfill` hängt zusätzlich alle fehlenden Tags an, damit ein
früherer roter Lauf keine Lücke hinterlässt.

Einmal einrichten (ohne das bleibt der Job rot):

1. **Project Access Token** anlegen (Settings → Access tokens: Rolle Maintainer, Scope
   `write_repository`) und als CI-Variable `CE_CHANGELOG_TOKEN` hinterlegen, **maskiert**.
2. **Protected branch `main`** (Settings → Repository → Protected branches): den Token
   unter „Allowed to push and merge" aufnehmen. Steht dort „No one", lehnt GitLab den Push
   auch mit Maintainer-Token ab — der Token allein genügt nicht.

Vier Regeln, die den Aufbau erklären:

- **Nur stabile Releases auf `main`:** die `rules` des Jobs hängen an einem Push auf den
  Default-Branch (nicht an Tags, nicht an MR-Pipelines, nicht an Feature-Branches), und
  `changelog.py` lehnt Vorabversionen (`0.3.0-alpha.7`) ab. Alpha-Tags der Pipeline
  bekommen keinen Eintrag.

- **Keine Schleife:** `[skip ci]` im Commit verhindert, dass der Push wieder eine
  `main`-Pipeline startet — die würde erneut einen Tag anlegen.
- **Kein Selbst-Bump:** `next_version.py` zählt `docs(changelog):`-Commits nicht mit
  (`GENERATED`). Sonst würde jedes Release durch seinen eigenen Changelog-Commit das nächste
  um ein PATCH heben.
- **Idempotent:** Vorhandene Abschnitte bleiben stehen; ein Pipeline-Retry ändert nichts.
  `--force` erzeugt einen Abschnitt neu.

Der Tag zeigt weiter auf den Release-Commit, der Changelog-Commit folgt danach. Lokal
nachziehen (die Abschnitte entstehen aus den echten Tags):

    python3 scripts/changelog.py --version 0.6.2 --check    # zeigen, nichts schreiben
    python3 scripts/changelog.py --backfill                 # alle erreichbaren Tags nachziehen
    python3 scripts/changelog.py --version 0.6.2 --commit --push   # so läuft es im Job

Fehlt `CE_CHANGELOG_TOKEN`, bricht der Job mit dieser Meldung ab (`docs/gitlab.md`,
„Fehlermeldungen“); die Version und der Tag entstehen trotzdem, der Abschnitt lässt sich
danach mit `--version` von Hand nachziehen.

## Warum kein `pre-commit`-Framework

Es kann viel, braucht aber `pip` und Netzzugang beim ersten Lauf. Unsere Hooks sind zwei
Skripte mit 30 Zeilen Shell und zwei Python-Dateien, die im Repo liegen und getestet sind
(`tests/test_hooks.py`, 16 Fälle) — auf der VM, im Container und auf jedem Klon gleich.
