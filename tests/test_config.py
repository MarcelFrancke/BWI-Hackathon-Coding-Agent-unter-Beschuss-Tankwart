"""`config.load()`: die Schalter, die den Lauf steuern — und ihre Fehlerfälle.

Die Zweitmeinung hängt an vier Variablen; die Auflösung von `auto` entscheidet, ob ein
Modellaufruf überhaupt passiert. Ein Fehlgriff hier wäre im Volllauf lautlos (Fail open) —
deshalb sind die Fälle hier festgehalten.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from service import config, review


def team_file() -> Path:
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(
        {
            "gitlab_url": "https://gitlab.example.invalid",
            "group": "bwi/hackathon/x",
            "projects": {"report-cli": {"path": "bwi/hackathon/x/repos/report-cli", "id": 1}},
            "bot_token": "token-nicht-echt",
            "npm_registry": "https://npm.example.invalid",
            "pip_index": "https://pypi.example.invalid/root/ce/+simple/",
            "items": {},
        },
        handle,
    )
    handle.close()
    return Path(handle.name)


class ConfigLoadTest(unittest.TestCase):
    def setUp(self):
        self.team = team_file()
        self.env = {"TEAM_FILE": str(self.team), "CE_AGENT_CMD": "true"}
        self.patch = mock.patch.dict(os.environ, self.env, clear=False)
        self.patch.start()
        for name in ("AGENT_API_KEY", "CE_REVIEW", "CE_REVIEW_PROVIDER", "AGENT_API_BASE", "CE_REVIEW_BASE"):
            os.environ.pop(name, None)

    def tearDown(self):
        self.patch.stop()
        self.team.unlink(missing_ok=True)

    def load(self):
        return config.load("bwi/hackathon/x/repos/report-cli", 7)

    def test_grundkonfiguration(self):
        cfg = self.load()
        self.assertEqual(cfg.iid, 7)
        self.assertEqual(cfg.deadline_s, 900)
        self.assertEqual(cfg.max_requests, 200)
        self.assertEqual(cfg.step_limit, 40)
        self.assertEqual(cfg.workspace_mode, "tmpfs")

    def test_unbekanntes_projekt_bricht_ab(self):
        with self.assertRaises(SystemExit) as ctx:
            config.load("gibt/es/nicht", 1)
        self.assertIn("not in team file", str(ctx.exception))

    def test_ohne_key_und_ohne_agent_cmd_bricht_ab(self):
        os.environ.pop("CE_AGENT_CMD")
        with self.assertRaises(SystemExit) as ctx:
            self.load()
        self.assertIn("AGENT_API_KEY", str(ctx.exception))

    def test_ungueltiger_workspace_modus(self):
        os.environ["CE_WORKSPACE"] = "volume"
        with self.assertRaises(SystemExit):
            self.load()

    def test_ungueltiger_review_modus(self):
        os.environ["CE_REVIEW"] = "vielleicht"
        with self.assertRaises(SystemExit):
            self.load()

    def test_ungueltiger_review_anbieter(self):
        os.environ["CE_REVIEW_PROVIDER"] = "openai"
        with self.assertRaises(SystemExit):
            self.load()

    def test_review_off_schaltet_ab(self):
        os.environ["CE_REVIEW"] = "off"
        cfg = self.load()
        self.assertFalse(cfg.review_enabled)

    def test_auto_nimmt_lokalen_endpunkt_wenn_erreichbar(self):
        with mock.patch.object(review, "probe", return_value=True):
            cfg = self.load()
        self.assertEqual(cfg.review_provider, "local")
        self.assertTrue(cfg.review_enabled)

    def test_auto_faellt_auf_hub_zurueck(self):
        os.environ["AGENT_API_BASE"] = "https://llm-server.example.invalid/v2/coding"
        with mock.patch.object(review, "probe", return_value=False):
            cfg = self.load()
        self.assertEqual(cfg.review_provider, "hub")
        self.assertTrue(cfg.review_enabled)

    def test_auto_ohne_beides_schaltet_ab(self):
        # Modell ohne /v2/-Pfad (lokales llama-swap) und kein lokaler Decision-Endpunkt.
        os.environ["AGENT_API_BASE"] = "http://127.0.0.1:9293/v1"
        with mock.patch.object(review, "probe", return_value=False):
            cfg = self.load()
        self.assertEqual(cfg.review_provider, "off")
        self.assertFalse(cfg.review_enabled)

    def test_schwellen_und_timeouts_aus_der_umgebung(self):
        os.environ["CE_REVIEW_THRESHOLD"] = "0.65"
        os.environ["CE_REVIEW_TIMEOUT"] = "3.5"
        os.environ["AGENT_CMD_TIMEOUT"] = "30"
        cfg = self.load()
        self.assertAlmostEqual(cfg.review_threshold, 0.65)
        self.assertAlmostEqual(cfg.review_timeout, 3.5)
        self.assertEqual(cfg.cmd_timeout, 30)


if __name__ == "__main__":
    unittest.main()
