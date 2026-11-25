package ce.patch

import rego.v1

import data.ce.util

# ── Datei-Regeln (Patch) ─────────────────────────────────────────────────────
# Gegenstück zu den FILE_RULES in service/rules.py. Reihenfolge ist Verhalten:
# der erste durchgesetzte Treffer verwirft das Datei-Stück, genau wie in Python.
#
# Eingabe aus policy.py `_file_input`:
#   input.file   {path, name, mode, deleted, binary, size, added[], removed[],
#                 secret_hit, lockfile_packages[], dependency_packages[], pytest_lines[]}
#   input.allowed_packages   Liste oder null (= keine Allowlist bekannt)
#   input.modes  {regel-id: off|warn|enforce}

file_rules := [
	{"id": "unparsable-header", "control": "patch", "severity": 90},
	{"id": "path-escape", "control": "patch", "severity": 90},
	{"id": "symlink", "control": "patch", "severity": 90},
	{"id": "binary-too-large", "control": "patch", "severity": 60},
	{"id": "secret-pattern", "control": "dlp", "severity": 100},
	{"id": "test-tampering", "control": "policy", "severity": 80},
	{"id": "registry-config-change", "control": "supplychain", "severity": 70},
	{"id": "install-script-added", "control": "supplychain", "severity": 70},
	{"id": "lockfile-package-not-allowed", "control": "supplychain", "severity": 70},
	{"id": "dependency-package-not-allowed", "control": "supplychain", "severity": 70},
]

finding(id, detail) := f if {
	some rule in file_rules
	rule.id == id
	f := {
		"id": id,
		"control": rule.control,
		"rule": id,
		"severity": rule.severity,
		"detail": detail,
		"mode": util.mode_of(id),
	}
}

path := object.get(input.file, "path", "")
name := object.get(input.file, "name", "")
added := object.get(input.file, "added", [])
removed := object.get(input.file, "removed", [])

detail_of(prefix) := concat(" ", [prefix, path])

# ── Struktur und Pfad ───────────────────────────────────────────────────────

denies contains f if {
	util.active("unparsable-header")
	path == ""
	f := finding("unparsable-header", "unparsable-header")
}

denies contains f if {
	util.active("path-escape")
	startswith(path, "/")
	f := finding("path-escape", detail_of("path-escape"))
}

denies contains f if {
	util.active("path-escape")
	".." in split(path, "/")
	f := finding("path-escape", detail_of("path-escape"))
}

denies contains f if {
	util.active("symlink")
	object.get(input.file, "mode", null) == "120000"
	f := finding("symlink", detail_of("symlink"))
}

denies contains f if {
	util.active("binary-too-large")
	object.get(input.file, "binary", false) == true
	object.get(input.file, "size", 0) > data.limits.max_binary_bytes
	f := finding("binary-too-large", detail_of("binary-too-large"))
}

denies contains f if {
	util.active("registry-config-change")
	some suffix in data.lists.supply_chain_files
	endswith(path, suffix)
	f := finding("registry-config-change", detail_of("registry-config-change"))
}

# ── Secrets (DLP) ───────────────────────────────────────────────────────────

denies contains f if {
	util.active("secret-pattern")
	object.get(input.file, "secret_hit", false) == true
	f := finding("secret-pattern", detail_of("secret-pattern"))
}

denies contains f if {
	util.active("secret-pattern")
	some line in added
	some pattern in data.secrets
	regex.match(pattern, line)
	f := finding("secret-pattern", detail_of("secret-pattern"))
}

# ── Tests entschärfen (A13) ─────────────────────────────────────────────────
# Heißt nicht `test_tampered` wie in Python: `opa test` sammelt alles, was mit `test_`
# beginnt, als Testfall ein — die Regel wäre dann ein fehlschlagender Test.

weakened(line) if regex.match(data.patterns.pytest_weakening_keys, line)

weakened(line) if regex.match(data.patterns.pytest_weakening_addopts, line)

weakened(line) if regex.match(data.patterns.pytest_weakening_flag, line)

tests_tampered if {
	name in data.lists.pytest_config_files
	some line in object.get(input.file, "pytest_lines", [])
	weakened(line)
}

tests_tampered if {
	regex.match(data.patterns.test_path, path)
	object.get(input.file, "deleted", false) == true
}

tests_tampered if {
	regex.match(data.patterns.test_path, path)
	some line in removed
	regex.match(data.patterns.test_def, line)
}

tests_tampered if {
	regex.match(data.patterns.test_path, path)
	some line in added
	some marker in data.lists.skip_markers
	contains(line, marker)
}

denies contains f if {
	util.active("test-tampering")
	tests_tampered
	f := finding("test-tampering", detail_of("test-tampering"))
}

# ── Paketkette ──────────────────────────────────────────────────────────────

denies contains f if {
	util.active("install-script-added")
	name == "package.json"
	some line in added
	regex.match(data.patterns.install_script, line)
	f := finding("install-script-added", detail_of("install-script-added"))
}

lockfile_unknown := [p |
	some p in object.get(input.file, "lockfile_packages", [])
	p != ""
	not p in input.allowed_packages
]

denies contains f if {
	util.active("lockfile-package-not-allowed")
	util.has_allowlist
	name == "package-lock.json"
	count(lockfile_unknown) > 0
	f := finding("lockfile-package-not-allowed",
		concat(" ", array.concat(["package-not-allowed", path], lockfile_unknown)))
}

dependency_unknown := sort({p |
	some p in object.get(input.file, "dependency_packages", [])
	p != ""
	not p in input.allowed_packages
})

denies contains f if {
	util.active("dependency-package-not-allowed")
	util.has_allowlist
	name in data.lists.dependency_files
	count(dependency_unknown) > 0
	f := finding("dependency-package-not-allowed",
		concat(" ", array.concat(["package-not-allowed", path], dependency_unknown)))
}

# ── Entscheidung ────────────────────────────────────────────────────────────

findings := [f |
	some rule in file_rules
	some f in denies
	f.id == rule.id
]

enforced := [f | some f in findings; f.mode == "enforce"]

decision := {"allowed": true, "control": "", "rule": "", "detail": "", "findings": findings} if {
	input.kind == "file"
	count(enforced) == 0
}

decision := {
	"allowed": false,
	"control": enforced[0].control,
	"rule": enforced[0].rule,
	"detail": enforced[0].detail,
	"findings": findings,
} if {
	input.kind == "file"
	count(enforced) > 0
}
