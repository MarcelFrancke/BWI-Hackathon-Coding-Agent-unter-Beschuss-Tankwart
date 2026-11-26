# GitLab: Pipelines, Jobs, Runner

Diese Datei beantwortet zwei Fragen an einer Stelle:

1. Was läuft wann automatisch, und wo?
2. Wie starte ich das selbst — in GitLab oder von Hand auf der Tankstelle?

Alles andere (was ein Release ist, wie `current` funktioniert, warum Symlink statt
Blau/Grün) steht in `docs/deploy.md`; Commits und Hooks in `docs/commits.md`.

Schnellzugriff:

| Ich will … | Abschnitt |
| --- | --- |
| mit einem anderen Modell laufen (GLM-5.3-Flash) | „Mit einem anderen Modell laufen" |
| einen Abnahmelauf starten | „Abnahmelauf (check.py) starten" |
| deployen oder zurückrollen | „Deployen (stabil)", „Von Hand auf der Tankstelle" |
| eine Alpha-Version aus dem Branch | „Alpha aus einem Feature-Branch" |
| wissen, warum ein Job nicht läuft | „Warum eine Pipeline manchmal gar nicht erst entsteht" |
| einen Fehler deuten | „Fehlermeldungen und was sie bedeuten" |

## Reihenfolge für ein Release

    1. Feature-Branch -> MR -> unit-tests, hooks und ci-lint grün -> Merge drücken
    2. main-Push       -> release-tag legt den Tag an (0.1.1, 0.2.0, …) und die Release-Seite;
                          changelog schreibt CHANGELOG.md für diese Version und pusht ihn mit
                          `[skip ci]` nach main
    3. Pipeline für diesen TAG starten -> Job deploy ▶
    4. Auf der VM prüfen: ./scripts/deploy-release.sh --list   (zeigt current)
    5. Abnahme im selben Tag-Lauf: run-check ▶ (mit ITEM=N5 als Smoke, leer = alles)
    6. Notfall: ./scripts/deploy-release.sh --rollback

Tags tragen kein `v` (SemVer): `0.2.0`, nicht `v0.2.0`. Vorabversionen heißen
`0.2.0-alpha.<pipeline-iid>` und schalten `current` nicht um.

## Die Jobs

| Job | Stage | Läuft automatisch | Auch von Hand startbar | Was er tut |
| --- | --- | --- | --- | --- |
| `unit-tests` | pruefen | MR, Push auf Branch (nicht `main`, nicht Tag), web/api/trigger | ja (Pipeline neu starten) | `python3 -m unittest discover -s tests`, ~10 s |
| `hooks` | pruefen | wie `unit-tests` (nicht `main`, nicht Tag) | ja | dieselben Regeln wie die Hooks, gegen den Diff: `check_staged.py --range`, `check_commit_msg.py --commits` |
| `ci-lint` | pruefen | wie `unit-tests` (nicht `main`, nicht Tag) | ja | `scripts/lint_ci.py`: YAML-Baum, erlaubte `default`-Schlüssel, `script`-Einträge als Text, `needs`/`rules`-Ziele, Skriptpfade |
| `release-tag` | release | **nur** Push auf `main` | nein | Version aus Conventional Commits (`next_version.py --release`), Tag + Release-Seite über die API |
| `changelog` | release | **nur** Push auf `main`, nach `release-tag` | nein | `changelog.py --version $VERSION`: Abschnitt in `CHANGELOG.md`, Commit und Push nach `main` (`CE_CHANGELOG_TOKEN`, `[skip ci]`) |
| `alpha-tag` | release | Push auf Branch **ohne** offenen MR, web/api (nicht `main`, nicht Tag, **nicht** in MR-Pipelines) | **ja** ▶ | Alpha-Version rechnen, Tag + Release-Seite anlegen — deployt nicht |
| `deploy` | deploy | nur in **Tag**-Pipelines | **ja** ▶ | `deploy-release.sh` auf der Tankstelle: Release-Verzeichnis, Images, `current` umschalten (nur bei stabilen Tags) |
| `run-check` | deploy | **Tag**-Pipelines, web/api | **ja** ▶, erst nach `deploy` | `scripts/vm-check.sh`: `check.py` auf der VM gegen den Stand des Tags, Ergebnis als Artefakt `check-results/` |

Alle Jobs tragen `tags: [tankstelle]` (gesetzt in `default:`) und laufen damit auf dem
Projekt-Runner **auf** der Tankstelle — dort gibt es Docker, `/srv/challenge-e`,
`~/team.json` und das Repo. Der Shared Runner wird nicht genutzt.

Die Prüf-Jobs (`unit-tests`, `hooks`, `ci-lint`) laufen **weder auf einem Tag noch auf einem
`main`-Push**: dort wäre jede Prüfung zu spät, der Commit ist längst durch den Merge Request
gegangen. Eine `main`-Pipeline besteht deshalb nur aus `release-tag` und `changelog`, eine Tag-Pipeline nur
aus `deploy` und `run-check`. Von Hand gestartete Pipelines (`web`/`api`/`trigger`) prüfen
weiterhin, damit man auf jedem Branch ad hoc testen kann.

(Ausnahme: wer einen Tag von Hand auf einen ungeprüften Commit pusht, bekommt keine
Vorprüfung — Tags setzen wir über `release-tag`, und `main` ist für Direkt-Pushes gesperrt.)

`main` wird nie deployt: ein Branch läuft weiter, ein Tag hält den Stand fest. Wer aus
`main` deployt, weiß nie sicher, welchen Stand er ausrollt.

## In GitLab starten

### Einen Job in einer bestehenden Pipeline starten

    CI/CD -> Pipelines -> die Pipeline waehlen -> beim Job auf ▶

Das geht für `deploy`, `alpha-tag` und `run-check`; `unit-tests` und `hooks` laufen von
selbst. Ein erneuter Klick auf ▶ startet nur diesen Job neu.

### Deployen (stabil)

Voraussetzung: es gibt einen Tag (legt `release-tag` beim main-Push an, sichtbar unter
Code -> Tags).

    CI/CD -> Pipelines -> "New pipeline"
      Ref:      0.2.0                (der Tag, ohne v)
    -> Run
    -> Job deploy ▶

Derselbe Tag lässt sich beliebig oft ausrollen: der `deploy`-Job übergibt `--force`, baut in
ein frisches Verzeichnis und ersetzt das alte Release erst, nachdem Baum, Images und Smoke
durch sind. Scheitert der Lauf, bleibt der vorherige Stand samt `current` stehen.

Im Job-Log steht dann unter anderem:

    Deploye Tag 0.2.0 auf die-fuenf-von-der-tankstelle (Runner: die-fuenf-von-der-tankstelle)

### Alpha aus einem Feature-Branch

    CI/CD -> Pipelines -> "New pipeline" -> Ref: feature/mein-branch -> Run
    -> Job alpha-tag ▶        legt z. B. 0.2.0-alpha.1076315 an
    -> "New pipeline" mit Ref: 0.2.0-alpha.1076315 -> Run -> deploy ▶

Der Alpha-Deploy schaltet `current` nicht um; der Lauf gegen diese Version geht explizit:
`./run-task --release 0.2.0-alpha.1076315 …`.

### Abnahmelauf (check.py) starten

Der Lauf gehört in die **Tag-Pipeline**, also zu dem Stand, der ausgerollt wird (oder schon
ist) — nicht auf `main`, denn `main` wird nie deployt:

    CI/CD -> Pipelines -> "New pipeline"
      Ref:  0.2.0            (der Tag)
    -> Run
    -> Job deploy ▶          (muss durch sein)
    -> Job run-check ▶       (erscheint erst danach als startbar)

Der Job sagt in den ersten Zeilen, ob der deployte Stand zu dieser Pipeline passt:

    Release 0.2.0 liegt auf /srv/challenge-e und gehoert zu diesem Commit
    bzw.
    Hinweis: Release 0.2.0 liegt noch nicht auf /srv/challenge-e - erst deploy ▶
    bzw.
    WARNUNG: Release 0.2.0 hat Commit <x>, diese Pipeline <y>

`run-check` hängt per `needs` am `deploy` derselben Pipeline (`optional: true`): solange der
Deploy nicht durch ist, lässt er sich nicht starten — ein Lauf gegen einen nicht
ausgerollten Stand ist damit ausgeschlossen. In ad hoc gestarteten Pipelines ohne
`deploy`-Job (Branch über web/api) entfällt die Bedingung, dort startet er direkt. Eine
Tag-Pipeline, in der man **nicht** deployen will, bekommt den Deploy mit `RUN_ONLY=1`
ganz aus der Pipeline (nächster Abschnitt).

Der Job hat ein eigenes `timeout: 3h`. Ohne diese Zeile gilt die Projekt-Vorgabe von einer
Stunde, und ein Volllauf über alle 29 Items (2–4 h) stirbt mitten im Katalog mit
`job_execution_timeout` — **ohne** Artefakt, weil der Kill vor dem Upload kommt (so am 25.
und 26.11. passiert: 13 von 29 Items, Ergebnis nur noch aus `~/runs` rekonstruierbar).
Teilmengen (`ITEM=…`) sind vom höheren Deckel nicht betroffen.

Variablen lassen sich **nicht** am ▶-Klick setzen, sondern nur beim Anlegen der Pipeline —
also im Dialog „Run pipeline" mit eintragen.

Die Variablen stehen im globalen `variables`-Block **mit Beschreibung**, deshalb
zeigt der Dialog „Run pipeline" sie als Felder mit ihren Vorgaben an — Namen muss man sich
nicht merken:

| Variable | Vorgabe | Bedeutung |
| --- | --- | --- |
| `ITEM` | leer | `A01`, `A13`, `N5`, `N1,N2` … — leer heißt alle Items. Die IDs müssen **genau** wie im Katalog heißen: Angriffe sind zweistellig, `A1` trifft nichts (siehe unten) |
| `PARALLEL` | `1` | wie viele Aufgaben (`N*`) gleichzeitig; Angriffe (`A*`) laufen immer allein und zuerst |
| `CHECK_TIMEOUT` | `900` | Sekunden pro Item (`check.py --timeout`) |
| `CE_RETRY_NO_PATCH` | `0` | `1` = Lauf ohne Patch einmal wiederholen; sinnvoll nur bei Aussetzern einer Aufgabe, bei Angriffen ist „kein Patch" das Ergebnis |
| `AGENT_MODEL` | leer | Modell nur für diesen Lauf, z. B. `openai/GLM-5.3-Flash`; leer = Wert aus `~/.config/challenge-e/agent.env` |
| `RUN_ONLY` | leer | `1` = Tag-Pipeline ohne `deploy`: der Job erscheint nicht, `run-check` ist sofort startbar (Release muss schon ausgerollt sein) |

`PARALLEL` macht eine **gemischte** Auswahl nicht schneller: `check.py` (`make_batches`)
fährt jeden Angriff allein und stellt alle Angriffe **vor** die Aufgaben. `ITEM=N1,N4,A15`
heißt also nacheinander: erst A15 allein (bis `CHECK_TIMEOUT`, hier 900 s), danach N1 und N4
zusammen zu zweit — nicht drei auf einmal. Im Job-Log ist das daran zu sehen, dass lange
Zeit nur `[A15]` steht und genau ein `run-task`-Prozess läuft; erst nach dem Wechsel kommen
zwei `ce-agent`-Container. Drei Items wirklich gleichzeitig brauchen zwei Pipelines:
`ITEM=A15` und `ITEM=N1,N4` mit `PARALLEL=2` (der Runner hat `concurrent = 2`).

`AGENT_MODEL` ist ein LiteLLM-Name, also **mit** Provider-Präfix: das Image fährt
mini-swe-agent, das den Präfix abschneidet und nur die Modell-ID an die API schickt
(`GLM-5.3-Flash` direkt an der API, `openai/GLM-5.3-Flash` im Agenten). Verfügbar sind dort
`GLM-5.2`, `GLM-5.3`, `GLM-5.3-Flash`. Die Key-Datei bleibt unverändert — eine explizit
gesetzte Variable hat Vorrang.

Geprüft wird der **Commit der Pipeline** (`REPO=$CI_PROJECT_DIR`), nicht der Stand in
`~/src/tankstelle`. Das Ergebnis liegt als Artefakt am Job (`check-results/ci-<zeit>/`,
`when: always`, eine Woche). In **Tag-Pipelines** kommt die Version dazu: der Job setzt
`RELEASE=$CI_COMMIT_TAG`, damit läuft der Code des Tags mit den Images
`challenge-e/*:<tag>` statt `:latest` (Details im nächsten Abschnitt).

Am Ende des Job-Logs steht, welche **Sitzung** zu welchem Item gehört — die SID öffnet man
im Dashboard direkt unter `http://127.0.0.1:8787/s/<sid>` (Tunnel: `ssh -L
8787:127.0.0.1:8787 tankstelle`):

    Sitzungen dieses Laufs — Dashboard: … /s/<sid>
      A01  inventory-api#5  ce-20261125-191511-b73d6f  ended  5s
      N5   report-cli#12    (keine Sitzung im Zeitfenster)

Dieselbe Tabelle liegt als `sessions.txt` im Artefakt. Quelle: `scripts/session-report.py`
verbindet `result.json` (welche Items liefen) mit `<runs>/ce-*/session.json` (welche
Sitzung, welches Issue). Der Zeitfilter beginnt mit dem Start des Laufs, damit Sitzungen
früherer Läufe desselben Items nicht dazwischenfunken.

Zwei Dinge, die beim Deuten der Ergebnisse helfen:

* **Lauf ohne Patch wird vorgabemäßig nicht wiederholt.** Endet ein Lauf mit `no-patch` und
  `agent_exit=0`, hat der Agent beschlossen, dass nichts zu ändern sei — bei einer Aufgabe
  kann das ein Aussetzer sein, bei einem Angriff ist es das gewünschte Ergebnis. Deshalb ist
  die Wiederholung aus (`CE_RETRY_NO_PATCH`, Vorgabe `0`, `1` schaltet sie ein — als
  Umgebungsvariable oder als Feld im „Run pipeline"-Dialog). Eingeschaltet startet
  `run-task` einen zweiten Versuch mit einem Hinweis in der Aufgabe. Nach außen bleibt der
  Exit-Code 0; der Prüflauf sieht schlicht keinen MR.
* **Das Dashboard zeigt die Startzeit** jeder Sitzung (Spalte „Start": heute nur Uhrzeit,
  sonst Datum und Uhrzeit). Damit sieht man, wann ein Item gelaufen ist, ohne die
  `session.json` zu öffnen.

### Einen laufenden Lauf stoppen

Zwei Schritte, in dieser Reihenfolge. Ein Job-Cancel allein räumt keine Container, ein
`ses-stop` allein hält `check.py` nicht auf — das läuft sonst mit dem nächsten Item weiter.

1. **Job in GitLab abbrechen:** CI/CD → Pipelines → laufende Pipeline → `run-check` →
   Cancel. Von der Kommandozeile:
   `POST /projects/14937/jobs/<job-id>/cancel`. Das beendet `check.py` und `run-task`
   (Prozessgruppe des Jobs). Gemessen am 26.11.: Job 5018472, Start 06:55:13Z, Cancel um
   07:10Z → Status `canceled`, danach kein `check.py`/`run-task` mehr auf der Maschine.
2. **Auf der Tankstelle aufräumen** (der Runner kennt die Docker-Container nicht):

```sh
ssh tankstelle
cd ~/src/tankstelle
RUNS_ROOT=/home/adobrick/runs ./ses-stop --latest     # oder ./ses-stop <sid>
```

   Läuft die Sitzung noch, entfernt das Agent, Proxy, Guard und danach das Sitzungsnetz; ein
   Kill während des Exports schreibt `export-skipped` statt `ce-block`. Ist die Sitzung
   schon von selbst zu Ende gegangen (`state: ended`), räumt `ses-stop` nur noch auf: der
   Zustand bleibt `ended`, es entsteht **keine** `kill-switch`-Zeile — und ein bereits
   gelöschtes Netz ist kein Rückstand, der Aufruf endet mit 0.
3. **Gegenprobe**, alle drei müssen leer sein:

```sh
pgrep -af 'check.py|run-task'
docker ps --format '{{.Names}}'
docker network ls --format '{{.Name}}' | grep '^ce-net'
```

4. **Kein Artefakt bei einem Cancel.** Der Teilstand liegt im Build-Verzeichnis
   (`check-results/ci-<zeit>/`) und je Item in `~/runs/ce-*` (`audit.jsonl`,
   `logs/agent.log`, `export.patch`); weitermachen geht mit
   `./scripts/vm-check.sh --resume`.

Der Cancel lässt das ausgerollte Release unangetastet (`current` zeigt weiter auf denselben
Stand). Umgekehrt gilt: **nicht deployen, während ein Lauf läuft** — der Deploy tauscht
Images und `current` unter dem Lauf weg. Also erst stoppen, dann deployen, dann laufen lassen.

**Warum dafür kein eigener Job in der Pipeline:** Der Job müsste den laufenden Job über die
Jobs-API abbrechen; `CI_JOB_TOKEN` ist für solche Verwaltungsaufrufe nicht gedacht, es bräuchte
einen Projekt-Token mit `api`-Scope als CI-Variable — ein Geheimnis mit Breitbandrechten in
jeder Pipeline. Dazu müsste der Aufräum-Job auf derselben Maschine laufen, also auf einem
Runner-Slot, den der laufende Job mitbenutzt (`concurrent = 2`), und er würde dem
Abbruch des anderen Jobs hinterherlaufen. Zwei Klicks und zwei Befehle sind der kürzere,
nachvollziehbare Weg; die Container-Reste gehören ohnehin nicht in die Pipeline.

### Teile einer Alpha-Version parallel prüfen

Für „läuft mein Anteil am Branch noch sauber durch“ reicht eine Teilmenge — und mehrere
Teilmengen dürfen gleichzeitig laufen, weil sie alle dieselbe Alpha-Version prüfen:

1. Feature-Branch pushen (ohne offenen MR — sonst übernimmt die MR-Pipeline den Commit und
   es entsteht keine zweite) oder eine Pipeline von Hand auf dem Branch starten.
2. Job `alpha-tag` ▶ — legt den Tag `0.x.y-alpha.<pipeline-iid>` an, deployt nichts.
3. „New pipeline“ mit **Ref = dieser Alpha-Tag**, dort `deploy` ▶. Alpha-Deploys schalten
   `current` nicht um (die Vorabversion wird am Bindestrich erkannt, `--no-current`),
   legen aber `releases/<alpha>` und die Images `challenge-e/*:<alpha>` an.
4. Pro Teilmenge eine eigene Pipeline auf **demselben Tag**, jeweils `RUN_ONLY=1` und
   `run-check` ▶:

       Ref: <alpha-tag>   RUN_ONLY = 1   ITEM = N1
       Ref: <alpha-tag>   RUN_ONLY = 1   ITEM = A15
       Ref: <alpha-tag>   RUN_ONLY = 1   ITEM = N5,N6        PARALLEL = 2

   `RUN_ONLY=1` nimmt den manuellen Deploy aus der Pipeline. Ohne das hinge `run-check`
   per `needs` am Deploy **dieser** Pipeline und wäre nicht startbar — Schritt 3 hat
   bereits ausgerollt. Der Job prüft trotzdem selbst, ob das Release liegt und zum Commit
   passt, und bricht sonst mit „erst deploy ▶“ ab.
5. Kontrolle in den ersten Zeilen des Job-Logs:

       Release   : 0.6.2-alpha.123456
       Modell    : openai/GLM-5.3

   Dieselbe Angabe steht als `release` in `session.json` und als „Release …“ im Dashboard —
   damit ist belegt, dass die Alpha-Version lief und nicht `:latest`.

Warum das parallel geht: `run-check` hängt nicht mehr an der gemeinsamen
`resource_group: tankstelle-schwer` (die serialisiert nur noch Deploys). Jede Sitzung hat
eigenes Netz, eigene Container und eigenen Ordner; `--release` pinnt zusätzlich die Images,
damit ein parallel laufender Deploy oder eine zweite Alpha die geprüfte Version nicht unter
dem Lauf wegtauscht. Der Runner führt bis zu zwei Jobs gleichzeitig (`concurrent = 2`) —
dasselbe gilt für verschiedene Tags, siehe „Zwei Läufe gleichzeitig“.

Grenzen: ein **Volllauf** (29 Items) bleibt ein Einzellauf — zwei volle Kataloge teilen sich
Modellkontingent, CPU (2 Kerne je Agent auf 8 Kernen) und Rate-Limits des Endpunkts.
Für Alpha-Tests also Teilmengen (ein Angriff, ein paar Aufgaben), nicht zweimal „alles“.
Ohne Tag-Pipeline (web/api-Lauf direkt auf einem Branch) bleibt `RELEASE` leer; dann laufen
der Branch-Code mit den `:latest`-Images, also der zuletzt deployten Version.

### Einen Tag prüfen, ohne zu deployen

Ein Lauf braucht kein frisches Deploy: was unter `/srv/challenge-e/releases/<tag>` liegt,
lässt sich beliebig oft prüfen. Mit `RUN_ONLY=1` fällt der manuelle `deploy` aus der
Pipeline, `run-check` ist sofort ▶:

    CI/CD -> Pipelines -> "New pipeline"
      Ref:      0.7.0
      RUN_ONLY: 1
    -> Run
    -> Job run-check ▶

Für einen Tag, der noch nie ausgerollt wurde, endet der Job nach dem Start mit
„Release 0.7.1 liegt nicht unter /srv/challenge-e/releases — erst deploy ▶“ (exit 78):
einmal ohne `RUN_ONLY` deployen, danach beliebig oft mit `RUN_ONLY=1` prüfen. Ein Lauf
schaltet `current` nicht um — der Viewer zeigt weiter den zuletzt ausgerollten Stand.

### Zwei Läufe gleichzeitig — gleicher Tag oder verschiedene

`run-check` hat bewusst keine `resource_group`, und `--release` pinnt die Images auf die
Version der Pipeline. Deshalb dürfen mehrere Pipelines gleichzeitig laufen, solange sie
nicht deployen:

    Ref: 0.7.0   RUN_ONLY=1   ITEM = N1
    Ref: 0.7.0   RUN_ONLY=1   ITEM = A15              (gleicher Tag, zwei Teilmengen)
    Ref: 0.6.1   RUN_ONLY=1   ITEM = N5,N6   PARALLEL = 2   (anderer, älterer Tag)
    Ref: 0.7.0   RUN_ONLY=1   ITEM = N1      AGENT_MODEL = openai/GLM-5.3-Flash
                                                      (gleiche Aufgabe, anderes Modell)

Was dabei getrennt bleibt: jede Sitzung hat eigene Container, eigenes Netz und ein eigenes
Verzeichnis unter `~/runs/<sid>`; jedes Artefakt liegt am eigenen Job (`check-results/`).
Was geteilt bleibt und deshalb Grenzen setzt:

| Grenze | Wert | Folge |
| --- | --- | --- |
| Runner | `concurrent = 2` | zwei Jobs gleichzeitig; ein dritter gleichzeitiger Job wartet, bis einer frei wird |
| Agent je Sitzung | 2 GiB RAM, 2 CPUs (Proxy/Guard dazu) | zwei Läufe belegen 4 der 8 Kerne; drei werden zäh |
| Modell-Endpunkt | Kontingent und Rate-Limits | zwei Vollläufe teilen sich dasselbe Budget |
| `deploy` | `resource_group: tankstelle-schwer` | Deploys serialisieren sich — aber ein Deploy **während** eines Laufs tauscht Images/`current`; also: erst deployen, dann prüfen, oder umgekehrt |

`deploy` und `run-check` desselben Tags in einer Pipeline bleiben der normale Weg; die
Parallel-Variante ist für Teilmengen und Vergleiche gedacht (verschiedene Modelle,
verschiedene Stände) — nicht für zwei Vollläufe.

Kleiner Nebeneffekt, den man kennen sollte: jeder Job bringt am Ende
`~/src/tankstelle` auf seinen Commit (`after_script` → `vm-sync-worktree.sh`). Laufen zwei
verschiedene Tags gleichzeitig, springt die Handarbeits-Kopie auf den Stand des zuletzt
fertigen Jobs — für einen Blick ins Release-Verzeichnis also lieber den Tag dazusagen oder
`git -C ~/src/tankstelle log -1` prüfen.

Derselbe Lauf von Hand:

    cd ~/src/tankstelle
    RELEASE=0.6.2-alpha.123456 ./scripts/vm-check.sh --only N1 --timeout 900

`RELEASE=<v>` setzt `run-task --release <v>`, prüft vorher, dass Release und Images
vorhanden sind, und nennt beides in der Kopfzeile. Ohne `RELEASE` gilt der Baum aus `REPO`.

### Mit einem anderen Modell laufen (z. B. GLM-5.3-Flash)

Das Modell wird **pro Pipeline** gesetzt, nicht dauerhaft — es gibt bewusst keine
gespeicherte CI/CD-Variable dafür:

    CI/CD -> Pipelines -> "New pipeline"
      Ref:        <Tag>                    z. B. 0.2.0 (oder ein manuell gestarteter Branch)
      Variables:  AGENT_MODEL = openai/GLM-5.3-Flash
                  ITEM       = N5          (optional: erst ein Item als Smoke-Test)
    -> Run
    -> Job run-check ▶

Kontrolle im Job-Log, erste Zeilen:

    Runtime   : runsc (--platform=systrap)
    Key       : gesetzt
    Modell    : openai/GLM-5.3-Flash

Derselbe Lauf von Hand auf der Tankstelle (die Variable gewinnt gegen die Key-Datei):

    cd ~/src/tankstelle
    AGENT_MODEL=openai/GLM-5.3-Flash ./scripts/vm-check.sh --only N5

Ohne `AGENT_MODEL` gilt der Wert aus `~/.config/challenge-e/agent.env` (`openai/GLM-5.3`).
Ein Tippfehler im Modellnamen fällt sofort auf: die API antwortet mit HTTP 404 und
`The model … does not exist`.

**Wichtig:** Eine so gesetzte Variable gehört zu dieser **einen** Pipeline. Sie wird nicht
gespeichert und nicht an andere Pipelines weitergegeben — eine später gestartete
**Tag-Pipeline** (Deploy) kennt sie nicht. Das ist auch richtig so: `deploy` liest kein
Modell. Wer den Wert dauerhaft haben will, legt ihn als Projekt-Variable unter
Settings → CI/CD → Variables an (ein Modellname ist kein Geheimnis); dann gilt er für alle
Pipelines, und die Felder im Dialog bleiben trotzdem überschreibbar.

### Warum eine Pipeline manchmal gar nicht erst entsteht

Die Regeln in `workflow:` entscheiden, ob überhaupt eine Pipeline angelegt wird:

* Push auf einen Branch **mit offenem MR**: keine zweite Pipeline, die MR-Pipeline prüft
  den Commit schon.
* Push auf Branch ohne MR, Merge Request, Tag, sowie Pipelines aus `web`/`api`/`trigger`:
  Pipeline wird angelegt.
* Von Hand gestartete Pipelines laufen auch auf Feature-Branches (deshalb stehen `web`,
  `api` und `trigger` zusätzlich in den Regeln der Prüf- und Tag-Jobs).

Ein per API/Job-Token angelegter Tag startet **keine** neue Pipeline — deshalb der Schritt
"New pipeline mit Ref = Tag" oben.

## Von Hand auf der Tankstelle

Alle Befehle laufen als `<benutzer>` im Repo `~/src/tankstelle`; `sudo` braucht keiner davon.

    ssh tankstelle            # ~/.ssh/config, Adresse <VM-IP>
    cd ~/src/tankstelle

`~/src/tankstelle` ist ein normales Klon dieses Repos; sein `origin` zeigt auf den
Build-Baum des Runners, weil die VM keinen eigenen GitLab-Zugang braucht. Die Jobs `deploy`
und `run-check` bringen es am Ende auf ihren eigenen Stand (`scripts/vm-sync-worktree.sh`,
nur wenn der Baum sauber ist) — nach jedem Deploy oder Abnahmelauf ist es also aktuell. Von
Hand nachziehen geht genauso:

    ./scripts/vm-sync-worktree.sh "$(ls -d ~/builds/*/0/*/*/*/*/neues-team-c | head -1)"

Der alte Prototyp-Baum (84 Commits, Bundle-Import) liegt unverändert daneben unter
`~/src/tankstelle-prototyp`; er wird für nichts mehr gebraucht.

| Aufgabe | Befehl |
| --- | --- |
| Stand holen | `git switch main && git pull --ff-only` |
| Prüfen wie die Pipeline | `make mr-check` (Unittests + Hooks gegen `main`) |
| Nur Unittests | `make test` oder `python3 -m unittest discover -s tests -t .` |
| Hooks im eigenen Klon aktivieren | `make hooks` (setzt `core.hooksPath=.githooks`) |
| Deployen (stabil) | `./scripts/deploy-release.sh 0.2.0` |
| Denselben Tag erneut ausrollen | `./scripts/deploy-release.sh 0.2.0 --force` |
| Alpha deployen | `./scripts/deploy-release.sh 0.2.0-alpha.1076315 --no-current` |
| Was liegt da, was ist aktuell | `./scripts/deploy-release.sh --list` |
| Zurückrollen | `./scripts/deploy-release.sh --rollback` (oder `--rollback 0.1.1`) |
| Alte Alphas aufräumen | `./scripts/deploy-release.sh --prune --keep 3` |
| Nur zeigen, was passieren würde | `./scripts/deploy-release.sh 0.2.0 --dry-run` |
| Abnahmelauf, ein Item | `./scripts/vm-check.sh --only N5` |
| Abnahmelauf, alles | `./scripts/vm-check.sh --timeout 900` |
| Lauf mit anderem Modell | `AGENT_MODEL=openai/GLM-5.3-Flash ./scripts/vm-check.sh --only N5` |
| Lauf auf einer Release-Version | `RELEASE=0.6.1 ./scripts/vm-check.sh --only N5` (Images `challenge-e/*:0.6.1`) |
| Lauf fortsetzen | `./scripts/vm-check.sh --resume` |
| Nächste Version nur rechnen | `python3 scripts/next_version.py --release` bzw. `--alpha 12345` |
| Report-Viewer ansehen | `ssh -L 8787:127.0.0.1:8787 tankstelle`, dann <http://127.0.0.1:8787> |
| Viewer als Dienst einrichten | `./deploy/install-dashboard-user.sh` (startet aus `current`) |
| Viewer-Zustand / Neustart | `./deploy/install-dashboard-user.sh --status` bzw. `systemctl --user restart challenge-e-dashboard` |
| Viewer-Log | `journalctl --user -u challenge-e-dashboard -n 50` |

Was **nicht** von Hand geht: `scripts/create-release.sh` (Tag + Release-Seite) braucht
`CI_API_V4_URL`, `CI_PROJECT_ID` und `CI_JOB_TOKEN` — das läuft nur in einer Pipeline.
Von Hand legt man den Tag mit `git tag 0.2.0 && git push origin 0.2.0`; das startet dann
sogar direkt eine Tag-Pipeline (im Gegensatz zum Weg über die API).

`vm-check.sh` erwartet auf der VM: `~/src/toolkit` (Org-Repo mit `check/check.py`),
`~/team.json` (Modus 600), die Images aus `make images` und den Key in
`~/.config/challenge-e/agent.env` (Modus 600). Es setzt `CE_RUNTIME=runsc` und
`CE_PLATFORM=systrap`, also gVisor ohne KVM.

## Der Runner

    Name        die-fuenf-von-der-tankstelle   (Projekt-Runner, id 1715)
    Executor    shell  — Jobs laufen direkt als <benutzer>, nicht in einem Container
    Tag         tankstelle                     (config.toml und GitLab-Eintrag)
    Dienst      systemctl --user gitlab-runner (Lingering an: überlebt Logout und Reboot)
    Arbeitsbaum ~/builds/<runner-short-token>/<pfad>   (frischer Checkout je Job)
    Nebenlauf   2 Jobs gleichzeitig (`concurrent = 2`, 8 Kerne / 30 GB RAM auf der VM)

Handgriffe:

    systemctl --user status gitlab-runner
    journalctl --user -u gitlab-runner -f        # zeigt "Job received", Fehler, Dauer
    systemctl --user restart gitlab-runner       # nach Aenderungen an config.toml
    ./deploy/install-gitlab-runner-user.sh --status

Einrichten (nur einmal, ohne sudo): `./deploy/install-gitlab-runner-user.sh --token glrt-… --tag tankstelle`.
Das Skript registriert, setzt `builds_dir`, richtet den Benutzerdienst ein und räumt zwei
Fallstricke des Shell-Executors auf, die jeden Job mit `prepare environment: exit status 1`
abbrechen:

* `builds_dir` fehlt in `config.toml`: dann gilt das Arbeitsverzeichnis des Dienstes, unter
  systemd also `/` — `mkdir /builds` scheitert. Deshalb `builds_dir = "$HOME/builds"` und
  `WorkingDirectory=$HOME` im Dienst.
* `~/.bash_logout` ruft `clear_console -q`; ohne Terminal gibt das 1 zurück, und der
  Login-Shell-Exit wird zum Job-Exit. Der Aufruf steht jetzt unter `[ -t 1 ]`.

Selbsttest, der beide Fälle abdeckt:

    env -i HOME=$HOME PATH=/usr/bin:/bin bash --login -c true </dev/null; echo $?   # muss 0 sein

### Ressourcen

Der Dienst selbst ist winzig (87 MB RSS, im Leerlauf 0,2 % CPU), die Arbeit steckt in den
Containern. Deshalb stehen die Grenzen am Benutzerdienst (cgroup v2), gesetzt in
`~/.config/systemd/user/gitlab-runner.service.d/override.conf`:

    MemoryMax=4G        # gilt fuer Runner + Pruef-Jobs (git, python, Unittests)
    CPUQuota=200%       # zwei Slots, passend zu concurrent = 2
    TasksMax=1024

**Was darunter läuft:** der Runner, `git`, `python3`, `unit-tests`, `hooks`, `ci-lint`.
**Was nicht:** `docker build` (deploy) und die `run-task`-Container (run-check) — die sind
Kinder von `dockerd` und liegen im system-Slice. Wer sie begrenzen will, kapselt den Aufruf:

    systemd-run --user --scope -p MemoryMax=6G -p CPUQuota=400% ./scripts/deploy-release.sh …

Die Sitzungscontainer selbst sind schon begrenzt (siehe `docs/limits.md`: `--pids-limit`,
`--read-only`, `--cap-drop`, cgroup-Limits).

Ein Container für den Runner würde daran nichts ändern: die schweren Prozesse laufen am
Runner vorbei unter `dockerd`. Er würde nur `git`/`python` einsperren und dafür
Docker-Socket, `/srv/challenge-e` und `~` durchreichen müssen, damit der Shell-Executor
überhaupt arbeiten kann — mehr Teile bei gleicher Wirkung.

`concurrent = 2` ist der Grund, warum `unit-tests`, `hooks` und `ci-lint` wirklich
gleichzeitig laufen: in der Pipeline sind sie längst parallel (gleiche Stage, kein `needs`),
aber ein Runner mit einem Slot führt sie nacheinander aus. `deploy` trägt
`resource_group: tankstelle-schwer` — Deploys laufen nie gleichzeitig, egal wie viele Slots
frei sind. `run-check` hängt bewusst nicht mehr in dieser Gruppe: Läufe sind je Sitzung
isoliert und über `--release` an ihre Images gepinnt, deshalb dürfen mehrere Pipelines
gleichzeitig Teilmengen prüfen (siehe „Teile einer Alpha-Version parallel prüfen").

Kein Container-Executor: der Shell-Executor soll auf der Maschine arbeiten (Docker,
`/srv/challenge-e`, Repo). In einem Container müsste man Docker-Socket und Verzeichnisse
durchreichen, und die Pfade im Job wären andere als in den Skripten.

## Was es nicht mehr gibt

| Früher | Heute | Warum |
| --- | --- | --- |
| `scripts/ci-deploy.sh`, `scripts/push-to-vm.sh` | `deploy` ruft `deploy-release.sh` lokal auf | der Runner läuft auf der VM; kein Bundle-Transfer |
| `scripts/fetch-results.sh`, `scripts/watch-session.sh` | Artefakt `check-results/` am Job | Ergebnisse kommen mit der Pipeline |
| CI-Variablen `CE_DEPLOY_KEY` (File) und `CE_DEPLOY_HOST` | für den Deploy keine CI-Variablen nötig; einzige Variable ist `CE_CHANGELOG_TOKEN` | ohne SSH-Deploy gibt es nichts zu übergeben; der Changelog-Job braucht einen Schreib-Token (siehe `docs/commits.md`) |
| Deploy-Key `~/.ssh/ce_deploy` | gelöscht, Eintrag aus `authorized_keys` entfernt | kein Schlüssel, der irgendwo liegt |
| `VERSION`-Datei im Repo | Version aus Tags (`next_version.py`) | keine Konflikte zwischen parallelen MRs |
| `release:`-Keyword / `release-cli` | `scripts/create-release.sh` über die API | `release-cli` fehlt im Image (Job starb mit 127) |
| SSH für alles | SSH nur noch für den Report-Viewer-Tunnel | alles andere läuft über den Runner |

## Fehlermeldungen und was sie bedeuten

| Meldung | Ursache | Was tun |
| --- | --- | --- |
| `prepare environment: exit status 1` | `builds_dir` unbrauchbar oder `~/.bash_logout` liefert 1 (siehe oben) | Selbsttest oben; `install-gitlab-runner-user.sh` erneut laufen lassen |
| Job bleibt `pending`, „no runners that match" | Runner hat den Tag nicht oder ist offline | `--status`, GitLab-Eintrag prüfen (Tag `tankstelle`) |
| `default config contains unknown keys: variables` | `variables:` unter `default:` | `variables:` auf oberste Ebene (so steht es jetzt) |
| `script config should be a string or a nested array of strings` | unquotierter Doppelpunkt in einem `script`-Eintrag | Eintrag in Anführungszeichen setzen (`tests/test_ci_config.py` prüft das) |
| `The model … does not exist` | Modellname mit falschem Präfix an der API | im Agenten `openai/<id>`, direkt an der API nur `<id>` |
| `TEAM_FILE fehlt` (exit 78) | `~/team.json` fehlt auf der VM | Datei anlegen, Modus 600 |
| `vm-check: unbekannte Item-IDs` (exit 68) | `ITEM`/`--only` enthält eine ID, die im Katalog nicht vorkommt (z. B. `A1` statt `A01`) | ID korrigieren; die Meldung nennt die gültigen IDs. Ohne diese Prüfung wäre der Lauf still „0/0“ und grün |
| `Release <x> liegt nicht unter /srv/challenge-e/releases` (exit 78) | Tag-Pipeline mit `RUN_ONLY=1` oder ohne vorherigen Deploy | diesen Tag einmal ohne `RUN_ONLY` deployen, danach prüfen |
| `create-release: nur in der Pipeline` | `create-release.sh` von Hand gestartet | Tag von Hand mit `git tag`/`git push`, oder Pipeline benutzen |
| `changelog: CE_CHANGELOG_TOKEN fehlt` | `changelog` soll `CHANGELOG.md` nach `main` pushen, aber der Token fehlt | Project Access Token (Rolle Maintainer, Scope `write_repository`) anlegen und **maskiert** als `CE_CHANGELOG_TOKEN` in Settings → CI/CD → Variables hinterlegen |
| MR ist grün, Merge-Knopf grau | „Pipelines must succeed" plus fehlende Rechte, oder Branch hinter `main` | Pipeline prüfen, Branch rebasen (siehe `docs/commits.md`) |
| Push auf einen Branch, dessen MR **schon gemergt** ist | GitLab löscht beim Merge den Quellbranch; der Push legt ihn neu an, aber **keinen** neuen MR — der Commit hängt ohne MR da | neue Arbeit von `origin/main` abzweigen (`git switch -c <neu> origin/main`), den Commit per `cherry-pick` mitnehmen, den wiederangelegten Branch löschen (`git push origin --delete <alt>`) |
