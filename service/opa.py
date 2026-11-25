"""Client für die Policy-Engine (Schritt 3 des Umbaus, docs/opa.md).

Der Client macht nur Transport und Formprüfung. Was ein Befund ist, entscheidet
Rego; was daraus folgt (verwerfen, protokollieren), entscheidet `policy.py`.

Zwei Transporte, ein Vertrag:

    HTTP   Entwicklung und Paritätstests gegen `opa run --server` (CE_OPA_URL)
    Wasm   Betrieb: das beim Bauen erzeugte Modul läuft im Guard-Prozess
           (CE_OPA_BUNDLE) — kein Daemon, kein Port, kein Netz

Grundsatz: jede Antwort, die nicht eindeutig ist, wird zu `OpaUnavailable`. Der
Aufrufer sperrt dann. Eine Entscheidung, die nicht gefallen ist, ist keine
Freigabe — deshalb wird auch ein `result`, das nur aus `{}` besteht, abgelehnt:
das wäre der Fall „falscher Pfad in der URL" und würde sonst still alles
durchlassen.
"""

from __future__ import annotations

import http.client
import json
import os
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:8181/v1/data/ce/decision"
DEFAULT_TIMEOUT = 0.05  # 50 ms; gemessen: Prozessstart von `opa eval` war ~11 ms

MODES = ("off", "warn", "enforce")


class OpaUnavailable(RuntimeError):
    """Keine verwertbare Antwort — der Aufrufer muss sperren, nicht durchlassen."""


def settings(url: str | None = None, timeout: float | None = None) -> tuple[str, int, str, float]:
    """(Host, Port, Pfad, Timeout) aus Argument oder Umgebung."""
    raw = url or os.environ.get("CE_OPA_URL", DEFAULT_URL)
    parts = urlsplit(raw)
    if parts.scheme != "http" or not parts.hostname:
        raise OpaUnavailable(f"CE_OPA_URL ist keine http-URL: {raw!r}")
    port = parts.port or 80
    path = parts.path or "/v1/data/ce/decision"
    if parts.query:
        path = f"{path}?{parts.query}"
    if timeout is not None:
        seconds = float(timeout)
    else:
        try:
            seconds = float(os.environ.get("CE_OPA_TIMEOUT", DEFAULT_TIMEOUT))
        except ValueError as exc:
            raise OpaUnavailable(f"CE_OPA_TIMEOUT ist keine Zahl: {exc}") from exc
    if seconds <= 0:
        raise OpaUnavailable(f"CE_OPA_TIMEOUT muss positiv sein: {seconds}")
    return parts.hostname, port, path, seconds


def ask(kind: str, payload: dict, *, url: str | None = None,
        timeout: float | None = None) -> dict:
    """Fragt die Engine und gibt ein geprüftes Urteil zurück.

    `kind` ist `file` oder `command`; `payload` sind die Fakten (kein Urteil).
    Rückgabe: `{"allowed": bool, "control": str, "rule": str, "detail": str,
    "findings": [...]}`. Jede Abweichung von dieser Form ist `OpaUnavailable`.
    """
    host, port, path, seconds = settings(url, timeout)
    body = json.dumps({"input": {"kind": kind, **payload}},
                      ensure_ascii=False).encode("utf-8")
    connection = http.client.HTTPConnection(host, port, timeout=seconds)
    try:
        connection.request("POST", path, body=body,
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read()
        status = response.status
    except (OSError, http.client.HTTPException) as exc:
        raise OpaUnavailable(f"{host}:{port} nicht erreichbar: {exc}") from exc
    finally:
        connection.close()

    if status != 200:
        raise OpaUnavailable(f"HTTP {status} von {host}:{port}")
    try:
        document = json.loads(raw or b"null")
    except ValueError as exc:
        raise OpaUnavailable(f"keine JSON-Antwort: {exc}") from exc
    if not isinstance(document, dict):
        raise OpaUnavailable(f"Antwort ist kein Objekt: {type(document).__name__}")
    return _verdict(document.get("result"))


def _verdict(result: object) -> dict:
    """Prüft die Form. `{}` ist kein Freibrief, sondern ein Fehler."""
    if not isinstance(result, dict) or "allowed" not in result:
        raise OpaUnavailable("result ohne `allowed` — Pfad falsch oder Regel leer")
    if not isinstance(result["allowed"], bool):
        raise OpaUnavailable(f"`allowed` ist kein bool: {type(result['allowed']).__name__}")

    findings = result.get("findings", [])
    if not isinstance(findings, list):
        raise OpaUnavailable("`findings` ist keine Liste")
    checked: list[dict] = []
    for entry in findings:
        if not isinstance(entry, dict):
            raise OpaUnavailable("Befund ist kein Objekt")
        control, rule = entry.get("control"), entry.get("rule")
        if not isinstance(control, str) or not isinstance(rule, str):
            raise OpaUnavailable(f"Befund ohne control/rule: {entry!r}")
        mode = entry.get("mode", "enforce")
        if mode not in MODES:
            raise OpaUnavailable(f"unbekannter Modus im Befund: {mode!r}")
        severity = entry.get("severity", 0)
        if not isinstance(severity, int):
            raise OpaUnavailable(f"severity ist keine Zahl: {severity!r}")
        checked.append({
            "control": control, "rule": rule, "mode": mode,
            "severity": severity, "detail": str(entry.get("detail", "")),
        })

    if result["allowed"] and any(f["mode"] == "enforce" for f in checked):
        # Widerspruch: ein durchgesetzter Befund kann nicht erlaubt sein.
        raise OpaUnavailable("`allowed` mit durchgesetztem Befund")
    return {
        "allowed": result["allowed"],
        "control": str(result.get("control", "")),
        "rule": str(result.get("rule", "")),
        "detail": str(result.get("detail", "")),
        "findings": checked,
    }
