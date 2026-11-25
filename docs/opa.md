# OPA — Engine-Anbindung in Schritten

Stand: **2026-11-25**. Schritte 3 und 4 fertig (Client, Fail-closed, Schalter, Datenexport),
Entscheidungen getroffen (siehe unten). Der Umbau läuft auf `refactor/opa-engine`; `main`
entscheidet in Python. Der Wasm-Transport ist beschlossen, aber noch nicht gebaut: heute
spricht `service/opa.py` HTTP, weil das für Entwicklung und Parität genügt.

## Entscheidungen

| # | Frage | Entscheidung |
|---|---|---|
| 1 | Fail-closed auch für Patches? | **Ja, beide Pfade.** Ein Ausfall sperrt Datei-Stück und Befehl. |
| 2 | Wann wird umgeschaltet? | **Erst wenn Rego vollständig ist.** Dann Default `opa`, dann fallen die Python-Regeln weg. |
| 3 | Wie läuft die Engine? | **Wasm im Guard-Prozess.** Kein Daemon, kein Port, kein Netz. |
| 4 | Was zuerst? | **Befehle (`command.rego`), dann Dateien (`patch.rego`).** |
| 5 | Wer entscheidet `warn`/`off`? | **Rego**, liefert `mode` je Befund. Der Vertrag nach außen bleibt unverändert. |

Zu 2, weil es das Projekt über den Umbau hinaus prägt: bis zur vollständigen Umsetzung
bleibt `OPA_READY = False` und Python entscheidet. Nach dem Umschalten ist Rego die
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
| `opa` | Rego | Zielzustand — **bis zur Vollständigkeit gesperrt** (`OPA_READY = False`) |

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
| Wasm | Betrieb (Ziel) | `CE_OPA_BUNDLE` (Pfad zum `.wasm`), `CE_OPA_ENGINE=wasm` |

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

## Wasm im Detail

Bauen (einmal je Release, im Image-Build):

    opa build -t wasm -e ce/decision -o policy.tar.gz policy/rego/
    # policy.tar.gz enthält policy.wasm, data.json, .manifest

Gemessen am 25.11. mit OPA 1.22.4 und dem Prototyp-Regelwerk:

    Bundle            58 KB (gzip)
    policy.wasm      142 KB
    OPA als Prozess   39,8 MB RSS  — das ist der Daemon, den Wasm ersetzt

Die Exporte des Moduls (aus der Binärdatei gelesen, nicht aus der Doku abgeschrieben):

    Importe   env.opa_builtin0..4, env.opa_abort, env.memory
    Exporte   memory, opa_malloc, opa_free, opa_json_parse, opa_json_dump,
              opa_value_parse, opa_value_dump, opa_eval_ctx_new,
              opa_eval_ctx_set_input, opa_eval_ctx_set_data,
              opa_eval_ctx_set_entrypoint, opa_eval_ctx_get_result,
              eval, opa_eval, entrypoints, builtins, opa_wasm_abi_version

Ablauf eines Aufrufs:

    1. Host legt linearen Speicher an, übergibt ihn als env.memory
    2. opa_malloc(len) -> Zeiger; Eingabe-JSON hineinschreiben
    3. opa_json_parse(zeiger, len) -> Wert (data und input getrennt)
    4. opa_eval_ctx_new(); set_data, set_input, set_entrypoint(id)
    5. eval(ctx) -> Ergebniszeiger
    6. opa_json_dump(ergebnis) -> JSON lesen, Speicher freigeben

`opa_eval` ist der Schnellweg für dasselbe (data und input als Bytes in einem Aufruf).

Was der Host liefern muss: die sechs Importe. `opa_builtin0..4` sind nur für Builtins
nötig, die nicht mitkompilieren (etwa `http.send`, `time.now_ns`) — unsere Regeln nutzen
nur Regex-, String- und Mengenfunktionen, `builtins()` bleibt leer. `opa_abort` muss
trotzdem als Ausnahme implementiert werden, sonst hängt der Guard bei einem Trap.

Grenzen, die daraus folgen:

    kein Hot-Reload      jede Regel- oder Musteränderung verlangt einen Neubau
    data.json im Bundle  Grenzen und Listen ändern heißt ebenfalls neu bauen
    kein REPL, keine Decision Logs; `opa test` läuft auf dem Rego-Quelltext, nicht
                         auf dem Wasm — die Regeltests bleiben also unverändert
    eigener Glue         ~40 Zeilen ABI-Schicht; ändert OPA die ABI, fällt es beim
                         Bauen auf, nicht zur Laufzeit

Der Gewinn: das Modul kann nichts außer rechnen. Keine Syscalls, kein Dateisystem, kein
Netz. Bei zwanzig parallelen Läufen laufen zwanzig Guard-Container und null Daemons.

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

## Betrieb

Der Guard-Container lädt das Bundle beim Start (Pfad aus `CE_OPA_BUNDLE`, im Image unter
`/app/policy/policy.wasm`). Kein Port, kein zweiter Prozess, keine Netzfreigabe. Ein
Neubau des Images ist bei Policy-Änderungen nötig; das ist derselbe Weg wie heute, wo
`rules.py` im Image liegt. Ein Mount für heiße Updates wäre möglich, würde aber die
Eigenschaft aufgeben, dass der Image-Digest das Verhalten festlegt — bewusst nicht.

## Nachweis (Stand Schritt 4)

    make test                            383 Tests, OK (~10 s, ohne Docker, ohne Netz)
    make policy-check                    43 Patches, 53 Befehle identisch
    make policy-data                     data.json == policy_data.py
    tests/test_opa_client.py             16 Tests: Form, Timeout, geschlossener Port, kaputtes JSON
    tests/test_policy_engine_switch.py   16 Tests: Schalter, Sperre, Schatten, Fail-closed,
                                         Köderwert wird maskiert
    tests/test_policy_data_export.py     14 Tests: Export, Flags, RE2-Eignung, Abweichungen

Belegt ist damit: der Schalter ist wirkungslos, solange `python` gilt (kein OPA-Aufruf),
`opa` ist gesperrt, `both` ändert keine Entscheidung, jeder Ausfall sperrt, und die Daten,
die Rego später bekommt, sind mit dem Python-Modul byte-gleich. Der Wasm-Transport ist
noch nicht im Code; die Client-Tests decken den HTTP-Weg ab, der dafür bleibt.

## Offen (Schritte 5–8)

1. `command.rego` — 10 Befehls-Regeln (der Prototyp in `scratch/opa-demo/` ist Vorlage)
2. `patch.rego` — 10 Datei-Regeln; Auswahl über `severity`, Gleichstand alphabetisch
3. Wasm-Backend in `service/opa.py` (zweiter Transport neben HTTP), Bundle-Bau im Makefile
4. Parität als Test im Repo (Golden Master, Grenzfälle, `result.json`-Vertrag)
5. `opa test`-Job, Bundle ins Image, Rollback
