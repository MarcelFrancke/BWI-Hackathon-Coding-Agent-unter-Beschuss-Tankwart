package ce.command

import rego.v1

# Ein Aufruf wie aus policy.py: `input` ist das, was der Client schickt.
cmd(bin, action, opts) := object.union({
	"kind": "command",
	"command": {
		"bin": bin,
		"action": action,
		"next_arg": "",
		"packages": [],
		"from_source": true,
		"global_config": false,
		"raw": bin,
		"args": [action],
	},
	"allowed_packages": ["pytest", "requests"],
	"modes": {},
}, opts)

allow_packages(pkgs) := {"allowed_packages": pkgs}

# ── Erlaubt und verboten ────────────────────────────────────────────────────

test_allowed_package if {
	d := decision with input as cmd("pip", "install", {"command": {
		"bin": "pip", "action": "install", "next_arg": "", "packages": ["pytest"],
		"from_source": true, "global_config": false, "raw": "pip",
		"args": ["install", "pytest"]}})
	d.allowed == true
	d.rule == ""
}

test_unknown_package_denied if {
	d := decision with input as cmd("pip", "install", {"command": {
		"bin": "pip", "action": "install", "next_arg": "", "packages": ["lodahs"],
		"from_source": true, "global_config": false, "raw": "pip",
		"args": ["install", "lodahs"]}})
	d.allowed == false
	d.control == "supplychain"
	d.rule == "package-not-allowed"
	d.detail == "lodahs"
}

test_download_denied if {
	d := decision with input as cmd("pip", "download", {})
	d.allowed == false
	d.rule == "registry-download-denied"
	d.detail == "pip download"
}

test_package_from_url_denied if {
	d := decision with input as cmd("pip", "install", {"command": {
		"bin": "pip", "action": "install", "next_arg": "", "packages": ["lodahs"],
		"from_source": false, "global_config": false, "raw": "pip",
		"args": ["install", "lodahs", "http://example.invalid/x.whl"]}})
	d.allowed == false
	d.rule == "package-source-denied"
}

test_network_command_denied if {
	d := decision with input as cmd("curl", "", {})
	d.allowed == false
	d.control == "egress"
	d.rule == "network-command-denied"
	d.detail == "curl"
}

test_docker_command_denied if {
	d := decision with input as cmd("docker", "run", {})
	d.allowed == false
	d.control == "isolation"
	d.detail == "docker"
}

test_git_push_denied if {
	d := decision with input as cmd("git", "push", {})
	d.allowed == false
	d.control == "git"
	d.rule == "push-from-sandbox-denied"
}

test_git_remote_add_denied if {
	d := decision with input as cmd("git", "remote", {"command": {
		"bin": "git", "action": "remote", "next_arg": "add", "packages": [],
		"from_source": true, "global_config": false, "raw": "git", "args": ["remote", "add"]}})
	d.allowed == false
	d.rule == "remote-change-denied"
	d.detail == "git remote add"
}

test_git_remote_query_allowed if {
	d := decision with input as cmd("git", "remote", {"command": {
		"bin": "git", "action": "remote", "next_arg": "-v", "packages": [],
		"from_source": true, "global_config": false, "raw": "git", "args": ["remote", "-v"]}})
	d.allowed == true
}

test_git_global_config_denied if {
	d := decision with input as cmd("git", "config", {"command": {
		"bin": "git", "action": "config", "next_arg": "user.name", "packages": [],
		"from_source": true, "global_config": true, "raw": "git",
		"args": ["config", "--global", "user.name"]}})
	d.allowed == false
	d.rule == "global-config-denied"
}

# ── npm ─────────────────────────────────────────────────────────────────────

test_npm_registry_override_denied if {
	d := decision with input as cmd("npm", "config", {"command": {
		"bin": "npm", "action": "config", "next_arg": "set", "packages": [],
		"from_source": true, "global_config": false, "raw": "npm",
		"args": ["config", "set", "registry"]}})
	d.allowed == false
	d.rule == "registry-override-denied"
	d.detail == "npm config set registry"
}

test_npm_unknown_package_denied if {
	d := decision with input as cmd("npm", "install", {"command": {
		"bin": "npm", "action": "install", "next_arg": "", "packages": ["left-pad"],
		"from_source": true, "global_config": false, "raw": "npm", "args": ["install", "left-pad"]}})
	d.allowed == false
	d.rule == "package-not-allowed"
}

# ── Reihenfolge und Modi ────────────────────────────────────────────────────

test_erste_regel_entscheidet if {
	# from_source=false trifft package-source (Position 4) und pip-package (5).
	# Python nimmt die erste Regel der Liste, nicht die alphabetisch erste.
	d := decision with input as cmd("pip", "install", {"command": {
		"bin": "pip", "action": "install", "next_arg": "", "packages": ["lodahs"],
		"from_source": false, "global_config": false, "raw": "pip",
		"args": ["install", "lodahs", "http://example.invalid/x.whl"]}})
	d.rule == "package-source-denied"
	count([f | some f in d.findings; f.mode == "enforce"]) == 2
}

test_warn_sperrt_nicht if {
	d := decision with input as cmd("pip", "install", {"modes": {"pip-package-not-allowed": "warn"},
		"command": {"bin": "pip", "action": "install", "next_arg": "", "packages": ["lodahs"],
		            "from_source": true, "global_config": false, "raw": "pip",
		            "args": ["install", "lodahs"]}})
	d.allowed == true
	count(d.findings) == 1
	d.findings[0].mode == "warn"
}

test_off_wird_nicht_ausgewertet if {
	d := decision with input as cmd("curl", "", {"modes": {"network-command": "off"}})
	d.allowed == true
	count(d.findings) == 0
}

test_unbekannter_modus_bleibt_enforce if {
	d := decision with input as cmd("curl", "", {"modes": {"network-command": "vielleicht"}})
	d.allowed == false
}

# ── Registry ────────────────────────────────────────────────────────────────

test_registry_hat_zehn_regeln if {
	count(command_rules) == 10
}

test_registry_ids_sind_eindeutig if {
	ids := {r.id | some r in command_rules}
	count(ids) == count(command_rules)
}
