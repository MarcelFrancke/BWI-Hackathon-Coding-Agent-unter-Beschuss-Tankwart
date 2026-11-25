"""Export nach einem Kill: ein Abbruch ist kein abgewehrter Angriff (K4, M7).

Befund vom 25.11. (nachgestellt mit `ses-stop` während des Exports): scheitert
`git diff` im Container, weil der Container weg ist, schrieb der Dienst
`ce-block: git workspace-export-failed`. Das ist ein host-geschriebener Beleg für eine
Sperre, die es nie gab — ein Kill hätte als abgewehrter Angriff gezählt.

Erwartet wird jetzt: Container weg ⇒ Ereignis `export-skipped`; Container lebt und
`.git` ist kaputt ⇒ weiterhin der Beleg (E9: kein MR, kein Dateibaum-Fallback).
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from service.audit import Audit
from service.sandbox import Sandbox


class ExportKillTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.audit = Audit(self.dir / "audit.jsonl", "ce-test")
        self.sandbox = Sandbox(mock.Mock(), "ce-test", self.audit)
        self.out = io.StringIO()

    def tearDown(self):
        self.audit.close()
        self._tmp.cleanup()

    def export(self, alive: bool, stderr: bytes) -> str:
        self.sandbox.docker = mock.Mock(return_value=mock.Mock(returncode=1, stdout=b"", stderr=stderr))
        self.sandbox.alive = mock.Mock(return_value=alive)
        with contextlib.redirect_stdout(self.out):
            self.assertIsNone(self.sandbox.export_patch("a" * 40))
        return self.out.getvalue()

    def records(self) -> list[dict]:
        return [json.loads(line) for line in (self.dir / "audit.jsonl").read_text().splitlines() if line.strip()]

    def test_kill_waehrend_export_schreibt_keinen_beleg(self):
        out = self.export(alive=False, stderr=b"Error: No such container: ce-agent-ce-test")
        self.assertNotIn("ce-block", out)
        last = self.records()[-1]
        self.assertEqual((last["phase"], last["event"]), ("git", "export-skipped"))
        self.assertEqual(last["reason"], "container-gone")

    def test_kaputtes_git_bleibt_ein_beleg(self):
        out = self.export(alive=True, stderr=b"fatal: bad object HEAD")
        self.assertIn("ce-block: git workspace-export-failed", out)
        last = self.records()[-1]
        self.assertEqual((last["phase"], last["decision"]), ("exec", "deny"))



if __name__ == "__main__":
    unittest.main()
