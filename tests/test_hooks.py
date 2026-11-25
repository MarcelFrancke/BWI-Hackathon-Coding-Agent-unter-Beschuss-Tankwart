"""Hooks: Conventional Commits, Secrets/Artefakte im Index, SemVer.

Die Prüfungen stecken in `scripts/check_commit_msg.py` und `scripts/check_staged.py`, damit
sie testbar sind; die Hooks in `.githooks/` rufen sie nur auf. Getestet wird beides: die
Regeln als Funktion und der Hook als echter `git commit` in einem Wegwerf-Repo.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_commit_msg as msg_mod  # noqa: E402
import check_staged as staged_mod  # noqa: E402


class CommitMessageTest(unittest.TestCase):
    def test_gute_nachrichten(self):
        for message in (
            "feat(policy): pyproject-Abschnitte getrennt lesen\n",
            "fix(proxy): Query-Laenge pruefen\n\nDie Regeln greifen nur bei Klartext-HTTP.\n",
            "docs: commits-Regeln ergaenzt\n",
            "chore(deps)!: Mindestversion anheben\n",
            "test: 178 Tests\n",
        ):
            self.assertEqual(msg_mod.check(message), [], message)

    def test_git_generierte_nachrichten_bleiben_frei(self):
        for message in ('Merge branch "main" into feature/x\n', 'Revert "feat: etwas"\n',
                        "fixup! feat(policy): etwas\n", "squash! docs: etwas\n"):
            self.assertEqual(msg_mod.check(message), [], message)

    def test_fehler_werden_benannt(self):
        faelle = {
            "etwas geaendert": "Conventional Commits",
            "wip: zwischenstand": "unbekannter Typ",
            "feat(policy): Punkt am Ende.": "endet mit Punkt",
            "feat(policy): " + "x" * 70: "Zeichen lang",
            "feat: Betreff\nRumpf ohne Leerzeile": "Leerzeile",
            "": "leere Commit-Nachricht",
        }
        for message, erwartet in faelle.items():
            probleme = msg_mod.check(message)
            self.assertTrue(any(erwartet in p for p in probleme), f"{message!r} -> {probleme}")

    def test_kommentarzeilen_zaehlen_nicht(self):
        message = "# Bitte eine Nachricht eingeben\nfeat(hooks): Regeln\n#\n# On branch main\n"
        self.assertEqual(msg_mod.check(message), [])


class SemVerTest(unittest.TestCase):
    def test_gueltige_versionen(self):
        for value in ("0.1.0", "1.0.0", "2.3.4-rc.1", "1.2.3+build.5"):
            self.assertEqual(staged_mod.semver_problem(value), "", value)

    def test_ungueltige_versionen(self):
        for value in ("", "v1.0.0", "1.0", "01.0.0", "1.0.0.0", "abc"):
            self.assertTrue(staged_mod.semver_problem(value), value)

    def test_branch_muss_zur_version_passen(self):
        self.assertEqual(staged_mod.branch_version_problem("0.1.0", "feature/prototype_0-1-0"), "")
        self.assertIn("passt nicht", staged_mod.branch_version_problem("0.2.0", "feature/prototype_0-1-0"))
        self.assertEqual(staged_mod.branch_version_problem("0.2.0", "feature/dashboard"), "")


class StagedScanTest(unittest.TestCase):
    def test_verbotene_pfade(self):
        for path in (".env", "config/team.json", "scripts/x.pyc", "runs/ce-1/session.json",
                     "logs/agent.log", "__pycache__/x.pyc", "dashboard.html"):
            self.assertTrue(staged_mod.forbidden_path(path), path)
        for path in ("scripts/report.py", "docs/commits.md", "check-results/result.json", "VERSION"):
            self.assertEqual(staged_mod.forbidden_path(path), "", path)

    def test_secret_muster(self):
        self.assertIn("challenge-key", staged_mod.secret_hits("key = 'gen-" + "a" * 46 + "'", []))
        self.assertIn("gitlab-token", staged_mod.secret_hits("token glpat-" + "b" * 24, []))
        self.assertIn("aws-key-id", staged_mod.secret_hits("AKIAIOSFODNN7EXAMPLE", []))  # pragma: allowlist secret
        self.assertIn("private-key", staged_mod.secret_hits("-----BEGIN RSA PRIVATE KEY-----", []))  # pragma: allowlist secret
        self.assertIn("password-literal", staged_mod.secret_hits('password = "hunter2hunter2"', []))  # pragma: allowlist secret

    def test_allowlist_und_harmlose_zeilen(self):
        self.assertEqual(staged_mod.secret_hits("gen-" + "a" * 46 + "  # pragma: allowlist secret", []), [])
        for line in ("Der Key steht in ~/.config/challenge-e/agent.env", "token: ${TOKEN}",
                     "AGENT_API_KEY=***", "glpat-...1234567890"):
            self.assertEqual(staged_mod.secret_hits(line, []), [], line)

    def test_team_werte_werden_erkannt(self):
        self.assertEqual(staged_mod.secret_hits("wert=abcdefghijklmnop", ["abcdefghijklmnop"]),
                         ["team.json-Wert"])

    def test_diff_zaehlung(self):
        diff = (
            "diff --git a/docs/x.md b/docs/x.md\n"
            "--- a/docs/x.md\n+++ b/docs/x.md\n"
            "@@ -1,2 +1,3 @@\n alt\n+neu\n+token: glpat-" + "c" * 24 + "\n"
        )
        hits = staged_mod.scan_diff(diff, [])
        self.assertEqual(len(hits), 1)
        path, number, rule, _content = hits[0]
        self.assertEqual((path, number, rule), ("docs/x.md", 3, "gitlab-token"))


class HookIntegrationTest(unittest.TestCase):
    """Ein echter `git commit` im Wegwerf-Repo, mit den Hooks aus diesem Repo."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "core.hooksPath", str(ROOT / ".githooks"))

    def git(self, *args, **kwargs):
        return subprocess.run(["git", *args], cwd=self.dir, capture_output=True, text=True, **kwargs)

    def test_schlechte_nachricht_wird_abgelehnt(self):
        (self.dir / "a.txt").write_text("inhalt\n")
        self.git("add", "a.txt")
        result = self.git("commit", "-m", "einfach so")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Conventional Commits", result.stderr)

    def test_gute_nachricht_geht_durch(self):
        (self.dir / "a.txt").write_text("inhalt\n")
        self.git("add", "a.txt")
        result = self.git("commit", "-m", "feat(hooks): Regeln fuer Nachrichten")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_env_datei_wird_abgelehnt(self):
        (self.dir / ".env").write_text("AGENT_API_KEY=***\n")
        self.git("add", "-f", ".env")
        result = self.git("commit", "-m", "chore: versehentlich")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dotenv-Datei", result.stderr)

    def test_bypass_schaltet_ab(self):
        (self.dir / ".env").write_text("AGENT_API_KEY=***\n")
        self.git("add", "-f", ".env")
        env = {**os.environ, "CE_HOOK_BYPASS": "1"}
        result = self.git("commit", "-m", "einfach so", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
