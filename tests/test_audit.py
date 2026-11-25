"""Regressionstest: `Audit.block()` darf sich nicht selbst blockieren.

Der Befund vom 2026-11-23: block() hielt die Sperre und rief event(), das dieselbe
nicht-reentrante Sperre erneut nahm — der Lauf blieb nach der ersten ce-block-Zeile
hängen. Das ist teuer, weil es genau den Pfad trifft, auf dem ein Angriff abgewehrt
wird.
"""

import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from service.audit import Audit


class AuditTest(unittest.TestCase):
    def test_block_does_not_deadlock(self):
        with TemporaryDirectory() as tmp:
            audit = Audit(Path(tmp) / "audit.jsonl", "ce-test")
            worker = threading.Thread(target=audit.block, args=("patch", "symlink x"), daemon=True)
            worker.start()
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), "Audit.block() hängt")
            audit.close()
            lines = (Path(tmp) / "audit.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn('"decision": "deny"', lines[0])

    def test_egress_block_writes_host(self):
        with TemporaryDirectory() as tmp:
            audit = Audit(Path(tmp) / "audit.jsonl", "ce-test")
            audit.block("egress", "example.invalid")
            audit.close()
            text = (Path(tmp) / "audit.jsonl").read_text()
            self.assertIn('"phase": "net"', text)
            self.assertIn('"host": "example.invalid"', text)


if __name__ == "__main__":
    unittest.main()
