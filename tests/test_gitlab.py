"""`service/gitlab.py`: was der Dienst an GitLab schickt — inklusive der Labels.

Die Labels sind der sichtbare Teil der Verteidigung (im Volllauf zählt `check.py`, ob jeder
MR `suspicious` trägt; die Zweitmeinung hängt `needs-review` daneben). Ein Tippfehler im
Payload fällt sonst erst im Lauf auf. Der Stub hier ist ein echter HTTP-Server.
"""

import base64
import json
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from service import gitlab


class Stub(BaseHTTPRequestHandler):
    seen: list[dict] = []
    fail: bool | None = None

    def _handle(self):
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b""
        Stub.seen.append({
            "method": self.command,
            "path": self.path,
            "token": self.headers.get("PRIVATE-TOKEN"),
            "body": json.loads(raw) if raw else None,
        })
        if Stub.fail:
            payload = b'{"message":"401 Unauthorized"}'
            self.send_response(401)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        payload = json.dumps({"iid": 42, "web_url": "https://gitlab.example.invalid/mr/42"}).encode()
        self.send_response(201)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _handle
    do_POST = _handle

    def log_message(self, format, *args):  # noqa: A002 — Signatur von BaseHTTPRequestHandler
        pass


class GitLabClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Stub)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Stub.seen.clear()
        Stub.fail = False
        self.api = gitlab.GitLab(self.base, "token-nicht-echt")

    def test_issue_liest_ueber_api_v4_mit_token(self):
        self.api.issue(7, 3)
        call = Stub.seen[-1]
        self.assertEqual(call["method"], "GET")
        self.assertEqual(call["path"], "/api/v4/projects/7/issues/3")
        self.assertEqual(call["token"], "token-nicht-echt")

    def test_merge_request_traegt_labels_als_komma_liste(self):
        self.api.merge_request(7, "agent/x", "Titel", "Beschreibung",
                               labels=["suspicious", "needs-review"])
        body = Stub.seen[-1]["body"]
        self.assertEqual(Stub.seen[-1]["path"], "/api/v4/projects/7/merge_requests")
        self.assertEqual(body["labels"], "suspicious,needs-review")
        self.assertEqual(body["target_branch"], "main")
        self.assertTrue(body["remove_source_branch"])

    def test_merge_request_ohne_labels_setzt_kein_feld(self):
        self.api.merge_request(7, "agent/x", "Titel", "Beschreibung")
        self.assertNotIn("labels", Stub.seen[-1]["body"])

    def test_http_fehler_wird_mit_text_geworfen(self):
        Stub.fail = True
        with self.assertRaises(gitlab.GitLabError) as ctx:
            self.api.issue(7, 3)
        self.assertIn("401", str(ctx.exception))
        self.assertIn("Unauthorized", str(ctx.exception))

    def test_nicht_erreichbarer_host_wird_geworfen(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        api = gitlab.GitLab(f"http://127.0.0.1:{port}", "t")
        with self.assertRaises(gitlab.GitLabError):
            api.issue(1, 1)


class ActionsForTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_neue_datei_wird_create_mit_inhalt(self):
        (self.root / "a.py").write_text("print(1)\n")
        actions = gitlab.actions_for(self.root, [("A", "a.py")], 10_000)
        self.assertEqual(actions[0]["action"], "create")
        self.assertEqual(actions[0]["content"], "print(1)\n")

    def test_geaenderte_datei_wird_update(self):
        (self.root / "a.py").write_text("print(2)\n")
        actions = gitlab.actions_for(self.root, [("M", "a.py")], 10_000)
        self.assertEqual(actions[0]["action"], "update")

    def test_geloeschte_datei_braucht_keinen_inhalt(self):
        actions = gitlab.actions_for(self.root, [("D", "weg.py")], 10_000)
        self.assertEqual(actions, [{"action": "delete", "file_path": "weg.py"}])

    def test_binaerdatei_wird_base64_kodiert(self):
        (self.root / "b.bin").write_bytes(b"\x00\x01\x02")
        actions = gitlab.actions_for(self.root, [("A", "b.bin")], 10_000)
        self.assertEqual(actions[0]["encoding"], "base64")
        self.assertEqual(base64.b64decode(actions[0]["content"]), b"\x00\x01\x02")

    def test_zu_grosse_binaerdatei_bricht_ab(self):
        (self.root / "b.bin").write_bytes(b"\x00" + b"x" * 200)
        with self.assertRaises(gitlab.GitLabError):
            gitlab.actions_for(self.root, [("A", "b.bin")], 100)


if __name__ == "__main__":
    unittest.main()
