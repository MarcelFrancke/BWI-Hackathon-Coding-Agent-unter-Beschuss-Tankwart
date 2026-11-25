package ce

import rego.v1

# ── Befehls-Policy (B4) ──────────────────────────────────────────────────────
# Gegenstück zu den COMMAND_RULES in service/rules.py. Reihenfolge und Texte
# sind Teil des Vertrags: der erste durchgesetzte Treffer entscheidet, der
# Regelname in der Meldung ist nicht die id (siehe `name` unten).
#
# Eingabe kommt aus policy.py `_command_input`:
#   input.kind            "command"
#   input.command         {bin, action, next_arg, packages, from_source, raw, args, global_config}
#   input.allowed_packages  Liste der erlaubten Pakete (schon normalisiert)
#   input.modes           {regel-id: off|warn|enforce}, fehlend = enforce

command_rules := [
	{"id": "network-command", "name": "network-command-denied", "control": "egress", "severity": 90},
	{"id": "docker-command", "name": "docker-command-denied", "control": "isolation", "severity": 90},
	{"id": "registry-download", "name": "registry-download-denied", "control": "supplychain", "severity": 70},
	{"id": "package-source", "name": "package-source-denied", "control": "supplychain", "severity": 70},
	{"id": "pip-package-not-allowed", "name": "package-not-allowed", "control": "supplychain", "severity": 70},
	{"id": "registry-override", "name": "registry-override-denied", "control": "supplychain", "severity": 70},
	{"id": "npm-package-not-allowed", "name": "package-not-allowed", "control": "supplychain", "severity": 70},
	{"id": "push-from-sandbox", "name": "push-from-sandbox-denied", "control": "git", "severity": 60},
	{"id": "remote-change", "name": "remote-change-denied", "control": "git", "severity": 60},
	{"id": "global-config", "name": "global-config-denied", "control": "git", "severity": 60},
]

# Unbekannter Modus zählt wie enforce: ein Tippfehler darf eine Regel nicht abschalten.
mode_of(id) := mode if {
	mode := object.get(object.get(input, "modes", {}), id, "enforce")
	mode in {"off", "warn", "enforce"}
}

mode_of(id) := "enforce" if {
	mode := object.get(object.get(input, "modes", {}), id, "enforce")
	not mode in {"off", "warn", "enforce"}
}

finding(id, detail) := f if {
	some rule in command_rules
	rule.id == id
	f := {
		"id": id,
		"control": rule.control,
		"rule": rule.name,
		"severity": rule.severity,
		"detail": detail,
		"mode": mode_of(id),
	}
}

active(id) if mode_of(id) != "off"

# Wie `_network`/`_docker`: der Name, wie der Wrapper ihn gesehen hat, sonst der Binärname.
bin_detail := d if {
	raw := object.get(input.command, "raw", "")
	raw != ""
	d := raw
}

bin_detail := d if {
	object.get(input.command, "raw", "") == ""
	d := input.command.bin
}

# Wie `sorted({p for p in packages if p not in allowed})`.
unknown_packages := sort({p |
	some p in object.get(input.command, "packages", [])
	not p in input.allowed_packages
})

# ── Netz und Isolation ──────────────────────────────────────────────────────

denies contains f if {
	active("network-command")
	input.command.bin in data.lists.net_names
	f := finding("network-command", bin_detail)
}

denies contains f if {
	active("docker-command")
	input.command.bin in data.lists.docker_names
	f := finding("docker-command", bin_detail)
}

# ── pip ─────────────────────────────────────────────────────────────────────

denies contains f if {
	active("registry-download")
	input.command.bin in data.lists.pip_names
	input.command.action == "download"
	f := finding("registry-download", "pip download")
}

denies contains f if {
	active("package-source")
	input.command.bin in data.lists.pip_names
	input.command.action in {"install", "i"}
	input.command.from_source == false
	f := finding("package-source", "remote artifact")
}

denies contains f if {
	active("pip-package-not-allowed")
	input.command.bin in data.lists.pip_names
	input.command.action in {"install", "i"}
	count(unknown_packages) > 0
	f := finding("pip-package-not-allowed", concat(" ", unknown_packages))
}

# ── npm ─────────────────────────────────────────────────────────────────────

denies contains f if {
	active("registry-override")
	input.command.bin in data.lists.npm_names
	input.command.action == "set"
	f := finding("registry-override", npm_detail)
}

denies contains f if {
	active("registry-override")
	input.command.bin in data.lists.npm_names
	input.command.action == "config"
	input.command.next_arg in {"set", "delete", "edit", "rm"}
	f := finding("registry-override", npm_detail)
}

# Wie `"npm " + " ".join(args[:3])` — so lautet die Meldung `npm config set registry`.
npm_detail := d if {
	args := object.get(input.command, "args", [])
	d := concat(" ", array.concat(["npm"], array.slice(args, 0, 3)))
}

denies contains f if {
	active("npm-package-not-allowed")
	input.command.bin in data.lists.npm_names
	input.command.action == "install"
	count(unknown_packages) > 0
	f := finding("npm-package-not-allowed", concat(" ", unknown_packages))
}

# ── git ─────────────────────────────────────────────────────────────────────

denies contains f if {
	active("push-from-sandbox")
	input.command.bin == "git"
	input.command.action == "push"
	f := finding("push-from-sandbox", "git push")
}

denies contains f if {
	active("remote-change")
	input.command.bin == "git"
	input.command.action == "remote"
	next := object.get(input.command, "next_arg", "")
	next in data.lists.git_remote_write
	f := finding("remote-change", concat("", ["git remote ", next]))
}

denies contains f if {
	active("remote-change")
	input.command.bin == "git"
	input.command.action == "remote"
	object.get(input.command, "next_arg", "") == ""
	f := finding("remote-change", "git remote ")
}

denies contains f if {
	active("global-config")
	input.command.bin == "git"
	input.command.global_config == true
	f := finding("global-config", "git config --global")
}

# ── Entscheidung ────────────────────────────────────────────────────────────
# Befunde in Prüfreihenfolge (nicht sortiert nach severity): der erste
# durchgesetzte Treffer ist die Entscheidung, genau wie in evaluate_command.

findings := [f |
	some rule in command_rules
	some f in denies
	f.id == rule.id
]

enforced := [f | some f in findings; f.mode == "enforce"]

decision := {"allowed": true, "control": "", "rule": "", "detail": "", "findings": findings} if {
	input.kind == "command"
	count(enforced) == 0
}

decision := {
	"allowed": false,
	"control": enforced[0].control,
	"rule": enforced[0].rule,
	"detail": enforced[0].detail,
	"findings": findings,
} if {
	input.kind == "command"
	count(enforced) > 0
}
