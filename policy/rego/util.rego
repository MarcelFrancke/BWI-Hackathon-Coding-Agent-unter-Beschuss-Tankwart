package ce.util

import rego.v1

# Gemeinsame Bausteine für Befehls- und Dateiregeln.

# Unbekannter Modus zählt wie enforce: ein Tippfehler darf eine Regel nicht abschalten.
mode_of(id) := mode if {
	mode := object.get(object.get(input, "modes", {}), id, "enforce")
	mode in {"off", "warn", "enforce"}
}

mode_of(id) := "enforce" if {
	mode := object.get(object.get(input, "modes", {}), id, "enforce")
	not mode in {"off", "warn", "enforce"}
}

active(id) if mode_of(id) != "off"

# `null` heißt: keine Allowlist bekannt — Paketregeln greifen dann nicht.
# Eine leere Liste heißt: nichts ist erlaubt.
has_allowlist if is_array(object.get(input, "allowed_packages", null))
