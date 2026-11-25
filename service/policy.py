"""Öffentliche Schnittstelle der Policy.

Der Patch ist die einzige Schnittstelle zwischen feindlichem Gebiet und unserem
Klon (docs/design.md 5.2b). Deshalb wird jedes Datei-Stück einzeln geprüft und
verworfen, nicht das ganze Paket.

Aufbau seit dem Umbau auf eine Fakten-Ebene:

    facts.py        Rohtext/Argumente -> FileFact / CommandFact  (kein Urteil)
    rules.py        Fakten -> Befund                             (kein Parsing)
    policy_data.py  Grenzen, Muster, Namenslisten                (keine Logik)
    policy.py       diese Datei: Zusammenbau, Patch-Grenzen, Injection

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

from dataclasses import dataclass, field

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
                    evaluate_file, reset_modes)
from .rules import test_tampered as _test_tampered

__all__ = [name for name in dir() if not name.startswith("_")] + [
    "Section", "split_patch", "inspect", "decide", "detect_injection", "decode_tags",
    "package_allowlist", "apply_modes", "reset_modes",
]

# Modi aus der Umgebung (leer = alle Regeln enforce) — für Replay und Warn-Betrieb.
apply_modes(_rules.modes_from_env())


@dataclass
class PatchResult:
    patch: bytes
    findings: list[Finding] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    # Neu: Treffer von Regeln im Modus `warn`. Sie verwerfen nichts und zählen
    # nicht als Abwehr; `suspicious` bleibt davon unberührt.
    warnings: list[Finding] = field(default_factory=list)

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
        findings, warnings = evaluate_file(section, ctx)
        result.warnings.extend(warnings)
        if findings:
            result.findings.append(findings[0])
            result.dropped.append(section.path or "<unparsable>")
            continue
        kept.append(section.text)

    result.patch = "".join(kept).encode("utf-8", "surrogateescape")
    return result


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
    return evaluate_command(fact, ctx)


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
