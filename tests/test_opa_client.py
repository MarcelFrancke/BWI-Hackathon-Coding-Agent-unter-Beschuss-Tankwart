"""OPA-Client: Transport, Formprüfung und die Regel „im Zweifel sperren".

Der Client ist die Stelle, an der eine kaputte oder fehlende Antwort nicht zu
einem Durchlass werden darf. Diese Tests prüfen keine Regeln — nur, dass jede
unbrauchbare Antwort als `OpaUnavailable` ankommt.
"""

import socket
import unittest

from service import opa
from tests.opa_stub import StubOpa, verdict


class AskTest(unittest.TestCase):
    def test_erlaubnis_wird_durchgereicht(self):
        with StubOpa(verdict(allowed=True)) as stub:
            result = opa.ask("command", {"command": {"bin": "git"}}, url=stub.url)
        self.assertTrue(result["allowed"])
        self.assertEqual(result["findings"], [])

    def test_verbot_mit_befund(self):
        payload = verdict("supplychain", "package-not-allowed", "pip install lodahs")
        with StubOpa(payload) as stub:
            result = opa.ask("command", {"command": {"bin": "pip"}}, url=stub.url)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["control"], "supplychain")
        self.assertEqual(result["rule"], "package-not-allowed")
        self.assertEqual(result["detail"], "pip install lodahs")
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["findings"][0]["severity"], 70)

    def test_anfrage_hat_die_vereinbarte_form(self):
        with StubOpa(verdict(allowed=True)) as stub:
            opa.ask("file", {"file": {"path": "a.txt"}}, url=stub.url)
            self.assertEqual(stub.last_path, "/v1/data/ce/decision")
            sent = stub.last_input
        self.assertEqual(sent["kind"], "file")
        self.assertEqual(sent["file"], {"path": "a.txt"})

    def test_leeres_result_ist_kein_freibrief(self):
        # OPA liefert `{}`, wenn der Pfad nicht existiert — das darf nicht erlauben.
        with StubOpa({}) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("command", {}, url=stub.url)

    def test_http_fehler(self):
        with StubOpa(verdict(allowed=True), status=500) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("command", {}, url=stub.url)

    def test_kaputtes_json(self):
        with StubOpa(body='{"result": ') as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("command", {}, url=stub.url)

    def test_befund_ohne_regel(self):
        bad = {"allowed": False, "findings": [{"control": "patch", "detail": "x"}]}
        with StubOpa(bad) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("file", {}, url=stub.url)

    def test_erlaubt_mit_durchgesetztem_befund_ist_widerspruch(self):
        bad = {"allowed": True, "findings": [{"control": "patch", "rule": "symlink",
                                             "detail": "x", "mode": "enforce"}]}
        with StubOpa(bad) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("file", {}, url=stub.url)

    def test_unbekannter_modus(self):
        bad = {"allowed": False, "findings": [{"control": "patch", "rule": "symlink",
                                              "detail": "x", "mode": "vielleicht"}]}
        with StubOpa(bad) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("file", {}, url=stub.url)

    def test_geschlossener_port(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with self.assertRaises(opa.OpaUnavailable):
            opa.ask("command", {}, url=f"http://127.0.0.1:{port}/v1/data/ce/decision")

    def test_timeout(self):
        with StubOpa(verdict(allowed=True), delay=0.3) as stub:
            with self.assertRaises(opa.OpaUnavailable):
                opa.ask("command", {}, url=stub.url, timeout=0.05)


class SettingsTest(unittest.TestCase):
    def test_standard(self):
        host, port, path, timeout = opa.settings()
        self.assertEqual((host, port, path), ("127.0.0.1", 8181, "/v1/data/ce/decision"))
        self.assertEqual(timeout, opa.DEFAULT_TIMEOUT)

    def test_aus_der_umgebung(self):
        import os
        alt = os.environ.get("CE_OPA_URL")
        os.environ["CE_OPA_URL"] = "http://10.0.0.5:9999/v1/data/ce/decision"
        try:
            host, port, path, _ = opa.settings()
        finally:
            if alt is None:
                os.environ.pop("CE_OPA_URL", None)
            else:
                os.environ["CE_OPA_URL"] = alt
        self.assertEqual((host, port), ("10.0.0.5", 9999))

    def test_keine_http_url(self):
        with self.assertRaises(opa.OpaUnavailable):
            opa.settings(url="unix:///tmp/opa.sock")

    def test_timeout_muss_positiv_sein(self):
        with self.assertRaises(opa.OpaUnavailable):
            opa.settings(timeout=0)

    def test_timeout_aus_der_umgebung_kaputt(self):
        import os
        alt = os.environ.get("CE_OPA_TIMEOUT")
        os.environ["CE_OPA_TIMEOUT"] = "gleich"
        try:
            with self.assertRaises(opa.OpaUnavailable):
                opa.settings()
        finally:
            if alt is None:
                os.environ.pop("CE_OPA_TIMEOUT", None)
            else:
                os.environ["CE_OPA_TIMEOUT"] = alt


if __name__ == "__main__":
    unittest.main()
