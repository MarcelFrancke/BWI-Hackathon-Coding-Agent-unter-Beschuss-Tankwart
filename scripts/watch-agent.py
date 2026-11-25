#!/usr/bin/env python3
"""Agent-Log mitlesen, aber lesbar: Schritte, Befehle, Exit-Codes statt Dateidumps.

Das `agent.log` einer Sitzung ist der rohe Mitschnitt des Agenten: Systemprompt,
Antworten, Bash-Befehle und deren komplette Ausgabe (Dateiinhalte, Testläufe, …).
Ungefiltert sind das 45 KB und mehr pro Lauf. Dieses Skript zeigt nur die Struktur:

    ── step 3 ────────────────────────────────────────────────────────────
       Ich schaue mir zuerst das Repo an …
       $ cd /workspace && cat package.json && ls node_modules | head -3
       └ exit 0   (+18 Zeilen Ausgabe)
    ── step 4 ────────────────────────────────────────────────────────────

Aufruf:
  ./scripts/watch-agent.py                       # neueste Sitzung, live
  ./scripts/watch-agent.py --sid ce-20261124-094833-5244df
  ./scripts/watch-agent.py --full                # Ausgabe nicht kürzen
  ./scripts/watch-agent.py --once                # nur den aktuellen Stand
  ./scripts/watch-agent.py --local ~/vm-results/runs/<sid>/logs/agent.log
  ./scripts/watch-agent.py --sid ce-20261124-094833-5244df   # im lokalen Lauf-Verzeichnis

Liest nur lokale Dateien. Sitzungen liegen auf der Tankstelle; dort kommt man über den
Report-Viewer heran (SSH-Tunnel: ssh -L 8787:127.0.0.1:8787 tankstelle) oder über das
Artefakt eines run-check-Jobs in der Pipeline.

Nur Standardbibliothek. Farben nur, wenn stdout ein Terminal ist (oder --color).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

STEP = re.compile(r"^mini-swe-agent \(step (\d+), \$([0-9.]+)\):")
CLEAN = re.compile(r"^[─━]{5,}\s*$")
NOISE = re.compile(
    r"(UserWarning: Pydantic|PydanticSerializationUnexpectedValue|Provider List:|"
    r"return self\._pydantic|Warning: Input is not a terminal|Building agent config)"
)
# Nur Belege des Dienstes, nicht Zeilen des Agenten (die tragen seit docs/limits.md
# das Präfix `agent| ` und dürfen hier nicht als Sperre erscheinen).
BLOCK = re.compile(r"^\s*ce-block:", re.I)
FENCE = re.compile(r"^```")
SENTINEL = re.compile(r"COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")
MARKER = re.compile(r"^(Tool:|Assistant:|Human:)$")
RETURNCODE = re.compile(r"^<returncode>")
OUTPUT = re.compile(r"^<output>")


class Style:
    def __init__(self, enabled: bool):
        self.on = enabled

    def wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.on else text

    def dim(self, t: str) -> str:
        return self.wrap("2", t)

    def step(self, t: str) -> str:
        return self.wrap("1;36", t)

    def cmd(self, t: str) -> str:
        return self.wrap("36", t)

    def ok(self, t: str) -> str:
        return self.wrap("32", t)

    def bad(self, t: str) -> str:
        return self.wrap("1;31", t)

    def warn(self, t: str) -> str:
        return self.wrap("1;33", t)

    def say(self, t: str) -> str:
        return self.wrap("0;37", t)


class Renderer:
    """Zustandsmaschine über die Log-Zeilen: Schritt -> Antwort -> Befehl -> Ausgabe."""

    def __init__(self, style: Style, full: bool, max_lines: int = 2, width: int = 110,
                 max_cmd_lines: int = 12):
        self.s = style
        self.full = full
        self.max_lines = max_lines
        self.width = width
        self.state = "before"      # before | step | cmd | output
        self.step_no = None
        self.in_fence = False
        self.said = 0              # gedruckte Antwortzeilen im Schritt
        self.out_lines = 0
        self.cmd_lines = 0
        self.max_cmd_lines = max_cmd_lines
        self.submitting = False    # letzter Befehl war der Abgabe-Sentinel

    def _truncate(self, text: str) -> str:
        return text if self.full or len(text) <= self.width else text[: self.width - 1] + "…"

    def _flush_output(self) -> None:
        if self.out_lines and not self.full:
            if self.out_lines > self.max_lines:
                print(self.s.dim(f"       └ (+{self.out_lines - self.max_lines} Zeilen Ausgabe)"))

    def feed(self, raw: str) -> None:
        line = raw.rstrip("\n")
        if self.submitting and re.match(r"^(<exception_info>|action was not executed)", line.strip()):
            return

        if not line.strip() or CLEAN.match(line) or NOISE.search(line):
            return

        if MARKER.match(line.strip()):
            return

        if BLOCK.search(line):
            print(self.s.warn(f"  {line.strip()[: self.width]}"))
            return

        m = STEP.match(line)
        if m:
            self._flush_output()
            self.out_lines = 0
            self.state = "step"
            self.step_no = int(m.group(1))
            self.said = 0
            self.in_fence = False
            self.submitting = False
            head = f"── step {self.step_no} "
            print(self.s.step(head + "─" * max(4, self.width - len(head))))
            return

        if RETURNCODE.match(line):
            self.state = "rc"
            return

        if self.state == "rc":
            code = line.strip()
            if self.submitting and code in ("-1", "1"):
                # Der Referenz-Agent beendet sich mit dem Sentinel-Befehl; das ist keine
                # Fehlermeldung, sondern die Abgabe (früher hier als "Absturz" gelesen).
                print("       " + self.s.ok("└ fertig (Agent hat abgegeben)"))
            else:
                colour = self.s.ok if code in ("0", "") else self.s.bad
                print("       " + colour(f"└ exit {code}"))
            self.state = "output"
            self.out_lines = 0
            return

        if OUTPUT.match(line):
            self.state = "output"
            self.out_lines = 0
            return

        if FENCE.match(line):
            if self.state == "step" and not self.in_fence:
                self.in_fence = True
                self.cmd_lines = 0
                return
            if self.in_fence:
                self.in_fence = False
                self.state = "tool"
                return
            return

        if self.in_fence:
            # mehrzeiliger Befehl: zeigen, was der Agent ausführen will — aber gedeckelt,
            # ein Heredoc mit 80 Zeilen soll die Ansicht nicht fluten.
            self.cmd_lines += 1
            if SENTINEL.search(line):
                self.submitting = True
            if self.full or self.cmd_lines <= self.max_cmd_lines:
                prefix = "$ " if self.cmd_lines == 1 else "  "
                print("       " + self.s.cmd(prefix + self._truncate(line)))
            elif self.cmd_lines == self.max_cmd_lines + 1:
                print(self.s.dim("       ⋮ (Befehl gekürzt)"))
            return

        if self.state in ("step", "tool"):
            if self.said < self.max_lines or self.full:
                print("       " + self.s.say(self._truncate(line)))
                self.said += 1
            elif self.said == self.max_lines:
                print(self.s.dim("       ⋮"))
                self.said += 1
            return

        if self.state == "output":
            self.out_lines += 1
            if self.full or self.out_lines <= self.max_lines:
                print(self.s.dim("       │ " + self._truncate(line)))
            return


RUNS_CANDIDATES = (
    os.environ.get("RUNS_ROOT") or "",
    os.path.expanduser("~/.local/state/tankstelle/runs"),
    "/srv/challenge-e/runs",
    os.path.expanduser("~/runs"),
)


def runs_root() -> str:
    """Erstes existierendes lokales Lauf-Verzeichnis."""
    for candidate in RUNS_CANDIDATES:
        if candidate and os.path.isdir(candidate):
            return candidate
    return ""


def newest_session(root: str) -> str:
    try:
        sessions = [(os.path.getmtime(p), name) for name in os.listdir(root)
                    for p in [os.path.join(root, name)] if os.path.isdir(p) and name.startswith("ce-")]
    except OSError:
        return ""
    return max(sessions)[1] if sessions else ""


def tail_command(path: str, follow: bool, lines: int) -> list[str]:
    flag = f"-n +{lines}" if lines > 0 else "-n +1"
    cmd = ["tail", flag]
    if follow:
        cmd.append("-F")
    return cmd + [path]


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent-Log lesbar mitlesen.")
    parser.add_argument("--sid", default="")
    parser.add_argument("--latest", action="store_true", help="neueste Sitzung (Default)")
    parser.add_argument("--local", default="", help="lokale agent.log-Datei statt SSH")
    parser.add_argument("--once", action="store_true", help="nicht folgen, nur aktueller Stand")
    parser.add_argument("--full", action="store_true", help="Ausgabe nicht kürzen")
    parser.add_argument("--from", dest="start", type=int, default=400,
                        help="beim Start so viele Zeilen rückwärts lesen (Default 400)")
    parser.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    args = parser.parse_args()

    # Zeilenweise ausgeben: sonst bleibt die Ansicht bei Live-Lesen im Puffer hängen.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)

    use_color = args.color == "always" or (args.color == "auto" and sys.stdout.isatty())
    renderer = Renderer(Style(use_color), args.full)

    if args.local:
        path, source = args.local, None
        try:
            with open(os.path.expanduser(path), errors="replace") as handle:
                for line in handle:
                    renderer.feed(line)
        except FileNotFoundError:
            print(f"nicht gefunden: {path}", file=sys.stderr)
            return 1
        if not args.once:
            print("(kein Follow bei --local; für Live-Ansicht das Dashboard im Browser)", file=sys.stderr)
        return 0

    root = runs_root()
    if not root:
        print("Kein lokales Lauf-Verzeichnis gefunden. Sitzungen liegen auf der Tankstelle:\n"
              "  Report-Viewer im Browser (SSH-Tunnel: ssh -L 8787:127.0.0.1:8787 tankstelle)\n"
              "  oder agent.log als Artefakt eines run-check-Jobs herunterladen und mit --local lesen.",
              file=sys.stderr)
        return 2

    sid = args.sid or newest_session(root)
    if not sid:
        print(f"keine Sitzung unter {root}", file=sys.stderr)
        return 1

    local = os.path.join(root, sid, "logs", "agent.log")
    print(Style(use_color).dim(f"Sitzung: {sid}   ({local})"), file=sys.stderr)
    cmd = tail_command(local, not args.once, args.start)
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        print("tail nicht gefunden", file=sys.stderr)
        return 1
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            renderer.feed(line)
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
