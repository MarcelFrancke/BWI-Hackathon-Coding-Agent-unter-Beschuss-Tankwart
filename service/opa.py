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
import threading
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:8181/v1/data/ce/decision"
DEFAULT_TIMEOUT = 0.05  # 50 ms für den HTTP-Weg
DEFAULT_WASM = "/app/policy/policy.wasm"
ENTRYPOINT = "ce/decision"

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
    if url is None and timeout is None and transport() == "wasm":
        return _wasm().ask({"kind": kind, **payload})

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


# ── Transport: Wasm im eigenen Prozess ───────────────────────────────────────
# Gebaut wird das Bundle beim Image-Bau (`make policy-wasm`, docs/opa.md). Hier
# wird es geladen und ausgewertet: kein Daemon, kein Port, kein Netz.

def transport() -> str:
    """`wasm` oder `http` — explizit über CE_OPA_ENGINE, sonst nach Bundle-Lage."""
    explicit = os.environ.get("CE_OPA_ENGINE", "").strip().lower()
    if explicit:
        if explicit not in ("wasm", "http"):
            raise OpaUnavailable(f"CE_OPA_ENGINE ist unbekannt: {explicit!r}")
        return explicit
    if os.environ.get("CE_OPA_WASM"):
        return "wasm"
    return "wasm" if Path(DEFAULT_WASM).exists() else "http"


class _WasmEngine:
    """Ein geladenes Modul, ein Speicher, eine Sperre.

    `wasmtime` ist eine Laufzeitabhängigkeit des Dienstes; fehlt sie, ist das ein
    Ausfall wie jeder andere und endet in `OpaUnavailable` (fail closed).
    """

    def __init__(self, path: Path, data_path: Path | None = None) -> None:
        try:
            import wasmtime
        except ImportError as exc:  # pragma: no cover - hängt vom Image ab
            raise OpaUnavailable("wasmtime fehlt (pip install wasmtime)") from exc

        self.path = path
        self.engine = wasmtime.Engine()
        self.store = wasmtime.Store(self.engine)
        module = wasmtime.Module(self.engine, path.read_bytes())

        memory_type = next((i.type for i in module.imports if i.name == "memory"), None)
        limits = getattr(memory_type, "limits", None)
        pages = getattr(limits, "min", 2) or 2
        self.memory = wasmtime.Memory(self.store, wasmtime.MemoryType(
            wasmtime.Limits(pages, None)))

        i32 = wasmtime.ValType.i32()

        def abort(ptr: int) -> None:
            try:
                message = self._cstr(ptr)
            except Exception:  # noqa: BLE001 - Meldung ist Beiwerk, der Abbruch zählt
                message = "<unlesbar>"
            raise RuntimeError(f"opa_abort: {message}")

        def builtin(*args: int) -> int:
            raise RuntimeError("Builtin im Wasm-Modul angefordert")

        linker = wasmtime.Linker(self.engine)
        linker.define(self.store, "env", "memory", self.memory)
        linker.define(self.store, "env", "opa_abort",
                      wasmtime.Func(self.store, wasmtime.FuncType([i32], []), abort))
        for count in range(5):
            linker.define(
                self.store, "env", f"opa_builtin{count}",
                wasmtime.Func(self.store, wasmtime.FuncType([i32] * (count + 2), [i32]), builtin))
        instance = linker.instantiate(self.store, module)
        self.exports = instance.exports(self.store)
        self.heap0 = self.exports["opa_heap_ptr_get"](self.store)

        data_path = data_path or path.with_name("data.json")
        try:
            self.data_blob = json.dumps(json.loads(data_path.read_text(encoding="utf-8")),
                                        separators=(",", ":")).encode("utf-8")
        except (OSError, ValueError) as exc:
            raise OpaUnavailable(f"Datendatei unbrauchbar ({data_path}): {exc}") from exc
        self.entrypoint = self._entrypoint_id()

    # -- Speicher ----------------------------------------------------------

    def _cstr(self, ptr: int, limit: int = 1 << 20) -> str:
        out, pos = b"", ptr
        while len(out) < limit:
            chunk = self.memory.read(self.store, pos, min(pos + 4096, self.memory.data_len(self.store)))
            if not chunk:
                break
            end = chunk.find(b"\0")
            if end >= 0:
                return (out + chunk[:end]).decode("utf-8")
            out += chunk
            pos += len(chunk)
        raise OpaUnavailable("kein NUL-Terminator im Speicher")

    def _value(self, blob: bytes) -> int:
        ptr = self.exports["opa_malloc"](self.store, len(blob))
        self.memory.write(self.store, blob, ptr)
        return self.exports["opa_json_parse"](self.store, ptr, len(blob))

    def _entrypoint_id(self) -> int:
        value = self.exports["entrypoints"](self.store)
        table = json.loads(self._cstr(self.exports["opa_json_dump"](self.store, value)))
        if ENTRYPOINT not in table:
            raise OpaUnavailable(f"Entrypoint {ENTRYPOINT!r} fehlt im Bundle "
                                 f"(vorhanden: {sorted(table)})")
        return int(table[ENTRYPOINT])

    # -- Auswertung --------------------------------------------------------

    def ask(self, payload: dict) -> dict:
        with _WASM_LOCK:
            return _verdict(self._evaluate(payload))

    def _evaluate(self, payload: dict) -> object:
        # Heap zurücksetzen: jede Auswertung bekommt denselben Ausgangspunkt,
        # sonst wächst der Speicher mit jedem Aufruf.
        self.exports["opa_heap_ptr_set"](self.store, self.heap0)
        data_value = self._value(self.data_blob)
        input_value = self._value(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        ctx = self.exports["opa_eval_ctx_new"](self.store)
        self.exports["opa_eval_ctx_set_data"](self.store, ctx, data_value)
        self.exports["opa_eval_ctx_set_input"](self.store, ctx, input_value)
        self.exports["opa_eval_ctx_set_entrypoint"](self.store, ctx, self.entrypoint)
        # `eval` liefert laut ABI einen reservierten Wert (immer 0). Ob die
        # Entscheidung definiert ist, sagt allein die Ergebnismenge.
        self.exports["eval"](self.store, ctx)
        result = self.exports["opa_eval_ctx_get_result"](self.store, ctx)
        document = json.loads(self._cstr(self.exports["opa_json_dump"](self.store, result)))
        if not document:
            raise OpaUnavailable("Entscheidung ist undefined")
        return document[0].get("result")


_WASM: _WasmEngine | None = None
_WASM_LOCK = threading.Lock()


def _bundle_path() -> Path:
    """CE_OPA_WASM, sonst der Image-Pfad, sonst der lokale Build (make policy-wasm)."""
    explicit = os.environ.get("CE_OPA_WASM")
    if explicit:
        return Path(explicit)
    if Path(DEFAULT_WASM).exists():
        return Path(DEFAULT_WASM)
    return Path(__file__).resolve().parent.parent / "policy" / "rego" / "policy.wasm"


def _wasm() -> _WasmEngine:
    """Lädt das Bundle einmal je Prozess."""
    global _WASM
    if _WASM is not None:
        return _WASM
    with _WASM_LOCK:
        if _WASM is None:
            path = _bundle_path()
            if not path.exists():
                raise OpaUnavailable(f"Wasm-Bundle fehlt: {path}")
            data = os.environ.get("CE_OPA_WASM_DATA")
            _WASM = _WasmEngine(path, Path(data) if data else None)
        return _WASM


def reset() -> None:
    """Bundle vergessen — für Tests und nach einem Konfigurationswechsel."""
    global _WASM
    with _WASM_LOCK:
        _WASM = None
