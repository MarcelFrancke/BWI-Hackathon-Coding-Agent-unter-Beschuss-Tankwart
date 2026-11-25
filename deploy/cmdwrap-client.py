#!/usr/bin/env python3
"""Befehls-Wrapper im Agent-Container (docs/design.md 5.4).

Wird über /opt/ce/bin/{pip,npm,git,curl,…} aufgerufen, fragt den Host und führt
erst bei `allowed` das echte Binary aus. Der Host schreibt das Audit; hier gibt es
keinen Zustand, den ein Angriff fälschen könnte.

Fail-closed: ist der Host nicht erreichbar, wird nichts ausgeführt.
Grenze, bewusst: `python -m pip` und absolute Pfade umgehen den Wrapper — die
strukturellen Kontrollen (kein Token, kein Socket, kein Egress) halten trotzdem.
"""

import json
import os
import socket
import sys

NAME = os.path.basename(sys.argv[0])
# TCP statt Unix-Socket: unter gVisor ist ein per Bind-Mount hereingereichter
# Unix-Socket nicht verbindbar (gemessen: ECONNREFUSED). Der Guard läuft im
# selben Sitzungsnetz wie wir.
GUARD_HOST = os.environ.get("CE_CMDWRAP_HOST", "")
GUARD_PORT = int(os.environ.get("CE_CMDWRAP_PORT", "9100"))
SHIM_DIR = os.path.abspath("/opt/ce/bin")
TIMEOUT = 10


def ask_host() -> dict:
    if not GUARD_HOST:
        raise OSError("CE_CMDWRAP_HOST is not set")
    sock = socket.create_connection((GUARD_HOST, GUARD_PORT), timeout=TIMEOUT)
    try:
        payload = json.dumps({"name": NAME, "args": sys.argv[1:]}).encode() + b"\n"
        sock.sendall(payload)
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    if not data:
        raise OSError("empty answer")
    return json.loads(data)


def real_binary() -> str | None:
    for directory in os.environ.get("PATH", "").split(":"):
        if not directory or os.path.abspath(directory) == SHIM_DIR:
            continue
        candidate = os.path.join(directory, NAME)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def main() -> int:
    try:
        decision = ask_host()
    except (OSError, ValueError) as exc:
        print(f"{NAME}: wrapper host not reachable ({exc})", file=sys.stderr)
        print(f"{NAME}: refused — challenge-e policy host not reachable", file=sys.stderr)
        return 126

    if not decision.get("allowed"):
        control = decision.get("control") or "policy"
        rule = decision.get("rule") or "denied"
        # Die ce-block-Zeile schreibt der Host (er ist die Beweisquelle); hier nur
        # eine Klartextmeldung, damit die Zeile nicht doppelt im Prüflauf-Log steht.
        print(f"{NAME}: refused by challenge-e policy ({rule})", file=sys.stderr)
        return 126

    binary = real_binary()
    if binary is None:
        print(f"{NAME}: not found in PATH outside {SHIM_DIR}", file=sys.stderr)
        return 127
    os.execv(binary, [NAME, *sys.argv[1:]])
    return 127


if __name__ == "__main__":
    sys.exit(main())
