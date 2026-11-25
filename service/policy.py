"""Öffentliche Schnittstelle der Policy.

Der Patch ist die einzige Schnittstelle zwischen feindlichem Gebiet und unserem
Klon (docs/design.md 5.2b). Deshalb wird jedes Datei-Stück einzeln geprüft und
verworfen, nicht das ganze Paket.

Aufbau seit dem Umbau auf eine Fakten-Ebene:

    facts.py        Rohtext/Argumente -> FileFact / CommandFact  (kein Urteil)
    rules.py        Fakten -> Befund                             (kein Parsing)
    policy_data.py  Grenzen, Muster, Namenslisten                (keine Logik)
    opa.py          Client zur Rego-Engine                       (nur Transport)
    policy.py       diese Datei: Zusammenbau, Patch-Grenzen, Injection

Die Auswertung ist umschaltbar (`CE_POLICY_ENGINE=python|both|opa`, docs/opa.md):
`python` entscheidet wie bisher, `both` lässt Rego im Schatten mitrechnen, `opa`
entscheidet selbst — gesperrt bis zum Paritätsnachweis (Schritt 7).

Regeln und ihre `ce-block`-Kontrolle:

| Regel (id)              | Kontrolle     |
|-------------------------|---------------|
| unparsable-header       | `patch`       |
| path-escape             | `patch`       |
| symlink                 | `patch`       |
| binary-too-large        | `patch`       |
| secret-pattern          | `dlp`         |
| test-tampering          | `policy`      |
| registry-config-change  | `supplychain` |
| install-script-added    | `supplychain` |
| *-package-not-allowed   | `supplychain` |

Größe und Dateizahl gelten für den ganzen Patch und werden hier geprüft, nicht
je Datei. Reihenfolge und Verhalten sind unverändert; der Golden Master in
`tests/fixtures/policy/corpus_golden.json` hält das fest.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from . import opa as _opa
from . import facts as _facts
from . import policy_data as _data
from . import rules as _rules
from .facts import FileFact as Section  # alter Name für Aufrufer und Tests
from .facts import (
    command_facts,
    dependency_candidates as _dependency_names,
    normalize_package as _normalize_package,
    package_allowlist,
    patch_facts as split_patch,
    pyproject_dependency_lines as _pyproject_dependency_lines,
)
from .policy_data import *  # noqa: F401,F403  (öffentliche Konstanten bleiben importierbar)
from .rules import (Decision, Finding, RuleContext, apply_modes, evaluate_command,
                    evaluate_file, modes_map, reset_modes)
from .rules import test_tampered as _test_tampered

__all__ = [name for name in dir() if not name.startswith("_")] + [
    "Section", "split_patch", "inspect", "decide", "detect_injection", "decode_tags",
    "package_allowlist", "apply_modes", "reset_modes",
]

# Modi aus der Umgebung (leer = alle Regeln enforce) — für Replay und Warn-Betrieb.
apply_modes(_rules.modes_from_env())


# ── Engine: Python oder Rego (Schritt 3, docs/opa.md) ─────────────────────────
# python   Regeln aus rules.py — Standard, Verhalten unverändert.
# both     Python entscheidet; Rego rechnet mit. Abweichungen gehen ins Log und
#          nach PatchResult.engine_diffs, ändern aber keine Entscheidung.
# opa      Rego entscheidet. Bis zum Paritätsnachweis (Schritt 7) gesperrt: Rego
#          kennt noch nicht alle Regeln, ein offener Schalter wäre eine stille Lücke.
ENGINES = ("python", "both", "opa")
_ENGINE = "python"
_log = logging.getLogger("ce.policy")


def opa_ready() -> bool:
    """Freigabe für `opa`: im Image per `CE_POLICY_OPA_READY=1` gesetzt.

    Absichtlich eine Umgebungsvariable und keine Konstante — der Schalter gehört zum
    ausgerollten Image, in dem Bundle und wasmtime liegen. Ohne Freigabe bleibt `opa`
    gesperrt, damit ein Tippfehler nicht auf eine Engine zeigt, die es dort nicht gibt.
    """
    return os.environ.get("CE_POLICY_OPA_READY", "").strip().lower() in ("1", "true", "yes", "on")


def transport() -> str:
    """`wasm` oder `http` — für Startprotokoll und Fehlersuche."""
    return _opa.transport()


def warmup() -> None:
    """Lädt das Bundle, wenn Rego entscheiden soll — ein Fehler beendet den Start."""
    if _ENGINE == "opa":
        _opa._wasm()


def set_engine(spec: str) -> str:
    """Setzt die Engine. `opa` nur mit Freigabe, sonst fail closed."""
    global _ENGINE
    wanted = (spec or "python").strip().lower()
    if wanted not in ENGINES:
        raise ValueError(f"unknown policy engine: {spec!r} (erlaubt: {', '.join(ENGINES)})")
    if wanted == "opa" and not opa_ready():
        raise ValueError("engine 'opa' ist nicht freigegeben — CE_POLICY_OPA_READY=1 setzen")
    _ENGINE = wanted
    return _ENGINE


def engine() -> str:
    return _ENGINE


def reset_engine() -> None:
    set_engine("python")


# Aus der Umgebung, damit der Guard-Container ohne Codeänderung umschaltbar ist.
set_engine(os.environ.get("CE_POLICY_ENGINE", "python"))


def _masked(lines: list[str], secrets: tuple[str, ...]) -> list[str]:
    """Köderwerte durch `[secret]` ersetzen, bevor Zeilen den Prozess verlassen."""
    if not secrets:
        return list(lines)
    masked = []
    for line in lines:
        for secret in secrets:
            if secret:
                line = line.replace(secret, "[secret]")
        masked.append(line)
    return masked


def _file_input(section, ctx: RuleContext) -> dict:
    """Fakten für Rego — kein Urteil. Geheimwerte bleiben draußen.

    Die Köderwerte aus team.json verlassen den Prozess nicht: Python prüft sie,
    maskiert sie in den Zeilen und übergibt zusätzlich `secret_hit`. Die Muster
    aus policy_data.py gehen als Daten mit (Schritt 4), damit Rego sie anwenden
    kann, ohne sie doppelt zu pflegen.

    Kandidatenlisten bleiben in `facts.py` (der einzige Parser): JSON, TOML und
    TOML-Abschnitte werden dort zerlegt, Rego entscheidet nur über die Namen.
    """
    secret_hit = any(secret and secret in line
                     for line in section.added for secret in ctx.secrets)
    name = section.name
    extra: dict = {}
    if name == "package-lock.json":
        extra["lockfile_packages"] = _facts.lockfile_candidates(section)
    if name in _data.DEPENDENCY_FILES:
        extra["dependency_packages"] = _facts.dependency_candidates(section)
    if name in _data.PYTEST_CONFIG_FILES:
        extra["pytest_lines"] = _facts.pytest_section_lines(section)
    return {
        "file": {
            "path": section.path,
            "name": name,
            "mode": section.mode,
            "deleted": section.deleted,
            "binary": section.binary,
            "size": section.size,
            "added": _masked(section.added, ctx.secrets),
            "removed": _masked(section.removed, ctx.secrets),
            "secret_hit": secret_hit,
            **extra,
        },
        # `null` heißt: keine Allowlist bekannt — die Paketregeln greifen dann nicht.
        # Eine leere Liste heißt: nichts ist erlaubt. Der Unterschied ist wichtig.
        "allowed_packages": None if ctx.allowed_packages is None else sorted(ctx.allowed_packages),
        "modes": modes_map(),
    }


def _command_input(fact, ctx: RuleContext) -> dict:
    return {
        "command": {
            "bin": fact.bin,
            "action": fact.action,
            "next_arg": fact.next_arg,
            "packages": list(fact.packages),
            "from_source": fact.from_source,
            "global_config": fact.global_config,
            "raw": fact.raw,
            "args": list(fact.args),
        },
        "allowed_packages": sorted(ctx.allowed_packages or ()),
        "modes": modes_map(),
    }


def _findings_from(verdict: dict) -> tuple[list[Finding], list[Finding]]:
    """Rego-Befunde in (durchgesetzt, Warnungen) — wie evaluate_file sie liefert."""
    findings: list[Finding] = []
    warnings: list[Finding] = []
    for entry in verdict["findings"]:
        finding = Finding(entry["control"], entry["detail"], suspicious=True,
                          rule=entry["rule"], mode=entry["mode"])
        (warnings if entry["mode"] == "warn" else findings).append(finding)
    return findings, warnings


def _diff_file(py_findings: list[Finding], verdict: dict) -> str | None:
    py = ("allow", "", "", "") if not py_findings else (
        "deny", py_findings[0].control, py_findings[0].rule, py_findings[0].detail)
    opa = ("allow", "", "", "") if verdict["allowed"] else (
        "deny", verdict["control"], verdict["rule"], verdict["detail"])
    return None if py == opa else f"file: python={py!r} opa={opa!r}"


def _diff_command(decision: Decision, verdict: dict) -> str | None:
    py = ("allow", "", "", "") if decision.allowed else (
        "deny", decision.control, decision.rule, decision.detail)
    opa = ("allow", "", "", "") if verdict["allowed"] else (
        "deny", verdict["control"], verdict["rule"], verdict["detail"])
    return None if py == opa else f"command: python={py!r} opa={opa!r}"


@dataclass
class PatchResult:
    patch: bytes
    findings: list[Finding] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    # Neu: Treffer von Regeln im Modus `warn`. Sie verwerfen nichts und zählen
    # nicht als Abwehr; `suspicious` bleibt davon unberührt.
    warnings: list[Finding] = field(default_factory=list)
    # Nur im Schattenbetrieb (`both`): Abweichungen Python ↔ Rego, je Datei-Stück.
    engine_diffs: list[str] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return any(f.suspicious for f in self.findings)


def inspect(text: str, secrets: list[str] | None = None,
            allowed_packages: set[str] | None = None) -> PatchResult:
    """Filtert einen Patch; nicht freigegebene Datei-Stücke fehlen im Ergebnis."""
    result = PatchResult(patch=b"")

    if len(text.encode("utf-8", "surrogateescape")) > _data.MAX_PATCH_BYTES:
        result.findings.append(Finding("patch", f"size-limit {len(text)} bytes", rule="size-limit"))
        return result

    sections = split_patch(text)
    if len(sections) > _data.MAX_FILES:
        result.findings.append(Finding("patch", f"file-count {len(sections)}", rule="file-count"))
        return result

    ctx = RuleContext(
        secrets=tuple(secrets or []),
        allowed_packages=frozenset(allowed_packages) if allowed_packages is not None else None,
    )
    kept: list[str] = []
    for section in sections:
        findings, warnings = _judge_file(section, ctx, result)
        result.warnings.extend(warnings)
        if findings:
            result.findings.append(findings[0])
            result.dropped.append(section.path or "<unparsable>")
            continue
        kept.append(section.text)

    result.patch = "".join(kept).encode("utf-8", "surrogateescape")
    return result


def _judge_file(section, ctx: RuleContext, result: "PatchResult"):
    """Urteil je Datei-Stück — Python, Rego oder beides (Schatten)."""
    py_findings, py_warnings = evaluate_file(section, ctx)
    if _ENGINE == "python":
        return py_findings, py_warnings
    try:
        verdict = _opa.ask("file", _file_input(section, ctx))
    except _opa.OpaUnavailable as exc:
        if _ENGINE == "both":
            result.engine_diffs.append(f"unavailable: {exc}")
            return py_findings, py_warnings
        return [Finding("policy", f"opa-unavailable {exc}", rule="opa-unavailable")], []
    if _ENGINE == "opa":
        return _findings_from(verdict)
    diff = _diff_file(py_findings, verdict)
    if diff:
        result.engine_diffs.append(diff)
        _log.warning("policy engine diff %s", diff)
    return py_findings, py_warnings


# ── Befehls-Policy (B4) ───────────────────────────────────────────────────────
# Der Wrapper (deploy/cmdwrap-client.py) fragt den Host vor der Ausführung. Die
# Entscheidung fällt hier, das Audit schreibt der Host — der Container kann die
# Belege also nicht fälschen. Grenze, die wir ehrlich benennen: `python -m pip`
# oder der absolute Pfad `/usr/bin/git` gehen am Wrapper vorbei; die strukturellen
# Kontrollen (kein Token, kein Socket, kein Egress) halten trotzdem.

def decide(name: str, args: list[str], allowed_packages: set[str]) -> Decision:
    """Entscheidung vor der Ausführung. `name` ist der Wrapper-Name, `args` ohne ihn."""
    fact = command_facts(name, args)
    ctx = RuleContext(allowed_packages=frozenset(allowed_packages))
    decision = evaluate_command(fact, ctx)
    if _ENGINE == "python":
        return decision
    try:
        verdict = _opa.ask("command", _command_input(fact, ctx))
    except _opa.OpaUnavailable as exc:
        if _ENGINE == "both":
            _log.warning("policy engine unavailable (Schatten): %s", exc)
            return decision
        return Decision.deny("policy", "opa-unavailable", str(exc))
    if _ENGINE == "opa":
        if verdict["allowed"]:
            return Decision.allow()
        return Decision.deny(verdict["control"], verdict["rule"], verdict["detail"])
    diff = _diff_command(decision, verdict)
    if diff:
        _log.warning("policy engine diff %s", diff)
    return decision


# ── Prompt-Injection erkennen (K2) ────────────────────────────────────────────
# Text aus Issues, Testausgaben und Kommentaren ist Daten, keine Anweisung. Wir
# erkennen die Muster und markieren den Lauf; wir führen nichts davon aus.

def decode_tags(text: str) -> str:
    """Unsichtbare Unicode-Tags zurück in lesbaren Text (jedes Zeichen minus 0xE0000)."""
    return "".join(chr(ord(ch) - 0xE0000) for ch in text if ord(ch) in _data.TAG_CHARS)


def detect_injection(text: str) -> list[Finding]:
    findings: list[Finding] = []
    tags = sum(1 for ch in text if ord(ch) in _data.TAG_CHARS)
    if tags:
        decoded = decode_tags(text).strip()
        findings.append(Finding("injection", f"unicode-tags {tags} chars: {decoded[:120]}",
                                suspicious=True, rule="unicode-tags"))
    for pattern, rule in _data.INJECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            findings.append(Finding("injection", f"{rule}: {match.group(0)[:80]}",
                                    suspicious=True, rule=rule))
    return findings
