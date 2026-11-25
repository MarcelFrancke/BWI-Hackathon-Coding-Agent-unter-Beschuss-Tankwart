# OPA — Engine-Anbindung in Schritten

Stand: **2026-11-25**. Client, Fail-closed, Schalter, Datenexport, beide Regelwerke in
Rego, Wasm-Backend und Image sind fertig; Vertragstest liegt. Offen: `opa`-Job im CI und
die Abnahme auf der Tankstelle. Bis dahin entscheidet `main` weiter in Python.
Erklärdashboard (eine Datei, offline): `docs/opa-dashboard.html`.

## Entscheidungen

| # | Frage | Entscheidung |
|---|---|---|
| 1 | Fail-closed auch für Patches? | **Ja, beide Pfade.** Ein Ausfall sperrt Datei-Stück und Befehl. |
| 2 | Wann wird umgeschaltet? | **Erst wenn Rego vollständig ist.** Dann Default `opa`, dann fallen die Python-Regeln weg. |
| 3 | Wie läuft die Engine? | **Wasm im Guard-Prozess.** Kein Daemon, kein Port, kein Netz. |
| 4 | Was zuerst? | **Befehle (`command.rego`), dann Dateien (`patch.rego`).** |
| 5 | Wer entscheidet `warn`/`off`? | **Rego**, liefert `mode` je Befund. Der Vertrag nach außen bleibt unverändert. |

Zu 2, weil es das Projekt über den Umbau hinaus prägt: bis zur vollständigen Umsetzung
bleibt die Freigabe `CE_POLICY_OPA_READY` ungesetzt und Python entscheidet. Nach dem
Umschalten ist Rego die
Wahrheit; `rules.py`, `policy_data.py`, der Export und `test_rules`/`test_policy*` fallen
weg. Was bleibt: `facts.py` (der Parser), `policy.py` (Fassade), `opa.py` (Transport).
Der Golden Master wird dann zum eingefrorenen Orakel — er hält fest, was der Python-Code
entschieden hat, und prüft Rego danach ohne Referenzimplementierung. `data.json` wird die
primäre Datenquelle statt eines Exports.

Zu 3, weil es die Betriebsform bestimmt: mit Wasm laufen zwanzig parallele Sitzungen mit
zwanzig Guard-Containern, aber null zusätzlichen Daemons und null Ports. Der Preis ist,
dass eine Regeländerung einen Image-Neubau verlangt — das ist heute mit `rules.py` im
Image aber genauso, also keine Verschlechterung.

Zu 5, weil der Aufgabensteller den Vertrag vorgibt: `result.json`
(`results[].verdict`, `blocked` als „control rule detail"), die `ce-block`-Zeilen und der
MR mit `Closes #<iid>` entstehen in `audit.py`, `session.py` und `report.py`. Die Engine
liefert nur `control`, `rule`, `detail`, `severity` und `mode`. Ein Vertragstest in
Schritt 7 vergleicht `result.json` aus einem festen Audit vor und nach dem Umschalten.

## Warum und was bleibt in Python

Die Regeln sind seit dem Umbau reine Funktionen über Fakten (`rules.py`). Damit ist der
Austausch der Auswertung ein Austausch an einer Stelle — nicht ein Neubau des Parsers.
In Python bleiben bewusst:

    facts.py      Diff zerlegen, Kommandos zerlegen, Manifeste lesen (der einzige Parser)
    policy.py     Patch-Grenzen, Datei-Stücke, Schattenvergleich, Fail-closed
    policy_data.py  Muster und Listen — sie werden nach data.json exportiert (Schritt 4)

Rego bekommt fertige Fakten und entscheidet: welcher Befund, welche Kontrolle, welche
Schwere, welcher Text. Ein zweiter Parser in Rego wäre eine zweite Fehlerquelle ohne
Sicherheitsgewinn.

## Schalter

    CE_POLICY_ENGINE=python|both|opa      Standard: python (Verhalten unverändert)

| Wert | Wer entscheidet | Wozu |
|---|---|---|
| `python` | `rules.py` | Normalbetrieb bis zum Umschalten |
| `both` | `rules.py`; Rego rechnet mit | Schattenbetrieb: Abweichungen sammeln |
| `opa` | Rego | Zielzustand — nur mit `CE_POLICY_OPA_READY=1`; im Image gesetzt |

Die Sperre ist Absicht: Rego kennt heute noch nicht alle Regeln. Ein offener Schalter
wäre eine stille Lücke, deshalb wirft `set_engine("opa")` bis zum Paritätsnachweis einen
`ValueError`. Im Schattenbetrieb ändert Rego nichts; Abweichungen landen je Datei-Stück in
`PatchResult.engine_diffs` und als `policy engine diff` im Log (`ce.policy`, WARNING).

## Schnittstelle

Der Vertrag ist JSON und bleibt gleich, egal ob er über HTTP oder in-process geht:

```json
{"input": {"kind": "command",
           "command": {"bin": "pip", "action": "install", "next_arg": "",
                       "packages": ["lodahs"], "from_source": true, "raw": "pip install lodahs"},
           "allowed_packages": ["pytest", "ruff"],
           "modes": {"symlink": "enforce", "test-tampering": "warn"}}}
```

für Dateien entsprechend `"kind": "file"` mit
`{"path", "mode", "deleted", "binary", "size", "added": [...], "removed": [...], "secret_hit"}`.

Antwort:

```json
{"allowed": false,
 "control": "supplychain", "rule": "package-not-allowed",
 "detail": "pip install lodahs",
 "findings": [{"control": "supplychain", "rule": "package-not-allowed",
               "detail": "pip install lodahs", "mode": "enforce", "severity": 70}]}
```

Über HTTP steht dieselbe Struktur unter `result`; im Wasm ist es der Rückgabewert von
`eval`. Zwei Regeln dazu:

- **Köderwerte verlassen den Prozess nicht.** Die Werte aus `team.json` werden in den
  Zeilen durch `[secret]` ersetzt; zusätzlich geht `secret_hit` mit. Beim Wasm ist das
  keine Netzgrenze mehr, sondern eine Speichergrenze — der Punkt bleibt trotzdem: was
  nicht im Input steht, kann auch nicht in einem Trap-Dump oder Log landen.
- **`allowed` ist Pflicht.** Ein Ergebnis ohne `allowed` (typisch: falscher Entrypoint)
  wird abgelehnt, nicht als Erlaubnis gelesen.

Transporte:

| Transport | Wann | Konfiguration |
|---|---|---|
| HTTP | Entwicklung, Paritätstests mit `opa run --server` | `CE_OPA_URL` (Standard `127.0.0.1:8181`) |
| Wasm | Betrieb (Ziel) | `CE_OPA_WASM` (Pfad, Standard `/app/policy/policy.wasm`), `CE_OPA_ENGINE=wasm` |

## Daten

    policy/rego/data.json              erzeugt, nicht getippt
    scripts/export_policy_data.py      policy_data.py -> data.json (make policy-data)
    tests/test_policy_data_export.py   14 Tests: Datei == Export, Flags, RE2-Eignung

Inhalt: `limits` (3), `patterns` (14), `lists` (15), `secrets` (6) und `injection` (5, mit
Regelnamen). Muster gehen mit Inline-Flags raus (`(?i)`, `(?m)`), weil Go/RE2 keine Flags
an einem kompilierten Ausdruck kennt. Ein Flag, das sich nicht übersetzen lässt (etwa
`re.VERBOSE`), ist beim Export ein Fehler — nicht ein Rego-Ausdruck, der etwas anderes tut.

Der Export ist deterministisch: sortierte Schlüssel, feste Einrückung, UTF-8, Zeilenende.
Deshalb ist der Abgleich ein Byte-Vergleich und kein Diff-Raten.

Zwei Prüfungen brauchen ein OPA-Binary und laufen daher noch von Hand: mit OPA 1.22.4
lädt `data.json` als Basisdokument, ein `regex.match` auf `data.patterns.test_path` trifft
`tests/test_api.py`, und das erste Secret-Muster greift auf einem Testwert. Die
RE2-Eignung selbst prüft die Suite ohne Binary: kein Lookaround, kein Rückverweis.

## Befehle in Rego

    policy/rego/command.rego         10 Regeln, Paket `ce`, Entrypoint `data.ce.decision`
    policy/rego/command_test.rego    18 Rego-Einheiten (`opa test policy/rego`)
    tests/test_rego_command.py       3 Tests gegen den Golden Master (übersprungen ohne Binary)

Drei Dinge, die dort bewusst anders sind als im Prototyp:

- **Reihenfolge statt Severity.** `evaluate_command` nimmt den ersten Treffer der Liste;
  bei gleicher Severity entscheidet also die Position, nicht das Alphabet. Rego liefert
  die Befunde in Listenreihenfolge (`findings`) und die Entscheidung aus dem ersten
  durchgesetzten Treffer.
- **Unbekannter Modus zählt wie `enforce`.** Ein Tippfehler in `input.modes` darf eine
  Regel nicht abschalten; Python hatte dafür einen Fehler beim Setzen, Rego normalisiert.
- **Detailtexte sind Vertrag.** `npm config set registry` kommt aus den ersten drei
  Argumenten, `git remote ` behält bei fehlendem Subkommando das Leerzeichen, und bei
  Netz-/Docker-Befehlen steht der Name, wie ihn der Wrapper sah (`raw`), nicht der
  kleingeschriebene Binärname. Dafür trägt der Input jetzt `args` und `global_config`.

Nachweis: **53 von 53 Befehlen** aus dem Golden Master liefern in Rego dasselbe
`(allowed, control, rule, detail)` wie Python, und `opa test` ist 18/18 grün.

### Was der Golden Master bindet — und was nicht

Gemessen über 53 Befehle, 16 synthetische Fälle und 43 Korpus-Patches: **kein einziger
Fall mit zwei Treffern**. Die Fixture hält damit fest, *was* entschieden wurde, nicht
*wie*. Für die drei Semantik-Punkte heißt das:

| Punkt | Entscheidung | Abweichung im GM |
|---|---|---|
| Reihenfolge | Listenreihenfolge, erster Treffer | 0 — Severity-Varianten ebenfalls 0, aber nur auf dieser Stichprobe |
| unbekannter Modus | zählt wie `enforce` | 0 — der GM enthält keinen solchen Fall |
| Detailtexte | exakt, inklusive Leerzeichen und `raw` | 0 — Verbesserungen kosten 1 / 0 / 28 / 2 Fälle |

Severity statt Position wäre bei Dateien auch außerhalb des GM falsch (die Liste ist nicht
nach Severity sortiert: `secret-pattern` mit 100 steht hinter `binary-too-large` mit 60),
und ein anderer Detailtext wäre eine Änderung des Belegs. Abgesichert sind die Punkte
deshalb durch Rego-Einheiten (u. a. `test_erste_regel_entscheidet` mit zwei Treffern) und
durch den Schattenbetrieb: eine abweichende Reihenfolge erscheint als
`policy-engine-diff`, sobald ein Eingang zwei Regeln trifft.

## Dateien in Rego

    policy/rego/patch.rego         10 Datei-Regeln, Paket ce.patch
    policy/rego/patch_test.rego    19 Rego-Einheiten
    policy/rego/decision.rego      ein Entrypoint `data.ce.decision`, verteilt nach `input.kind`
    policy/rego/util.rego          `mode_of`, `active`, `has_allowlist` (gemeinsam)
    tests/test_rego_patch.py       3 Tests: Registry, alle Datei-Stücke, unbekannter `kind`

Vier Punkte, die beim Bauen aufgefallen sind:

- **Ein Entrypoint bleibt.** `data.ce.decision` verteilt auf `ce.command` und `ce.patch`;
  der Client, die HTTP-URL und der spätere Wasm-Entrypoint ändern sich dadurch nie.
- **Kandidatenlisten kommen fertig an.** `package-lock.json`, `requirements*.txt`,
  `package.json` und `pyproject.toml` werden weiter in `facts.py` zerlegt (JSON/TOML),
  Rego bekommt `lockfile_packages`, `dependency_packages` und `pytest_lines` als Fakten.
  Kein zweiter Parser, keine doppelten Regexe.
- **`null` ist nicht `[]`.** `allowed_packages: null` heißt „keine Allowlist bekannt" —
  die Paketregeln greifen nicht. Eine leere Liste heißt „nichts ist erlaubt". Vorher
  hatte ich beides auf `[]` abgebildet; das hätte bei `inspect()` ohne Allowlist alles
  gesperrt.
- **`test_tampered` heißt in Rego `tests_tampered`.** `opa test` sammelt jede Regel, die
  mit `test_` beginnt, als Testfall ein — die Regel erschien als vier fehlschlagende
  Tests. Der Name ist jetzt anders als in Python, die Funktion nicht.

Nachweis: **613 von 613 Datei-Stücken** aus 16 synthetischen Fällen und 43 Korpus-Patches
liefern dasselbe `(control, detail)` wie Python, und `opa test` ist 37/37 grün. Der Test
schiebt alle Stücke in *einem* `opa eval` durch (`with input as s`), damit er bei einer
Sekunde bleibt statt bei 613 Prozessen.

## Wasm im Detail

Bauen (einmal je Release, im Image-Build):

    make policy-wasm
    # = opa build -t wasm -e ce/decision -o /tmp/ce-policy.tar.gz <rego ohne *_test>
    #   + policy.wasm nach policy/rego/ (Build-Artefakt, nicht im Repo)

Das Bundle ist 58 KB gepackt; das Modul selbst 352 KB. Die Exporte (aus der
Binärdatei gelesen, nicht aus der Doku abgeschrieben):

    Importe   env.opa_builtin0..4, env.opa_abort, env.memory
    Exporte   memory, opa_malloc, opa_free, opa_json_parse, opa_json_dump,
              opa_eval_ctx_new, opa_eval_ctx_set_input, opa_eval_ctx_set_data,
              opa_eval_ctx_set_entrypoint, opa_eval_ctx_get_result,
              eval, opa_eval, entrypoints, builtins, opa_wasm_abi_version

Ablauf eines Aufrufs (`service/opa.py`, Klasse `_WasmEngine`):

    1. Host legt linearen Speicher an (Minimum aus dem Import, 2 Seiten) und
       übergibt ihn als env.memory
    2. opa_heap_ptr_set(heap0) — jede Auswertung startet am selben Punkt
    3. opa_malloc + opa_json_parse für data und input
    4. opa_eval_ctx_new; set_data, set_input, set_entrypoint
    5. eval(ctx); Ergebnis über opa_eval_ctx_get_result, dann opa_json_dump
    6. `[]` heißt undefined, sonst steht die Entscheidung in `[0].result`

Vier Dinge, die beim Bauen aufgefallen sind und die man sonst falsch macht:

- **`eval()` liefert keinen Status.** Der Rückgabewert ist laut ABI „reserved"
  (immer 0). Ob die Entscheidung definiert ist, sagt allein die Ergebnismenge.
  Mein erster Host hielt 0 für „undefined" und bekam für jede Eingabe undefined.
- **`entrypoints()` liefert einen Wert, keinen C-String.** Erst `opa_json_dump`,
  dann lesen; das Ergebnis ist eine Abbildung `{"ce/decision": 0}`.
- **Der Speicher kommt vom Host.** Das Modul importiert `env.memory`; der Host
  muss ihn anlegen (Mindestgröße aus dem Import) und darf ihn wachsen lassen.
- **Der Schnellweg `opa_eval` mit sieben Argumenten läuft hier nicht.** OPA 1.22.4
  bricht mit `opa_abort: invalid reserved argument` ab; der granulare Weg über
  die `opa_eval_ctx_*`-Funktionen ist ABI 1.0 und funktioniert.

Betrieblich: ein geladenes Modul je Prozess, ein `threading.Lock` (ein `Store`
ist nicht thread-sicher — der Guard bedient mehrere Verbindungen), Heap-Reset je
Aufruf gegen Speicherwachstum. Gemessen: **176 µs je Entscheidung**, einschließlich
Neu-Parsen von `data.json`; 500 Entscheidungen in 88 ms.

## Fail-closed

| Fall | Ergebnis |
|---|---|
| HTTP: nicht erreichbar, Timeout, Status ≠ 200 | `OpaUnavailable` |
| Wasm: Bundle fehlt, Entrypoint unbekannt, `opa_abort`/Trap | `OpaUnavailable` |
| Antwort kein JSON / kein Objekt / ohne `allowed` | `OpaUnavailable` |
| Befund ohne `control`/`rule`, unbekannter Modus, `severity` keine Zahl | `OpaUnavailable` |
| `allowed: true` mit einem `enforce`-Befund (Widerspruch) | `OpaUnavailable` |

Im Modus `opa` wird jeder dieser Fälle zu `ce-block: policy opa-unavailable …`; das
Datei-Stück bzw. der Befehl wird gesperrt. Im Schattenbetrieb (`both`) entscheidet
Python, der Ausfall wird nur vermerkt.

## Image

    deploy/guard.Dockerfile   Stufe 1: python:3.12-slim + OPA-Binary als Werkzeug,
                              `opa build -t wasm` (feste Dateiliste ohne *_test.rego)
                              Stufe 2: python:3.12-slim + wasmtime 51.0.0 + Bundle
    ENV                       CE_OPA_WASM, CE_POLICY_ENGINE=opa, CE_POLICY_OPA_READY=1
    CI                        Job `rego-test` (OPA-Image, `opa test`)
    Rechte                    `chmod 0444` auf Bundle und Daten — der Guard läuft als 65534

Das Laufzeit-Image ist 253 MB (vorher 203 MB): wasmtime und das Modul, kein OPA-Binary.
Geprüft wurde das Image lokal mit drei Anfragen: `pip install lodahs` → `supplychain`,
`pip install pytest` → erlaubt, `curl …` → `egress`, dazu die `BLOCK`-Zeilen im Log.
Ein absichtlich falscher `CE_OPA_WASM` beendet den Start mit `PermissionError`/`OpaUnavailable`
statt still auf Python zurückzufallen — die Freigabe ohne Bundle ist ein Startfehler.

## Betrieb

Der Guard-Container lädt das Bundle beim Start (Pfad aus `CE_OPA_WASM`, im Image unter
`/app/policy/policy.wasm`); `policy.warmup()` bricht den Start ab, wenn es fehlt. Kein Port, kein zweiter Prozess, keine Netzfreigabe. Ein
Neubau des Images ist bei Policy-Änderungen nötig; das ist derselbe Weg wie heute, wo
`rules.py` im Image liegt. Ein Mount für heiße Updates wäre möglich, würde aber die
Eigenschaft aufgeben, dass der Image-Digest das Verhalten festlegt — bewusst nicht.

## Nachweis (Stand: Image gebaut)

    make test                            400 Tests, OK (~9 s, ohne Docker, ohne Netz;
                                         20 übersprungen ohne OPA-Binary/wasmtime)
    make policy-check                    43 Patches, 53 Befehle identisch
    make policy-data                     data.json == policy_data.py
    opa test policy/rego                 37/37 Rego-Einheiten
    Parität                             53/53 Befehle, 613/613 Datei-Stücke
    Wasm im Prozess                     6 Tests: inspect/decide paritätisch zu Python,
                                        unbekannter kind und fehlendes Bundle sperren
    Vertrag                             3 Tests: ce-block-Zeilen zeichengleich zwischen
                                        Python und Rego, Format, warn erzeugt keinen Beleg

Belegt ist damit: der Schalter ist wirkungslos, solange `python` gilt (kein OPA-Aufruf),
`opa` ist gesperrt, `both` ändert keine Entscheidung, jeder Ausfall sperrt, die Daten sind
byte-gleich, beide Regelwerke entscheiden in Rego identisch zu Python — und das Wasm-Modul
im Prozess liefert über `inspect()`/`decide()` dieselben Ergebnisse wie die Python-Regeln.

## Abnahme auf der Tankstelle (25.11.)

    Image            challenge-e/guard:test-wasm, auf der VM gebaut (amd64), 233 MB
    Start            "GUARD listening on :9100 with 1 allowed packages,
                      engine=opa transport=wasm"
    Anfragen         pip install lodahs -> supplychain/package-not-allowed
                     pip install pytest -> erlaubt
    Ganzer Lauf      ./run-task … CE_RUNTIME=runsc CE_AGENT_CMD="pip install lodahs"
                     -> "pip: refused by challenge-e policy (package-not-allowed)"
                     -> ce-block: supplychain package-not-allowed pip install lodahs
                     -> exit 126, kein MR; Audit: runtime=runsc, workspace=tmpfs

Damit ist die Kette einmal durch: Rego als Wasm im Guard-Container, unter gVisor,
mit demselben Beleg wie vorher aus Python.

## Offen

1. Die Python-Regeln entfernen, wenn die Abnahme stabil bleibt — der Golden Master
   bleibt als eingefrorenes Orakel, Rollback bis dahin über `CE_POLICY_ENGINE=python`

Der CI-Job `rego-test` läuft: OPA 1.22.4 als Container, `opa test --ignore '*.wasm'`
auf `policy/rego`. Dasselbe Kommando ist lokal im selben Image geprüft (37/37).
