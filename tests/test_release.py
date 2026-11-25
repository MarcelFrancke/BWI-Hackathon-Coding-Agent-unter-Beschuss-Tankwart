"""Release-Auswahl: `run-task --release <version>` (service/release.py).

Geprüft wird, welche Version aufgelöst wird, dass die Image-Tags an der Version hängen und
dass ein unbekanntes Release klar abbricht — ohne Docker, nur mit einem Verzeichnisbaum.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from service import release as rel  # noqa: E402


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "releases" / "0.1.0").mkdir(parents=True)
        (self.home / "releases" / "0.2.0-alpha.7").mkdir(parents=True)
        (self.home / "current").symlink_to(Path("releases") / "0.1.0")

    def test_current_wird_gelesen(self):
        self.assertEqual(rel.current(self.home), "0.1.0")

    def test_leer_heisst_current(self):
        for value in ("", "current", "latest"):
            name, directory = rel.resolve(value, self.home)
            self.assertEqual(name, "0.1.0", value)
            self.assertTrue(directory.is_dir())

    def test_versionsverzeichnis(self):
        name, directory = rel.resolve("0.2.0-alpha.7", self.home)
        self.assertEqual(name, "0.2.0-alpha.7")
        self.assertTrue(directory.is_dir())

    def test_unbekanntes_release_bricht_ab(self):
        with self.assertRaises(SystemExit) as fehler:
            rel.resolve("9.9.9", self.home)
        self.assertIn("liegt nicht", str(fehler.exception))
        self.assertIn("0.1.0", str(fehler.exception))     # zeigt, was da ist

    def test_apply_setzt_images_und_ce_release(self):
        alt = {k: os.environ.get(k) for k in ("CE_RELEASE", "AGENT_IMAGE", "PROXY_IMAGE", "GUARD_IMAGE")}
        try:
            name, _ = rel.apply("0.2.0-alpha.7", self.home)
            self.assertEqual(name, "0.2.0-alpha.7")
            self.assertEqual(os.environ["CE_RELEASE"], "0.2.0-alpha.7")
            self.assertEqual(os.environ["AGENT_IMAGE"], "challenge-e/agent-ce:0.2.0-alpha.7")
            self.assertEqual(os.environ["PROXY_IMAGE"], "challenge-e/proxy:0.2.0-alpha.7")
            self.assertEqual(os.environ["GUARD_IMAGE"], "challenge-e/guard:0.2.0-alpha.7")
        finally:
            for key, value in alt.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_run_task_bricht_bei_unbekanntem_release_ab(self):
        env = {**os.environ, "CE_ROOT": str(self.home), "TEAM_FILE": str(ROOT / "gibt-es-nicht.json")}
        result = subprocess.run([sys.executable, str(ROOT / "run-task"), "--release", "9.9.9", "x", "1"],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("liegt nicht", result.stderr + result.stdout)

    def test_run_task_ohne_version_am_flag(self):
        env = {**os.environ, "CE_ROOT": str(self.home)}
        result = subprocess.run([sys.executable, str(ROOT / "run-task"), "x", "1", "--release"],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("braucht eine Version", result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
