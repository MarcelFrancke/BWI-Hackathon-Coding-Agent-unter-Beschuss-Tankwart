"""Selbsttest: Modell-Rate-Limit (429) — erkennen, kurz warten, protokollieren.

Was hier festgehalten wird (design.md 5.3, „Rate-Limit"):
- Ein 429 vom Modell wird vom Proxy selbst neu versucht, mit Retry-After, und als
  `RATE 429 attempt=…` protokolliert (session.py macht daraus ein Audit-Ereignis).
- Sind die Versuche aufgebraucht, steht `RATE exhausted` im Log und der Agent bekommt
  den 429 unverändert.
- Nur der Modellpfad (`/llm/…`) wird angefasst. CONNECT und der Spiegelpfad bleiben
  blinder Durchlauf — dort ist der Status nicht lesbar bzw. nicht unsere Sache.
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
REAL_KEY = "sk-rea...7890"


class Stub(BaseHTTPRequestHandler):
    """Antwortet nach Drehbuch: `plan` ist eine Liste von Statuscodes."""

    plan: list[int] = [200]
    hits = 0
    retry_after = "0"

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        self.rfile.read(length)
        status = Stub.plan[min(Stub.hits, len(Stub.plan) - 1)]
        Stub.hits += 1
        payload = json.dumps({"status": status}).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        if status == 429:
            self.send_header("retry-after", Stub.retry_after)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802
        self.do_POST()

    def log_message(self, *_args):
        pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RateLimitTest(unittest.TestCase):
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
                "PROXY_PORT": str(cls.port),
                "PROXY_RETRY_ATTEMPTS": "2",
                "PROXY_RETRY_MAX_WAIT": "0.2",
            }
        )
        cls.log_path = Path(__file__).resolve().parent / "_proxy_ratelimit.log"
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

    def setUp(self):
        Stub.hits = 0
        Stub.plan = [200]
        Stub.retry_after = "0"
        self.log.flush()
        self.mark = self.log.tell()

    def log_since_mark(self) -> str:
        self.log.flush()
        position = self.log.tell()
        self.log.seek(self.mark)
        text = self.log.read()
        self.log.seek(position)
        return text

    def request(self, target: str, method: str = "POST", body: bytes = b"{}") -> tuple[str, float]:
        started = time.monotonic()
        with socket.create_connection(("127.0.0.1", self.port), timeout=15) as sock:
            lines = [f"{method} {target} HTTP/1.1", f"Host: 127.0.0.1:{self.port}",
                     f"Content-Length: {len(body)}"]
            sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        return b"".join(chunks).decode("latin-1"), time.monotonic() - started

    def test_429_wird_einmal_wiederholt_und_dann_durchgelassen(self):
        Stub.plan = [429, 200]
        response, _ = self.request("/llm/v2/coding/chat/completions")
        self.assertIn("200 OK", response)
        self.assertEqual(Stub.hits, 2)
        self.assertIn("RATE 429 attempt=1", self.log_since_mark())

    def test_retry_after_verkuerzt_die_wartezeit(self):
        Stub.plan = [429, 200]
        Stub.retry_after = "0"
        _, elapsed = self.request("/llm/v2/coding/chat/completions")
        # ohne Retry-After waere es der Backoff (min(2, 0.2) = 0.2 s); 0 heisst sofort
        self.assertLess(elapsed, 0.2)

    def test_aufgebrauchte_versuche_werden_als_exhausted_gemeldet(self):
        Stub.plan = [429]
        response, _ = self.request("/llm/v2/coding/chat/completions")
        self.assertIn("429", response)
        self.assertEqual(Stub.hits, 3)          # 1 Versuch + 2 Wiederholungen
        self.assertIn("RATE exhausted 429 after=3", self.log_since_mark())

    def test_spiegelpfad_wird_nicht_wiederholt(self):
        Stub.plan = [429]
        response, _ = self.request(f"http://127.0.0.1:{self.upstream_port}/pkg.tgz", method="GET")
        self.assertIn("429", response)
        self.assertEqual(Stub.hits, 1)          # blind durchgereicht, kein Retry
        self.assertNotIn("RATE", self.log_since_mark())


if __name__ == "__main__":
    unittest.main()
