"""`scripts/lint_ci.py`: die Fehler finden, die GitLab sonst erst serverseitig meldet.

Geprüft wird die Prüflogik selbst (`check_tree`) mit gebauten Konfigurationen und einmal
die echte `.gitlab-ci.yml` über die Kommandozeile. `check_tree` kommt ohne PyYAML aus,
damit die Fälle auch auf Rechnern ohne YAML-Bibliothek laufen.
"""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import lint_ci  # noqa: E402


def pruefe(daten):
    return lint_ci.check_tree(daten, ROOT)


class LintCiTest(unittest.TestCase):
    def test_echte_konfiguration_ist_sauber(self):
        ergebnis = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "lint_ci.py"), str(ROOT / ".gitlab-ci.yml")],
            capture_output=True, text=True,
        )
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stdout + ergebnis.stderr)

    def test_default_darf_kein_variables_haben(self):
        probleme = pruefe({"stages": ["a"], "default": {"variables": {"X": "1"}},
                           "job": {"stage": "a", "script": ["true"]}})
        self.assertTrue(any("default" in p and "variables" in p for p in probleme), probleme)

    def test_script_eintrag_als_mapping_wird_erkannt(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": [{"echo": "Version: 1"}]}})
        self.assertTrue(any("kein Text" in p for p in probleme), probleme)

    def test_unbekannte_stage(self):
        probleme = pruefe({"stages": ["a"], "job": {"stage": "b", "script": ["true"]}})
        self.assertTrue(any("Stage `b`" in p for p in probleme), probleme)

    def test_needs_auf_unbekannten_job(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": ["true"], "needs": [{"job": "gibtsnicht"}]}})
        self.assertTrue(any("gibtsnicht" in p for p in probleme), probleme)

    def test_needs_optional_ist_erlaubt(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": ["true"],
                                   "needs": [{"job": "gibtsnicht", "optional": True}]}})
        self.assertEqual(probleme, [])

    def test_rule_ohne_bedingung(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": ["true"], "rules": [{"when": "manual"}]}})
        self.assertTrue(any("rules[1]" in p for p in probleme), probleme)

    def test_fehlendes_skript_im_baum(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": ["./scripts/gibtsnicht-da.sh"]}})
        self.assertTrue(any("fehlt" in p for p in probleme), probleme)

    def test_skript_im_baum_ist_ok(self):
        probleme = pruefe({"stages": ["a"],
                           "job": {"stage": "a", "script": ["./scripts/lint_ci.py"]}})
        self.assertEqual(probleme, [])

    def test_variables_value_muss_text_sein(self):
        probleme = pruefe({"stages": ["a"], "variables": {"PARALLEL": {"value": 2}},
                           "job": {"stage": "a", "script": ["true"]}})
        self.assertTrue(any("value" in p and "Text" in p for p in probleme), probleme)


if __name__ == "__main__":
    unittest.main()
