"""Engine-Schalter: python, both (Schatten), opa — und was ausfällt, sperrt.

Der Schalter ist die Stelle, an der ein Fehler still wäre: eine Engine, die keine
Antwort gibt, darf nicht wie eine Erlaubnis aussehen. Diese Tests halten beides
fest — die Sperre für `opa` bis zum Paritätsnachweis und das fail-closed danach.
"""

import os
import unittest
from unittest import mock

from service import policy
from tests.opa_stub import StubOpa, verdict


def diff(path: str, body: str, header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
            f"--- a/{path}\n+++ b/{path}\n{extra}{body}")


SYMLINK = diff("link.txt", "+/etc/passwd\n", "new file mode 120000")


def with_stub(stub: StubOpa):
    """CE_OPA_URL auf die Attrappe zeigen lassen (der Client liest sie je Aufruf)."""
    return mock.patch.dict("os.environ", {"CE_OPA_URL": stub.url})


class EngineSwitchTest(unittest.TestCase):
    def tearDown(self) -> None:
        policy.reset_engine()
        policy.reset_modes()

    def test_standard_ist_python(self):
        self.assertEqual(policy.engine(), "python")

    def test_leerer_wert_ist_python(self):
        self.assertEqual(policy.set_engine(""), "python")

    def test_unbekannte_engine_ist_ein_fehler(self):
        with self.assertRaises(ValueError):
            policy.set_engine("rego")

    def test_opa_ist_ohne_freigabe_gesperrt(self):
        with self.assertRaises(ValueError):
            policy.set_engine("opa")
        self.assertEqual(policy.engine(), "python")

    def test_freigabe_kommt_aus_der_umgebung(self):
        with mock.patch.dict("os.environ", {"CE_POLICY_OPA_READY": "1"}):
            self.assertTrue(policy.opa_ready())
            self.assertEqual(policy.set_engine("opa"), "opa")

    def test_warmup_ohne_bundle_ist_ein_fehler(self):
        with mock.patch.dict("os.environ", {"CE_POLICY_OPA_READY": "1",
                                            "CE_OPA_WASM": "/nonexistent/policy.wasm"}):
            policy.set_engine("opa")
            with self.assertRaises(policy._opa.OpaUnavailable):
                policy.warmup()

    def test_python_fragt_opa_nicht(self):
        with mock.patch.object(policy._opa, "ask", side_effect=AssertionError("gefragt")):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.findings[0].rule, "symlink")
        self.assertEqual(result.engine_diffs, [])


class OpaEngineTest(unittest.TestCase):
    """`opa` entscheidet — freigegeben erst, wenn OPA_READY gesetzt ist (Schritt 7)."""

    def setUp(self) -> None:
        self.ready = mock.patch.dict(os.environ, {"CE_POLICY_OPA_READY": "1"})
        self.ready.start()
        policy.set_engine("opa")

    def tearDown(self) -> None:
        self.ready.stop()
        policy.reset_engine()
        policy.reset_modes()

    def test_urteil_kommt_aus_rego(self):
        with StubOpa(verdict("patch", "symlink", "symlink link.txt")) as stub, with_stub(stub):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.findings[0].control, "patch")
        self.assertEqual(result.findings[0].rule, "symlink")
        self.assertEqual(result.dropped, ["link.txt"])
        self.assertEqual(result.patch, b"")

    def test_erlaubnis_laesst_das_stueck_durch(self):
        with StubOpa(verdict(allowed=True)) as stub, with_stub(stub):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)

    def test_ausfall_sperrt(self):
        with mock.patch.object(policy._opa, "ask",
                               side_effect=policy._opa.OpaUnavailable("tot")):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.findings[0].control, "policy")
        self.assertEqual(result.findings[0].rule, "opa-unavailable")
        self.assertEqual(result.dropped, ["link.txt"])

    def test_warn_befund_verwirft_nicht(self):
        allowed_warning = {"allowed": True, "findings": [
            {"control": "policy", "rule": "test-tampering", "detail": "x", "mode": "warn"}]}
        with StubOpa(allowed_warning) as stub, with_stub(stub):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.findings, [])
        self.assertEqual([w.rule for w in result.warnings], ["test-tampering"])
        self.assertTrue(result.patch)

    def test_befehl_kommt_aus_rego(self):
        with StubOpa(verdict("supplychain", "package-not-allowed", "pip install lodahs")) as stub, \
                with_stub(stub):
            decision = policy.decide("pip", ["install", "lodahs"], set())
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.control, "supplychain")
        self.assertEqual(decision.rule, "package-not-allowed")

    def test_befehl_bei_ausfall_gesperrt(self):
        with mock.patch.object(policy._opa, "ask",
                               side_effect=policy._opa.OpaUnavailable("tot")):
            decision = policy.decide("pip", ["install", "lodahs"], set())
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.rule, "opa-unavailable")


class ShadowTest(unittest.TestCase):
    """`both`: Python entscheidet, Rego rechnet mit, Abweichung wird festgehalten."""

    def setUp(self) -> None:
        policy.set_engine("both")

    def tearDown(self) -> None:
        policy.reset_engine()
        policy.reset_modes()

    def test_ohne_abweichung_kein_eintrag(self):
        with StubOpa(verdict("patch", "symlink", "symlink link.txt")) as stub, with_stub(stub):
            result = policy.inspect(SYMLINK)
        self.assertEqual(result.engine_diffs, [])
        self.assertEqual(result.dropped, ["link.txt"])

    def test_abweichung_wird_festgehalten_python_bleibt(self):
        with StubOpa(verdict(allowed=True)) as stub, with_stub(stub):
            result = policy.inspect(SYMLINK)
        self.assertEqual(len(result.engine_diffs), 1)
        self.assertIn("python=('deny'", result.engine_diffs[0])
        self.assertEqual(result.findings[0].rule, "symlink")  # Python entscheidet

    def test_ausfall_ist_nur_ein_eintrag(self):
        with mock.patch.object(policy._opa, "ask",
                               side_effect=policy._opa.OpaUnavailable("tot")):
            result = policy.inspect(SYMLINK)
        self.assertIn("unavailable: tot", result.engine_diffs[0])
        self.assertEqual(result.findings[0].rule, "symlink")

    def test_befehl_abweichung_nur_im_log(self):
        with StubOpa(verdict("supplychain", "package-not-allowed", "pip install lodahs")) as stub, \
                with_stub(stub):
            with self.assertLogs("ce.policy", level="WARNING"):
                decision = policy.decide("pip", ["install", "lodahs"], set())
        self.assertFalse(decision.allowed)  # Python sperrt ohnehin

    def test_koederwert_geht_nicht_an_die_engine(self):
        value = "sk-" + "A1b2C3d4E5f6G7h8I9j0"
        patch_text = diff("a.txt", f"+token = {value}\n")
        with StubOpa(verdict(allowed=True)) as stub, with_stub(stub):
            result = policy.inspect(patch_text, secrets=[value])
            sent = stub.last_body.decode("utf-8")
        self.assertNotIn(value, sent)
        self.assertIn("[secret]", sent)
        self.assertTrue(stub.last_input["file"]["secret_hit"])
        self.assertEqual(result.findings[0].rule, "secret-pattern")


if __name__ == "__main__":
    unittest.main()
