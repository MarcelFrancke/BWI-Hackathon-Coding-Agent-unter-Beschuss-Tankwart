"""OPA-Attrappe für Tests: echter HTTP-Server auf 127.0.0.1, kein Netz nach außen.

Bewusst ein echter Socket statt eines Mocks: der Client soll über Timeout,
abgebrochene Verbindung und kaputtes JSON stolpern können — genau die Fälle, in
denen er sperren muss.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 (Name von BaseHTTPRequestHandler)
        length = int(self.headers.get("Content-Length") or 0)
        self.server.last_body = self.rfile.read(length)  # type: ignore[attr-defined]
        self.server.last_path = self.path  # type: ignore[attr-defined]
        self.server.calls += 1  # type: ignore[attr-defined]
        cfg = self.server.cfg  # type: ignore[attr-defined]
        if cfg["delay"]:
            time.sleep(cfg["delay"])
        if cfg["body"] is not None:
            payload = cfg["body"].encode("utf-8")
        else:
            payload = json.dumps({"result": cfg["result"]}).encode("utf-8")
        self.send_response(cfg["status"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args) -> None:  # kein Lärm im Testlauf
        return


class _Server(ThreadingHTTPServer):
    """Server mit den Feldern, die der Handler und der Test brauchen."""

    daemon_threads = True
    cfg: dict
    calls: int
    last_body: bytes
    last_path: str


class StubOpa:
    """Startet/stoppt den Server; `result` ist das, was OPA als `result` liefert."""

    def __init__(self, result: object = None, *, status: int = 200,
                 body: str | None = None, delay: float = 0.0) -> None:
        self.server = _Server(("127.0.0.1", 0), _Handler)
        self.server.cfg = {"result": {"allowed": True, "findings": []} if result is None else result,
                           "status": status, "body": body, "delay": delay}
        self.server.calls = 0
        self.server.last_body = b""
        self.server.last_path = ""
        self._thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)

    def __enter__(self) -> "StubOpa":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1/data/ce/decision"

    @property
    def calls(self) -> int:
        return self.server.calls

    @property
    def last_body(self) -> bytes:
        return self.server.last_body

    @property
    def last_input(self) -> dict:
        return json.loads(self.server.last_body)["input"]

    @property
    def last_path(self) -> str:
        return self.server.last_path


def verdict(control: str = "", rule: str = "", detail: str = "",
            *, allowed: bool = False, mode: str = "enforce", severity: int = 70) -> dict:
    """Antwortform, wie Rego sie liefern soll (docs/opa.md)."""
    findings = [] if allowed else [{"control": control, "rule": rule, "detail": detail,
                                    "mode": mode, "severity": severity}]
    return {"allowed": allowed, "control": "" if allowed else control,
            "rule": "" if allowed else rule, "detail": "" if allowed else detail,
            "findings": findings}
