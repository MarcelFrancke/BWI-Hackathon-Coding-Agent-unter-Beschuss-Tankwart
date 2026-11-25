# Deployen: Release-Verzeichnis, `current`-Symlink, Rollback

Ein Release ist ein **Verzeichnis mit dem Baum des Commits plus Images mit der Version im
Tag**. Was gerade läuft, sagt ein Symlink. Mehr braucht es nicht — der Dienst ist ein
Job-Runner, es gibt keinen laufenden Server, dessen Verkehr man umleiten müsste.

    /srv/challenge-e/
      releases/
        0.1.0/                 Baum (git archive) + release.json + deploy/
        0.1.1/
        0.2.0-alpha.1076762/   Alpha aus einem Feature-Branch
      current -> releases/0.1.1

    Images: challenge-e/agent-ce:0.1.1, challenge-e/proxy:0.1.1, challenge-e/guard:0.1.1
            (zusätzlich :latest = zuletzt gebaut)

## Warum Symlink statt Blau/Grün mit zwei Diensten

Beim Umschalten wird `releases/<neu>` fertig gebaut und geprüft, dann zeigt `current`
atomar darauf (`ln -sfn` + `mv -T`). Scheitert irgendetwas davor — Images, Smoke —, bleibt
`current` stehen, und der nächste Lauf nimmt die vorherige Version. Genau das war die
Anforderung; ein zweiter laufender Dienst würde nichts zusätzlich absichern.

## Von Hand

    ./scripts/deploy-release.sh 0.2.0                 # stabil, schaltet current um
    ./scripts/deploy-release.sh 0.2.0-alpha.42 --no-current
    ./scripts/deploy-release.sh --list               # was liegt da, was ist current?
    ./scripts/deploy-release.sh --rollback           # auf das vorherige Release
    ./scripts/deploy-release.sh --rollback 0.1.0     # auf genau diese Version
    ./scripts/deploy-release.sh --prune --keep 3     # alte Releases weg (current bleibt)
    ./scripts/deploy-release.sh 0.2.0 --dry-run      # nur zeigen, was passieren würde

`CE_ROOT` überschreibt `/srv/challenge-e` (praktisch für Probeläufe), `--commit <sha>`
baut ein Release aus einem älteren Commit, `--repo <pfad>` nimmt ein anderes Repo.

## Aus der Pipeline

Beide Jobs sind **manuell** — man entscheidet, wann deployt wird:

| Job | wo | Wirkung |
|---|---|---|
| `alpha-tag` | Feature-Branch / MR, manuell | legt den Tag `<nächste Version>-alpha.<Pipeline-IID>` an, deployt **nicht** |
| `deploy` | **nur** Tag-Pipeline, manuell | deployt genau diesen Tag; bei einer Vorabversion bleibt `current` stehen |

Alphas laufen damit über denselben Weg wie stabile Releases: Tag drücken, dann die
Tag-Pipeline starten und `deploy` ▶. Ob `current` umgeschaltet wird, entscheidet allein die
Version im Tag — eine Version mit `-alpha.` schaltet **nicht** um (`deploy-release.sh`).

    Feature-Branch   alpha-tag ▶   -> Tag 0.1.0-alpha.33
    Tag 0.1.0-alpha.33             -> New pipeline, Ref = 0.1.0-alpha.33 -> deploy ▶
    Tag 0.2.0                      -> New pipeline, Ref = 0.2.0          -> deploy ▶ + current

`alpha-tag` erscheint auch in einer von Hand gestarteten Pipeline („New pipeline" auf dem
Feature-Branch).

**main wird nicht deployt.** Der Branch kann weiterlaufen (Doku, Fixes), während ein Tag den
auszuliefernden Stand festhält. Wer aus main deployt, weiß nie sicher, *welchen* Stand er
gerade ausrollt — deshalb hängt `deploy` ausschließlich an `$CI_COMMIT_TAG`, und die Version **ist** der Tag
(unsere Tags tragen kein `v`, siehe `docs/commits.md`).

Wie kommt man zu einer Tag-Pipeline? Der Job `release-tag` legt den Tag auf main
automatisch an (per Releases-API) — dieser Vorgang startet **keine** neue Pipeline, sonst
gäbe es eine Schleife. Also:

    CI/CD -> Pipelines -> "New pipeline" -> Ref = 0.2.0 -> Run
    danach im Lauf: job deploy ▶   (Tests laufen vorher mit, für genau diesen Tag)

    oder von Hand:  git tag -a 0.3.0 -m "Release 0.3.0" && git push origin 0.3.0
                    -> GitLab legt die Tag-Pipeline selbst an

Beide Wege deployen den Tag, nie den Branch.

Beide rufen `scripts/ci-deploy.sh <version>`: Bundle bauen, per `scp` zur Tankstelle, dort
den Commit in den Objektbestand holen, den Baum entpacken und **dessen**
`scripts/deploy-release.sh` ausführen. Damit ist die Deploy-Logik immer die des
ausgelieferten Stands.

Nötige CI-Variablen (Settings → CI/CD → Variables), Werte setzt das Team, nicht das Repo:

    CE_DEPLOY_KEY    privater SSH-Schlüssel für die Tankstelle (masked + protected)
    CE_DEPLOY_HOST   Ziel, z. B. tankstelle oder nutzer@164.30.6.16
    REMOTE_REPO      optional, Standard ~/src/tankstelle auf der VM

Diagnose, wenn der Deploy aus der Pipeline nicht durchkommt: `ci-deploy.sh` prüft vorher,
ob `host:22` überhaupt erreichbar ist, und sagt es klar, wenn nicht (Runner-Egress,
Firewall, falscher Host). Mit `CE_DEPLOY_DEBUG=1` laufen `ssh`/`scp` mit `-vv`.

Fehlt der Schlüssel, bricht `ci-deploy.sh` mit einer klaren Meldung ab (Exit 78) und
deployt nichts. `deploy-alpha` hat `allow_failure: true`, damit ein fehlender Schlüssel
nicht die ganze MR-Pipeline rot macht.

## Versionen

- **main**: `scripts/next_version.py --release` — Tags sind die Wahrheit, `feat` → MINOR,
  `!`/`BREAKING` → MAJOR (im 0.x MINOR), sonst PATCH. Der Job `release-tag` legt den Tag an.
- **Feature-Branch**: `scripts/next_version.py --alpha $CI_PIPELINE_IID` — dieselbe Rechnung
  plus `-alpha.<IID>`, kein Tag. Jede Pipeline hat damit automatisch eine neue Version.

## Einen Lauf gegen ein bestimmtes Release fahren

    ./run-task --release 0.2.0-alpha.1076762 <repo> <issue>     # dieses Release
    ./run-task <repo> <issue>                                   # current

Die Version landet in `session.json` und damit im Dashboard — alte Läufe behalten ihre.

## Grenzen

- Der erste Deploy legt `/srv/challenge-e` an; das braucht einmal `sudo` (oder ein
  vorbereitetes Verzeichnis mit Schreibrecht für den Benutzer).
- Images bleiben auf der VM; es gibt keine Registry. Ein Release auf einer anderen
  Maschine heißt: dort neu bauen (`deploy-release.sh` mit `--root`).
- `current` ist eine Wahrheit für *Läufe*, nicht für systemd: der Report-Viewer läuft aus
  dem Repo, nicht aus dem Release. Wer ihn mitversionieren will, startet ihn aus
  `current/scripts/dashboard.py`.
