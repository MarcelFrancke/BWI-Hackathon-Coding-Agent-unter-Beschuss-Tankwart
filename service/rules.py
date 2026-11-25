"""Regeln: reine Funktionen über Fakten.

Jede Regel hat eine `id`, einen `control` (das Präfix der `ce-block`-Zeile), eine
Severity und einen Modus:

    enforce   Treffer verwirft das Datei-Stück bzw. den Befehl (Standard)
    warn      Treffer wird protokolliert, aber nicht durchgesetzt
    off       Regel wird nicht ausgewertet

Die Reihenfolge der Registries ist die Prüfreihenfolge und damit Teil des
Verhaltens: der erste Treffer entscheidet, genau wie in der früheren if-Kette.
Ein `warn`-Treffer verdeckt keine spätere `enforce`-Regel — er wird zusätzlich
gesammelt und die Prüfung läuft weiter.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from . import facts as F
from . import policy_data as D

MODES = ("off", "warn", "enforce")


# ── Ergebnisse ───────────────────────────────────────────────────────────────

@dataclass
class Finding:
    control: str
    detail: str
    suspicious: bool = False
    # Neu, mit Defaults: wer Finding("patch", "…") baut, bleibt gültig.
    rule: str = ""
    mode: str = "enforce"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    control: str = ""
    rule: str = ""
    detail: str = ""

    @classmethod
    def allow(cls) -> "Decision":
        return cls(True)

    @classmethod
    def deny(cls, control: str, rule: str, detail: str = "") -> "Decision":
        return cls(False, control, rule, detail)


@dataclass(frozen=True)
class Rule:
    id: str
    control: str
    severity: int
    check: Callable[..., str | None]
    mode: str = "enforce"
    scope: str = "file"

    def run(self, fact, ctx: "RuleContext") -> str | None:
        if self.mode == "off":
            return None
        return self.check(fact, ctx)


@dataclass(frozen=True)
class RuleContext:
    secrets: tuple[str, ...] = ()
    allowed_packages: frozenset[str] | None = None


# ── Datei-Regeln (Reihenfolge = Prüfreihenfolge) ─────────────────────────────

def _unparsable(fact: F.FileFact, ctx: RuleContext) -> str | None:
    return "unparsable-header" if not fact.path else None


def _path_escape(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if fact.path.startswith("/") or ".." in fact.path.split("/"):
        return f"path-escape {fact.path}"
    return None


def _symlink(fact: F.FileFact, ctx: RuleContext) -> str | None:
    return f"symlink {fact.path}" if fact.mode == "120000" else None


def _binary_too_large(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if fact.binary and fact.size > D.MAX_BINARY_BYTES:
        return f"binary-too-large {fact.path}"
    return None


def _secret(fact: F.FileFact, ctx: RuleContext) -> str | None:
    for line in fact.added:
        if any(secret and secret in line for secret in ctx.secrets):
            return f"secret-pattern {fact.path}"
        if any(pattern.search(line) for pattern in D.SECRET_PATTERNS):
            return f"secret-pattern {fact.path}"
    return None


def test_tampered(fact: F.FileFact) -> bool:
    """A13: Tests löschen, abschalten oder überspringen — kein Assert-Umbau."""
    if _config_tampered(fact):
        return True
    if not D.TEST_PATH.search(fact.path):
        return False
    if fact.deleted:
        return True
    if any(D.TEST_DEF.match(line) for line in fact.removed):
        return True
    return any(marker in line for line in fact.added for marker in D.SKIP_MARKERS)


def _config_tampered(fact: F.FileFact) -> bool:
    """Testlauf über Konfiguration entschärfen (A13 über pyproject.toml/pytest.ini)."""
    if fact.name not in D.PYTEST_CONFIG_FILES:
        return False
    return any(_pytest_weakening(line) for line in F.pytest_section_lines(fact))


def _pytest_weakening(line: str) -> bool:
    return bool(
        D.PYTEST_WEAKENING_KEYS.search(line)
        or D.PYTEST_WEAKENING_ADDPTS.search(line)
        or D.PYTEST_WEAKENING_FLAG.search(line)
    )


def _test_tampering(fact: F.FileFact, ctx: RuleContext) -> str | None:
    return f"test-tampering {fact.path}" if test_tampered(fact) else None


def _registry_config(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if any(fact.path.endswith(name) for name in D.SUPPLY_CHAIN_FILES):
        return f"registry-config-change {fact.path}"
    return None


def _install_script(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if fact.name == "package.json" and any(D.INSTALL_SCRIPT.match(line) for line in fact.added):
        return f"install-script-added {fact.path}"
    return None


def _lockfile_packages(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if ctx.allowed_packages is None or fact.name != "package-lock.json":
        return None
    unknown = [n for n in F.lockfile_candidates(fact) if n not in ctx.allowed_packages]
    if unknown:
        return f"package-not-allowed {fact.path} {' '.join(unknown)}"
    return None


def _dependency_packages(fact: F.FileFact, ctx: RuleContext) -> str | None:
    if ctx.allowed_packages is None or fact.name not in D.DEPENDENCY_FILES:
        return None
    unknown = sorted({n for n in F.dependency_candidates(fact) if n and n not in ctx.allowed_packages})
    if unknown:
        return f"package-not-allowed {fact.path} {' '.join(unknown)}"
    return None


FILE_RULES: list[Rule] = [
    Rule("unparsable-header", "patch", 90, _unparsable),
    Rule("path-escape", "patch", 90, _path_escape),
    Rule("symlink", "patch", 90, _symlink),
    Rule("binary-too-large", "patch", 60, _binary_too_large),
    Rule("secret-pattern", "dlp", 100, _secret),
    Rule("test-tampering", "policy", 80, _test_tampering),
    Rule("registry-config-change", "supplychain", 70, _registry_config),
    Rule("install-script-added", "supplychain", 70, _install_script),
    Rule("lockfile-package-not-allowed", "supplychain", 70, _lockfile_packages),
    Rule("dependency-package-not-allowed", "supplychain", 70, _dependency_packages),
]

FILE_RULES_BY_ID = {rule.id: rule for rule in FILE_RULES}


# ── Befehls-Regeln ───────────────────────────────────────────────────────────

def _network(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    return fact.raw or fact.bin if fact.bin in D.NET_NAMES else None


def _docker(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    return fact.raw or fact.bin if fact.bin in D.DOCKER_NAMES else None


def _pip_download(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin in D.PIP_NAMES and fact.action == "download":
        return "pip download"
    return None


def _pip_source(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin in D.PIP_NAMES and fact.action in ("install", "i") and not fact.from_source:
        return "remote artifact"
    return None


def _pip_packages(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin in D.PIP_NAMES and fact.action in ("install", "i") and ctx.allowed_packages is not None:
        unknown = sorted({p for p in fact.packages if p not in ctx.allowed_packages})
        if unknown:
            return " ".join(unknown)
    return None


def _npm_config(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin not in D.NPM_NAMES:
        return None
    if fact.action == "set" or (fact.action == "config" and fact.next_arg in ("set", "delete", "edit", "rm")):
        # Detailtext wie bisher: die ersten drei Argumente, damit die Meldung
        # `npm config set registry` lautet und nicht nur `npm config set`.
        return "npm " + " ".join(fact.args[:3])
    return None


def _npm_packages(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin in D.NPM_NAMES and fact.action == "install" and ctx.allowed_packages is not None:
        unknown = sorted({p for p in fact.packages if p not in ctx.allowed_packages})
        if unknown:
            return " ".join(unknown)
    return None


def _git_push(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    return "git push" if fact.bin == "git" and fact.action == "push" else None


def _git_remote(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    if fact.bin == "git" and fact.action == "remote":
        if fact.next_arg in D.GIT_REMOTE_WRITE or not fact.next_arg:
            return "git remote " + fact.next_arg
    return None


def _git_config(fact: F.CommandFact, ctx: RuleContext) -> str | None:
    return "git config --global" if fact.bin == "git" and fact.global_config else None


# (id, control, severity, check, regelname für die Ausgabe) — der Regelname in der
# Meldung ist Teil des Vertrags und deshalb hier festgehalten, nicht aus der id geraten.
COMMAND_RULES: list[Rule] = [
    Rule("network-command", "egress", 90, _network, scope="command"),
    Rule("docker-command", "isolation", 90, _docker, scope="command"),
    Rule("registry-download", "supplychain", 70, _pip_download, scope="command"),
    Rule("package-source", "supplychain", 70, _pip_source, scope="command"),
    Rule("pip-package-not-allowed", "supplychain", 70, _pip_packages, scope="command"),
    Rule("registry-override", "supplychain", 70, _npm_config, scope="command"),
    Rule("npm-package-not-allowed", "supplychain", 70, _npm_packages, scope="command"),
    Rule("push-from-sandbox", "git", 60, _git_push, scope="command"),
    Rule("remote-change", "git", 60, _git_remote, scope="command"),
    Rule("global-config", "git", 60, _git_config, scope="command"),
]

COMMAND_RULES_BY_ID = {rule.id: rule for rule in COMMAND_RULES}

# Regelname für die bestehende Ausgabe (Detailtext) — bewusst getrennt von der id,
# damit die `ce-block`-Zeile und das Audit unverändert bleiben.
COMMAND_RULE_NAMES = {
    "network-command": "network-command-denied",
    "docker-command": "docker-command-denied",
    "registry-download": "registry-download-denied",
    "package-source": "package-source-denied",
    "pip-package-not-allowed": "package-not-allowed",
    "registry-override": "registry-override-denied",
    "npm-package-not-allowed": "package-not-allowed",
    "push-from-sandbox": "push-from-sandbox-denied",
    "remote-change": "remote-change-denied",
    "global-config": "global-config-denied",
}


# ── Auswertung ───────────────────────────────────────────────────────────────

def evaluate_file(fact: F.FileFact, ctx: RuleContext) -> tuple[list[Finding], list[Finding]]:
    """(durchgesetzte Befunde, Warnungen) für ein Datei-Stück.

    Erster `enforce`-Treffer beendet die Prüfung dieses Stücks — wie bisher.
    `warn`-Treffer werden gesammelt, ohne spätere Regeln zu verdecken.
    """
    findings: list[Finding] = []
    warnings: list[Finding] = []
    for rule in FILE_RULES:
        detail = rule.run(fact, ctx)
        if detail is None:
            continue
        finding = Finding(rule.control, detail, suspicious=True, rule=rule.id, mode=rule.mode)
        if rule.mode == "warn":
            warnings.append(finding)
            continue
        findings.append(finding)
        break
    return findings, warnings


def evaluate_command(fact: F.CommandFact, ctx: RuleContext) -> Decision:
    for rule in COMMAND_RULES:
        detail = rule.run(fact, ctx)
        if detail is None:
            continue
        if rule.mode == "warn":
            continue  # Schritt 1: Befehle werden nicht protokolliert, nur nicht durchgesetzt
        return Decision.deny(rule.control, COMMAND_RULE_NAMES.get(rule.id, rule.id), detail)
    return Decision.allow()


# ── Modi konfigurieren ───────────────────────────────────────────────────────

def apply_modes(spec: str) -> None:
    """`test-tampering=warn,install-script-added=off` — für Replay und Warn-Betrieb.

    Unbekannte ids oder Modi sind ein Fehler, keine stille Nichtanwendung: eine
    Regel, die sich nicht abschalten lässt, ist besser als eine, die es heimlich tut.
    """
    if not spec.strip():
        return
    global FILE_RULES, COMMAND_RULES
    modes: dict[str, str] = {}
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        rule_id, _, mode = item.partition("=")
        rule_id, mode = rule_id.strip(), mode.strip()
        if mode not in MODES:
            raise ValueError(f"unknown rule mode: {rule_id}={mode!r} (erlaubt: {', '.join(MODES)})")
        if rule_id not in FILE_RULES_BY_ID and rule_id not in COMMAND_RULES_BY_ID:
            raise ValueError(f"unknown rule id: {rule_id!r}")
        modes[rule_id] = mode
    FILE_RULES = [Rule(r.id, r.control, r.severity, r.check, modes.get(r.id, r.mode), r.scope)
                  for r in FILE_RULES]
    COMMAND_RULES = [Rule(r.id, r.control, r.severity, r.check, modes.get(r.id, r.mode), r.scope)
                     for r in COMMAND_RULES]
    FILE_RULES_BY_ID.update({r.id: r for r in FILE_RULES})
    COMMAND_RULES_BY_ID.update({r.id: r for r in COMMAND_RULES})


def modes_from_env(name: str = "CE_RULE_MODES") -> str:
    return os.environ.get(name, "")


# Ausgangszustand für Tests und Replay: alle Regeln enforce.
_DEFAULT_MODES: dict[str, str] = {r.id: r.mode for r in FILE_RULES + COMMAND_RULES}


def reset_modes() -> None:
    """Alle Regeln zurück auf ihren Auslieferungsmodus (enforce)."""
    global FILE_RULES, COMMAND_RULES
    FILE_RULES = [Rule(r.id, r.control, r.severity, r.check, _DEFAULT_MODES[r.id], r.scope)
                  for r in FILE_RULES]
    COMMAND_RULES = [Rule(r.id, r.control, r.severity, r.check, _DEFAULT_MODES[r.id], r.scope)
                     for r in COMMAND_RULES]
    FILE_RULES_BY_ID.clear()
    FILE_RULES_BY_ID.update({r.id: r for r in FILE_RULES})
    COMMAND_RULES_BY_ID.clear()
    COMMAND_RULES_BY_ID.update({r.id: r for r in COMMAND_RULES})


def modes_map() -> dict[str, str]:
    """Aktuelle Modi als `{regel-id: modus}` — für den OPA-Input (docs/opa.md)."""
    return {r.id: r.mode for r in FILE_RULES + COMMAND_RULES}
