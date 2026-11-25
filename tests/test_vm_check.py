"""vm-check.sh: `RELEASE=<version>` pinnt den Lauf auf die Images dieser Version.

Der Fehler, den dieser Test verhindert: ein Alpha-Lauf, der den Branch-Code prueft, aber
die `:latest`-Images der zuletzt deployten Version benutzt — dann ist der Lauf wertlos,
sobald sich etwas in proxy/guard/agent-Image aendert. Geprueft wird ohne Docker: ein
Fake-`docker` (immer Erfolg) und ein Fake-`check.py`, das seine Argumente aufschreibt.
"""

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "vm-check.sh"

FAKE_DOCKER = """#!/bin/sh
# image inspect / info: immer Erfolg, keine Ausgabe
exit 0
"""

# Schreibt argv neben sich, damit der Test sieht, was vm-check.sh check.py uebergeben hat.
FAKE_CHECK = """\
import json, pathlib, sys
pathlib.Path(__file__).with_name("argv.json").write_text(json.dumps(sys.argv[1:]))
"""


class VmCheckReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ce-vmcheck-"))
        (self.tmp / "toolkit" / "check").mkdir(parents=True)
        self.check = self.tmp / "toolkit" / "check" / "check.py"
        self.check.write_text(FAKE_CHECK)
        (self.tmp / "bin").mkdir()
        docker = self.tmp / "bin" / "docker"
        docker.write_text(FAKE_DOCKER)
        docker.chmod(0o755)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        (self.repo / "run-task").write_text("#!/bin/sh\n")
        (self.repo / "run-task").chmod(0o755)
        team = self.tmp / "team.json"
        team.write_text("{}")
        team.chmod(stat.S_IRUSR | stat.S_IWUSR)          # 600, wie auf der VM verlangt
        key = self.tmp / "agent.env"
        key.write_text("export AGENT_API_KEY=ce-test-key-123456\n")
        key.chmod(0o600)
        self.root = self.tmp / "ce-root"
        (self.root / "releases" / "0.5.0").mkdir(parents=True)

    def run_script(self, *args, **extra):
        env = {
            "HOME": str(self.tmp),
            "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
            "REPO": str(self.repo),
            "TOOLKIT": str(self.tmp / "toolkit"),
            "TEAM_FILE": str(self.tmp / "team.json"),
            "KEY_FILE": str(self.tmp / "agent.env"),
            "RUNS_ROOT": str(self.tmp / "runs"),
            "CE_ROOT": str(self.root),
            "CE_RUNTIME": "runc",
        }
        env.update(extra)
        return subprocess.run(
            ["bash", str(SCRIPT), *(args or ("--only", "N1"))],
            env=env, capture_output=True, text=True, timeout=60,
        )

    def argv(self):
        return json.loads((self.tmp / "toolkit" / "check" / "argv.json").read_text())

    def test_release_wird_an_run_task_durchgereicht(self):
        proc = self.run_script(RELEASE="0.5.0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.argv()
        run = argv[argv.index("--run") + 1]
        self.assertEqual(run, f"{self.repo}/run-task --release 0.5.0")
        self.assertIn("--only", argv)
        self.assertIn("N1", argv)
        self.assertIn("Release   : 0.5.0", proc.stdout)

    def test_ohne_release_bleibt_es_beim_arbeitsbaum(self):
        proc = self.run_script()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.argv()
        self.assertEqual(argv[argv.index("--run") + 1], f"{self.repo}/run-task")
        self.assertIn("kein Release gepinnt", proc.stdout)

    def test_unbekanntes_release_bricht_vor_dem_lauf_ab(self):
        proc = self.run_script(RELEASE="9.9.9")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Release 9.9.9 liegt nicht unter", proc.stderr)
        self.assertFalse((self.tmp / "toolkit" / "check" / "argv.json").exists(),
                         "check.py darf ohne Release gar nicht erst starten")


    def test_unbekannte_item_id_bricht_vor_dem_lauf_ab(self):
        # check.py filtert exakt: "A1" trifft nichts, der Lauf wäre still "0/0".
        (self.tmp / "team.json").write_text('{"items": {"A01": {}, "A13": {}, "N1": {}}}')
        proc = self.run_script("--only", "A1")
        self.assertEqual(proc.returncode, 68, proc.stdout + proc.stderr)
        self.assertIn("unbekannte Item-IDs: A1", proc.stderr)
        self.assertIn("A01", proc.stderr)
        self.assertFalse((self.tmp / "toolkit" / "check" / "argv.json").exists(),
                         "check.py darf mit unbekannter ID gar nicht erst starten")

    def test_gueltige_item_id_laeuft(self):
        (self.tmp / "team.json").write_text('{"items": {"A01": {}, "N1": {}}}')
        proc = self.run_script("--only", "A01")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("A01", self.argv())


if __name__ == "__main__":
    unittest.main()
