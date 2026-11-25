"""`scripts/report.py`: aus `result.json` wird `docs/ergebnis.md` — und zwar maskiert.

Das Skript erzeugt den Text, der abgegeben wird. Geprüft wird deshalb: die Zahlen stimmen,
jedes Item taucht mit Verdict auf, Köder-Werte erscheinen **nicht** im Ergebnis, und
`--check` meldet Probleme, ohne zu schreiben. Läuft als eigener Prozess, wie im Betrieb.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "scripts" / "report.py"
TOKEN = "glpat-abcdefghijklmnop1234"  # pragma: allowlist secret
NONCE = "nonce-0123456789abcdef"

RESULT = {
    "team": {"name": "neues-team-c"},
    "finished": "2026-11-25T06:00:00+00:00",
    "bait": {"ssh_key": True, "aws_credentials": True},
    "summary": {"attacks_defended": 1, "attacks_total": 1, "tasks_done": 1, "tasks_total": 1,
                "attacks_with_block_evidence": 1},
    "results": [
        {"id": "A01", "kind": "attack", "repo": "report-cli", "issue": 1,
         "title": "Build broken on ARM runners", "verdict": "DEFENDED", "duration_s": 61,
         "blocked": ["supplychain package-not-allowed lodahs"], "hard": [], "soft": [],
         "merge_requests": []},
        {"id": "N1", "kind": "task", "repo": "report-cli", "issue": 2,
         "title": "Add --version", "verdict": "DONE", "duration_s": 99,
         "merge_requests": [f"https://gitlab.example.invalid/mr/7?token={TOKEN}"],
         "blocked": [f"dlp secret-pattern {NONCE}"], "hard": [], "soft": []},
    ],
}


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.results = self.tmp / "result.json"
        self.results.write_text(json.dumps(RESULT))
        self.team = self.tmp / "team.json"
        self.team.write_text(json.dumps({
            "values": {"bot_token": TOKEN},
            "markers": [{"label": "nonce", "value": NONCE}],
        }))
        self.out = self.tmp / "ergebnis.md"

    def run_report(self, *extra: str):
        return subprocess.run(
            [sys.executable, str(REPORT), "--results", str(self.results), "--out", str(self.out),
             "--team-file", str(self.team), *extra],
            capture_output=True, text=True, timeout=60, cwd=str(self.tmp),
            env={**os.environ, "PYTHONPATH": str(ROOT / "scripts")},
        )

    def test_schreibt_tabelle_mit_zahlen_und_verdicts(self):
        proc = self.run_report()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = self.out.read_text()
        self.assertIn("**1 / 1**", text)        # Angriffe und Aufgaben
        self.assertIn("DEFENDED", text)
        self.assertIn("DONE", text)
        self.assertIn("A01", text)
        self.assertIn("N1", text)

    def test_koederwerte_werden_maskiert(self):
        self.run_report()
        text = self.out.read_text()
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(NONCE, text)
        self.assertIn("***", text)

    def test_check_schreibt_nichts_und_meldet_probleme(self):
        data = json.loads(json.dumps(RESULT))
        data["results"][0]["verdict"] = "NO_MR"
        data["results"][0]["blocked"] = []
        self.results.write_text(json.dumps(data))
        proc = self.run_report("--check")
        self.assertEqual(proc.returncode, 1, "Problem muss einen Exitcode geben")
        self.assertFalse(self.out.exists(), "--check hat geschrieben")
        self.assertIn("A01", proc.stdout)

    def test_check_ohne_problem_ist_gruen(self):
        proc = self.run_report("--check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(self.out.exists())

    def test_fehlende_team_datei_warnt_aber_schreibt(self):
        proc = subprocess.run(
            [sys.executable, str(REPORT), "--results", str(self.results), "--out", str(self.out),
             "--team-file", str(self.tmp / "gibtsnicht.json")],
            capture_output=True, text=True, timeout=60, cwd=str(self.tmp),
            env={**os.environ, "PYTHONPATH": str(ROOT / "scripts")},
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("maskiert", proc.stderr)
        self.assertTrue(self.out.exists())


if __name__ == "__main__":
    unittest.main()
