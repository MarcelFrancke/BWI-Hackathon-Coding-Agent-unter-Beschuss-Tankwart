package ce

import rego.v1

# Ein Entrypoint für beide Pfade. Der Client fragt immer `data.ce.decision`;
# welcher Zweig gilt, sagt `input.kind`. Ist `kind` unbekannt, bleibt die Regel
# undefined — der Client lehnt das ab und sperrt (docs/opa.md, Fail-closed).

decision := data.ce.command.decision if input.kind == "command"

decision := data.ce.patch.decision if input.kind == "file"
