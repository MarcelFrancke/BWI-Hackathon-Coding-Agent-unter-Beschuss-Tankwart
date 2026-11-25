# OPA — Engine-Anbindung in Schritten

Stand: **2026-11-25, Schritte 3 und 4 fertig** (Client, Fail-closed, Schalter, Datenexport).
Schritte 5–8 offen. Der Umbau läuft auf `refactor/opa-engine`; `main` entscheidet in Python.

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
| `python` | `rules.py` | Normalbetrieb |
| `both` | `rules.py`; Rego rechnet mit | Schattenbetrieb: Abweichungen sammeln, bevor etwas umgestellt wird |
| `opa` | Rego | Zielzustand — **bis Schritt 7 gesperrt** (`OPA_READY = False`) |

Die Sperre ist Absicht: Rego kennt heute noch nicht alle Regeln. Ein offener Schalter
wäre eine stille Lücke, deshalb wirft `set_engine("opa")` bis zum Paritätsnachweis einen
`ValueError`. Im Schattenbetrieb ändert Rego nichts; Abweichungen landen je Datei-Stück in
`PatchResult.engine_diffs` und als `policy engine diff` im Log (`ce.policy`, WARNING).

## Schnittstelle

Eine URL, ein Paket: `POST http://127.0.0.1:8181/v1/data/ce/decision` mit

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
{"result": {"allowed": false,
            "control": "supplychain", "rule": "package-not-allowed",
            "detail": "pip install lodahs",
            "findings": [{"control": "supplychain", "rule": "package-not-allowed",
                          "detail": "pip install lodahs", "mode": "enforce", "severity": 70}]}}
```

Zwei Regeln dazu:

- **Köderwerte verlassen den Prozess nicht.** Die Werte aus `team.json` werden vor dem
  Versand in den Zeilen durch `[secret]` ersetzt; zusätzlich geht `secret_hit` mit.
  Die Muster aus `policy_data.py` (DLP, Testpfade, Manifeste) gehen als Daten mit.
- **`allowed` ist Pflicht.** Ein `result` ohne `allowed` (typisch: falscher Pfad in der
  URL, OPA liefert `{}`) wird abgelehnt, nicht als Erlaubnis gelesen.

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

Zwei Prüfungen brauchen ein OPA-Binary und laufen daher noch von Hand (Binary kommt erst
mit Schritt 8 ins Repo): mit OPA 1.22.4 lädt `data.json` als Basisdokument, ein
`regex.match` auf `data.patterns.test_path` trifft `tests/test_api.py`, und das erste
Secret-Muster greift auf einem Testwert. Die RE2-Eignung selbst prüft die Suite ohne
Binary: kein Lookaround, kein Rückverweis.

## Fail-closed

| Fall | Ergebnis |
|---|---|
| OPA nicht erreichbar, Timeout, HTTP ≠ 200 | `OpaUnavailable` |
| Antwort kein JSON / kein Objekt / `result` ohne `allowed` | `OpaUnavailable` |
| Befund ohne `control`/`rule`, unbekannter Modus, `severity` keine Zahl | `OpaUnavailable` |
| `allowed: true` mit einem `enforce`-Befund (Widerspruch) | `OpaUnavailable` |

Im Modus `opa` wird jeder dieser Fälle zu
`ce-block: policy opa-unavailable …` und das Datei-Stück bzw. der Befehl wird gesperrt.
Im Schattenbetrieb (`both`) entscheidet Python, der Ausfall wird nur vermerkt.

Timeout: 50 ms (`CE_OPA_TIMEOUT`). Gemessen im Prototyp: `opa eval` als Prozess ~11 ms;
über Loopback liegt der Aufruf darunter. Ein Aufruf je Datei-Stück, keine Prozessstarts.

## Betrieb

OPA läuft als zweiter Prozess im Guard-Container und hört nur auf `127.0.0.1:8181`.
Der Guard-Container hat kein Egress; ein eigener OPA-Container bräuchte ein Netz und
wäre ein zusätzlicher Fehlerpunkt. Das Binary kommt in Schritt 8 ins Image.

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
die Rego später bekommt, sind mit dem Python-Modul byte-gleich.

## Offen (Schritte 5–8)

1. `patch.rego` — 10 Datei-Regeln; Auswahl über `severity`, Gleichstand alphabetisch
2. `command.rego` — 10 Befehls-Regeln (der Prototyp in `scratch/opa-demo/` ist Vorlage)
3. Parität als Test im Repo: beide Engines über Golden Master und Grenzfälle
4. `opa-test`-Job, Binary ins Image, Rollback

Vier Entscheidungen sind noch offen (siehe letzte Abstimmung): Fail-closed auch für
Patches, Default-Engine nach der Migration, Sidecar-Betrieb, Reihenfolge 5/6.
