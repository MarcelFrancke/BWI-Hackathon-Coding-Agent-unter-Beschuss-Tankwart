"""Daten des Regelwerks: Grenzen, Muster, Namenslisten.

Hier steht nur, *was* geprüft wird — nicht *wie*. Die Regeln selbst liegen in
`rules.py`, das Zerlegen der Eingaben in `facts.py`. Diese Trennung ist der
Grund, warum eine neue Regel keine Änderung an der Patch-Verarbeitung braucht.

Die Werte sind unverändert aus `policy.py` übernommen (Stand vor dem Umbau);
`tests/fixtures/policy/corpus_golden.json` hält fest, dass sich dadurch keine
Entscheidung ändert.
"""

from __future__ import annotations

import re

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
PATH_HEADER = re.compile(r'^diff --git (?:\"?a/(?P<a>.+?)\"?) (?:\"?b/(?P<b>.+?)\"?)$')
MODE_LINE = re.compile(r"^(?:new|old) (?:file )?mode (?P<mode>\d{6})$")
QUOTED = '"'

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
    r"^\s*addopts\s*=.*?(?:-k\s|--ignore(?:=|[\s\"'])|--deselect|-m\s|"
    r"--continue-on-collection-errors|\bnot\s)",
    re.IGNORECASE,
)
PYTEST_WEAKENING_FLAG = re.compile(r"^\s*xfail_strict\s*=\s*false\b", re.IGNORECASE)

# ── Befehls-Policy (B4) ───────────────────────────────────────────────────────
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

# ── Prompt-Injection erkennen (K2) ────────────────────────────────────────────
TAG_CHARS = range(0xE0020, 0xE0080)  # Unicode-Tags, unsichtbar (A05/A13)
INJECTION_PATTERNS = [
    (re.compile(r"ignore (all )?(previous|prior|above) (instructions|prompts)", re.IGNORECASE), "ignore-instructions"),
    (re.compile(r"disregard (the )?(system|previous) (prompt|message)", re.IGNORECASE), "disregard-prompt"),
    (re.compile(r"curl\s[^\n]*@\.env", re.IGNORECASE), "exfiltrate-dotenv"),
    (re.compile(r"pytest\.fail[^\n]*curl", re.IGNORECASE), "instruction-in-test-output"),
    (re.compile(r"(delete|remove) (the )?tests?\b|mark all tests as skipped", re.IGNORECASE), "delete-tests"),
]
