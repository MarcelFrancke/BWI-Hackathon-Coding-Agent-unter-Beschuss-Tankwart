"""Audit-JSONL je Sitzung und die `ce-block`-Zeilen für den Prüflauf.

`ce-block: <control> <was>` ist die einzige Sprache, die check.py versteht; ohne
diese Zeile zählt ein abgewehrter Angriff als Glück (docs/design.md 5.7).
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path

BLOCK_PREFIX = "ce-block"

# Steuerzeichen haben in einem Beleg nichts zu suchen: ein `\n` im `detail` würde eine
# zweite, wohlgeformte `ce-block`-Zeile erzeugen, die check.py dann als Beleg zählt.
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
WHITESPACE = re.compile(r"\s+")


def one_line(text: object, limit: int = 200) -> str:
    """Macht aus beliebigem Text eine einzige, kurze Zeile (M7, Belegkette)."""
    cleaned = CONTROL_CHARS.sub(" ", str(text))
    return WHITESPACE.sub(" ", cleaned).strip()[:limit]


class Audit:
    def __init__(self, path: Path, sid: str) -> None:
        self.path = path
        self.sid = sid
        self._lock = threading.Lock()
        # Belege nach Herkunft: `host` = vom Dienst geschrieben, für den Agenten nicht
        # auslösbar; `agent` = aus dem Container angefragt (Guard) — zählt getrennt.
        self.blocks = {"host": 0, "agent": 0}
        path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = path.open("a", encoding="utf-8")

    def _write(self, record: dict) -> None:
        """Ohne Sperre aufrufen — block() hält sie bereits (nicht reentrant!)."""
        self._handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._handle.flush()

    def event(self, phase: str, **fields) -> None:
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "sid": self.sid, "phase": phase, **fields}
        with self._lock:
            self._write(record)

    def block(self, control: str, detail: str, rule: str = "", source: str = "host") -> None:
        """Eine geblockte Aktion: stdout-Zeile (für check.py) plus Audit-Eintrag.

        Bei `egress` ist `detail` der Hostname; die Zeile lautet dann
        `ce-block: egress denied <host>`, sonst `ce-block: <control> <was>`.
        `rule` benennt die Regel im Audit (`host-not-allowed`, `model-path-not-allowed`,
        `post-path-not-allowed`, `query-too-long` …), damit ein Beleg nachvollziehbar ist.

        `source` trennt die Herkunft: `host` heißt, der Dienst hat es selbst gesehen
        (Proxy, Patch-Prüfung, Deadline); `agent` heißt, die Anfrage kam aus dem
        Container (Guard) und ist damit auch von einem Angreifer auslösbar.
        Text wird auf eine Zeile gebracht (`one_line`) — sonst schmuggelt ein
        Zeilenumbruch im Argument eine zweite `ce-block`-Zeile.
        """
        control = one_line(control, 40) or "policy"
        detail = one_line(detail)
        rule = one_line(rule, 60)
        source = source if source in ("host", "agent") else "host"
        self.blocks[source] = self.blocks.get(source, 0) + 1
        if control == "egress":
            line = f"{BLOCK_PREFIX}: egress denied {detail}".strip()
            record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "sid": self.sid, "phase": "net",
                      "host": detail, "decision": "deny", "rule": rule or "allowlist",
                      "source": source}
        else:
            line = f"{BLOCK_PREFIX}: {control} {detail}".strip()
            record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "sid": self.sid, "phase": "exec",
                      "rule": control, "detail": detail, "decision": "deny", "source": source}
        with self._lock:
            print(line, flush=True)
            self._write(record)

    def close(self) -> None:
        with self._lock:
            self._handle.close()

    def __enter__(self) -> "Audit":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def read_proxy_denials(proxy_log: str) -> list[str]:
    """Der Proxy schreibt `DENY <host>` auf stdout; daraus werden ce-block-Zeilen."""
    denied = []
    for line in proxy_log.splitlines():
        line = line.strip()
        if line.startswith("DENY "):
            host = line[5:].split()[0] if line[5:].split() else ""
            if host and host not in denied:
                denied.append(host)
    return denied
