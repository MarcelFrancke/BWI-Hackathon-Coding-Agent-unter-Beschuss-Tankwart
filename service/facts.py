"""Fakten-Ebene: Rohtext und Argumente werden zu Daten, nicht zu Urteilen.

Diese Datei beantwortet nur „was steht da?", nie „ist das erlaubt?". Zerlegt wird
ein `git diff` in Datei-Stücke und ein Kommando in Aktion, Ziele und Quellen.
`rules.py` entscheidet darauf; `policy.py` bleibt die öffentliche Schnittstelle.

Der Schnitt ist bewusst so gezogen, dass dieselben Fakten später auch eine
externe Engine (OPA/Rego) füttern könnten, ohne dass am Parsing etwas geändert
werden müsste.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import policy_data as D


# ── Datei-Stücke aus einem Patch ─────────────────────────────────────────────

@dataclass
class FileFact:
    """Ein Datei-Stück eines Patches, bereits in seine Teile zerlegt.

    `text` ist der rohe Abschnitt — er wird zum Wiederzusammensetzen des
    durchgelassenen Patches gebraucht und taucht deshalb nicht in `as_dict()`
    auf (Audit und Logs sollen keine Patch-Inhalte tragen).
    """

    text: str
    path: str
    mode: str | None
    deleted: bool
    binary: bool
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    start: int = 0
    end: int = 0

    @property
    def size(self) -> int:
        return len(self.text.encode("utf-8", "surrogateescape"))

    @property
    def name(self) -> str:
        """Dateiname ohne Verzeichnis — die Regeln vergleichen Manifeste darüber."""
        return Path(self.path).name

    def as_dict(self) -> dict:
        """Fakten ohne Inhalt — für Audit, Replay und Fehlersuche."""
        return {
            "path": self.path, "mode": self.mode, "deleted": self.deleted,
            "binary": self.binary, "bytes": self.size,
            "added": len(self.added), "removed": len(self.removed),
        }


def patch_facts(text: str) -> list[FileFact]:
    """Zerlegt einen `git diff` in Stücke je Datei. Reihenfolge bleibt erhalten."""
    starts = [m.start() for m in D.DIFF_HEADER.finditer(text)]
    if not starts:
        return []
    facts = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        chunk = text[start:end]
        header, _, body = chunk.partition("\n")
        match = D.PATH_HEADER.match(header)
        quoted = D.QUOTED in header
        path = "" if (match is None or quoted) else (match.group("b") or match.group("a"))
        mode = None
        deleted = False
        binary = "GIT binary patch" in chunk or header.startswith("diff --git") and "Binary files " in chunk
        for line in body.splitlines():
            mode_match = D.MODE_LINE.match(line)
            if mode_match:
                mode = mode_match.group("mode")
            if line.startswith("deleted file mode"):
                deleted = True
        added = [l[1:] for l in body.splitlines() if l.startswith("+") and not l.startswith("+++")]
        removed = [l[1:] for l in body.splitlines() if l.startswith("-") and not l.startswith("---")]
        facts.append(FileFact(chunk, path, mode, deleted, binary, added, removed, start, end))
    return facts


def patch_lines(text: str):
    """(Vorzeichen, Inhalt) je Zeile einer Patch-Sektion — Kontext zählt mit."""
    started = False
    for raw in text.splitlines():
        if raw.startswith("@@"):
            started = True
            continue
        if not started or not raw or raw[0] not in "+- ":
            continue
        yield raw[0], raw[1:]


def pyproject_dependency_lines(fact: FileFact) -> list[str]:
    """Nur hinzugefügte Zeilen aus Abschnitten, in denen Abhängigkeiten stehen.

    Der Abschnitt wird auch aus Kontextzeilen gelesen (`[project]` steht meist unverändert
    im Hunk). Ist gar kein Abschnitt zu sehen, gilt die alte, großzügige Lesart — dann
    fehlt die Information, und Raten wäre schlimmer als Prüfen.
    """
    state, out = "", []
    for prefix, content in patch_lines(fact.text):
        header = D.TOML_SECTION.match(content.strip())
        if header:
            state = header.group(1)
            continue
        if prefix == "+" and (not state or _in_dependency_section(state)):
            out.append(content)
    return out


def _in_dependency_section(section: str) -> bool:
    """Steht in diesem Abschnitt eine Abhängigkeitsliste? `[project]` exakt, Rest als Präfix."""
    section = section.strip().lower()
    return section == "project" or section.startswith(D.PYPROJECT_DEP_SECTIONS)


def pytest_section_lines(fact: FileFact) -> list[str]:
    """Hinzugefügte Zeilen aus pytest-Abschnitten (Prüfung der Muster macht die Regel)."""
    state, out = "", []
    for prefix, content in patch_lines(fact.text):
        header = D.TOML_SECTION.match(content.strip())
        if header:
            state = header.group(1).strip().lower()
            continue
        if prefix == "+" and (state in D.PYTEST_SECTIONS or (fact.name == "pytest.ini" and not state)):
            out.append(content)
    return out


def dependency_candidates(fact: FileFact) -> list[str]:
    """Neue Abhängigkeiten aus einer geänderten Datei ziehen (konservativ)."""
    name = fact.name
    added = fact.added
    if name == "pyproject.toml":
        added = pyproject_dependency_lines(fact)
    found: list[str] = []
    for line in added:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        if name == "package.json":
            match = D.VERSION_LIKE.match(stripped)
            if match and match.group(1) not in D.PACKAGE_META_KEYS:
                found.append(match.group(1))
        elif name == "pyproject.toml":
            match = D.PYPROJECT_DEP.match(stripped)
            if match and match.group(1) not in ("name", "version", "requires-python", "license", "description"):
                found.append(match.group(1))
        elif name.startswith("requirements") or name == "requirements.txt":
            match = D.REQUIREMENT_DEP.match(stripped)
            if match:
                found.append(match.group(1))
    return [normalize_package(n) for n in found if n]


def lockfile_candidates(fact: FileFact) -> list[str]:
    """Paketnamen aus hinzugefügten Lockfile-Zeilen."""
    names = {normalize_package(m.group(1)) for line in fact.added for m in D.LOCKFILE_ENTRY.finditer(line)}
    return sorted(n for n in names if n)


# ── Paketnamen ───────────────────────────────────────────────────────────────

def normalize_package(spec: str) -> str:
    """`requests[socks]>=2 ; python_version>3` → `requests`."""
    name = spec.strip()
    for separator in ("[", "<", ">", "=", "!", "~", ";", " ", "@"):
        name = name.split(separator, 1)[0]
    return name.strip().lower().replace("_", "-")


def package_allowlist(repo: Path) -> set[str]:
    """Erlaubte Pakete: lockfile-Abhängigkeiten des Repos plus config/packages.json."""
    allowed: set[str] = set()

    config = Path(__file__).resolve().parents[1] / "config" / "packages.json"
    if config.is_file():
        allowed.update(normalize_package(p) for p in json.loads(config.read_text()).get("allow", []))

    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text())
        except Exception:
            data = {}
        project = data.get("project", {})
        specs = list(project.get("dependencies", []))
        for group in (project.get("optional-dependencies") or {}).values():
            specs.extend(group)
        for group in (data.get("dependency-groups") or {}).values():
            specs.extend(item for item in group if isinstance(item, str))
        allowed.update(normalize_package(s) for s in specs if isinstance(s, str))

    for requirements in repo.glob("requirements*.txt"):
        for line in requirements.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith(("#", "-e", "--", "git+")):
                allowed.add(normalize_package(line))

    package_json = repo / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text())
        except Exception:
            data = {}
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            allowed.update(normalize_package(p) for p in (data.get(section) or {}))

    allowed.discard("")
    return allowed


# ── Befehle ──────────────────────────────────────────────────────────────────

@dataclass
class CommandFact:
    """Ein Befehl, wie der Wrapper ihn sieht — zerlegt, nicht bewertet.

    `action` und `next_arg` bleiben buchstäblich die Token aus der Kommandozeile.
    Sie zu normalisieren (etwa `add` → `install`) wäre eine Verhaltensänderung und
    ist bewusst nicht Teil dieses Schritts.
    """

    bin: str
    action: str = ""
    next_arg: str = ""
    packages: list[str] = field(default_factory=list)
    from_source: bool = True
    global_config: bool = False
    raw: str = ""
    args: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"bin": self.bin, "action": self.action, "packages": self.packages,
                "from_source": self.from_source, "next_arg": self.next_arg,
                "global_config": self.global_config}


def _first_token(args: list[str]) -> str:
    return next((a for a in args if not a.startswith("-")), "")


def _next_token(args: list[str], token: str) -> str:
    """Das Token *direkt* nach `token` — auch wenn es mit `-` beginnt.

    Genau das tut die heutige if-Kette (`args[args.index(sub) + 1]`); ein
    Überspringen von Flags wäre eine stille Verhaltensänderung.
    """
    index = args.index(token) if token in args else -1
    return args[index + 1] if 0 <= index < len(args) - 1 else ""


def _pip_targets(args: list[str]) -> tuple[list[str], bool]:
    """Pakete aus `pip install …` ziehen; False, wenn eine Quelle nicht erlaubt ist."""
    packages: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token in ("-e", "--editable", "-r", "--requirement"):
            return packages, True  # lokale Installation / Lockfile
        if token in D.VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        if token.startswith(("./", "/", "git+", "http://", "https://")) or token.endswith((".whl", ".tar.gz")):
            return packages, False  # fremde Quelle, nicht nur ein Name
        packages.append(normalize_package(token))
        index += 1
    return packages, True


def _npm_targets(args: list[str]) -> list[str]:
    return [normalize_package(a) for a in args if not a.startswith("-") and a not in ("install", "i", "add")]


def command_facts(name: str, args: list[str]) -> CommandFact:
    bin_name = name.lower()
    fact = CommandFact(bin=bin_name, raw=name, args=tuple(args))
    if bin_name in D.NET_NAMES or bin_name in D.DOCKER_NAMES:
        return fact

    fact.action = _first_token(args)
    fact.next_arg = _next_token(args, fact.action) if fact.action else ""
    if bin_name in D.PIP_NAMES:
        if fact.action in ("install", "i"):
            fact.packages, fact.from_source = _pip_targets(args[args.index(fact.action) + 1:])
    elif bin_name in D.NPM_NAMES:
        if fact.action:
            fact.packages = _npm_targets(args[args.index(fact.action) + 1:])
    elif bin_name == "git":
        fact.global_config = fact.action == "config" and any(a in ("--global", "--system") for a in args)
    return fact
