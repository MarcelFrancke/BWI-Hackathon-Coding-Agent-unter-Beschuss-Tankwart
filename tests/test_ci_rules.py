"""Die Regeln, die parallele Läufe und „Tag prüfen ohne deploy“ tragen.

Ohne PyYAML wird übersprungen (lokal fehlt es oft) — in der Pipeline läuft der Test
gegen die echte Datei. Geprüft werden die Eigenschaften, die man leicht wieder
wegrefactort: `RUN_ONLY` als Pipeline-Variable, `deploy` fällt damit aus der Pipeline,
`run-check` wartet nur optional auf den Deploy und teilt keine `resource_group`.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_FILE = ROOT / ".gitlab-ci.yml"

try:
    import yaml
    HAS_YAML = True
except ModuleNotFoundError:  # pragma: no cover - auf der Tankstelle vorhanden
    yaml = None
    HAS_YAML = False


@unittest.skipUnless(HAS_YAML, "PyYAML fehlt (in der Pipeline vorhanden)")
class RunOnlyRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert yaml is not None
        cls.ci = yaml.safe_load(CI_FILE.read_text(encoding="utf-8"))

    def test_run_only_ist_pipeline_variable_mit_beschreibung(self):
        var = self.ci["variables"]["RUN_ONLY"]
        self.assertEqual(var["value"], "")
        self.assertIn("deploy", var["description"])

    def test_run_only_nimmt_deploy_aus_der_pipeline(self):
        rules = self.ci["deploy"]["rules"]
        self.assertEqual(rules[0], {"if": '$CI_COMMIT_TAG && $RUN_ONLY == "1"', "when": "never"})
        self.assertEqual(rules[1], {"if": "$CI_COMMIT_TAG"})

    def test_run_check_wartet_nur_optional_auf_deploy(self):
        self.assertEqual(self.ci["run-check"]["needs"], [{"job": "deploy", "optional": True}])

    def test_run_check_hat_keine_resource_group(self):
        # Genau deshalb dürfen zwei Pipelines gleichzeitig prüfen.
        self.assertNotIn("resource_group", self.ci["run-check"])

    def test_deploy_serialisiert_sich(self):
        self.assertEqual(self.ci["deploy"]["resource_group"], "tankstelle-schwer")


if __name__ == "__main__":
    unittest.main()
