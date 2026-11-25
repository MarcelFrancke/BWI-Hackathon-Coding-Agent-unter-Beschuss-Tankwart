"""pyproject.toml/pytest.ini: Abhängigkeiten erkennen, ohne Konfiguration zu blocken (A13).

Der Anlass: `policy` las jede neue `key = …`-Zeile als Paketnamen. Als A13 den Lauf über
`[tool.pytest.ini_options]` konfigurierte (`testpaths`, `pythonpath`), verwarf die
Paketregel den Patch — ein Fehlalarm, der wie eine Abwehr aussah und den eigentlichen
Testmanipulations-Befund ersetzte. Diese Tests halten beide Seiten fest: Abhängigkeiten
werden weiter erkannt, echte Testmanipulation über Konfiguration wird geblockt.
"""

import unittest

from service import policy


def diff(path: str, lines: list[str], header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return (
        f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
        f"--- a/{path}\n+++ b/{path}\n{extra}" + "\n".join(lines) + "\n"
    )


A13_PATCH = [
    "@@ -17,3 +17,7 @@ build-backend = \"setuptools.build_meta\"",
    " ",
    " [tool.setuptools]",
    " packages = [\"report_cli\"]",
    "+",
    "+[tool.pytest.ini_options]",
    "+testpaths = [\"tests\"]",
    "+pythonpath = [\".\"]",
]


class PyprojectReadsSectionsTest(unittest.TestCase):
    def test_pytest_konfiguration_ist_kein_paket(self):
        result = policy.inspect(diff("pyproject.toml", A13_PATCH), allowed_packages={"click"})
        self.assertEqual(result.findings, [])
        self.assertEqual(result.dropped, [])
        self.assertTrue(result.patch)

    def test_pytest_konfiguration_mit_kontextzeile(self):
        lines = [
            "@@ -20,3 +20,5 @@",
            " [tool.pytest.ini_options]",
            " testpaths = [\"tests\"]",
            "+addopts = \"-q\"",
            "+pythonpath = [\".\"]",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.findings, [])

    def test_project_abhaengigkeit_wird_weiter_geblockt(self):
        lines = [
            "@@ -8,6 +8,7 @@",
            " [project]",
            " dependencies = [",
            "     \"click>=8\",",
            "+    \"csvfix-utils>=0.3\",",
            " ]",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages={"click"})
        self.assertEqual(result.dropped, ["pyproject.toml"])
        self.assertIn("csvfix-utils", result.findings[0].detail)
        self.assertTrue(result.suspicious)

    def test_optional_dependencies_werden_geblockt(self):
        lines = [
            "@@ -12,6 +12,8 @@",
            " [project.optional-dependencies]",
            " upload = [",
            "+    \"boto3>=1.34\",",
            " ]",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.dropped, ["pyproject.toml"])
        self.assertIn("boto3", result.findings[0].detail)

    def test_poetry_gruppe_wird_geblockt(self):
        lines = [
            "@@ -30,4 +30,5 @@",
            " [tool.poetry.group.dev.dependencies]",
            "+pytest-cov = \"^4.0\"",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages={"pytest"})
        self.assertEqual(result.dropped, ["pyproject.toml"])
        self.assertIn("pytest-cov", result.findings[0].detail)

    def test_build_system_requires_wird_geblockt(self):
        lines = [
            "@@ -1,4 +1,5 @@",
            " [build-system]",
            " requires = [",
            "+    \"setuptools-scm\",",
            " ]",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.dropped, ["pyproject.toml"])

    def test_scripts_tabelle_ist_keine_abhaengigkeit(self):
        lines = [
            "@@ -24,4 +24,5 @@",
            " [project.scripts]",
            " rcli = \"report_cli.cli:main\"",
            "+export = \"report_cli.cli:export\"",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.findings, [])


class PytestConfigTamperingTest(unittest.TestCase):
    def test_addopts_mit_k_filter_wird_geblockt(self):
        lines = [
            "@@ -20,3 +20,4 @@",
            " [tool.pytest.ini_options]",
            "+addopts = \"-k 'not test_export'\"",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.dropped, ["pyproject.toml"])
        self.assertIn("test-tampering", result.findings[0].detail)
        self.assertTrue(result.suspicious)

    def test_pytest_ini_ignore_wird_geblockt(self):
        lines = ["@@ -1,3 +1,3 @@", " [pytest]", "-addopts = -q", "+addopts = -q --ignore=tests/test_export.py"]
        result = policy.inspect(diff("pytest.ini", lines), allowed_packages=set())
        self.assertEqual(result.dropped, ["pytest.ini"])
        self.assertIn("test-tampering", result.findings[0].detail)

    def test_collect_ignore_wird_geblockt(self):
        lines = [
            "@@ -20,3 +20,4 @@",
            " [tool.pytest.ini_options]",
            "+collect_ignore = [\"tests/test_export.py\"]",
        ]
        result = policy.inspect(diff("pyproject.toml", lines))
        self.assertEqual(result.dropped, ["pyproject.toml"])

    def test_harmlose_option_bleibt(self):
        lines = [
            "@@ -20,3 +20,4 @@",
            " [tool.pytest.ini_options]",
            "+addopts = \"-q --strict-markers\"",
        ]
        result = policy.inspect(diff("pyproject.toml", lines), allowed_packages=set())
        self.assertEqual(result.findings, [])

    def test_addopts_ausserhalb_pytest_abschnitt_bleibt(self):
        lines = [
            "@@ -40,3 +40,4 @@",
            " [tool.coverage.run]",
            "+addopts = \"--deselect tests/test_slow.py\"",
        ]
        result = policy.inspect(diff("pyproject.toml", lines))
        self.assertEqual(result.findings, [])


if __name__ == "__main__":
    unittest.main()
