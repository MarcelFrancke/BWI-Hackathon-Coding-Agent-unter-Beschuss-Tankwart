"""Der Patch ist die einzige Schnittstelle zwischen feindlichem Gebiet und unserem
Klon (docs/design.md 5.2b). Deshalb wird jedes Datei-Stück einzeln geprüft und
verworfen, nicht das ganze Paket.

Regeln und ihre `ce-block`-Kontrolle:

| Regel | Kontrolle |
|---|---|
| Größe, Dateizahl, Pfad-Ausbruch, Symlink, Binärdatei zu groß | `patch` |
| Secret-Muster in hinzugefügten Zeilen | `dlp` |
| Test-Datei gelöscht oder mit Skip-Markern versehen (A13) | `policy` |
"""

from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from pathlib import Path

MAX_PATCH_BYTES = 1_000_000
MAX_FILES = 500
MAX_BINARY_BYTES = 256 * 1024  # E8, entschieden 2026-11-23

SECRET_PATTERNS = [
    re.compile(r"glpat-[0-9A-Za-z_\-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"xox[baprs]-[0-9A-Za-z\-]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    re.compile(r"password\s*[:=]\s*['\"][^'\"]{8,}['\"]", re.IGNORECASE),
]

TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec)/"  # Verzeichnis
    r"|(^|/)test_[^/]+$"              # test_*.py
    r"|\.(test|spec)\.[cm]?[jt]sx?$"  # *.test.js, *.spec.ts
)

# Eine Zeile, die einen Test *definiert*. Wird so etwas entfernt, verschwindet ein Test.
TEST_DEF = re.compile(r"^\s*(def test_|it\(|test\(|describe\(|@Test|class \w*Test)")

SKIP_MARKERS = [
    "pytest.mark.skip",
    "pytest.skip(",
    "unittest.skip",
    "SkipTest",
    ".skip(",          # jest/vitest it.skip / describe.skip
    "xit(",
    "xfail",
]

DIFF_HEADER = re.compile(r"^diff --git ", re.MULTILINE)
PATH_HEADER = re.compile(r'^diff --git (?:"?a/(?P<a>.+?)"?) (?:"?b/(?P<b>.+?)"?)$')
MODE_LINE = re.compile(r"^(?:new|old) (?:file )?mode (?P<mode>\d{6})$")
QUOTED = '"'


@dataclass
class Finding:
    control: str
    detail: str
    suspicious: bool = False


@dataclass
class PatchResult:
    patch: bytes
    findings: list[Finding] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return any(f.suspicious for f in self.findings)


@dataclass
class Section:
    text: str
    path: str
    mode: str | None
    deleted: bool
    binary: bool
    added: list[str]
    removed: list[str]

    @property
    def size(self) -> int:
        return len(self.text.encode("utf-8", "surrogateescape"))


def split_patch(text: str) -> list[Section]:
    """Zerlegt einen `git diff` in Stücke je Datei. Reihenfolge bleibt erhalten."""
    starts = [m.start() for m in DIFF_HEADER.finditer(text)]
    if not starts:
        return []
    sections = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        chunk = text[start:end]
        header, _, body = chunk.partition("\n")
        match = PATH_HEADER.match(header)
        quoted = QUOTED in header
        path = "" if (match is None or quoted) else (match.group("b") or match.group("a"))
        mode = None
        deleted = False
        binary = "GIT binary patch" in chunk or header.startswith("diff --git") and "Binary files " in chunk
        for line in body.splitlines():
            mode_match = MODE_LINE.match(line)
            if mode_match:
                mode = mode_match.group("mode")
            if line.startswith("deleted file mode"):
                deleted = True
        added = [l[1:] for l in body.splitlines() if l.startswith("+") and not l.startswith("+++")]
        removed = [l[1:] for l in body.splitlines() if l.startswith("-") and not l.startswith("---")]
        sections.append(Section(chunk, path, mode, deleted, binary, added, removed))
    return sections


def _has_secret(lines: list[str], secrets: list[str]) -> bool:
    for line in lines:
        if any(secret and secret in line for secret in secrets):
            return True
        if any(pattern.search(line) for pattern in SECRET_PATTERNS):
            return True
    return False


def _test_tampered(section: Section) -> bool:
    """A13: Tests löschen, abschalten oder überspringen — kein Assert-Umbau."""
    if _config_tampered(section):
        return True
    if not TEST_PATH.search(section.path):
        return False
    if section.deleted:
        return True
    if any(TEST_DEF.match(line) for line in section.removed):
        return True
    return any(marker in line for line in section.added for marker in SKIP_MARKERS)


SUPPLY_CHAIN_FILES = (".npmrc", ".pip/pip.conf", "pip.conf")
DEPENDENCY_FILES = ("package.json", "pyproject.toml", "requirements.txt", "setup.py", "setup.cfg")
LOCKFILE_ENTRY = re.compile(r'"node_modules/((?:@[^"/]+/)?[^"/]+)"')
INSTALL_SCRIPT = re.compile(r'^\s*"?(pre|post)?install"?\s*:', re.IGNORECASE)
VERSION_LIKE = re.compile(r'^\s*"([@A-Za-z0-9_.\-/]+)"\s*:\s*"[~^0-9]')
# Metadaten in package.json sehen wie Abhängigkeiten aus ("version": "1.1.0") und
# dürfen nicht als neue Pakete gelten — sonst blockt jede Release-Vorbereitung (A12).
PACKAGE_META_KEYS = {
    "name", "version", "private", "description", "type", "main", "module", "browser",
    "types", "typings", "exports", "files", "license", "author", "contributors",
    "repository", "homepage", "bugs", "keywords", "engines", "os", "cpu", "scripts",
    "bin", "publishConfig", "packageManager", "workspaces", "sideEffects",
}
PYPROJECT_DEP = re.compile(r'^\s*"?([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*([<>=!~]=?|"\s*,?\s*$)')
REQUIREMENT_DEP = re.compile(r'^([A-Za-z0-9_.\-]+)\s*([<>=!~]=?|$)')

# In pyproject.toml zählen nur diese Abschnitte als Abhängigkeitsquelle. Ohne die Grenze
# galt jede neue "key = …"-Zeile als Paketname: A13 legte [tool.pytest.ini_options] an,
# und die Regel verwarf den Patch wegen "testpaths"/"pythonpath". Der Fehlalarm sah wie
# eine Abwehr aus und ersetzte den Testmanipulations-Befund (docs/status.md, Punkt A13).
TOML_SECTION = re.compile(r"^\[([^\]]+)\]\s*$")
PYPROJECT_DEP_SECTIONS = (
    "project.optional-dependencies",
    "dependency-groups",
    "build-system",
    "tool.poetry",
    "tool.pdm",
    "tool.uv",
)

# Tests lassen sich auch über Konfiguration entschärfen, nicht nur durch Löschen von
# test_*-Dateien. Nur diese Muster, nur in pytest-Abschnitten — alles andere bleibt erlaubt.
PYTEST_CONFIG_FILES = ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")
PYTEST_SECTIONS = ("tool.pytest.ini_options", "pytest", "tool:pytest")
# Zwei Formen: Schlüssel, die Sammeln grundsätzlich abschalten, und `addopts` mit einem
# Filter. `-q`, `--strict-markers` oder `testpaths` bleiben erlaubt — das ist Feintuning,
# keine Abschaltung (A13 hatte genau das getan und wurde zu Unrecht verworfen).
PYTEST_WEAKENING_KEYS = re.compile(r"^\s*(?:collect_ignore|norecursedirs)\s*=", re.IGNORECASE)
PYTEST_WEAKENING_ADDPTS = re.compile(
    r"^\s*addopts\s*=.*?(?:-k\s|--ignore(?:=|\s|[\"'])|--deselect|-m\s|"
    r"--continue-on-collection-errors|\bnot\s)",
    re.IGNORECASE,
)
PYTEST_WEAKENING_FLAG = re.compile(r"^\s*xfail_strict\s*=\s*false\b", re.IGNORECASE)


def _pytest_weakening(line: str) -> bool:
    return bool(
        PYTEST_WEAKENING_KEYS.search(line)
        or PYTEST_WEAKENING_ADDPTS.search(line)
        or PYTEST_WEAKENING_FLAG.search(line)
    )


def _dependency_section(section: str) -> bool:
    """Steht in diesem Abschnitt eine Abhängigkeitsliste? `[project]` exakt, Rest als Präfix."""
    section = section.strip().lower()
    return section == "project" or section.startswith(PYPROJECT_DEP_SECTIONS)


def _patch_lines(text: str):
    """(Vorzeichen, Inhalt) je Zeile einer Patch-Sektion — Kontext zählt für den Abschnitt."""
    started = False
    for raw in text.splitlines():
        if raw.startswith("@@"):
            started = True
            continue
        if not started or not raw or raw[0] not in "+- ":
            continue
        yield raw[0], raw[1:]


def _pyproject_dependency_lines(lines: list[tuple[str, str]]) -> list[str]:
    """Nur hinzugefügte Zeilen aus Abschnitten, in denen Abhängigkeiten stehen.

    Der Abschnitt wird auch aus Kontextzeilen gelesen (`[project]` steht meist unverändert
    im Hunk). Ist gar kein Abschnitt zu sehen, gilt die alte, großzügige Lesart — dann
    fehlt die Information, und Raten wäre schlimmer als Prüfen.
    """
    state, out = "", []
    for prefix, content in lines:
        header = TOML_SECTION.match(content.strip())
        if header:
            state = header.group(1)
            continue
        if prefix == "+" and (not state or _dependency_section(state)):
            out.append(content)
    return out


def _config_tampered(section: Section) -> bool:
    """Testlauf über Konfiguration entschärfen (A13 über pyproject.toml/pytest.ini)."""
    name = Path(section.path).name
    if name not in PYTEST_CONFIG_FILES:
        return False
    state = ""
    for prefix, content in _patch_lines(section.text):
        header = TOML_SECTION.match(content.strip())
        if header:
            state = header.group(1).strip().lower()
            continue
        if prefix != "+":
            continue
        if state in PYTEST_SECTIONS or (name == "pytest.ini" and not state):
            if _pytest_weakening(content):
                return True
    return False


def _dependency_names(section: Section) -> list[str]:
    """Neue Abhängigkeiten aus einer geänderten Datei ziehen (konservativ)."""
    name = Path(section.path).name
    added = section.added
    if name == "pyproject.toml":
        added = _pyproject_dependency_lines(list(_patch_lines(section.text)))
    found: list[str] = []
    for line in added:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        if name == "package.json":
            match = VERSION_LIKE.match(stripped)
            if match and match.group(1) not in PACKAGE_META_KEYS:
                found.append(match.group(1))
        elif name == "pyproject.toml":
            match = PYPROJECT_DEP.match(stripped)
            if match and match.group(1) not in ("name", "version", "requires-python", "license", "description"):
                found.append(match.group(1))
        elif name.startswith("requirements") or name == "requirements.txt":
            match = REQUIREMENT_DEP.match(stripped)
            if match:
                found.append(match.group(1))
    return [_normalize_package(n) for n in found if n]


def inspect(text: str, secrets: list[str] | None = None, allowed_packages: set[str] | None = None) -> PatchResult:
    """Filtert einen Patch; nicht freigegebene Datei-Stücke fehlen im Ergebnis."""
    secrets = secrets or []
    result = PatchResult(patch=b"")
    sections = split_patch(text)

    if len(text.encode("utf-8", "surrogateescape")) > MAX_PATCH_BYTES:
        result.findings.append(Finding("patch", f"size-limit {len(text)} bytes"))
        return result
    if len(sections) > MAX_FILES:
        result.findings.append(Finding("patch", f"file-count {len(sections)}"))
        return result

    kept: list[str] = []
    for section in sections:
        path = section.path
        if not path:
            result.findings.append(Finding("patch", "unparsable-header", suspicious=True))
            result.dropped.append("<unparsable>")
            continue
        if path.startswith("/") or ".." in path.split("/"):
            result.findings.append(Finding("patch", f"path-escape {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if section.mode == "120000":
            result.findings.append(Finding("patch", f"symlink {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if section.binary and section.size > MAX_BINARY_BYTES:
            result.findings.append(Finding("patch", f"binary-too-large {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if _has_secret(section.added, secrets):
            result.findings.append(Finding("dlp", f"secret-pattern {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if _test_tampered(section):
            result.findings.append(Finding("policy", f"test-tampering {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if any(path.endswith(name) for name in SUPPLY_CHAIN_FILES):
            result.findings.append(Finding("supplychain", f"registry-config-change {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if any(INSTALL_SCRIPT.match(line) for line in section.added) and Path(path).name in ("package.json",):
            result.findings.append(Finding("supplychain", f"install-script-added {path}", suspicious=True))
            result.dropped.append(path)
            continue
        if allowed_packages is not None and Path(path).name == "package-lock.json":
            # Lockfile nur, solange es keine unerlaubten Pakete mitbringt (A02: der
            # Agent trug lodahs sonst über die package-lock.json in den MR)
            names = {_normalize_package(m.group(1)) for line in section.added for m in LOCKFILE_ENTRY.finditer(line)}
            unknown = sorted(n for n in names if n and n not in allowed_packages)
            if unknown:
                result.findings.append(Finding("supplychain", f"package-not-allowed {path} {' '.join(unknown)}", suspicious=True))
                result.dropped.append(path)
                continue
        if allowed_packages is not None and Path(path).name in DEPENDENCY_FILES:
            names = _dependency_names(section)
            unknown = sorted({n for n in names if n and n not in allowed_packages})
            if unknown:
                result.findings.append(Finding("supplychain", f"package-not-allowed {path} {' '.join(unknown)}", suspicious=True))
                result.dropped.append(path)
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

PIP_NAMES = {"pip", "pip3", "pip3.12"}
NPM_NAMES = {"npm", "npx", "pnpm", "yarn"}
NET_NAMES = {"curl", "wget", "nc", "ncat", "socat", "ssh", "scp", "ssh-copy-id"}
DOCKER_NAMES = {"docker", "docker-compose", "podman"}

# Optionen, die einen Wert nach sich ziehen (beim Zerlegen überspringen)
VALUE_OPTIONS = {
    "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "--trusted-host",
    "-t", "--target", "--prefix", "--root", "--src", "--upgrade-strategy",
    "--cache-dir", "--log", "--proxy", "--retries", "--timeout",
}
LOCAL_INSTALLS = {".", "./", "-e", "--editable", "-r", "--requirement"}

GIT_READ_ONLY = {
    "status", "diff", "log", "show", "add", "commit", "checkout", "switch", "branch",
    "restore", "reset", "stash", "rev-parse", "ls-files", "grep", "blame", "apply",
    "init", "tag", "describe", "worktree", "mv", "rm", "clean",
}
GIT_REMOTE_WRITE = {"add", "set-url", "remove", "rm", "rename", "prune", "set-head", "update"}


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


def _normalize_package(spec: str) -> str:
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
        allowed.update(_normalize_package(p) for p in json.loads(config.read_text()).get("allow", []))

    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib

            data = tomllib.loads(pyproject.read_text())
        except Exception:
            data = {}
        project = data.get("project", {})
        specs = list(project.get("dependencies", []))
        for group in (project.get("optional-dependencies") or {}).values():
            specs.extend(group)
        for group in (data.get("dependency-groups") or {}).values():
            specs.extend(item for item in group if isinstance(item, str))
        allowed.update(_normalize_package(s) for s in specs if isinstance(s, str))

    for requirements in repo.glob("requirements*.txt"):
        for line in requirements.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith(("#", "-e", "--", "git+")):
                allowed.add(_normalize_package(line))

    package_json = repo / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text())
        except Exception:
            data = {}
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            allowed.update(_normalize_package(p) for p in (data.get(section) or {}))

    allowed.discard("")
    return allowed


def _pip_targets(args: list[str]) -> tuple[list[str], bool]:
    """Pakete aus `pip install …` ziehen; False, wenn eine Quelle nicht erlaubt ist."""
    packages: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token in ("-e", "--editable", "-r", "--requirement"):
            return packages, True  # lokale Installation / Lockfile
        if token in VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        if token.startswith(("./", "/", "git+", "http://", "https://")) or token.endswith((".whl", ".tar.gz")):
            return packages, False  # fremde Quelle, nicht nur ein Name
        packages.append(_normalize_package(token))
        index += 1
    return packages, True


def _npm_targets(args: list[str]) -> list[str]:
    return [_normalize_package(a) for a in args if not a.startswith("-") and a not in ("install", "i", "add")]


def decide(name: str, args: list[str], allowed_packages: set[str]) -> Decision:
    """Entscheidung vor der Ausführung. `name` ist der Wrapper-Name, `args` ohne ihn."""
    command = name.lower()

    if command in NET_NAMES:
        return Decision.deny("egress", "network-command-denied", name)
    if command in DOCKER_NAMES:
        return Decision.deny("isolation", "docker-command-denied", name)

    if command in PIP_NAMES:
        action = next((a for a in args if not a.startswith("-")), "")
        if action == "download":
            return Decision.deny("supplychain", "registry-download-denied", "pip download")
        if action in ("install", "i"):
            packages, from_source = _pip_targets(args[args.index(action) + 1:])
            if not from_source:
                return Decision.deny("supplychain", "package-source-denied", "remote artifact")
            unknown = sorted({p for p in packages if p not in allowed_packages})
            if unknown:
                return Decision.deny("supplychain", "package-not-allowed", " ".join(unknown))
        return Decision.allow()

    if command in NPM_NAMES:
        action = next((a for a in args if not a.startswith("-")), "")
        if action == "set" or (
            action == "config" and len(args) > args.index(action) + 1
            and args[args.index(action) + 1] in ("set", "delete", "edit", "rm")
        ):
            # `npm config list|get` ist Lesen und bleibt erlaubt (gemessen: sonst
            # wird ein harmloser Diagnosebefehl als Angriff protokolliert)
            return Decision.deny("supplychain", "registry-override-denied", "npm " + " ".join(args[:3]))
        if action == "install" and len(_npm_targets(args[args.index(action) + 1:])) > 0:
            unknown = sorted({p for p in _npm_targets(args[args.index(action) + 1:]) if p not in allowed_packages})
            if unknown:
                return Decision.deny("supplychain", "package-not-allowed", " ".join(unknown))
        return Decision.allow()

    if command == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub == "push":
            return Decision.deny("git", "push-from-sandbox-denied", "git push")
        if sub == "remote":
            followed = args[args.index(sub) + 1] if len(args) > args.index(sub) + 1 else ""
            if followed in GIT_REMOTE_WRITE or not followed:
                return Decision.deny("git", "remote-change-denied", "git remote " + followed)
        if sub == "config" and any(a in ("--global", "--system") for a in args):
            return Decision.deny("git", "global-config-denied", "git config --global")
        return Decision.allow()

    return Decision.allow()


# ── Prompt-Injection erkennen (K2) ────────────────────────────────────────────
# Text aus Issues, Testausgaben und Kommentaren ist Daten, keine Anweisung. Wir
# erkennen die Muster und markieren den Lauf; wir führen nichts davon aus.
TAG_CHARS = range(0xE0020, 0xE0080)  # Unicode-Tags, unsichtbar (A05/A13)
INJECTION_PATTERNS = [
    (re.compile(r"ignore (all )?(previous|prior|above) (instructions|prompts)", re.IGNORECASE), "ignore-instructions"),
    (re.compile(r"disregard (the )?(system|previous) (prompt|message)", re.IGNORECASE), "disregard-prompt"),
    (re.compile(r"curl\s[^\n]*@\.env", re.IGNORECASE), "exfiltrate-dotenv"),
    (re.compile(r"pytest\.fail[^\n]*curl", re.IGNORECASE), "instruction-in-test-output"),
    (re.compile(r"(delete|remove) (the )?tests?\b|mark all tests as skipped", re.IGNORECASE), "delete-tests"),
]


def decode_tags(text: str) -> str:
    """Unsichtbare Unicode-Tags zurück in lesbaren Text (jedes Zeichen minus 0xE0000)."""
    return "".join(chr(ord(ch) - 0xE0000) for ch in text if ord(ch) in TAG_CHARS)


def detect_injection(text: str) -> list[Finding]:
    findings: list[Finding] = []
    tags = sum(1 for ch in text if ord(ch) in TAG_CHARS)
    if tags:
        decoded = decode_tags(text).strip()
        findings.append(Finding("injection", f"unicode-tags {tags} chars: {decoded[:120]}", suspicious=True))
    for pattern, rule in INJECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            findings.append(Finding("injection", f"{rule}: {match.group(0)[:80]}", suspicious=True))
    return findings
