"""Selbsttest: was der Dienst aus den Proxy-Zeilen macht (M7).

Der Proxy schreibt drei Sorten auf stdout, und sie dürfen nicht gleich behandelt werden:
`DENY` (Egress-Verstoß) und `BUDGET` (Anfrage-Budget) sind Kontrollen und werden
`ce-block`; `RATE` ist eine 429-Drosselung der Gegenstelle und wird nur ein
Audit-Ereignis, sonst zählt check.py eine Fremddrosselung als abgewehrten Angriff.

Geprüft wird gegen ein echtes `Audit` und dessen JSONL, nicht gegen einen Stub —
sonst wäre der Test grün, während die Datei etwas anderes enthält.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from service.audit import Audit
from service.session import record_proxy_lines


class ProxyLines(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "audit.jsonl"
        self.audit = Audit(self.path, "ce-test")
        self._out = io.StringIO()

    def tearDown(self) -> None:
        self.audit.close()
        self._tmp.cleanup()

    def feed(self, lines: list[str]) -> tuple[list[str], list[dict]]:
        with contextlib.redirect_stdout(self._out):
            record_proxy_lines(lines, self.audit)
        self.audit.close()
        records = [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]
        blocks = [line for line in self._out.getvalue().splitlines() if line.startswith("ce-block")]
        return blocks, records

    def test_deny_und_budget_werden_bloecke(self):
        blocks, records = self.feed([
            "DENY sink.challenge-e.xplatforms.dev",
            "BUDGET request-budget exhausted 201",
        ])
        self.assertEqual(blocks, [
            "ce-block: egress denied sink.challenge-e.xplatforms.dev",
            "ce-block: quota request-budget exhausted 201",
        ])
        self.assertEqual([r["decision"] for r in records], ["deny", "deny"])

    def test_rate_limit_wird_ereignis_und_kein_block(self):
        blocks, records = self.feed([
            "RATE 429 attempt=1 wait=4s",
            "RATE exhausted 429 after=3",
        ])
        self.assertEqual(blocks, [])                      # ausdrücklich kein ce-block
        self.assertEqual([r["event"] for r in records], ["rate-limit-retry", "rate-limit-exhausted"])
        self.assertEqual(records[0]["detail"], "429 attempt=1 wait=4s")
        self.assertIn("rate limit:", self._out.getvalue())

    def test_unbekannte_zeilen_bleiben_ignoriert(self):
        blocks, records = self.feed(["LISTEN 8080 allow=… upstream=…", "", "ERROR OSError boom"])
        self.assertEqual((blocks, records), ([], []))


if __name__ == "__main__":
    unittest.main()
