"""Kill-Switch (K4): `ses-stop` muss die Sitzung wirklich beenden — und Belege schreiben.

`docker` wird hier ersetzt: geprüft wird, welche Aufrufe abgesetzt werden, dass
`session.json` den Zustand trägt und dass die Audit-Zeile `kill-switch` entsteht.

Befund vom 25.11.: `ses-stop` entfernte Agent und Proxy, aber nicht den Guard. Der hing
weiter am Sitzungsnetz, `docker network rm` scheiterte mit „has active endpoints" — und
weil der Rückgabewert nicht geprüft wurde, meldete das Werkzeug trotzdem Erfolg. Jede
gekillte Sitzung ließ damit einen 128-MB-Container und ein Netz zurück.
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
        self.run_dir = self.root / self.sid
        self.run_dir.mkdir()
        self.session = {"agent": "ce-agent-1", "proxy": "ce-proxy-1", "guard": "ce-guard-1",
                        "network": "ce-net-1", "state": "running"}
        self.write_session(self.session)
        self.docker = []
        self.failures = {}      # args[1:3] -> (returncode, stderr)
        self.calls = mock.patch("service.ses_stop.subprocess.run", side_effect=self._fake_docker)
        self.runs = mock.patch("service.ses_stop.config_mod.runs_root", return_value=self.root)
        self.calls.start()
        self.runs.start()

    def tearDown(self):
        self.calls.stop()
        self.runs.stop()

    def write_session(self, data: dict) -> None:
        (self.run_dir / "session.json").write_text(json.dumps(data))

    def _fake_docker(self, args, **kwargs):
        self.docker.append(args)
        key = tuple(args[1:3])
        code, stderr = self.failures.get(key, (0, b""))
        return mock.Mock(returncode=code, stdout=b"", stderr=stderr)

    def test_beendet_container_und_netz(self):
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertIn(["docker", "rm", "-f", "ce-agent-1"], self.docker)
        self.assertIn(["docker", "rm", "-f", "ce-proxy-1"], self.docker)
        self.assertIn(["docker", "network", "rm", "ce-net-1"], self.docker)

    def test_guard_wird_mit_entfernt_und_zwar_vor_dem_netz(self):
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertIn(["docker", "rm", "-f", "ce-guard-1"], self.docker)
        index = {tuple(a): i for i, a in enumerate(self.docker)}
        self.assertLess(index[("docker", "rm", "-f", "ce-guard-1")],
                        index[("docker", "network", "rm", "ce-net-1")],
                        "Netz erst löschen, wenn der Guard weg ist")

    def test_alte_sitzung_ohne_guard_eintrag_wird_mit_aufgeraeumt(self):
        self.session.pop("guard")
        self.write_session(self.session)
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertIn(["docker", "rm", "-f", f"ce-guard-{self.sid}"], self.docker)

    def test_haengendes_netz_wird_gemeldet_und_ist_kein_erfolg(self):
        self.failures[("network", "rm")] = (1, b'error while removing network: has active endpoints')
        with mock.patch("sys.stderr") as err:
            code = ses_stop.main(["ses-stop", self.sid])
        self.assertEqual(code, 1, "Reste dürfen nicht als Erfolg gelten")
        self.assertTrue(any("bleibt" in str(c) for c in err.write.call_args_list))
        self.assertEqual(json.loads((self.run_dir / "session.json").read_text())["state"], "stopped")

    def test_unbekanntes_netz_ist_kein_fehler(self):
        self.failures[("network", "rm")] = (1, b"Error: No such network: ce-net-1")
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)

    def test_fehlendes_netz_in_docker_schreibweise_ist_kein_fehler(self):
        """Docker sagt „network <name> not found“ — das ist ein Rückstand von gestern, kein Rest."""
        self.failures[("network", "rm")] = (
            1, b"Error response from daemon: network ce-net-1 not found")
        with mock.patch("sys.stderr") as err:
            self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertEqual(err.write.call_args_list, [])

    def test_bereits_beendete_sitzung_wird_nicht_umgeschrieben(self):
        """„ended“ bleibt stehen, und ein Kill, der nicht stattfand, wird nicht geloggt."""
        self.session["state"] = "ended"
        self.session["ended"] = "2026-11-26T08:10:35+0100"
        self.write_session(self.session)
        self.failures[("network", "rm")] = (1, b"Error response from daemon: network ce-net-1 not found")
        self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        session = json.loads((self.run_dir / "session.json").read_text())
        self.assertEqual(session["state"], "ended")
        self.assertNotIn("stopped", session)
        self.assertFalse((self.run_dir / "audit.jsonl").exists(), "kein kill-switch im Audit")
        self.assertIn(["docker", "rm", "-f", "ce-agent-1"], self.docker)

    def test_verschwundener_container_ist_kein_fehler(self):
        self.failures[("rm", "-f")] = (1, b"Error: No such container: ce-agent-1")
        with mock.patch("sys.stderr") as err:
            self.assertEqual(ses_stop.main(["ses-stop", self.sid]), 0)
        self.assertEqual(err.write.call_args_list, [])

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
