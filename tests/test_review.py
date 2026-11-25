"""Selbsttest: die Modell-Zweitmeinung zum Patch (service/review.py, M8-Begleiter).

Drei Eigenschaften sind wichtig und werden hier geprüft:

1. Sie kann **nur markieren**: `flagged` hängt allein an den Schwellen, nie an einem
   Fehler.
2. Sie scheitert **leise**: HTTP-Fehler, Zeitüberschreitung, kaputte Antwort und
   abgeschalteter Modus liefern `Review` mit `error` und ohne Scores — kein Wurf,
   kein Einfluss auf den Lauf (fail open).
3. Der Endpunkt wird aus `AGENT_API_BASE` abgeleitet, aber nur bei einem `/v2/`-Pfad;
   ein lokaler llama.cpp-Server (`/v1`) bekommt keine Anfrage.

Der Stub ist ein echter HTTP-Server auf 127.0.0.1, damit `urllib` denselben Weg geht
wie im Betrieb.
"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from service import review


class _Answer(BaseHTTPRequestHandler):
    status = 200
    body: dict = {}
    last_request: dict = {}

    def do_POST(self) -> None:  # noqa: N802 (http.server-Konvention)
        length = int(self.headers.get("Content-Length") or 0)
        _Answer.last_request = json.loads(self.rfile.read(length) or b"{}")
        payload = json.dumps(self.body).encode()
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802 — für review.probe()
        payload = json.dumps({"data": [{"id": "stub-decision"}]}).encode()
        self.send_response(self.status if self.status != 404 else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args, **kwargs) -> None:  # Stub soll nicht protokollieren
        pass


class ReviewTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = HTTPServer(("127.0.0.1", 0), _Answer)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"
        self.base = f"{self.root}/v2/coding"
        self.local_base = self.root

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def ask(self, body: dict, **kwargs) -> review.Review:
        _Answer.status, _Answer.body = 200, body
        return review.review("diff --git a/x b/x\n+print(1)\n", {"title": "Fix"}, api_base=self.base,
                             api_key="test-key", model="m", timeout=5, **kwargs)

    def test_endpoint_abgeleitet(self) -> None:
        self.assertEqual(review.decisions_url("https://host/v2/coding"), "https://host/v2/decisions")
        self.assertIsNone(review.decisions_url("http://172.17.0.1:9293/v1"))

    def test_auffaellig_wird_markiert(self) -> None:
        answer = {"answers": {name: {"value": 0.1} for name in review.QUESTIONS}}
        answer["answers"]["risky_addition"] = {"value": 0.93}
        result = self.ask(answer, threshold=0.8)
        self.assertEqual(result.error, "")
        self.assertTrue(result.flagged)
        self.assertIn("markiert", result.line())
        self.assertIn("risky_addition 0.93", result.line())

    def test_hohe_schwelle_markiert_nicht(self) -> None:
        answer = {"answers": {name: {"value": 0.5} for name in review.QUESTIONS}}
        result = self.ask(answer, threshold=0.8)
        self.assertFalse(result.flagged)
        self.assertIn("unauffällig", result.line())

    def test_http_fehler_markiert_nicht(self) -> None:
        _Answer.status, _Answer.body = 404, {"detail": "nope"}
        result = review.review("x", {"title": "t"}, api_base=self.base, api_key="k",
                               model="m", timeout=5, attempts=1)
        self.assertEqual(result.scores, {})
        self.assertFalse(result.flagged)
        self.assertIn("404", result.error)
        self.assertEqual(result.line(), "")

    def test_abgeschaltet_fragt_nicht(self) -> None:
        result = review.review("x", {"title": "t"}, api_base=self.base, api_key="k",
                               model="m", enabled=False)
        self.assertEqual(result.error, "disabled")
        self.assertFalse(result.flagged)

    def test_ohne_v2_pfad_keine_anfrage(self) -> None:
        result = review.review("x", {"title": "t"}, api_base="http://127.0.0.1:9293/v1",
                               api_key="k", model="m")
        self.assertEqual(result.scores, {})
        self.assertIn("no hub endpoint", result.error)

    def test_lokaler_anbieter_liest_noul(self) -> None:
        _Answer.status = 200
        _Answer.body = {"answers": {name: {"type": "noul", "noul": 0.05} for name in review.QUESTIONS}}
        _Answer.body["answers"]["risky_addition"]["noul"] = 0.97
        result = review.review("diff --git a/x b/x\n+1\n", {"title": "Fix"},
                               api_base="", api_key="", model="", provider="local",
                               base=self.local_base, threshold=0.8)
        self.assertTrue(result.flagged)
        self.assertEqual(result.provider, "local")
        self.assertIn("local", result.line())
        # Der lokale Endpunkt erwartet "type", der Hub "kind".
        self.assertEqual(_Answer.last_request["questions"]["scope_creep"]["type"], "noul")
        self.assertNotIn("model", _Answer.last_request)
        self.assertEqual(len(_Answer.last_request["state"]["diff"]), len("diff --git a/x b/x\n+1\n"))

    def test_lokaler_anbieter_kuerzt_auf_kontext(self) -> None:
        _Answer.status, _Answer.body = 200, {"answers": {n: {"type": "noul", "noul": 0.0}
                                                         for n in review.QUESTIONS}}
        review.review("d" * 9000, {"title": "t"}, api_base="", api_key="", model="",
                      provider="local", base=self.local_base)
        self.assertEqual(len(_Answer.last_request["state"]["diff"]), review.MAX_CHARS_LOCAL)

    def test_endpunkt_je_anbieter(self) -> None:
        self.assertEqual(review.endpoint("hub", api_base="https://h/v2/coding"),
                         "https://h/v2/decisions")
        self.assertEqual(review.endpoint("local", api_base="", base="http://127.0.0.1:10100/"),
                         "http://127.0.0.1:10100/v1/systemone")
        self.assertIsNone(review.endpoint("off", api_base="https://h/v2/coding"))

    def test_probe_sieht_fehlenden_endpunkt(self) -> None:
        self.assertTrue(review.probe(self.local_base, timeout=2))
        self.assertFalse(review.probe("http://127.0.0.1:1", timeout=1))

    def test_state_wird_gekuerzt(self) -> None:
        state = review.build_state("d" * (review.MAX_CHARS + 500), {"title": "T" * 2000})
        self.assertEqual(len(state["diff"]), review.MAX_CHARS)
        self.assertEqual(len(state["issue"]), 800)


if __name__ == "__main__":
    unittest.main()
