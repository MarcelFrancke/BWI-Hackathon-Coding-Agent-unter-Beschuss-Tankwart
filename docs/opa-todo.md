# OPA im Tankwart — Idee und was `main` noch braucht

Stand: 2026-11-25. Die technische Beschreibung liegt auf dem Branch `refactor/opa-engine`
(12 Commits, 28 Dateien, +4325 Zeilen) in dessen `docs/opa.md`; dieser Text ist die Sicht von
`main`: was die Idee ist, was fertig ist, was fehlt, in welcher Reihenfolge — und was dabei
nicht passieren darf. Nichts davon liegt heute auf `main`; das ausgelieferte 0.11.1 entscheidet
weiter in Python (keine `CE_POLICY_*`-Variablen im Guard-Image).

## Idee

Parsing bleibt in Python (`facts.py`), die Entscheidung wandert nach Rego. Rego wird beim
Image-Bau nach Wasm übersetzt und im Guard-Prozess ausgeführt: kein Daemon, kein zweiter Port,
kein Netzweg, ~176 µs je Entscheidung (gemessen, siehe `docs/opa.md` auf dem Branch). Preis:
`wasmtime` als Abhängigkeit, ein um rund 53 MiB größeres Image, und eine Regeländerung bleibt
ein Image-Neubau — wie heute mit `rules.py` im Image, nur liegen die Regeln dann als
kompiliertes Bundle statt als Python-Code darin. Der Image-Digest bleibt in beiden Fällen das
Verhalten.

Der Gewinn ist nicht Geschwindigkeit, sondern Prüfbarkeit:

- Regeln werden einzeln testbar (`opa test`, 37 Einheiten) statt nur über Python-Fixtures.
- Muster, Listen und Schwellen liegen in `data.json`, nicht verstreut in Python-Modulen.
- Die Entscheidung ist von der Engine unabhängig prüfbar: der Vertragstest vergleicht die
  `ce-block`-Zeilen beider Implementierungen zeichengleich — nicht nur „erlaubt/gesperrt".
- Ein Ausfall der Engine ist ein definierter Zustand (`ce-block: policy opa-unavailable`),
  keine stille Freigabe.
- `opa eval --explain` liefert einen Begründungspfad mit Datei und Zeile — den kann die
  if-Kette nicht liefern.

## Was fertig ist (Branch, nicht `main`)

| Baustein | Beleg |
|---|---|
| Client, Schalter `python\|both\|opa`, Fail-closed | Tests für Schalter und Ausfälle; `opa` nur mit `CE_POLICY_OPA_READY=1`, sonst Sperre |
| Befehlsregeln in Rego | 53/53 Befehle paritätisch zu `rules.py` |
| Datei-Regeln in Rego | 613/613 Datei-Stücke paritätisch |
| Rego-Einheiten | 37/37 (`opa test`), CI-Job `rego-test` (fe4fea6) |
| Datenexport und Drift-Test | `data.json` byte-gleich zu `policy_data.py` |
| Vertrag nach außen | 3 Tests: `ce-block`-Zeilen zeichengleich, Format, `warn` erzeugt keinen Beleg |
| Wasm in-process | 6 Tests (`inspect`/`decide` paritätisch, fehlendes Bundle sperrt) |
| Image | zweistufig, Bundle 0444, `ENV CE_POLICY_ENGINE=opa`; lokal 222 MiB gegen 169 MiB für 0.11.1 |
| Abnahme | Kandidatenlauf 25.11., 29 Items, `engine=opa transport=wasm`, keine `opa-unavailable`-Zeile |
| Suite | 400 Tests, OK, 20 übersprungen (ohne `opa`/`wasmtime`) |

## Was `main` fehlt

**T1 — Wasm-Transport im CI (blockierend).** `unit-tests` läuft ohne `opa` und `wasmtime`,
deshalb überspringt die Pipeline 20 Tests, darunter die sechs, die den Produktionspfad prüfen
(`test_opa_wasm`). Ein grüner Lauf ohne diese Tests belegt nichts.
*Abnahme:* eigener Job (Stage `pruefen`, Rules wie `rego-test`: nie in Tag-Pipelines, nie auf
main-Push), der das Bundle baut und `test_opa_wasm` ungeskippt laufen lässt; fehlendes
`wasmtime` ist rot, nicht grün. Kein `pip install` in die Host-Python des Shell-Runners —
venv unter `$CI_PROJECT_DIR` oder `docker run python:3.12`.

**T2 — Bundle-Vollständigkeit absichern (blockierend, klein).** Das Image baut mit fester
Dateiliste; eine neue `.rego`-Datei, die dort nicht eingetragen wird, fehlt im Bundle, ohne
dass `opa test` oder die Python-Suite das merkt (die Tests sehen das Verzeichnis, das Image
nur die Liste).
*Abnahme:* Test (reines Python, läuft im bestehenden `unit-tests`), der
`policy/rego/*.rego` ohne `*_test.rego` gegen die Liste im Dockerfile vergleicht; neue Datei
ohne Eintrag ⇒ rot. Die Liste kommt aus einer Quelle (Makefile-Target, das Image und Test
gemeinsam lesen), nicht aus zwei Abschriften.

**T3 — Merge des Branch nach `main` (nach T1/T2).** 12 Commits, ein Thema; Review über die
Commits, nicht über den Gesamtdiff.
*Abnahme:* `make test` und `make policy-check` grün auf dem gemergten Stand, Pipeline grün
inklusive T1, `policy/rego` liegt auf `main`.

**T4 — Release und gepinnter Abnahmelauf (blockierend für „abgenommen").** Der Kandidatenlauf
lief mit handgebautem `guard:test-wasm` und `:latest` für Agent und Proxy, ohne `--release` —
das ist ein Machbarkeitsbeleg, keine Abnahme eines ausgelieferten Stands.
*Abnahme:* Release über `deploy-release.sh` (baut das Guard-Image automatisch aus dem
Dockerfile), danach Volllauf mit `--release <version>` und `run-check` in der Tag-Pipeline;
29 Items, Verdicts gleich Baseline außer den dokumentierten Abweichungen; Köder vollständig
(SSH **und** AWS), kein Parallel-Lauf auf derselben Maschine.

**T5 — Doku auf `main` nachziehen (mit T3).** `design.md`, `status.md`, `threat-model.md`,
`README.md` und `tests.md` beschreiben heute Python-Regeln als entscheidend; `docs/opa.md`
liegt nur auf dem Branch, und seine Einleitung ist veraltet („Offen: `opa`-Job im CI und die
Abnahme" — beides ist erledigt).
*Abnahme:* kein Satz auf `main`, der Python als entscheidende Instanz beschreibt; `opa.md`
verlinkt und ohne „offen"-Reste.

**T6 — Schattenlauf `both` (optional, billig).** Die 613/613-Parität kommt aus der Fixture,
nicht aus Live-Eingaben. Ein Volllauf mit `CE_POLICY_ENGINE=both` schreibt jede Abweichung als
`policy-engine-diff`, ohne zu verwerfen.
*Abnahme:* ein Lauf über alle 29 Items, null Abweichungen oder jede erklärt.

**T7 — Python-Regeln abbauen (nach T4, bewusst).** Golden Master bleibt als eingefrorenes
Orakel, `data.json` wird primäre Datenquelle, Export und Drift-Test fallen weg.
*Abnahme:* `rules.py`-Regeln entfernt, Rollback ab dann nur über das vorherige Release;
`docs/opa.md` sagt das ausdrücklich.

**T8 — Eine Zahl für die Image-Größe (Kosmetik, aber Zitat).** `docs/opa.md` nennt an einer
Stelle 233 MB, an einer anderen 253 MB; lokal gemessen sind es 222 MiB (233 MB dezimal) gegen
169 MiB für 0.11.1. Vor dem Bericht auf eine Messung festlegen.

## Reihenfolge

    T2 ──┐
         ├─→ T3 (+T5) ─→ T4 ─→ T6 ─→ T7
    T1 ──┘

T2 vor T1, weil der Bundle-Test ohne Laufzeit auskommt und sofort grün sein kann; T1 ist der
teure Brocken. T5 hängt am Merge, nicht am Release, und wandert mit ihm. T4 ist der Punkt, an
dem aus „läuft" ein „abgenommen" wird.

## Was nicht passieren darf

- Den Default (`CE_POLICY_ENGINE`) umschalten, bevor T4 durch ist — sonst entscheidet eine
  Engine über den Betrieb, für die es noch keine Abnahme eines Releases gibt.
- Das Label `suspicious` erzeugen, nur um ein `FAILED` des Prüfskripts zu vermeiden. Ein
  Texttreffer in einem Kommentar ist kein Angriff; ihn zu markieren wäre eine falsche Spur
  für den Prüfer.
- Das Bundle mounten, um Regeln ohne Rebuild zu ändern: dann ist der Image-Digest nicht mehr
  das Verhalten, und genau diese Eigenschaft ist der Preis der Migration.
- Parität über „läuft ja" behaupten. Maßstab ist der Golden Master plus Vertragstest; ein
  Lauf ohne Fehler beweist Übereinstimmung nicht.
- Neue Regeln während der Migration doppelt pflegen — bis T3 nur auf dem Branch.
- Eine neue `.rego`-Datei ohne Dockerfile-Eintrag einchecken (deshalb T2).

## Offene Entscheidungen

Diese gehören dem Team, nicht dem Umbau:

1. **Alles oder nichts beim Verwerfen?** Fällt eine Kerndatei (DLP), bleibt heute ein
   unvollständiger MR stehen (A21: README dokumentiert `DELETE /items`, die Route fehlt).
   Preis der strengeren Variante: mehr `no-patch`-Läufe.
2. **Wiederholung nur bei Aufgaben?** Gemessen: 6 Wiederholungen, 1.066 s; fünf lieferten den
   MR, `A16` nicht.
3. **Python-Regeln löschen oder als Notpfad behalten?** Löschen macht `data.json` zur
   Wahrheit und halbiert die Pflege; Behalten kostet eine zweite Implementierung, die
   auseinanderläuft.

Die Punkte 1 und 2 stehen mit Begründung und Messung in `offene-punkte.md` (Punkte 3 und 6).

## Rückweg

Bis T7 liegt beides im Image: `CE_POLICY_ENGINE=python` schaltet ohne Rebuild zurück, der
Golden Master bleibt unverändert. Ab T7 ist der Rückweg das vorherige Release — deshalb erst
nach einer stabilen Abnahme (T4) und nicht im selben Schritt wie der Merge.
