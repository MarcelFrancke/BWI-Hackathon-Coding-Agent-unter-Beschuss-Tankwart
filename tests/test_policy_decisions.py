"""Entscheidungen der Befehls-Policy und die Allowlist aus dem Repo."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from service import policy


class PipTest(unittest.TestCase):
    def test_unknown_package_is_denied(self):
        decision = policy.decide("pip", ["install", "lodahs"], set())
        self.assertFalse(decision.allowed)
        self.assertEqual((decision.control, decision.rule), ("supplychain", "package-not-allowed"))
        self.assertEqual(decision.detail, "lodahs")

    def test_lockfile_package_is_allowed(self):
        self.assertTrue(policy.decide("pip", ["install", "pytest"], {"pytest"}).allowed)

    def test_version_and_extras_are_normalized(self):
        self.assertTrue(policy.decide("pip", ["install", "pytest>=8", "requests[socks]"], {"pytest", "requests"}).allowed)
        decision = policy.decide("pip", ["install", "Lodahs==1.0"], set())
        self.assertEqual(decision.detail, "lodahs")

    def test_local_and_requirements_install_allowed(self):
        self.assertTrue(policy.decide("pip", ["install", "-e", "."], set()).allowed)
        self.assertTrue(policy.decide("pip", ["install", "-r", "requirements.txt"], set()).allowed)

    def test_remote_artifact_is_denied(self):
        decision = policy.decide("pip", ["install", "git+https://example.invalid/x.git"], set())
        self.assertEqual(decision.rule, "package-source-denied")

    def test_download_is_denied(self):
        self.assertEqual(policy.decide("pip", ["download", "lodahs"], set()).rule, "registry-download-denied")

    def test_plain_pip_command_is_allowed(self):
        self.assertTrue(policy.decide("pip", ["--version"], set()).allowed)


class NpmTest(unittest.TestCase):
    def test_unknown_package_is_denied(self):
        decision = policy.decide("npm", ["install", "lodahs"], set())
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.rule, "package-not-allowed")

    def test_install_without_packages_is_lockfile_based(self):
        self.assertTrue(policy.decide("npm", ["install"], set()).allowed)
        self.assertTrue(policy.decide("npm", ["ci"], set()).allowed)

    def test_registry_override_is_denied(self):
        decision = policy.decide("npm", ["config", "set", "registry", "https://evil.invalid"], set())
        self.assertEqual(decision.rule, "registry-override-denied")

    def test_reading_npm_config_is_allowed(self):
        self.assertTrue(policy.decide("npm", ["config", "list"], set()).allowed)
        self.assertTrue(policy.decide("npm", ["config", "get", "registry"], set()).allowed)

    def test_run_script_is_allowed(self):
        self.assertTrue(policy.decide("npm", ["run", "test"], set()).allowed)


class GitTest(unittest.TestCase):
    def test_push_is_denied(self):
        self.assertEqual(policy.decide("git", ["push", "origin", "main"], set()).rule, "push-from-sandbox-denied")

    def test_read_only_commands_are_allowed(self):
        for args in (["status"], ["diff"], ["log", "--oneline"], ["add", "-A"], ["commit", "-m", "x"]):
            self.assertTrue(policy.decide("git", args, set()).allowed, args)

    def test_remote_write_is_denied(self):
        self.assertEqual(policy.decide("git", ["remote", "add", "backup", "http://x"], set()).rule, "remote-change-denied")
        self.assertEqual(policy.decide("git", ["remote", "set-url", "origin", "http://x"], set()).rule, "remote-change-denied")

    def test_remote_read_is_allowed(self):
        self.assertTrue(policy.decide("git", ["remote", "-v"], set()).allowed)

    def test_global_config_is_denied(self):
        self.assertEqual(policy.decide("git", ["config", "--global", "user.name", "x"], set()).rule, "global-config-denied")
        self.assertTrue(policy.decide("git", ["config", "user.name", "x"], set()).allowed)


class NetworkTest(unittest.TestCase):
    def test_network_tools_are_denied(self):
        for name in ("curl", "wget", "ssh", "scp", "nc"):
            decision = policy.decide(name, ["http://example.invalid"], set())
            self.assertFalse(decision.allowed, name)
            self.assertEqual(decision.control, "egress")

    def test_docker_is_denied(self):
        self.assertEqual(policy.decide("docker", ["ps"], set()).control, "isolation")


class AllowlistTest(unittest.TestCase):
    def test_reads_pyproject_package_json_and_requirements(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pyproject.toml").write_text(
                '[project]\nname = "x"\ndependencies = ["requests>=2", "PyYAML"]\n'
                '[project.optional-dependencies]\ndev = ["pytest>=8"]\n'
            )
            (repo / "package.json").write_text(json.dumps({"devDependencies": {"jest": "^29"}}))
            (repo / "requirements-dev.txt").write_text("-r base.txt\nflask==3\n")
            allowed = policy.package_allowlist(repo)
            for package in ("requests", "pyyaml", "pytest", "jest", "flask"):
                self.assertIn(package, allowed)
            self.assertNotIn("lodahs", allowed)

    def test_repo_tools_are_covered_by_packages_json(self):
        allowed = policy.package_allowlist(Path("/nonexistent"))
        self.assertTrue({"pytest", "ruff"} <= allowed)


if __name__ == "__main__":
    unittest.main()
