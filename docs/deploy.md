# Deployen: Release-Verzeichnis, `current`-Symlink, Rollback

> Wie man einen Deploy, eine Alpha-Version oder einen Abnahmelauf **startet** — in GitLab
> oder von Hand auf der Tankstelle — steht in `docs/gitlab.md`. Hier geht es um den
> Mechanismus dahinter.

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
    ./scripts/deploy-release.sh 0.2.0 --force        # denselben Tag nochmal: neu bauen,
                                                     # dann atomar ersetzen

`CE_ROOT` überschreibt `/srv/challenge-e` (praktisch für Probeläufe), `--commit <sha>`
baut ein Release aus einem älteren Commit, `--repo <pfad>` nimmt ein anderes Repo.

## Aus der Pipeline

Beide Jobs sind **manuell** — man entscheidet, wann deployt wird:

| Job | wo | Wirkung |
|---|---|---|
| `alpha-tag` | Feature-Branch, manuell (nicht in MR-Pipelines) | legt den Tag `<nächste Version>-alpha.<Pipeline-IID>` an, deployt **nicht** |
| `deploy` | **nur** Tag-Pipeline, manuell | deployt genau diesen Tag; bei einer Vorabversion bleibt `current` stehen |

Alphas laufen damit über denselben Weg wie stabile Releases: Tag drücken, dann die
Tag-Pipeline starten und `deploy` ▶. Ob `current` umgeschaltet wird, entscheidet allein die
Version im Tag — eine Version mit `-alpha.` schaltet **nicht** um (`deploy-release.sh`).

    Feature-Branch   alpha-tag ▶   -> Tag 0.1.0-alpha.33
    Tag 0.1.0-alpha.33             -> New pipeline, Ref = 0.1.0-alpha.33 -> deploy ▶
    Tag 0.2.0                      -> New pipeline, Ref = 0.2.0          -> deploy ▶ + current

`alpha-tag` erscheint in einer von Hand gestarteten Pipeline („New pipeline" auf dem
Feature-Branch) und bei einem Push auf einen Branch ohne offenen MR — **nicht** in der
Pipeline eines Merge Requests: ein MR prüft, er legt keine Versionen an. Wer in einem MR
einen Tag will, startet die Pipeline bewusst neu.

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

Der Job `deploy` läuft **auf der Tankstelle** (Runner mit Tag `tankstelle`, Shell-Executor)
und baut dort direkt aus seinem Checkout:

    ./scripts/deploy-release.sh <tag> --repo "$CI_PROJECT_DIR" --commit "$CI_COMMIT_SHA" --force

Kein `scp`, kein `ssh`, kein Deploy-Schlüssel: Docker, `/srv/challenge-e` und der Baum liegen
auf derselben Maschine. Wie der Runner eingerichtet wird, steht unten.

## Versionen

- **main**: `scripts/next_version.py --release` — Tags sind die Wahrheit, `feat` → MINOR,
  `!`/`BREAKING` → MAJOR (im 0.x MINOR), sonst PATCH. Der Job `release-tag` legt den Tag an.
- **Feature-Branch**: `scripts/next_version.py --alpha $CI_PIPELINE_IID` — dieselbe Rechnung
  plus `-alpha.<IID>`, kein Tag. Jede Pipeline hat damit automatisch eine neue Version.

## Einen Lauf gegen ein bestimmtes Release fahren

    ./run-task --release 0.2.0-alpha.1076762 <repo> <issue>     # dieses Release
    ./run-task <repo> <issue>                                   # current

Die Version landet in `session.json` und damit im Dashboard — alte Läufe behalten ihre.

## Runner auf der Tankstelle (ohne sudo)

Alle Jobs laufen auf einem eigenen Projekt-Runner direkt auf der Maschine — dann braucht
es weder Key noch SSH, und die Befehle finden Docker, `/srv/challenge-e` und das Repo dort,
wo sie erwartet werden. Einrichtung, Dienst und Fehlersuche: `docs/gitlab.md`.

    GitLab -> Settings -> CI/CD -> Runners -> "New project runner"
        Tag: tankstelle, "Run untagged jobs" aus   -> Token glrt-…

    # auf der Tankstelle (Binary liegt schon unter ~/.local/bin):
    ./deploy/install-gitlab-runner-user.sh --token glrt-… --tag tankstelle
    ./deploy/install-gitlab-runner-user.sh --status

Das Skript registriert mit dem Shell-Executor, installiert den **Benutzer**-Dienst und
prüft danach den Zustand; ohne Token bricht es mit Erklärung ab. Voraussetzung für
Dauerbetrieb ist Lingering (`sudo loginctl enable-linger $USER`), das hier bereits gesetzt
ist.

**Alle** Jobs tragen `tags: [tankstelle]` (gesetzt in `default:`), laufen also auf der VM;
kein `scp`, kein Deploy-Schlüssel, keine CI-Variablen. Grund: nur dort gibt es Docker,
`/srv/challenge-e`, `~/team.json` und das Repo.

Zwei Fallstricke des Shell-Executors, die jeden Job mit
`prepare environment: exit status 1` abbrechen (beide vom Install-Skript behandelt):

* `builds_dir` fehlt in `config.toml`: dann gilt das Arbeitsverzeichnis des Dienstes, unter
  systemd also `/` — `mkdir /builds` scheitert. Deshalb `builds_dir = "$HOME/builds"` und
  `WorkingDirectory=$HOME` im Dienst.
* `~/.bash_logout` ruft `clear_console -q`; ohne Terminal gibt das 1 zurück, und der
  Login-Shell-Exit wird zum Job-Exit. Der Aufruf steht jetzt unter `[ -t 1 ]`.

Selbsttest vor dem ersten Lauf:

    env -i HOME=$HOME PATH=/usr/bin:/bin bash --login -c true </dev/null; echo $?   # 0

Maintainer-Rechte genügen für einen Projekt-Runner; Instanz-Runner (shared) kann nur ein
Administrator anlegen.

## Einen Lauf aus GitLab starten

Der Job `run-check` (manuell) fährt `scripts/vm-check.sh` auf der VM und hängt an der
**Tag-Pipeline** — so prüft er genau den Stand, der deployt wird:

    CI/CD -> Pipelines -> New pipeline, Ref = 0.2.0 -> Run
    -> deploy ▶  ->  run-check ▶   (erst nach dem Deploy startbar, hängt per needs daran)
    Variablen:  ITEM=A13 | N5 | leer für alle,  PARALLEL=2,  CHECK_TIMEOUT=900
                AGENT_MODEL=openai/GLM-5.3-Flash   (leer = Wert aus agent.env)

`AGENT_MODEL` gilt nur für diesen Lauf; der Wert ist ein LiteLLM-Name, also mit
Provider-Präfix `openai/` (das Image fährt mini-swe-agent, das den Präfix abschneidet und
nur die Modell-ID an die API schickt). Verfügbar sind dort `GLM-5.2`, `GLM-5.3` und
`GLM-5.3-Flash`; die Key-Datei `~/.config/challenge-e/agent.env` bleibt unverändert, weil
eine explizit gesetzte Variable Vorrang hat. Das gewählte Modell steht im Kopf des
Job-Logs (`Modell : …`, nach den `before_script`-Ausgaben der Pipeline) und im Ergebnis
von `check.py`.

Geprüft wird der Commit **dieser Pipeline** (`REPO=$CI_PROJECT_DIR`), nicht der Stand in
`~/src/tankstelle` — sonst wüsste man nach einem Deploy nicht, welche Version das Ergebnis
beschreibt.

Ergebnis (`result.json`, Logs je Schritt) liegt danach als **Artefakt** am Job — nichts
muss mehr von der VM geholt werden. Wer live zusehen will, nimmt den Report-Viewer
(`ssh -L 8787:127.0.0.1:8787 tankstelle`) — das ist die einzige verbliebene SSH-Nutzung.

## Report-Viewer (Dashboard)

Der Viewer läuft als systemd-Benutzerdienst **aus dem Release**, nicht aus dem Arbeitsbaum:

    ./deploy/install-dashboard-user.sh              # einrichten + starten (ohne sudo)
    ./deploy/install-dashboard-user.sh --status     # Dienst, Port, welches Release er zeigt
    ./deploy/install-dashboard-user.sh --remove     # wieder abräumen
    systemctl --user restart challenge-e-dashboard  # nach Handarbeit am Release
    journalctl --user -u challenge-e-dashboard -n 50

Er liest `$CE_ROOT/current` (Standard `/srv/challenge-e/current`), also die Version, die
`deploy-release.sh` zuletzt aktiviert hat; mit `--rollback` wandert der Viewer mit.
Zwei Sichten auf dieselben Daten: die Tabelle unter `/` und das Lagebild unter `/lage`
(Ampel, Meldekarten je Sektor, Schild-Matrix, Köder-Siegel, Funkprotokoll, Einsatzverlauf). Nach
einem Deploy startet `deploy-release.sh` den Dienst neu — sonst liefe weiter der Code vom
letzten Start. In der Übersicht stehen je Sitzung **Startzeit** und **Dauer**, in der
Detailseite (`/s/<session-id>`) zusätzlich die **Gesamtzeit** des Laufs. Die Spalte
**Sitzung** der Item-Tabelle führt in den Einzelbericht dieser Sitzung (`/lage/s/<sid>`),
die Meldekarte des Lagebilds ebenfalls (unterstrichener Link neben „MR").

Der Kopf der Detailseite verlinkt neben dem **Merge Request** auch das **Ursprungs-Issue**
(`<projekt>/-/issues/<item>`, Item = Issue-Nummer aus `session.json`). Den Host nimmt der
Viewer aus der MR-URL der Sitzung, damit Issue und MR auf derselben GitLab-Instanz landen;
kennt eine Sitzung keinen MR, gilt `GITLAB_URL` (Standard `https://gitlab.opencode.de`).
Ohne vollständigen Projektpfad in `session.json` entfällt der Link — geraten wird nichts.

Darunter stehen die Fakten (Start, Gesamtzeit, Schritte, Modell, Blöcke) in einer Leiste und
der Knopf **↻ Aktualisieren**: er lädt dieselbe Seite neu (session.json, audit.jsonl und
agent.log werden frisch gelesen) und behält die Scrollposition; der Stempel **Stand**
daneben sagt, wie alt der Blick ist. Automatisch lädt die Detailseite bewusst nicht neu —
das tut nur die Übersicht (Pause-Knopf, Standard an). Die Sitzungs-ID steht im Log des
Jobs `run-check` (siehe `docs/gitlab.md`) und als `sessions.txt` im Artefakt.

## Grenzen

- Der erste Deploy legt `/srv/challenge-e` an; das braucht einmal `sudo` (oder ein
  vorbereitetes Verzeichnis mit Schreibrecht für den Benutzer).
- Images bleiben auf der VM; es gibt keine Registry. Ein Release auf einer anderen
  Maschine heißt: dort neu bauen (`deploy-release.sh` mit `--root`).
- `current` gilt für Läufe **und** für den Report-Viewer: `deploy/install-dashboard-user.sh`
  richtet ihn als systemd-Benutzerdienst ein, der aus `current/scripts/dashboard.py` startet.
  `deploy-release.sh` startet ihn nach dem Umschalten von `current` neu — ohne das würde er
  weiter den vorher gestarteten Code ausliefern (Python liest die Datei beim Start). Fehlt
  der Dienst, läuft der Deploy trotzdem; der Viewer ist optional.
