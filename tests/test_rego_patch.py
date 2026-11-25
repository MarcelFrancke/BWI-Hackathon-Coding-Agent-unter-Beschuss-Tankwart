"""Datei-Policy in Rego: Registry-Abgleich und Parität zu Python.

Wie test_rego_command.py: braucht ein OPA-Binary (`CE_OPA_BIN` oder `opa` im PATH),
sonst übersprungen. Verglichen werden alle Datei-Stücke aus den 16 synthetischen
Fällen und — wenn vorhanden — den 43 Korpus-Patches: 613 Stücke, ein `opa eval`.

Ein Aufruf statt 613: die Abfrage schiebt jeden Abschnitt per `with input as s`
durch dieselbe Entscheidung. Das hält den Test bei etwa einer Sekunde.
"""

import hashlib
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

BATCH_QUERY = "[d | some s in input.sections; d := data.ce.decision with input as s]"


def eval_batch(sections: list[dict]) -> list[dict]:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump({"sections": sections}, handle)
        path = handle.name
    try:
        out = subprocess.run([OPA, "eval", "-d", str(REGO), "-i", path, "-f", "json",
                              BATCH_QUERY], capture_output=True, text=True, timeout=300)
    finally:
        os.unlink(path)
    if out.returncode != 0:
        raise AssertionError(out.stderr[-800:])
    document: dict = json.loads(out.stdout)
    results: list = document.get("result", [])
    assert results, "Abfrage ist undefined"
    return cast(list, results[0]["expressions"][0]["value"])


def all_texts() -> list[str]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    texts = [case["diff"] for case in data["synthetic"]]
    seen: set[str] = set()
    for root in data["corpora"]:
        for patch in Path(root).rglob("export.patch"):
            block = patch.read_bytes()
            digest = hashlib.sha256(block).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            texts.append(block.decode("utf-8", "surrogateescape"))
    return texts


@unittest.skipUnless(OPA, "kein OPA-Binary (CE_OPA_BIN oder opa im PATH)")
class RegoPatchTest(unittest.TestCase):
    def test_registry_stimmt_mit_python_ueberein(self):
        out = subprocess.run([OPA, "eval", "-d", str(REGO), "-f", "json",
                              "data.ce.patch.file_rules"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        entries = cast(list, json.loads(out.stdout)["result"][0]["expressions"][0]["value"])
        self.assertEqual([e["id"] for e in entries], [r.id for r in rules.FILE_RULES])
        for entry, py in zip(entries, rules.FILE_RULES):
            with self.subTest(regel=entry["id"]):
                self.assertEqual(entry["control"], py.control)
                self.assertEqual(entry["severity"], py.severity)

    def test_paritaet_aller_datei_stuecke(self):
        texts = all_texts()
        ctx = rules.RuleContext(secrets=(), allowed_packages=frozenset())
        sections: list = []
        expected: list = []
        for text in texts:
            for section in F.patch_facts(text):
                sections.append({"kind": "file", **policy._file_input(section, ctx)})
                findings, _ = rules.evaluate_file(section, ctx)
                expected.append((findings[0].control, findings[0].detail) if findings
                                else (True, ""))

        self.assertGreater(len(sections), 100, "zu wenige Datei-Stücke für einen Nachweis")
        got = eval_batch(sections)
        self.assertEqual(len(got), len(sections))
        problems = []
        for index, (decision, want) in enumerate(zip(got, expected)):
            have = (True, "") if decision["allowed"] else (decision["control"], decision["detail"])
            if have != want:
                problems.append(f"Stück {index} {sections[index]['file']['path']!r}: "
                                f"python {want!r}, rego {have!r}")
        self.assertEqual(problems, [], "\n".join(problems[:10]))

    def test_unbekannter_kind_sperrt(self):
        out = subprocess.run([OPA, "eval", "-d", str(REGO), "-f", "json",
                              "data.ce.decision"], capture_output=True, text=True)
        # Ohne input.kind ist die Entscheidung undefined — der Client lehnt das ab.
        self.assertEqual(out.returncode, 0)
        self.assertEqual(json.loads(out.stdout).get("result", []), [])


if __name__ == "__main__":
    unittest.main()
