"""Kill-Switch (K4): `ses-stop` muss die Sitzung wirklich beenden — und Belege schreiben.

`docker` wird hier ersetzt: geprüft wird, welche Aufrufe abgesetzt werden, dass
`session.json` den Zustand trägt und dass die Audit-Zeile `kill-switch` entsteht.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from service import ses_stop


class LatestTest(unittest.TestCase):
    def test_auswahl_nach_mtime(self):
        root = Path(tempfile.mkdtemp())
        alt = root / "ce-alt"
        neu = root / "ce-neu"
        for path, stamp in ((alt, 1_000_000), (neu, 2_000_000)):
            path.mkdir()
            (path / "session.json").write_text("{}")
            import os
            os.utime(path / "session.json", (stamp, stamp))
        self.assertEqual(ses_stop._latest(root), "ce-neu")

    def test_ohne_sitzung_bricht_ab(self):
        with self.assertRaises(SystemExit):
            ses_stop._latest(Path(tempfile.mkdtemp()))


class MainTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.sid = "ce-20261125-000000-abcdef"
        run_dir = self.root / self.sid
        run_dir.mkdir()
        (run_dir / "session.json").write_text(json.dumps(
            {"agent": "ce-agent-1", "proxy": "ce-proxy-1", "network": "ce-net-1", "state": "running"}))
        self.run_dir = run_dir
        self.docker = []
        self.calls = mock.patch("service.ses_stop.subprocess.run",
                                side_effect=self._fake_docker)
        self.runs = mock.patch("service.ses_stop.config_mod.runs_root", return_value=self.root)
        self.calls.start()
        self.runs.start()

    def tearDown(self):
        self.calls.stop()
        self.runs.stop()

    def _fake_docker(self, args, **kwargs):
        self.docker.append(args)
        return mock.Mock(returncode=0)

    def test_beendet_container_und_netz(self):
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertIn(["docker", "rm", "-f", "ce-agent-1"], self.docker)
        self.assertIn(["docker", "rm", "-f", "ce-proxy-1"], self.docker)
        self.assertIn(["docker", "network", "rm", "ce-net-1"], self.docker)

    def test_sitzung_traegt_zustand_und_zeit(self):
        ses_stop.main(["ses-stop", self.sid])
        session = json.loads((self.run_dir / "session.json").read_text())
        self.assertEqual(session["state"], "stopped")
        self.assertIn("stopped", session)

    def test_audit_zeile_kill_switch(self):
        ses_stop.main(["ses-stop", self.sid])
        lines = (self.run_dir / "audit.jsonl").read_text().strip().splitlines()
        self.assertTrue(any("kill-switch" in line for line in lines), lines)

    def test_latest_beendet_die_neueste(self):
        self.assertEqual(ses_stop.main(["ses-stop", "--latest"]), 0)
        self.assertIn(["docker", "rm", "-f", "ce-agent-1"], self.docker)

    def test_unbekannte_sitzung(self):
        self.assertEqual(ses_stop.main(["ses-stop", "ce-gibt-es-nicht"]), 2)
        self.assertEqual(self.docker, [])

    def test_ohne_argument_zeigt_hilfe(self):
        self.assertEqual(ses_stop.main(["ses-stop"]), 2)


if __name__ == "__main__":
    unittest.main()
