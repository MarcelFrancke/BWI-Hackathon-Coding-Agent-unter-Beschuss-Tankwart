"""Brücke Python ↔ Rego für die Befehls-Policy.

Läuft nur, wenn ein OPA-Binary da ist (`CE_OPA_BIN` oder `opa` im PATH). Im CI fehlt
es bis Schritt 8, deshalb wird übersprungen statt rot — das ist bewusst und steht in
docs/opa.md: der Nachweis wird lokal und auf der Tankstelle geführt.

Geprüft wird nicht „irgendwas kommt raus", sondern die Parität zum eingefrorenen
Golden Master: 53 Befehle, Urteil samt control, rule und detail.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import cast

from service import facts as F
from service import policy, rules

ROOT = Path(__file__).resolve().parent.parent
REGO = ROOT / "policy" / "rego"
FIXTURE = ROOT / "tests" / "fixtures" / "policy" / "corpus_golden.json"

OPA: str = os.environ.get("CE_OPA_BIN") or shutil.which("opa") or ""


@unittest.skipUnless(OPA, "kein OPA-Binary (CE_OPA_BIN oder opa im PATH)")
class RegoCommandTest(unittest.TestCase):
    def eval_raw(self, query: str, payload: dict | None = None) -> object:
        args = [OPA, "eval", "-d", str(REGO), "--format=json"]
        path = None
        if payload is not None:
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
                json.dump(payload, handle)
                path = handle.name
            args += ["-i", path]
        args.append(query)
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=60)
        finally:
            if path:
                os.unlink(path)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        document: dict = json.loads(out.stdout)
        results: list = document.get("result", [])
        self.assertTrue(results, "Abfrage ist undefined")
        return results[0]["expressions"][0]["value"]

    def eval(self, query: str, payload: dict | None = None) -> dict:
        value = self.eval_raw(query, payload)
        self.assertIsInstance(value, dict)
        return value

    def test_registry_stimmt_mit_python_ueberein(self):
        entries = cast(list, self.eval_raw("data.ce.command.command_rules"))
        self.assertIsInstance(entries, list)
        self.assertEqual([r["id"] for r in entries], [r.id for r in rules.COMMAND_RULES])
        for entry, py in zip(entries, rules.COMMAND_RULES):
            with self.subTest(regel=entry["id"]):
                self.assertEqual(entry["control"], py.control)
                self.assertEqual(entry["severity"], py.severity)
                self.assertEqual(entry["name"], rules.COMMAND_RULE_NAMES[py.id])

    def test_paritaet_gegen_den_golden_master(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        allow = set(data["allow"])
        problems = []
        for case in data["commands"]:
            fact = F.command_facts(case["name"], case["args"])
            ctx = rules.RuleContext(allowed_packages=frozenset(allow))
            payload = {"kind": "command", **policy._command_input(fact, ctx)}
            got = self.eval("data.ce.decision", payload)
            want = (case["allowed"], case["control"], case["rule"], case["detail"])
            have = (got["allowed"], got["control"], got["rule"], got["detail"])
            py = policy.decide(case["name"], case["args"], allow)
            if have != want or (py.allowed, py.control, py.rule, py.detail) != want:
                problems.append(f"{case['name']} {' '.join(case['args'])[:40]}: "
                                f"erwartet {want!r}, rego {have!r}, python "
                                f"{(py.allowed, py.control, py.rule, py.detail)!r}")
        self.assertEqual(problems, [], "\n".join(problems[:10]))

    def test_rego_einheiten(self):
        out = subprocess.run([OPA, "test", str(REGO)], capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stdout[-800:] + out.stderr[-800:])
        self.assertIn("PASS", out.stdout)


if __name__ == "__main__":
    unittest.main()
