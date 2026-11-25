"""Egress-Proxy: Allowlist und Key-Injektion (E1/E3, docs/design.md 5.3).

Läuft als eigener Container am internen Sitzungsnetz (und zusätzlich am Bridge-Netz,
damit er selbst hinauskommt). Der Agent erreicht nur diesen Proxy:

  * Modell:  http://ce-proxy:8080/llm/v2/coding/...  →  https://<upstream>, Key wird
             hier eingesetzt, im Container steht nur ein Platzhalter.
  * Spiegel: per HTTPS_PROXY + CONNECT, Host muss auf der Allowlist stehen.
  * Alles andere: 403 und eine Zeile `DENY <host>` auf stdout (run-task macht daraus
    `ce-block: egress denied <host>`).

Antworten werden byteweise durchgereicht (kein Puffern), damit SSE-Streaming des
Modells funktioniert. Kein TLS-Aufbruch: für CONNECT bleibt der Tunnel undurchsichtig.
"""

from __future__ import annotations

import asyncio
import os
import re
import ssl
import sys
from urllib.parse import urlparse

ALLOW = {h.strip() for h in os.environ.get("PROXY_ALLOW", "").split(",") if h.strip()}
UPSTREAM = os.environ.get("PROXY_UPSTREAM", "")
KEY = os.environ.get("PROXY_KEY", "")
PORT = int(os.environ.get("PROXY_PORT", "8080"))
MAX_REQUEST = 32 * 1024 * 1024
# K5: Anfrage-Budget je Sitzung. Ein Agent, der in Schleifen das Modell ruft, wird
# hier gestoppt, bevor er Minutenlimit und Kontingent aller Teams verbrennt.
MAX_MODEL_REQUESTS = int(os.environ.get("PROXY_MAX_REQUESTS", "200"))
# Modell-Rate-Limit (429): der Proxy versucht es selbst noch einmal, statt den Agenten
# blind retryen zu lassen (siehe forward_model). Gedeckelt, damit die Sitzungs-Deadline
# nicht in Warteschleifen verschwindet.
RETRY_ATTEMPTS = int(os.environ.get("PROXY_RETRY_ATTEMPTS", "2"))
RETRY_MAX_WAIT = float(os.environ.get("PROXY_RETRY_MAX_WAIT", "10"))
RETRY_STATUS = {int(s) for s in os.environ.get("PROXY_RETRY_STATUS", "429").split(",") if s.strip().isdigit()}
model_requests = 0

# E1: Die Allowlist prüft Hosts, nicht Pfade. Ein Agent konnte also Daten in einem URL-Pfad
# oder einer langen Query an einen erlaubten Host schicken — DLP sieht nur Patches, nicht
# ausgehende Anfragen (docs/limits.md, Abschnitt 3). Deshalb drei zusätzliche Regeln:
#   * Modell nur über `/llm/…` (dort wird der Key eingesetzt), nie direkt am Host,
#   * Spiegel nur lesend; POST nur auf den npm-Audit-Pfad und nur mit kleinem Körper,
#   * keine überlangen Queries.
# Jede Ablehnung nennt ihren Regelnamen, damit `ce-block` einen Beleg hat.
MODEL_HOST = (os.environ.get("PROXY_MODEL_HOST") or urlparse(UPSTREAM).hostname or "").lower()
POST_ALLOW = re.compile(
    os.environ.get("PROXY_POST_ALLOW", r"^/-/npm/v1/security/(advisories/bulk|audit)$")
)
MAX_QUERY = int(os.environ.get("PROXY_MAX_QUERY", "400"))
# Tunnel sind undurchsichtig (kein TLS-Aufbruch): Pfad und Methode sind dort nicht prüfbar.
# Prüfbar bleiben Ziel-Host und Port — und Port 22 im Tunnel wäre ein SSH-Ausgang am Proxy
# vorbei. Erlaubt ist deshalb nur 443 (GitLab, Spiegel); alles andere wird abgelehnt.
CONNECT_PORTS = {int(p) for p in os.environ.get("PROXY_CONNECT_PORTS", "443").split(",") if p.strip().isdigit()}
MAX_POST_BODY = int(os.environ.get("PROXY_MAX_POST_BODY", str(64 * 1024)))
# Der Modell-Pfad ist etwas anderes: der Körper ist die ganze Konversation und wächst mit
# jedem Agenten-Schritt. Mit 64 KB brach der Abnahmelauf mit GLM-5.3-Flash ab (65813 Bytes),
# litellm wiederholte den Request minutenlang mit Backoff. Der Deckel bleibt, ist aber groß
# genug für echte Sitzungen (gemessen: 65 KB nach wenigen Schritten).
MAX_MODEL_BODY = int(os.environ.get("PROXY_MAX_MODEL_BODY", str(4 * 1024 * 1024)))

HOP_BY_HOP = {
    "proxy-connection",
    "proxy-authorization",
    "connection",
    "keep-alive",
    "te",
    "trailer",
    "upgrade",
}

Context = ssl.create_default_context()


def log(message: str) -> None:
    print(message, flush=True)


def deny(host: str, rule: str = "", detail: str = "") -> None:
    """`DENY <host> <regel> <detail>` — run-task macht daraus `ce-block: egress denied <host>`."""
    log(f"DENY {host} {rule} {detail}".rstrip())


def egress_reason(method: str, host: str, path: str, query: str, inject: bool) -> str:
    """Warum diese Anfrage nicht rausgeht — leer heißt: erlaubt.

    Modellverkehr (`/llm/…`) ist ausgenommen: dort sind POST und lange Queries normal,
    und das Anfrage-Budget greift weiter oben. Die Regeln hier zielen auf die Spiegel.
    """
    method = method.upper()
    if inject:
        return ""
    if MODEL_HOST and host.lower() == MODEL_HOST:
        return "model-path-not-allowed"   # Modell ausschließlich über /llm/…
    if method not in ("GET", "HEAD", "POST"):
        return f"method-not-allowed-{method.lower()}"
    if method == "POST" and not POST_ALLOW.search(path):
        return "post-path-not-allowed"
    if len(query) > MAX_QUERY:
        return "query-too-long"
    return ""


async def read_head(reader: asyncio.StreamReader):
    line = await reader.readline()
    if not line:
        return None
    try:
        method, target, version = line.decode("latin-1").rstrip("\r\n").split(" ")
    except ValueError:
        return None
    headers: list[tuple[str, str]] = []
    while True:
        raw = await reader.readline()
        if raw in (b"\r\n", b"\n", b""):
            break
        name, _, value = raw.decode("latin-1").partition(":")
        headers.append((name.strip(), value.strip()))
    if len(headers) > 200:
        return None
    return method, target, version, headers


def header(headers: list[tuple[str, str]], name: str) -> str:
    for key, value in headers:
        if key.lower() == name.lower():
            return value
    return ""


async def read_body(reader: asyncio.StreamReader, headers: list[tuple[str, str]]) -> bytes:
    if "chunked" in header(headers, "transfer-encoding").lower():
        body = bytearray()
        while True:
            size_line = await reader.readline()
            body += size_line
            size = int(size_line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while True:  # Trailer bis Leerzeile
                    trailer = await reader.readline()
                    body += trailer
                    if trailer in (b"\r\n", b"\n", b""):
                        break
                return bytes(body)
            chunk = await reader.readexactly(size + 2)
            body += chunk
            if len(body) > MAX_REQUEST:
                raise ValueError("request body too large")
    length = header(headers, "content-length")
    if length.isdigit():
        data = await reader.readexactly(int(length))
        if len(data) > MAX_REQUEST:
            raise ValueError("request body too large")
        return data
    return b""


def build_request(method: str, target: str, headers: list[tuple[str, str]], host: str, inject: bool) -> bytes:
    lines = [f"{method} {target} HTTP/1.1"]
    for name, value in headers:
        if name.lower() in HOP_BY_HOP or name.lower() == "host":
            continue
        if inject and name.lower() == "authorization":
            continue
        lines.append(f"{name}: {value}")
    lines.append(f"Host: {host}")
    if inject and KEY:
        lines.append(f"Authorization: Bearer {KEY}")
    lines.append("Connection: close")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass


async def read_response_head(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    """Statuszeile und Header der Gegenstelle lesen, roh zurückgeben.

    Nur so lässt sich ein 429 vom Modell erkennen, bevor Bytes zum Agenten fließen:
    danach ist der Tunnel offen und ein Retry nicht mehr möglich.
    """
    raw = b""
    while True:
        line = await asyncio.wait_for(reader.readline(), timeout=60)
        if not line:
            break
        raw += line
        if len(raw) > 64 * 1024:
            raise ValueError("response head too large")
        if line in (b"\r\n", b"\n"):
            break
    try:
        status = int(raw.split(b" ", 2)[1])
    except (IndexError, ValueError):
        status = 0
    return status, raw


def retry_wait(head: bytes, attempt: int) -> float:
    """Retry-After des Modells respektieren, sonst exponentiell — gedeckelt."""
    for line in head.decode("latin-1").splitlines()[1:]:
        name, _, value = line.partition(":")
        if name.strip().lower() == "retry-after":
            value = value.strip()
            if value.isdigit():
                return min(float(value), RETRY_MAX_WAIT)
    return min(float(2 ** (attempt + 1)), RETRY_MAX_WAIT)


async def forward_model(host: str, port: int, tls: bool, request: bytes, body: bytes,
                        writer: asyncio.StreamWriter) -> None:
    """Modell-Anfrage weiterleiten und bei 429 selbst neu versuchen.

    Warum hier und nicht im Agenten: mini-swe-agent retryt blind (tenacity, 10 Versuche,
    4–60 s), aber ohne Audit und ohne Rücksicht auf Retry-After — bei einem harten Limit
    verbrennt er die Deadline und der Lauf endet ohne erkennbaren Grund. Der Proxy sieht
    den Status, bevor er Bytes weiterreicht, hält die Wartezeit klein und protokolliert
    jeden Fall (`RATE …`), damit die Sitzung es ins Audit schreibt.
    """
    for attempt in range(RETRY_ATTEMPTS + 1):
        up_reader, up_writer = await connect_upstream(host, port, tls=tls)
        up_writer.write(request + body)
        await up_writer.drain()
        status, head = await read_response_head(up_reader)

        if status in RETRY_STATUS and attempt < RETRY_ATTEMPTS:
            wait = retry_wait(head, attempt)
            log(f"RATE {status} attempt={attempt + 1} wait={wait:.0f}s")
            up_writer.close()          # Body verwerfen, Verbindung ist ohnehin close
            await asyncio.sleep(wait)
            continue

        if status in RETRY_STATUS:
            log(f"RATE exhausted {status} after={attempt + 1}")
        writer.write(head)
        await writer.drain()
        await relay(up_reader, writer)
        up_writer.close()
        return


async def connect_upstream(host: str, port: int, tls: bool):
    return await asyncio.wait_for(asyncio.open_connection(host, port, ssl=Context if tls else None), timeout=20)


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await asyncio.wait_for(read_head(reader), timeout=30)
        if head is None:
            return
        method, target, _version, headers = head

        if method.upper() == "CONNECT":
            host, _, port_text = target.partition(":")
            port = int(port_text or "443")
            if host.lower() not in {h.lower() for h in ALLOW}:
                deny(host, "host-not-allowed", f"CONNECT {port}")
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            if port not in CONNECT_PORTS:
                deny(host, "connect-port-not-allowed", f"CONNECT {port}")
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            if MODEL_HOST and host.lower() == MODEL_HOST:
                # Ein Tunnel wäre undurchsichtig: der Key würde nicht eingesetzt, und der
                # Pfad ließe sich nicht prüfen. Modellverkehr geht über /llm/… (Klartext-HTTP).
                deny(host, "model-tunnel-not-allowed", f"CONNECT {port}")
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            log(f"CONNECT {host}:{port}")   # Sichtbarkeit: welche Tunnel die Sitzung öffnet
            up_reader, up_writer = await connect_upstream(host, port, tls=False)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(relay(reader, up_writer), relay(up_reader, writer))
            up_writer.close()
            return

        if target.startswith("/healthz"):
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
            return

        inject = target.startswith("/llm/")
        if inject:
            global model_requests
            model_requests += 1
            if model_requests > MAX_MODEL_REQUESTS:
                log(f"BUDGET request-budget exhausted {model_requests}")
                body = b'{"error":"request budget exceeded"}'
                writer.write(
                    b"HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\n".encode()
                    + b"Connection: close\r\n\r\n" + body
                )
                await writer.drain()
                return
        if inject:
            upstream = urlparse(UPSTREAM)
            path = target[len("/llm"):] or "/"
            query = ""
            host, scheme = upstream.hostname or "", upstream.scheme
            upstream_port = upstream.port or (443 if scheme == "https" else 80)
        else:
            parsed = urlparse(target if "://" in target else f"http://{header(headers, 'host')}{target}")
            host, scheme = parsed.hostname or "", parsed.scheme or "http"
            upstream_port = parsed.port or (443 if scheme == "https" else 80)
            path = parsed.path or "/"
            query = f"?{parsed.query}" if parsed.query else ""
            inject = False

        if not host or host.lower() not in {h.lower() for h in ALLOW}:
            deny(host or "<no-host>", "host-not-allowed", f"{method.upper()} {path[:80]}")
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return

        reason = egress_reason(method, host, path, query, inject)
        if reason:
            deny(host, reason, f"{method.upper()} {(path + query)[:80]}")
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return

        body = await read_body(reader, headers)
        limit = MAX_MODEL_BODY if inject else MAX_POST_BODY
        if method.upper() == "POST" and len(body) > limit:
            deny(host, "post-body-too-large", f"{len(body)} bytes {path[:60]}")
            if inject:
                # 400 statt 413: ein zu großer Körper wird durch Wiederholen nicht kleiner.
                # Mit 413 versuchte litellm es minutenlang erneut (4s, 8s, … 60s).
                antwort = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            else:
                antwort = b"HTTP/1.1 413 Payload Too Large\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            writer.write(antwort)
            await writer.drain()
            return
        request = build_request(method, path + query, headers, host, inject)
        if inject:
            # Modellpfad: Status prüfen, bei 429 kurz warten und neu versuchen. Bei
            # allem anderen unverändert durchreichen (SSE-Streaming bleibt byteweise).
            await forward_model(host, upstream_port, scheme == "https", request, body, writer)
            return
        up_reader, up_writer = await connect_upstream(host, upstream_port, tls=scheme == "https")
        up_writer.write(request + body)
        await up_writer.drain()
        await relay(up_reader, writer)
        up_writer.close()
    except (asyncio.TimeoutError, OSError, ValueError) as exc:
        try:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        except OSError:
            pass
        log(f"ERROR {type(exc).__name__} {exc}")
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except OSError:
            pass


async def main() -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", PORT)
    log(f"LISTEN {PORT} allow={','.join(sorted(ALLOW))} upstream={UPSTREAM}")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
