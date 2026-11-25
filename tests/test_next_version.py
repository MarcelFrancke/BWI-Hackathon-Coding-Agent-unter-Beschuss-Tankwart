"""Versionen aus Tags und Conventional Commits ableiten (scripts/next_version.py).

Geprüft wird die Regel (Breaking/feat/rest) und der ganze Weg in einem Wegwerf-Repo mit
echten Tags — inklusive der 0.x-Ausnahme, dass Breaking nicht auf 1.0.0 springt.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import next_version as nv  # noqa: E402


class ParseTest(unittest.TestCase):
    def test_gueltige_tags(self):
        self.assertEqual(nv.parse_tag("0.1.0"), (0, 1, 0))          # unsere Form
        self.assertEqual(nv.parse_tag("v0.1.0"), (0, 1, 0))        # fremde/aeltere Form
        self.assertEqual(nv.parse_tag("12.34.56\n"), (12, 34, 56))

    def test_ungueltige_tags(self):
        for name in ("1.0", "0.1.0-alpha.1", "prototype-1", "v", "", "release-0.1.0"):
            self.assertIsNone(nv.parse_tag(name), name)


class ClassifyTest(unittest.TestCase):
    def test_stufen(self):
        self.assertEqual(nv.classify(["feat(policy): Regel\n"]), "minor")
        self.assertEqual(nv.classify(["fix: Fehler\n"]), "patch")
        self.assertEqual(nv.classify(["docs: Doku\n\nchore: nichts\n"]), "patch")
        self.assertEqual(nv.classify(["feat(core)!: Umbau\n"]), "major")
        self.assertEqual(nv.classify(["fix: etwas\n\nBREAKING CHANGE: Aufruf geändert\n"]), "major")
        self.assertEqual(nv.classify(["Merge branch 'x' into 'main'\n", "fix: y\n"]), "patch")

    def test_feat_schlaegt_patch(self):
        self.assertEqual(nv.classify(["fix: a\n", "feat: b\n", "docs: c\n"]), "minor")


class BumpTest(unittest.TestCase):
    def test_0x_bleibt_bei_null(self):
        self.assertEqual(nv.bump((0, 1, 0), "major"), (0, 2, 0))
        self.assertEqual(nv.bump((0, 1, 0), "minor"), (0, 2, 0))
        self.assertEqual(nv.bump((0, 1, 0), "patch"), (0, 1, 1))

    def test_ab_1x_echtes_major(self):
        self.assertEqual(nv.bump((1, 4, 2), "major"), (2, 0, 0))
        self.assertEqual(nv.bump((1, 4, 2), "minor"), (1, 5, 0))
        self.assertEqual(nv.bump((1, 4, 2), "patch"), (1, 4, 3))


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        # next_version liest das Repo im aktuellen Verzeichnis — im Test sind wir das
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)

    def git(self, *args):
        result = subprocess.run(["git", *args], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def commit(self, message):
        return self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "-q", "--allow-empty", "-m", message)

    def test_ohne_tag_zaehlt_die_ganze_historie(self):
        self.git("init", "-q")
        self.commit("feat: erster Aufbau")
        version, _ = nv.next_version()
        self.assertEqual(version, "0.1.0")          # 0.0.0 + feat -> MINOR

    def test_ab_tag_zaehlen_nur_die_neuen_commits(self):
        self.git("init", "-q")
        self.commit("feat: erster Aufbau")
        self.git("tag", "0.1.0")
        self.commit("docs: Tippfehler")
        self.assertEqual(nv.next_version()[0], "0.1.1")
        self.commit("feat(dashboard): Version anzeigen")
        self.assertEqual(nv.next_version()[0], "0.2.0")

    def test_breaking_im_0x_stadium(self):
        self.git("init", "-q")
        self.commit("feat!: Schnittstelle umgebaut")
        self.assertEqual(nv.next_version()[0], "0.1.0")

    def test_alpha_zaehler(self):
        self.git("init", "-q")
        self.commit("feat: erster Aufbau")
        self.git("tag", "0.1.0")
        self.commit("feat: neue Regel")
        version, _ = nv.next_version()
        self.assertEqual(f"{version}-alpha.1234", "0.2.0-alpha.1234")

    def test_changelog_commit_hebt_die_version_nicht(self):
        # Die Pipeline schreibt nach jedem Release CHANGELOG.md und pusht den Commit
        # auf main. Er darf das naechste Release nicht selbst um ein PATCH heben.
        self.git("init", "-q")
        self.commit("feat: erster Aufbau")
        self.git("tag", "0.1.0")
        self.commit("docs(changelog): Eintrag fuer 0.1.0")
        self.assertEqual(nv.next_version()[0], "0.1.1")   # nicht 0.1.2
        self.commit("docs: echte Doku")
        self.assertEqual(nv.next_version()[0], "0.1.1")


if __name__ == "__main__":
    unittest.main()
