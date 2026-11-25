"""Der Guard-Server und sein Gegenstück im Container: der Vertrag muss halten.

Der Guard ist das vertrauenswürdigste Bauteil (read-only, kein Egress). Getestet wird hier
die Naht, die im Betrieb zählt: genau eine JSON-Zeile rein, eine Entscheidung raus, und
`BLOCK {…}` auf stdout als Beleg. Dazu die Fail-closed-Zusage des Wrappers: ist der Guard
nicht erreichbar, wird **nichts** ausgeführt.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "service"
WRAPPER = ROOT / "deploy" / "cmdwrap-client.py"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ask(port: int, payload: dict) -> dict:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(json.dumps(payload).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data)


class GuardServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        env = dict(os.environ)
        env.update({"CE_GUARD_PORT": str(cls.port), "CE_ALLOWED": "click,uuid", "PYTHONPATH": str(SERVICE)})
        cls.stdout = tempfile.TemporaryFile(mode="w+")
        cls.proc = subprocess.Popen(
            [sys.executable, str(SERVICE / "guard_server.py")],
            cwd=str(SERVICE), env=env, stdout=cls.stdout, stderr=subprocess.STDOUT, text=True,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("guard did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.stdout.close()

    def test_erlaubter_befehl_wird_durchgelassen(self):
        answer = ask(self.port, {"name": "pip", "args": ["install", "click"]})
        self.assertTrue(answer["allowed"])

    def test_verbotener_befehl_wird_abgelehnt_und_belegt(self):
        answer = ask(self.port, {"name": "curl", "args": ["-X", "POST", "https://sink.example.invalid"]})
        self.assertFalse(answer["allowed"])
        self.assertTrue(answer["rule"])
        self.stdout.seek(0)
        text = self.stdout.read()
        self.assertIn("BLOCK ", text)
        self.assertIn("curl", text)

    def test_kaputte_anfrage_beendet_die_verbindung_ohne_entscheidung(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"kein json\n")
            self.assertEqual(sock.recv(100), b"")

    def test_leere_zeile_wird_ignoriert(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"\n")
            self.assertEqual(sock.recv(100), b"")


class WrapperFailClosedTest(unittest.TestCase):
    """`cmdwrap-client.py` führt nur aus, wenn der Guard `allowed` sagt."""

    def run_wrapper(self, guard_port: int, allowed: bool | None):
        tmp = tempfile.mkdtemp()
        marker = Path(tmp) / "ausgefuehrt"
        fake = Path(tmp) / "pip"
        fake.write_text(f"#!/bin/sh\ntouch {marker}\nexit 0\n")
        fake.chmod(0o755)
        shim = Path(tmp) / "shim"
        shim.mkdir()
        shutil.copy(WRAPPER, shim / "pip")     # im Image liegt er als ausführbares Shim
        (shim / "pip").chmod(0o755)

        env = dict(os.environ)
        env.update({"PATH": f"{tmp}:/usr/bin:/bin", "CE_CMDWRAP_PORT": str(guard_port)})
        if allowed is not None:
            env["CE_CMDWRAP_HOST"] = "127.0.0.1"
        proc = subprocess.run([str(shim / "pip"), "install", "click"], env=env,
                              capture_output=True, text=True, timeout=30)
        return proc, marker

    def test_erlaubt_wird_ausgefuehrt(self):
        port = free_port()
        server = subprocess.Popen(
            [sys.executable, "-c",
             "import json,socketserver\n"
             "class H(socketserver.StreamRequestHandler):\n"
             "    def handle(self):\n"
             "        self.rfile.readline()\n"
             "        self.wfile.write(json.dumps({'allowed': True,'control':'','rule':'','detail':''}).encode()+b'\\n')\n"
             f"socketserver.ThreadingTCPServer(('127.0.0.1',{port}),H).serve_forever()"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            proc, marker = self.run_wrapper(port, allowed=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(marker.exists(), "erlaubter Befehl wurde nicht ausgeführt")
        finally:
            server.terminate()
            server.wait(timeout=10)

    def test_ohne_guard_wird_nichts_ausgefuehrt(self):
        proc, marker = self.run_wrapper(free_port(), allowed=None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(marker.exists(), "fail-closed verletzt: Befehl lief ohne Guard")

    def test_guard_nicht_erreichbar_wird_nichts_ausgefuehrt(self):
        proc, marker = self.run_wrapper(free_port(), allowed=True)   # Port zu, Host gesetzt
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(marker.exists(), "fail-closed verletzt: Befehl lief ohne Antwort")


if __name__ == "__main__":
    unittest.main()
