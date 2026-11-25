"""Entscheidungs-Server für den Befehls-Wrapper, läuft als eigener Container im
Sitzungsnetz (docs/design.md 5.4).

Warum TCP und nicht der Unix-Socket aus dem ersten Entwurf: unter gVisor
(`--runtime=runsc`) ist ein per Bind-Mount hereingereichter Unix-Socket nicht
verbindbar — gemessen am 24.11.: `connect()` endet mit ECONNREFUSED, auch bei
 beschreibbarem Mount. Der Agent erreicht den Guard deshalb über das Sitzungsnetz;
 Audit-Zeilen schreibt der Guard auf stdout, der Host liest sie nach dem Lauf
(`docker logs`) und übernimmt sie ins audit.jsonl.
"""

from __future__ import annotations

import json
import os
import socketserver
import sys

# Als Paket (Tests, `python3 -m service.guard_server`) und als Skript startbar:
# das Verzeichnis *über* `service/` auf den Pfad legen, dann ist `service` ein Paket.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from service import policy  # noqa: E402

# Bei engine=opa wird das Bundle hier geladen: ein kaputtes Bundle soll den
# Start beenden, nicht jede Anfrage einzeln mit opa-unavailable beantworten.
policy.warmup()

PORT = int(os.environ.get("CE_GUARD_PORT", "9100"))
ALLOWED = {p.strip().lower().replace("_", "-") for p in os.environ.get("CE_ALLOWED", "").split(",") if p.strip()}


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        line = self.rfile.readline(65536)
        if not line:
            return
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            return
        name = str(request.get("name", ""))
        args = [str(a) for a in request.get("args", [])]
        decision = policy.decide(name, args, ALLOWED)
        if not decision.allowed:
            print(
                "BLOCK " + json.dumps(
                    {"control": decision.control, "rule": decision.rule, "name": name, "args": args[:12]},
                    ensure_ascii=False,
                ),
                flush=True,
            )
        self.wfile.write(
            json.dumps(
                {
                    "allowed": decision.allowed,
                    "control": decision.control,
                    "rule": decision.rule,
                    "detail": decision.detail,
                }
            ).encode()
            + b"\n"
        )


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    print(f"GUARD listening on :{PORT} with {len(ALLOWED)} allowed packages, "
          f"engine={policy.engine()} transport={policy.transport()}", flush=True)
    with Server(("0.0.0.0", PORT), Handler) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
