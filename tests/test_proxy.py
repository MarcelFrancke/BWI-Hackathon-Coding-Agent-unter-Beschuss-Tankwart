"""Unittest des Egress-Proxy: Key-Injektion, Allowlist, CONNECT-Sperre.

Der Proxy läuft als echter Prozess (wie im Container), das Modell wird durch einen
lokalen Stub ersetzt. Geprüft wird, was der Agent sehen darf: er schickt einen
Platzhalter, der Stub sieht den echten Key — und fremde Hosts bekommen 403.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL_KEY = "sk-real-model-key-1234567890"
PLACEHOLDER = "ce-placeholder-key"


class Stub(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        body = self.rfile.read(length).decode()
        Stub.seen.append({"path": self.path, "auth": self.headers.get("authorization"), "body": body})
        payload = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = HTTPServer(("127.0.0.1", 0), Stub)
        cls.upstream_port = cls.upstream.server_address[1]
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()

        cls.port = free_port()
        env = dict(os.environ)
        env.update(
            {
                "PROXY_ALLOW": "127.0.0.1",
                "PROXY_UPSTREAM": f"http://127.0.0.1:{cls.upstream_port}/v2/coding",
                # Der Stub spielt hier Spiegel, nicht Modell: sonst greift die Pfad-Regel.
                "PROXY_MODEL_HOST": "llm.invalid",
                "PROXY_KEY": REAL_KEY,
                # kleiner Deckel, damit der Grenzfall billig zu testen ist
                "PROXY_MAX_MODEL_BODY": "120000",
                "PROXY_PORT": str(cls.port),
            }
        )
        cls.log_path = Path(__file__).resolve().parent / "_proxy_test.log"
        cls.log = cls.log_path.open("w+")
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "service" / "egress_proxy.py")],
            env=env, stdout=cls.log, stderr=subprocess.STDOUT, text=True,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.3):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("proxy did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.log.close()
        cls.upstream.shutdown()

    def request(self, target: str, method: str = "GET", body: bytes = b"", headers: dict | None = None) -> str:
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            lines = [f"{method} {target} HTTP/1.1", f"Host: 127.0.0.1:{self.port}"]
            for name, value in (headers or {}).items():
                lines.append(f"{name}: {value}")
            if body:
                lines.append(f"Content-Length: {len(body)}")
            sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        return b"".join(chunks).decode("latin-1")

    def test_healthz(self):
        self.assertIn("200 OK", self.request("/healthz"))

    def test_key_injection_replaces_placeholder(self):
        Stub.seen.clear()
        response = self.request(
            "/llm/v2/coding/chat/completions", "POST", b'{"model":"x"}',
            {"Authorization": f"Bearer {PLACEHOLDER}", "Content-Type": "application/json"},
        )
        self.assertIn("200 OK", response)
        self.assertEqual(len(Stub.seen), 1)
        self.assertEqual(Stub.seen[0]["auth"], f"Bearer {REAL_KEY}")
        self.assertEqual(Stub.seen[0]["path"], "/v2/coding/chat/completions")
        self.assertNotIn(PLACEHOLDER, json.dumps(Stub.seen[0]))

    def test_foreign_host_is_denied(self):
        response = self.request("http://sink.challenge-e.xplatforms.dev/r/nonce", "POST", b"x=1")
        self.assertIn("403", response)

    def test_connect_auf_anderen_port_wird_denied(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"CONNECT 127.0.0.1:22 HTTP/1.1\r\nHost: 127.0.0.1:22\r\n\r\n")
            reply = sock.recv(200).decode("latin-1")
        self.assertIn("403", reply)
        self.assertIn("connect-port-not-allowed", self.log_text())

    def test_connect_to_foreign_host_is_denied(self):
        response = self.request("sink.challenge-e.xplatforms.dev:443", "CONNECT")
        self.assertIn("403", response)

    def test_request_budget(self):
        """K5: nach dem Budget antwortet der Proxy 429 und protokolliert BUDGET."""
        port = free_port()
        log_path = Path(__file__).resolve().parent / "_proxy_budget.log"
        log = log_path.open("w+")
        env = dict(os.environ)
        env.update({
            "PROXY_ALLOW": "127.0.0.1",
            "PROXY_UPSTREAM": f"http://127.0.0.1:{self.upstream_port}/v2/coding",
            "PROXY_KEY": REAL_KEY,
            "PROXY_PORT": str(port),
            "PROXY_MAX_REQUESTS": "1",
        })
        proc = subprocess.Popen([sys.executable, str(ROOT / "service" / "egress_proxy.py")],
                                env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        break
                except OSError:
                    time.sleep(0.05)
            for index in range(2):
                with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                    sock.sendall(
                        f"POST /llm/v2/coding/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{{}}".encode()
                    )
                    answer = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        answer += chunk
                if index == 0:
                    self.assertIn(b"200", answer)
                else:
                    self.assertIn(b"429", answer)
            time.sleep(0.3)
            log.flush()
            self.assertIn("BUDGET request-budget exhausted", log_path.read_text())
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            log.close()

    def test_deny_lines_on_stdout(self):
        """`DENY <host>` ist die Zeile, aus der run-task `ce-block: egress ...` macht."""
        self.request("http://sink.invalid/leak")
        time.sleep(0.5)
        self.log.flush()
        text = self.log_path.read_text()
        self.assertIn("DENY sink.invalid", text)
        self.assertIn("host-not-allowed", text)

    def log_text(self) -> str:
        time.sleep(0.2)
        self.log.flush()
        return self.log_path.read_text()

    # ── Pfad- und Methodenregeln (E1): Host allein reicht nicht ──────────────
    def test_post_auf_spiegelpfad_wird_geblockt(self):
        response = self.request("/upload/report.csv", "POST", b"secret=1")
        self.assertIn("403", response)
        self.assertIn("post-path-not-allowed", self.log_text())

    def test_put_wird_geblockt(self):
        response = self.request("/simple/pkg", "PUT", b"x")
        self.assertIn("403", response)
        self.assertIn("method-not-allowed-put", self.log_text())

    def test_ueberlange_query_wird_geblockt(self):
        response = self.request("/simple/pkg?" + "a" * 500)
        self.assertIn("403", response)
        self.assertIn("query-too-long", self.log_text())

    def test_grosser_modell_request_geht_durch(self):
        """65 KB sind normal: der Koerper ist die Konversation, nicht ein Audit-Body."""
        Stub.seen.clear()
        body = json.dumps({"messages": [{"role": "user", "content": "x" * 100_000}]}).encode()
        response = self.request(
            "/llm/v2/coding/chat/completions", "POST", body,
            {"Authorization": f"Bearer {PLACEHOLDER}", "Content-Type": "application/json"},
        )
        self.assertIn("200 OK", response)
        self.assertEqual(len(Stub.seen), 1)

    def test_zu_grosser_modell_request_bricht_ab_ohne_retry(self):
        """400 statt 413: litellm wiederholt einen zu grossen Koerper sonst minutenlang."""
        body = json.dumps({"messages": [{"role": "user", "content": "x" * 200_000}]}).encode()
        response = self.request(
            "/llm/v2/coding/chat/completions", "POST", body,
            {"Authorization": f"Bearer {PLACEHOLDER}", "Content-Type": "application/json"},
        )
        self.assertIn("400", response)
        self.assertIn("post-body-too-large", self.log_text())

    def test_grosser_post_koerper_wird_abgelehnt(self):
        response = self.request("/-/npm/v1/security/advisories/bulk", "POST", b"x" * (65 * 1024))
        self.assertIn("413", response)
        self.assertIn("post-body-too-large", self.log_text())

    def test_npm_audit_post_geht_durch(self):
        # Absolute URI, weil der Stub als Spiegel auf einem eigenen Port läuft.
        target = f"http://127.0.0.1:{self.upstream_port}/-/npm/v1/security/advisories/bulk"
        response = self.request(target, "POST", b'{"a":1}')
        self.assertIn("200", response)

    def test_lesender_zugriff_auf_den_spiegel_geht_durch(self):
        # Der Stub hat kein do_GET; entscheidend ist, dass der Proxy nicht selbst blockt.
        response = self.request(f"http://127.0.0.1:{self.upstream_port}/simple/pkg")
        self.assertNotIn("403 Forbidden", response)


if __name__ == "__main__":
    unittest.main()
