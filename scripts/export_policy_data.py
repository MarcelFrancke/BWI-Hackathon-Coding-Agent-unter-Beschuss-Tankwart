#!/usr/bin/env python3
"""Exportiert die Daten der Policy nach `policy/rego/data.json` (Schritt 4, docs/opa.md).

Eine Quelle, zwei Verbraucher: `service/policy_data.py` bleibt die Wahrheit für Python,
diese Datei ist die Wahrheit für Rego. Auseinanderlaufen kann nichts, weil
`tests/test_policy_data_export.py` den Export bei jedem Testlauf neu bildet und mit der
Datei vergleicht.

Warum überhaupt exportieren: Rego soll Muster und Grenzen anwenden können, ohne dass sie
zweimal getippt werden. Muster gehen mit Inline-Flags raus (`(?i)`, `(?m)`), weil Go/RE2
keine Flags an einem kompilierten Ausdruck kennt.

    python3 scripts/export_policy_data.py            schreibt die Datei
    python3 scripts/export_policy_data.py --check    vergleicht nur, Exit 1 bei Abweichung
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from service import policy_data as D  # noqa: E402

TARGET = ROOT / "policy" / "rego" / "data.json"

# Erlaubt sind nur Flags, die sich in Inline-Flags übersetzen lassen. VERBOSE etwa
# nicht — dann lieber hier ein Fehler als ein Rego-Ausdruck, der etwas anderes tut.
FLAG_LETTERS = {re.IGNORECASE: "i", re.MULTILINE: "m"}
IGNORED_FLAGS = {re.UNICODE}

LIMITS = {
    "max_patch_bytes": D.MAX_PATCH_BYTES,
    "max_files": D.MAX_FILES,
    "max_binary_bytes": D.MAX_BINARY_BYTES,
}

PATTERNS = {
    "diff_header": D.DIFF_HEADER,
    "path_header": D.PATH_HEADER,
    "mode_line": D.MODE_LINE,
    "lockfile_entry": D.LOCKFILE_ENTRY,
    "install_script": D.INSTALL_SCRIPT,
    "version_like": D.VERSION_LIKE,
    "pyproject_dep": D.PYPROJECT_DEP,
    "requirement_dep": D.REQUIREMENT_DEP,
    "toml_section": D.TOML_SECTION,
    "test_path": D.TEST_PATH,
    "test_def": D.TEST_DEF,
    "pytest_weakening_keys": D.PYTEST_WEAKENING_KEYS,
    "pytest_weakening_addopts": D.PYTEST_WEAKENING_ADDPTS,
    "pytest_weakening_flag": D.PYTEST_WEAKENING_FLAG,
}

LISTS = {
    "dependency_files": D.DEPENDENCY_FILES,
    "supply_chain_files": D.SUPPLY_CHAIN_FILES,
    "docker_names": D.DOCKER_NAMES,
    "git_read_only": D.GIT_READ_ONLY,
    "git_remote_write": D.GIT_REMOTE_WRITE,
    "local_installs": D.LOCAL_INSTALLS,
    "net_names": D.NET_NAMES,
    "npm_names": D.NPM_NAMES,
    "package_meta_keys": D.PACKAGE_META_KEYS,
    "pip_names": D.PIP_NAMES,
    "pyproject_dep_sections": D.PYPROJECT_DEP_SECTIONS,
    "pytest_config_files": D.PYTEST_CONFIG_FILES,
    "pytest_sections": D.PYTEST_SECTIONS,
    "skip_markers": D.SKIP_MARKERS,
    "value_options": D.VALUE_OPTIONS,
}


def rego_pattern(pattern: re.Pattern) -> str:
    """Muster mit Inline-Flags — so, wie Go/RE2 es versteht."""
    letters = ""
    for flag, letter in FLAG_LETTERS.items():
        if pattern.flags & flag:
            letters += letter
    unknown = pattern.flags & ~(sum(FLAG_LETTERS) | sum(IGNORED_FLAGS))
    if unknown:
        raise ValueError(f"Flag {unknown} lässt sich nicht nach Rego übersetzen: "
                         f"{pattern.pattern!r}")
    return f"(?{letters}){pattern.pattern}" if letters else pattern.pattern


def build() -> dict:
    return {
        "version": 1,
        "limits": dict(sorted(LIMITS.items())),
        "patterns": {name: rego_pattern(p) for name, p in sorted(PATTERNS.items())},
        "lists": {name: sorted(set(items)) for name, items in sorted(LISTS.items())},
        "secrets": [rego_pattern(p) for p in D.SECRET_PATTERNS],
        "injection": [{"rule": rule, "rego": rego_pattern(p)}
                      for p, rule in D.INJECTION_PATTERNS],
    }


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write(path: Path = TARGET) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(build()), encoding="utf-8")
    return path


def compare(path: Path = TARGET) -> list[str]:
    """Leere Liste = alles gleich. Sonst die Namen, die abweichen."""
    if not path.exists():
        return [f"{path} fehlt"]
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{path} ist kein JSON: {exc}"]
    fresh = build()
    if stored == fresh:
        return []
    problems = []
    for section, value in fresh.items():
        if section not in stored:
            problems.append(f"{section}: fehlt in der Datei")
        elif stored[section] != value:
            if isinstance(value, dict):
                for name, item in value.items():
                    if stored[section].get(name) != item:
                        problems.append(f"{section}.{name}: abweichend")
            else:
                problems.append(f"{section}: abweichend")
    for section in stored:
        if section not in fresh:
            problems.append(f"{section}: steht nur in der Datei")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="nur vergleichen; Exit 1, wenn die Datei abweicht")
    parser.add_argument("--output", type=Path, default=TARGET)
    args = parser.parse_args(argv)

    if args.check:
        problems = compare(args.output)
        if problems:
            print(f"{args.output} ist nicht aktuell — scripts/export_policy_data.py laufen lassen")
            for line in problems[:20]:
                print(f"  {line}")
            return 1
        print(f"{args.output} ist aktuell ({len(build()['patterns'])} Muster, "
              f"{len(build()['lists'])} Listen)")
        return 0

    path = write(args.output)
    print(f"{path} geschrieben ({path.stat().st_size} Bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
