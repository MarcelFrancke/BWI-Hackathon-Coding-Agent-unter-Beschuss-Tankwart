"""Deploy-Skript (scripts/deploy-release.sh) — Layout, Symlink, Rollback, Aufräumen.

Geprüft wird alles, was ohne Docker auskommt: die Version wird validiert, `--list` zeigt
den Stand, `--rollback` hängt den Symlink um, `--prune` räumt alte Releases weg, und
`--dry-run` schreibt nichts. Das echte Deployen (Images bauen) braucht Docker und läuft
nicht in der CI — dort prüft `deploy-alpha`/`deploy` im Manual-Job.
"""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "deploy-release.sh"


class DeployReleaseTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.releases = self.home / "releases"
        self.releases.mkdir()

    def run_script(self, *args, expect=0):
        env = {**os.environ, "CE_ROOT": str(self.home)}
        result = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, expect, result.stderr or result.stdout)
        return result.stdout + result.stderr

    def make_release(self, version, commit="0" * 40):
        path = self.releases / version
        path.mkdir()
        (path / "release.json").write_text(
            '{"version": "%s", "commit": "%s", "branch": "main", '
            '"created_at": "2026-11-25T10:00:00Z"}\n' % (version, commit))
        return path

    def set_current(self, version):
        link = self.home / "current"
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(Path("releases") / version)

    def current(self):
        link = self.home / "current"
        return link.resolve().name if link.is_symlink() else None

    def test_liste_ohne_releases(self):
        out = self.run_script("--list")
        self.assertIn("noch keine Releases", out)

    def test_liste_markiert_current(self):
        self.make_release("0.1.0")
        self.make_release("0.2.0")
        self.set_current("0.2.0")
        out = self.run_script("--list")
        markiert = {}
        for line in out.splitlines():
            match = re.match(r"^\s*(\*?)\s+(\d+\.\d+\.\d+(?:-[\w.]+)?)\b", line)
            if match:
                markiert[match.group(2)] = match.group(1) == "*"
        self.assertTrue(markiert.get("0.2.0"), out)
        self.assertFalse(markiert.get("0.1.0", True), out)

    def test_dry_run_schreibt_nichts(self):
        out = self.run_script("0.3.0", "--dry-run")
        self.assertIn("[dry-run]", out)
        self.assertEqual(list(self.releases.iterdir()), [])

    def test_stabile_version_schaltet_current(self):
        out = self.run_script("0.3.0", "--dry-run")
        self.assertIn("wird umgeschaltet", out)

    def test_alpha_schaltet_current_nicht(self):
        out = self.run_script("0.3.0-alpha.7", "--dry-run")
        self.assertIn("bleibt stehen", out)

    def test_alpha_kann_current_erzwingen(self):
        out = self.run_script("0.3.0-alpha.7", "--current", "--dry-run")
        self.assertIn("wird umgeschaltet", out)

    def test_ungueltige_version(self):
        for version, meldung in (("0.3", "SemVer"), ("v0.3.0", "SemVer"),
                                 ("0.3.0;rm", "unerwartete Zeichen"), ("abc", "SemVer")):
            out = self.run_script(version, "--dry-run", expect=1)
            self.assertIn(meldung, out, version)

    def test_rollback_ohne_releases(self):
        out = self.run_script("--rollback", expect=1)
        self.assertIn("kein früheres Release", out)

    def test_rollback_geht_auf_das_vorherige(self):
        self.make_release("0.1.0")
        self.make_release("0.2.0")
        self.set_current("0.2.0")
        out = self.run_script("--rollback")
        self.assertIn("0.2.0 -> 0.1.0", out)
        self.assertEqual(self.current(), "0.1.0")

    def test_rollback_auf_genannte_version(self):
        self.make_release("0.1.0")
        self.make_release("0.2.0")
        self.set_current("0.2.0")
        self.run_script("--rollback", "0.1.0")
        self.assertEqual(self.current(), "0.1.0")

    def test_rollback_auf_unbekannte_version(self):
        self.make_release("0.1.0")
        out = self.run_script("--rollback", "9.9.9", expect=1)
        self.assertIn("gibt es nicht", out)

    def test_prune_behaelt_die_letzten_und_current(self):
        for version in ("0.1.0", "0.2.0", "0.3.0"):
            self.make_release(version)
        self.set_current("0.3.0")
        out = self.run_script("--prune", "--keep", "1", "--dry-run")
        self.assertIn("entferne 0.1.0", out)
        self.assertIn("entferne 0.2.0", out)
        self.assertNotIn("entferne 0.3.0", out)

    def test_prune_laesst_current_stehen(self):
        self.make_release("0.1.0")
        self.make_release("0.9.0")          # current, aber "alt" einsortiert
        self.set_current("0.1.0")
        self.run_script("--prune", "--keep", "1")
        self.assertTrue((self.releases / "0.1.0").is_dir(), "current darf nicht gelöscht werden")


if __name__ == "__main__":
    unittest.main()
