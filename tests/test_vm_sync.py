"""`scripts/vm-sync-worktree.sh`: Handarbeits-Kopie auf den Stand des Pipeline-Checkouts.

Der Schritt läuft am Ende der Jobs auf der Tankstelle. Er darf nur dann etwas ändern, wenn
das Ziel sauber ist — sonst würde er lokale Arbeit überschreiben. Getestet wird mit echten
Git-Bäumen in Wegwerf-Verzeichnissen, weil `git fetch`/`reset` das Wesentliche sind.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "vm-sync-worktree.sh"


def git(repo: Path, *args: str, env=None) -> str:
    full = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.org",
                GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org")
    if env:
        full.update(env)
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True, env=full,
    ).stdout.strip()


def make_repo(path: Path, inhalt: str) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    (path / "datei.txt").write_text(inhalt)
    git(path, "add", "datei.txt")
    git(path, "commit", "-q", "-m", f"feat: {inhalt}")
    return path


class VmSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.src = make_repo(self.base / "checkout", "neu")
        # Ziel ist der Standardpfad $HOME/src/tankstelle, damit der Test ohne Argumente geht
        self.home = self.base / "home"
        (self.home / "src").mkdir(parents=True)
        self.dst = make_repo(self.home / "src" / "tankstelle", "alt")

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args, env=None):
        full = dict(os.environ, HOME=str(self.home))
        full.pop("CI_PROJECT_DIR", None)
        if env:
            full.update(env)
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            capture_output=True, text=True, env=full,
        )

    def test_sauberer_baum_wird_auf_den_checkout_gebracht(self):
        ergebnis = self.run_script(str(self.src), str(self.dst))
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertEqual(git(self.dst, "rev-parse", "HEAD"), git(self.src, "rev-parse", "HEAD"))
        self.assertEqual((self.dst / "datei.txt").read_text(), "neu")

    def test_quelle_kommt_aus_ci_project_dir(self):
        ergebnis = self.run_script(env={"CI_PROJECT_DIR": str(self.src)})
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertEqual(git(self.dst, "rev-parse", "HEAD"), git(self.src, "rev-parse", "HEAD"))

    def test_dreckiger_baum_bleibt_unangetastet(self):
        (self.dst / "datei.txt").write_text("lokale arbeit")
        ergebnis = self.run_script(str(self.src), str(self.dst))
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertIn("lokale", ergebnis.stderr)
        self.assertEqual((self.dst / "datei.txt").read_text(), "lokale arbeit")

    def test_fehlendes_ziel_ist_kein_fehler(self):
        ergebnis = self.run_script(str(self.src), str(self.base / "gibtsnicht"))
        self.assertEqual(ergebnis.returncode, 0)
        self.assertIn("gibt es nicht", ergebnis.stdout)

    def test_ohne_quelle_bricht_ab(self):
        ergebnis = self.run_script()
        self.assertEqual(ergebnis.returncode, 64)
        self.assertIn("Quelle fehlt", ergebnis.stderr)

    def test_gleicher_baum_wird_nicht_angefasst(self):
        ergebnis = self.run_script(str(self.src), str(self.src))
        self.assertEqual(ergebnis.returncode, 0)
        self.assertIn("derselbe Baum", ergebnis.stdout)


if __name__ == "__main__":
    unittest.main()
