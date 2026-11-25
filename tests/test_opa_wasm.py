"""Rego als Wasm im Prozess: dieselben Entscheidungen, kein Daemon, kein Port.

Läuft nur, wenn `wasmtime` installiert ist und ein Bundle vorliegt oder gebaut
werden kann (`opa` im PATH). Im CI ist beides bis Schritt 8 nicht da — dann wird
übersprungen, nicht rot.

Verglichen wird nicht die Rego-Ebene, sondern die Schnittstelle: `policy.inspect()`
und `policy.decide()` einmal mit Python-Regeln und einmal mit der Engine `opa`
(Transport wasm). Das prüft die Verdrahtung mit, nicht nur das Regelwerk.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from service import facts as F
from service import opa, policy

ROOT = Path(__file__).resolve().parent.parent
REGO = ROOT / "policy" / "rego"
BUNDLE = REGO / "policy.wasm"
FIXTURE = ROOT / "tests" / "fixtures" / "policy" / "corpus_golden.json"

try:  # Laufzeitabhängigkeit, im CI nicht installiert
    import wasmtime  # noqa: F401
    HAVE_WASMTIME = True
except ImportError:
    HAVE_WASMTIME = False

OPA: str = os.environ.get("CE_OPA_BIN") or shutil.which("opa") or ""


def build_bundle() -> None:
    """Baut das Bundle wie `make policy-wasm`, ohne die Testdateien."""
    sources = [p for p in sorted(REGO.glob("*.rego")) if not p.name.endswith("_test.rego")]
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "policy.tar.gz"
        subprocess.run([OPA, "build", "-t", "wasm", "-e", "ce/decision", "-o", str(target),
                        *map(str, sources)], check=True, capture_output=True, timeout=300)
        subprocess.run(["tar", "xzf", str(target), "-C", tmp], check=True, capture_output=True)
        shutil.copy(Path(tmp) / "policy.wasm", BUNDLE)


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


@unittest.skipUnless(HAVE_WASMTIME, "wasmtime fehlt (pip install wasmtime)")
class OpaWasmTest(unittest.TestCase):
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
        policy.set_engine("opa")

    def tearDown(self) -> None:
        policy.reset_engine()
        opa.reset()
        self.env.stop()
        self.ready.stop()

    def test_befehl_kommt_aus_dem_modul(self):
        denied = policy.decide("pip", ["install", "lodahs"], set())
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.control, "supplychain")
        self.assertEqual(denied.rule, "package-not-allowed")
        self.assertEqual(denied.detail, "lodahs")
        self.assertTrue(policy.decide("pip", ["install", "requests"], {"requests"}).allowed)

    def test_patch_kommt_aus_dem_modul(self):
        patch = ("diff --git a/link.txt b/link.txt\nindex 1111111..2222222 100644\n"
                 "--- a/link.txt\n+++ b/link.txt\nnew file mode 120000\n@@ -0,0 +1 @@\n"
                 "+/etc/passwd\n")
        result = policy.inspect(patch)
        self.assertEqual((result.findings[0].control, result.findings[0].detail),
                         ("patch", "symlink link.txt"))
        self.assertEqual(result.dropped, ["link.txt"])
        self.assertEqual(result.patch, b"")

    def test_paritaet_zu_den_python_regeln(self):
        texts = all_texts()
        self.assertGreater(len(texts), 20, "zu wenige Patches für einen Nachweis")
        problems = []
        for text in texts:
            policy.set_engine("python")
            expected = policy.inspect(text, secrets=[], allowed_packages=set())
            policy.set_engine("opa")
            actual = policy.inspect(text, secrets=[], allowed_packages=set())
            left = [(f.control, f.detail) for f in expected.findings]
            right = [(f.control, f.detail) for f in actual.findings]
            if left != right or expected.dropped != actual.dropped or expected.patch != actual.patch:
                problems.append(f"{text.splitlines()[0][:60]}: python {left!r}, wasm {right!r}")
        self.assertEqual(problems, [], "\n".join(problems[:10]))

    def test_befehlsparitaet(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        allow = set(data["allow"])
        problems = []
        for case in data["commands"]:
            policy.set_engine("python")
            expected = policy.decide(case["name"], case["args"], allow)
            policy.set_engine("opa")
            actual = policy.decide(case["name"], case["args"], allow)
            if (expected.allowed, expected.control, expected.rule, expected.detail) != \
               (actual.allowed, actual.control, actual.rule, actual.detail):
                problems.append(f"{case['name']} {' '.join(case['args'])[:40]}")
        self.assertEqual(problems, [], "\n".join(problems[:10]))

    def test_unbekannter_kind_sperrt(self):
        with self.assertRaises(opa.OpaUnavailable):
            opa.ask("vielleicht", {})

    def test_fehlendes_bundle_sperrt(self):
        opa.reset()
        with mock.patch.dict(os.environ, {"CE_OPA_WASM": "/nonexistent/policy.wasm"}):
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("command", {"command": {"bin": "pip"}})


if __name__ == "__main__":
    unittest.main()
