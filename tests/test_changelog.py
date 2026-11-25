"""CHANGELOG.md je Release-Tag (scripts/changelog.py).

Geprüft wird der ganze Weg in einem Wegwerf-Repo mit echten Tags: die Spanne je
Version, die Gruppen aus den Conventional Commits, das Auslassen der Merge-Commits
und die Idempotenz (ein zweiter Lauf darf nichts ändern).
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "changelog.py"


class ChangelogTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        self.git("init", "-q", "-b", "main")
        self.commit("feat(policy): Regelwerk in Fakten und Regeln")
        self.git("tag", "0.1.0")
        self.commit("fix(proxy): Grenze fuer Modell-Requests")
        self.commit("docs: Tippfehler im README")
        self.git("tag", "0.2.0")
        self.commit("feat(ui): Gesamtzeit anzeigen")

    # -- Hilfen -----------------------------------------------------------------
    def git(self, *args):
        result = subprocess.run(["git", *args], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def commit(self, message):
        return self.git(
            "-c", "user.name=T", "-c", "user.email=t@example.invalid",
            "commit", "-q", "--allow-empty", "-m", message,
        )

    def run_script(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=self.dir, capture_output=True, text=True,
            env=env if env is not None else os.environ.copy(),
        )

    def changelog(self):
        return (self.dir / "CHANGELOG.md").read_text()

    def section(self, label):
        text = self.changelog()
        start = text.index(f"## {label} — ")
        nxt = text.find("\n## ", start + 1)
        return text[start: nxt if nxt != -1 else len(text)]

    # -- Faelle -----------------------------------------------------------------
    def test_backfill_nimmt_je_tag_die_eigene_spanne(self):
        result = self.run_script("--backfill")
        self.assertEqual(result.returncode, 0, result.stderr)

        first = self.section("0.1.0")
        self.assertIn("Regelwerk in Fakten und Regeln", first)
        self.assertNotIn("Grenze fuer Modell-Requests", first)   # erst 0.2.0

        second = self.section("0.2.0")
        self.assertIn("Grenze fuer Modell-Requests", second)
        self.assertIn("Tippfehler im README", second)
        self.assertNotIn("Gesamtzeit anzeigen", second)          # noch kein Tag

    def test_gruppen_und_bullet_format(self):
        self.run_script("--backfill")
        second = self.section("0.2.0")
        self.assertIn("### Behoben\n\n- `proxy`: Grenze fuer Modell-Requests (`", second)
        self.assertIn("### Doku\n\n- Tippfehler im README (`", second)

    def test_version_ohne_tag_nimmt_bis_head(self):
        result = self.run_script("--version", "0.3.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        section = self.section("0.3.0")
        self.assertIn("Gesamtzeit anzeigen", section)
        self.assertNotIn("Grenze fuer Modell-Requests", section)

    def test_neueste_version_steht_oben(self):
        self.run_script("--backfill")
        text = self.changelog()
        self.assertLess(text.index("## 0.2.0"), text.index("## 0.1.0"))

    def test_zweiter_lauf_aendert_nichts(self):
        self.run_script("--backfill")
        before = self.changelog()
        result = self.run_script("--backfill")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.changelog(), before)

    def test_merge_commits_erscheinen_nicht(self):
        branch = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        self.git("checkout", "-q", "-b", "neben")
        self.commit("fix(ui): Randfall")
        self.git("checkout", "-q", branch)
        self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid",
                 "merge", "--no-ff", "-q", "neben", "-m", "Merge branch 'neben'")
        self.run_script("--backfill")
        self.assertNotIn("Merge branch", self.section("0.2.0"))

    def test_check_schreibt_nichts(self):
        result = self.run_script("--version", "0.3.0", "--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("## 0.3.0 — ", result.stdout)
        self.assertFalse((self.dir / "CHANGELOG.md").exists())

    def test_vorabversion_wird_abgelehnt(self):
        # Alphas entstehen auf Feature-Branches (jede Pipeline eine); der Changelog
        # fuehrt nur stabile Releases, die auf main getaggt werden.
        result = self.run_script("--version", "0.3.0-alpha.7")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Vorabversion", result.stderr)
        self.assertFalse((self.dir / "CHANGELOG.md").exists())

    def test_push_ohne_token_bricht_vor_dem_schreiben_ab(self):
        # Der CI-Job ohne CE_CHANGELOG_TOKEN soll nicht erst committen und dann scheitern:
        # kein Commit, keine Datei, Meldung sofort.
        env = {k: v for k, v in os.environ.items()
               if k not in ("CE_CHANGELOG_TOKEN", "CE_CHANGELOG_REMOTE")}
        before = self.git("rev-list", "--count", "HEAD").strip()
        result = self.run_script("--version", "0.3.0", "--commit", "--push", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("CE_CHANGELOG_TOKEN fehlt", result.stderr)
        self.assertFalse((self.dir / "CHANGELOG.md").exists())
        self.assertEqual(self.git("rev-list", "--count", "HEAD").strip(), before)

    def test_version_und_backfill_zusammen(self):
        # So ruft der Job auf: fehlende Tags nachziehen und die Version dieses Laufs
        # schreiben, die im Klon noch kein Tag ist.
        result = self.run_script("--version", "0.3.0", "--backfill")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.changelog()
        for label in ("0.1.0", "0.2.0", "0.3.0"):
            self.assertIn(f"## {label} — ", text)
        self.assertIn("Gesamtzeit anzeigen", self.section("0.3.0"))
        self.assertIn("Grenze fuer Modell-Requests", self.section("0.2.0"))


if __name__ == "__main__":
    unittest.main()
