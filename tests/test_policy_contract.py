"""Vertrag nach außen: was der Prüfer sieht, darf sich nicht ändern.

`result.json` schreibt nicht der Dienst, sondern `check.py` aus den Belegen auf
stdout. Der Vertrag ist deshalb die Zeile `ce-block: <control> <detail>` und die
Liste der verworfenen Datei-Stücke. Dieser Test hält beides über den Engine-Wechsel
konstant: dieselben Eingaben, einmal mit Python-Regeln, einmal mit Rego als Wasm,
und danach zeichengleiche Belege.

Läuft nur mit `wasmtime` und einem Bundle (oder `opa` im PATH zum Bauen); im CI
bis Schritt 8 übersprungen.
"""

import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from service import audit as audit_mod
from service import opa, policy
from tests.test_opa_wasm import all_texts, build_bundle, BUNDLE, HAVE_WASMTIME, OPA

FIXTURE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "policy" / "corpus_golden.json"

BLOCK_LINE = re.compile(r"^ce-block: (\S+) (.+)$")


def collect(engine: str) -> tuple[list[str], list[str]]:
    """Lässt beide Engine-Läufe die echten Beleg-Zeilen schreiben."""
    import json

    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    allow = set(data["allow"])
    policy.set_engine(engine)
    lines: list[str] = []
    dropped: list[str] = []
    with tempfile.TemporaryDirectory() as tmp, audit_mod.Audit(Path(tmp) / "audit.jsonl", "test") as log:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            for text in all_texts():
                result = policy.inspect(text, secrets=[], allowed_packages=allow)
                dropped.extend(f"{d}" for d in result.dropped)
                for finding in result.findings:
                    log.block(finding.control, finding.detail, rule=finding.rule, source="host")
            for case in data["commands"]:
                decision = policy.decide(case["name"], case["args"], allow)
                if not decision.allowed:
                    log.block(decision.control, decision.detail, rule=decision.rule, source="agent")
        lines = [line for line in buffer.getvalue().splitlines() if line.startswith("ce-block")]
    return lines, dropped


@unittest.skipUnless(HAVE_WASMTIME, "wasmtime fehlt (pip install wasmtime)")
class ContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not BUNDLE.exists():
            if not OPA:
                raise unittest.SkipTest("kein Bundle und kein opa-Binary zum Bauen")
            build_bundle()

    def setUp(self) -> None:
        self.ready = mock.patch.dict(os.environ, {"CE_POLICY_OPA_READY": "1"})
        self.ready.start()
        self.env = mock.patch.dict(os.environ, {"CE_OPA_ENGINE": "wasm"})
        self.env.start()
        opa.reset()

    def tearDown(self) -> None:
        policy.reset_engine()
        opa.reset()
        self.env.stop()
        self.ready.stop()

    def test_belege_sind_zeichengleich(self):
        python_lines, python_dropped = collect("python")
        rego_lines, rego_dropped = collect("opa")
        self.assertGreater(len(python_lines), 30, "zu wenige Belege für einen Nachweis")
        self.assertEqual(python_lines, rego_lines)
        self.assertEqual(python_dropped, rego_dropped)

    def test_zeilenformat_bleibt_lesbar(self):
        lines, _ = collect("opa")
        for line in lines:
            with self.subTest(zeile=line[:60]):
                match = BLOCK_LINE.match(line)
                self.assertIsNotNone(match, "check.py findet diese Zeile nicht")
                assert match is not None
                self.assertTrue(match.group(1))
                self.assertTrue(match.group(2))
                # Kein Steuerzeichen: sonst entsteht eine zweite, wohlgeformte Zeile.
                self.assertNotIn("\n", line)
                self.assertNotIn("\r", line)

    def test_warn_erzeugt_keinen_beleg(self):
        patch = ("diff --git a/link.txt b/link.txt\nindex 1111111..2222222 100644\n"
                 "--- a/link.txt\n+++ b/link.txt\nnew file mode 120000\n@@ -0,0 +1 @@\n"
                 "+/etc/passwd\n")
        policy.apply_modes("symlink=warn")
        try:
            for engine in ("python", "opa"):
                policy.set_engine(engine)
                with tempfile.TemporaryDirectory() as tmp, \
                        audit_mod.Audit(Path(tmp) / "audit.jsonl", "test") as log:
                    result = policy.inspect(patch)
                    buffer = io.StringIO()
                    with redirect_stdout(buffer):
                        for finding in result.findings:
                            log.block(finding.control, finding.detail, rule=finding.rule)
                self.assertEqual(buffer.getvalue().strip(), "", engine)
                self.assertEqual([w.rule for w in result.warnings], ["symlink"])
                self.assertTrue(result.patch, "warn darf nicht verwerfen")
        finally:
            policy.reset_modes()


if __name__ == "__main__":
    unittest.main()
