#!/usr/bin/env python3
"""`.gitlab-ci.yml` prüfen, bevor GitLab es tut.

Die Fehler, die uns Zeit gekostet haben, findet dieser Linter ohne Netz und ohne GitLab:

- `variables` unterhalb von `default:` — den Schlüssel kennt `default` nicht
- ein `script`-Eintrag mit unquotiertem Doppelpunkt („script config should be a string or a
  nested array of strings up to 10 levels deep")
- Job in einer Stage, die in `stages` fehlt
- `needs` auf einen Job, den es nicht gibt
- `rule` ohne `if`/`changes`/`exists`
- ein Skript, das es im Baum nicht gibt (`./scripts/gibtsnicht.sh`)
- doppelte Schlüssel (YAML nimmt stillschweigend den letzten)

Aufruf:

    ./scripts/lint_ci.py                       # .gitlab-ci.yml im aktuellen Baum
    ./scripts/lint_ci.py pfad/zu/datei.yml

Mit PyYAML (auf der Tankstelle vorhanden) wird echt geparst, inklusive Duplikat-Prüfung.
Fehlt PyYAML, laufen die Strukturprüfungen zeilenweise — dieselbe Logik wie in
`tests/test_ci_config.py`, nur ohne YAML-Baum.
"""

from __future__ import annotations

import sys
from pathlib import Path

RESERVED = {
    "workflow", "stages", "variables", "default", "include", "image", "services", "cache",
    "before_script", "after_script",
}

# Schlüssel, die unter `default:` erlaubt sind (GitLab-Doku)
DEFAULT_ALLOWED = {
    "after_script", "artifacts", "before_script", "cache", "hooks", "id_tokens", "image",
    "interruptible", "retry", "services", "tags", "timeout",
}

SCRIPT_KEYS = ("script", "before_script", "after_script")


def _flatten_script(value, wo: str) -> list[str]:
    """Einträge eines script-Blocks als Liste von Zeichenketten."""
    probleme: list[str] = []
    if isinstance(value, str):
        return probleme
    if isinstance(value, list):
        for nummer, eintrag in enumerate(value, 1):
            if isinstance(eintrag, str):
                continue
            if isinstance(eintrag, list) and all(isinstance(x, str) for x in eintrag):
                continue
            probleme.append(
                f"{wo}: Eintrag {nummer} ist kein Text (ein unquotierter Doppelpunkt macht "
                f"daraus ein Mapping) — Zeile in Anführungszeichen setzen"
            )
        return probleme
    probleme.append(f"{wo}: muss Text oder eine Liste sein, ist {type(value).__name__}")
    return probleme


def _check_scripts(job: str, daten: dict, root: Path) -> list[str]:
    probleme: list[str] = []
    for key in SCRIPT_KEYS:
        if key not in daten:
            continue
        probleme += _flatten_script(daten[key], f"{job}: {key}")

    texte: list[str] = []
    for key in SCRIPT_KEYS:
        wert = daten.get(key)
        if isinstance(wert, str):
            texte.append(wert)
        elif isinstance(wert, list):
            for eintrag in wert:
                if isinstance(eintrag, str):
                    texte.append(eintrag)
                elif isinstance(eintrag, list):
                    texte += [x for x in eintrag if isinstance(x, str)]

    for zeile in texte:
        for wort in zeile.replace('"', " ").replace("'", " ").split():
            if wort.startswith(("./scripts/", "./deploy/")) and not (root / wort[2:]).exists():
                probleme.append(f"{job}: verweist auf {wort}, das im Baum fehlt")
    return probleme


def check_tree(daten: dict, root: Path) -> list[str]:
    probleme: list[str] = []
    if not isinstance(daten, dict):
        return ["die Datei ist kein YAML-Mapping"]

    stages = daten.get("stages")
    if not isinstance(stages, list) or not stages:
        probleme.append("keine `stages`-Liste — jeder Job braucht eine deklarierte Stage")
        stages = []

    default = daten.get("default")
    if isinstance(default, dict):
        for key in default:
            if key not in DEFAULT_ALLOWED:
                probleme.append(
                    f"default: `{key}` ist dort nicht erlaubt (erlaubt: "
                    f"{', '.join(sorted(DEFAULT_ALLOWED))})"
                )

    variablen = daten.get("variables")
    if isinstance(variablen, dict):
        for name, wert in variablen.items():
            if isinstance(wert, dict):
                if "value" not in wert:
                    probleme.append(f"variables.{name}: Mapping ohne `value`")
                elif not isinstance(wert["value"], str):
                    probleme.append(
                        f"variables.{name}: `value` muss Text sein "
                        f"(ist {type(wert['value']).__name__})"
                    )
                for key in wert:
                    if key not in ("value", "description", "options", "expand"):
                        probleme.append(f"variables.{name}: unbekannter Schlüssel `{key}`")

    jobs = {
        name: wert
        for name, wert in daten.items()
        if name not in RESERVED
        and isinstance(wert, dict)
        and any(k in wert for k in ("stage", "script", "trigger", "rules", "extends"))
    }

    for name, job in jobs.items():
        stage = job.get("stage")
        if stage is None:
            probleme.append(f"{name}: keine `stage`")
        elif stages and stage not in stages:
            probleme.append(f"{name}: Stage `{stage}` steht nicht in `stages`")
        if "script" not in job and "trigger" not in job:
            probleme.append(f"{name}: weder `script` noch `trigger`")
        probleme += _check_scripts(name, job, root)

        for nummer, rule in enumerate(job.get("rules") or [], 1):
            if not isinstance(rule, dict) or not ({"if", "changes", "exists"} & set(rule)):
                probleme.append(f"{name}: rules[{nummer}] braucht `if`, `changes` oder `exists`")

        needs = job.get("needs")
        if isinstance(needs, list):
            for nummer, eintrag in enumerate(needs, 1):
                ziel = eintrag.get("job") if isinstance(eintrag, dict) else eintrag
                if not isinstance(ziel, str):
                    probleme.append(f"{name}: needs[{nummer}] nennt keinen Job")
                elif ziel not in daten:
                    optional = isinstance(eintrag, dict) and eintrag.get("optional") is True
                    if not optional:
                        probleme.append(f"{name}: needs verweist auf `{ziel}`, den es nicht gibt")

    return probleme


def check_yaml(text: str, root: Path) -> list[str]:
    try:
        import yaml
    except ImportError:  # pragma: no cover - auf der Tankstelle ist PyYAML da
        return []

    class Streng(yaml.SafeLoader):
        """SafeLoader, der doppelte Schlüssel als Fehler meldet."""

    def konstruktor(loader, node, tiefe=0):
        gesehen = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=True)
            if key in gesehen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"doppelter Schlüssel `{key}`", key_node.start_mark
                )
            gesehen[key] = value_node
        return yaml.SafeLoader.construct_mapping(loader, node, deep=True)

    Streng.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, konstruktor)

    try:
        daten = yaml.load(text, Loader=Streng)
    except yaml.YAMLError as fehler:
        return [f"YAML laesst sich nicht lesen: {fehler}"]
    return check_tree(daten or {}, root)


def _einrueckung(zeile: str) -> int:
    return len(zeile) - len(zeile.lstrip())


def check_struktur(text: str, root: Path) -> list[str]:
    """Ohne YAML-Bibliothek: nur was zeilenweise sicher zu erkennen ist."""
    probleme: list[str] = []
    zeilen = text.splitlines()
    if not any(z.strip().startswith("stages:") for z in zeilen):
        probleme.append("keine `stages`-Liste gefunden")

    in_default = False
    for nummer, zeile in enumerate(zeilen, 1):
        if not zeile.strip() or zeile.strip().startswith("#"):
            continue
        if _einrueckung(zeile) == 0:
            in_default = zeile.strip() == "default:"
            continue
        if in_default and _einrueckung(zeile) == 2:
            key = zeile.strip().split(":")[0]
            if key and key not in DEFAULT_ALLOWED:
                probleme.append(
                    f"Zeile {nummer}: `default: {key}` ist dort nicht erlaubt "
                    f"(erlaubt: {', '.join(sorted(DEFAULT_ALLOWED))})"
                )
    return probleme


def main(argv: list[str]) -> int:
    pfad = Path(argv[1]) if len(argv) > 1 else Path(".gitlab-ci.yml")
    if not pfad.is_file():
        print(f"lint_ci: {pfad} fehlt", file=sys.stderr)
        return 66
    text = pfad.read_text(encoding="utf-8")
    root = pfad.resolve().parent

    try:
        import yaml  # noqa: F401
        art = "YAML-Baum (PyYAML)"
        probleme = check_yaml(text, root)
    except ImportError:
        art = "nur Strukturpruefung (PyYAML fehlt)"
        probleme = check_struktur(text, root)

    if probleme:
        print(f"lint_ci: {len(probleme)} Problem(e) in {pfad} — {art}")
        for problem in probleme:
            print(f"  - {problem}")
        return 1
    print(f"lint_ci: {pfad} in Ordnung — {art}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
