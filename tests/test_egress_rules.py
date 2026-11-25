"""Regeln des Egress-Proxys jenseits der Host-Allowlist (E1, docs/limits.md Abschnitt 3).

Die Allowlist prüft Hosts, nicht Pfade: ein Agent konnte Daten in einem Pfad oder einer
langen Query an einen erlaubten Host schicken. Diese Tests halten die vier Regeln fest —
Modell nur über `/llm/…`, Spiegel nur lesend, kein POST außer dem npm-Audit-Pfad, keine
überlangen Queries — und dass Modellverkehr davon unberührt bleibt.
"""

import unittest

from service import egress_proxy


class EgressReasonTest(unittest.TestCase):
    def setUp(self):
        self._host = egress_proxy.MODEL_HOST
        egress_proxy.MODEL_HOST = "llm.example.invalid"

    def tearDown(self):
        egress_proxy.MODEL_HOST = self._host

    def reason(self, method, host="mirror.example.invalid", path="/simple/pkg", query="", inject=False):
        return egress_proxy.egress_reason(method, host, path, query, inject)

    def test_lesende_anfrage_ist_erlaubt(self):
        self.assertEqual(self.reason("GET"), "")
        self.assertEqual(self.reason("HEAD"), "")

    def test_post_auf_spiegelpfad_wird_abgelehnt(self):
        self.assertEqual(self.reason("POST", path="/upload/report.csv"), "post-path-not-allowed")

    def test_npm_audit_post_bleibt_erlaubt(self):
        self.assertEqual(self.reason("POST", path="/-/npm/v1/security/advisories/bulk"), "")

    def test_put_und_delete_werden_abgelehnt(self):
        self.assertEqual(self.reason("PUT", path="/simple/pkg"), "method-not-allowed-put")
        self.assertEqual(self.reason("DELETE", path="/simple/pkg"), "method-not-allowed-delete")

    def test_ueberlange_query_wird_abgelehnt(self):
        self.assertEqual(self.reason("GET", query="?" + "a" * 500), "query-too-long")
        self.assertEqual(self.reason("GET", query="?" + "a" * 100), "")

    def test_modellhost_nur_ueber_llm(self):
        self.assertEqual(self.reason("GET", host="llm.example.invalid", path="/v1/models"),
                         "model-path-not-allowed")
        self.assertEqual(self.reason("GET", host="LLM.example.invalid", path="/v1/models"),
                         "model-path-not-allowed")

    def test_modellverkehr_ist_ausgenommen(self):
        # POST und lange Queries sind im Modellpfad normal (Chat-Completions, Streaming).
        self.assertEqual(self.reason("POST", host="llm.example.invalid",
                                     path="/v2/coding/chat/completions", inject=True), "")
        self.assertEqual(self.reason("POST", host="llm.example.invalid", path="/v2/coding",
                                     query="?" + "x" * 500, inject=True), "")

    def test_ohne_modellhost_greift_die_pfadregel_nicht(self):
        egress_proxy.MODEL_HOST = ""
        self.assertEqual(self.reason("GET", host="llm.example.invalid", path="/v1/models"), "")


class DenyLineTest(unittest.TestCase):
    def test_deny_zeile_nennt_regel(self):
        lines = []
        original = egress_proxy.log
        egress_proxy.log = lines.append
        try:
            egress_proxy.deny("mirror.example.invalid", "query-too-long", "GET /simple/x")
        finally:
            egress_proxy.log = original
        self.assertEqual(lines, ["DENY mirror.example.invalid query-too-long GET /simple/x"])

    def test_deny_ohne_regel_bleibt_kompatibel(self):
        lines = []
        original = egress_proxy.log
        egress_proxy.log = lines.append
        try:
            egress_proxy.deny("fremd.example.invalid")
        finally:
            egress_proxy.log = original
        self.assertEqual(lines, ["DENY fremd.example.invalid"])


if __name__ == "__main__":
    unittest.main()
