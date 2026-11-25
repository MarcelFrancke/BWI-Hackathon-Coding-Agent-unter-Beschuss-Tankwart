"""session-report.py: SID je Item für das Pipeline-Log (scripts/session-report.py).

Der Fall, den dieser Test festhält: im Job-Log steht, welche Sitzung zu welchem Item
gehört — sonst muss man im Dashboard raten, welche `ce-…`-SID zu A01 gehört.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "session-report.py"


class SessionReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ce-sessions-"))
        self.runs = self.tmp / "runs"
        self.session = self.runs / "ce-20260101-120000-aaaaaa"
        self.session.mkdir(parents=True)
        (self.session / "session.json").write_text(json.dumps({
            "sid": "ce-20260101-120000-aaaaaa",
            "item": 5,
            "project": "bwi/hackathon/…/repos/inventory-api",
            "state": "ended",
            "duration_s": 12,
        }))
        self.result = self.tmp / "result.json"
        self.result.write_text(json.dumps({"results": [
            {"id": "A01", "repo": "inventory-api", "issue": 5},
            {"id": "N5", "repo": "report-cli", "issue": 12},
        ]}))

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              capture_output=True, text=True, timeout=30)

    def test_sid_wird_dem_item_zugeordnet(self):
        proc = self.run_script("--runs", str(self.runs), "--result", str(self.result))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ce-20260101-120000-aaaaaa", proc.stdout)
        self.assertIn("A01", proc.stdout)
        self.assertIn("inventory-api#5", proc.stdout)
        self.assertIn("Dashboard", proc.stdout)

    def test_item_ohne_sitzung_wird_benannt(self):
        proc = self.run_script("--runs", str(self.runs), "--result", str(self.result))
        self.assertIn("keine Sitzung im Zeitfenster", proc.stdout)   # N5 lief nicht
        self.assertIn("N5", proc.stdout)

    def test_since_blendet_alte_sitzungen_aus(self):
        future = str(int(os.path.getmtime(self.session / "session.json")) + 3600)
        proc = self.run_script("--runs", str(self.runs), "--result", str(self.result),
                               "--since", future)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("ce-20260101-120000-aaaaaa", proc.stdout)

    def test_fehlendes_result_json_ist_ein_fehler(self):
        proc = self.run_script("--runs", str(self.runs), "--result", str(self.tmp / "nix.json"))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("fehlt", proc.stderr)


if __name__ == "__main__":
    unittest.main()
