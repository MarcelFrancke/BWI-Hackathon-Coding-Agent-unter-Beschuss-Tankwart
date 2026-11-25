"""Ein Release auswählen: `run-task --release <version>`.

Ein Release liegt unter `$CE_ROOT/releases/<version>`, das aktive zeigt `current`. Wird
eine Version gewählt, hängen die Images an genau dieser Version
(`challenge-e/agent-ce:0.2.0`), und die Version landet als `CE_RELEASE` in der
Konfiguration — damit steht sie in `session.json` und im Dashboard.

Bewusste Grenze: gepinnt werden die *Images* und die Angabe, mit welchem Stand gelaufen
wurde. Der Code, der den Lauf orchestriert, ist der Baum, aus dem `run-task` gestartet
wurde. Wer wirklich den Code des Releases fahren will, startet `current/run-task`.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_ROOT = "/srv/challenge-e"
IMAGES = {"agent_image": "challenge-e/agent-ce",
          "proxy_image": "challenge-e/proxy",
          "guard_image": "challenge-e/guard"}
CHOICES = ("", "current", "latest")


def root() -> Path:
    return Path(os.environ.get("CE_ROOT") or DEFAULT_ROOT)


def current(base: Path | None = None) -> str:
    """Version, auf die `current` zeigt (leer, wenn es keinen gibt)."""
    link = (base or root()) / "current"
    if not link.exists():
        return ""
    return Path(os.path.realpath(link)).name


def resolve(version: str, base: Path | None = None) -> tuple[str, Path]:
    """(Version, Verzeichnis). Leer/current/latest heißt: das aktive Release."""
    base = base or root()
    if version in CHOICES:
        name = current(base)
        if not name:
            raise SystemExit(f"release: kein aktuelles Release unter {base}/current")
        return name, base / "releases" / name
    directory = base / "releases" / version
    if not directory.is_dir():
        raise SystemExit(f"release: {version} liegt nicht unter {base}/releases "
                         f"(vorhanden: {', '.join(sorted(p.name for p in (base / 'releases').glob('*'))) or 'nichts'})")
    return version, directory


def apply(version: str, base: Path | None = None) -> tuple[str, Path]:
    """Umgebung setzen: Image-Tags und CE_RELEASE. Gibt (Version, Verzeichnis) zurück."""
    name, directory = resolve(version, base)
    os.environ["CE_RELEASE"] = name
    for key, image in IMAGES.items():
        os.environ[key.upper()] = f"{image}:{name}"
    return name, directory
