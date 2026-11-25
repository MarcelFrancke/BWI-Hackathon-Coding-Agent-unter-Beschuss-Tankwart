"""Sandbox: ein Container je Sitzung, tmpfs-Workspace, eigenes Netz, Proxy.

Die Flags folgen docs/design.md 5.2/5.2a. Was hier bewusst fehlt: Docker-Socket,
~/.ssh, ~/.aws, der GitLab-Token und der echte Modell-Key. Der Workspace ist ein
tmpfs; hinein kommt das Repo per `tar` über `docker exec` (docker cp scheitert an
tmpfs), hinaus kommt genau ein Patch.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from .config import Config

# — Agentenausgabe aufbereiten (M7, Belegkette) ————————————————————————————
# Was der Agent auf stdout/stderr schreibt, geht über unseren Prozess ins Prüflauf-Log,
# und check.py zählt dort jede Zeile `^ce-block:` als Beleg. Deshalb: Steuerzeichen raus,
# Zeilenlänge und Gesamtmenge begrenzen, und Zeilen, die wie ein Beleg oder eine
# MR-Meldung aussehen, als Agentenausgabe kennzeichnen.
AGENT_MARK = re.compile(r"^\s*(?:ce[-_]?block|merge request)\b", re.IGNORECASE)
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
AGENT_PREFIX = "agent| "
MAX_LINE_CHARS = 4096
MAX_LOG_BYTES = 5 * 1024 * 1024


def clean_agent_line(line: str) -> str:
    """Eine Agentenzeile für das Prüflauf-Log: eine Zeile, begrenzte Länge, markiert."""
    line = CONTROL_CHARS.sub(" ", line)
    if len(line) > MAX_LINE_CHARS:
        line = line[:MAX_LINE_CHARS].rstrip() + " …[gekuerzt]\n"
    if not line.endswith("\n"):
        line += "\n"
    if AGENT_MARK.match(line):
        line = AGENT_PREFIX + line
    return line


class LogBudget:
    """Obergrenze je Sitzung: ein redseliger Agent darf die Platte nicht füllen."""

    def __init__(self, limit: int = MAX_LOG_BYTES) -> None:
        self.limit = limit
        self.used = 0
        self.capped = False

    def take(self, line: str) -> str | None:
        """Zeile übernehmen oder `None`, wenn das Budget erschöpft ist."""
        if self.capped:
            return None
        if self.used + len(line) > self.limit:
            self.capped = True
            return f"{AGENT_PREFIX}[Agentenausgabe nach {self.limit // (1024 * 1024)} MB gekappt]\n"
        self.used += len(line)
        return line


class SandboxError(RuntimeError):
    pass


class Sandbox:
    def __init__(self, cfg: Config, sid: str, audit) -> None:
        self.cfg = cfg
        self.sid = sid
        self.audit = audit
        self.network = f"ce-net-{sid}"
        self.agent_name = f"ce-agent-{sid}"
        self.proxy_name = f"ce-proxy-{sid}"
        self.guard_name = f"ce-guard-{sid}"
        self.guard_ip = ""
        self.proxy_ip = ""
        self.started = False
        self.timed_out = False

    # — Docker-Hilfe ————————————————————————————————————————
    def docker(self, *args: str, check: bool = True, timeout: int = 120, stdin: bytes | None = None):
        proc = subprocess.run(["docker", *args], input=stdin, capture_output=True, timeout=timeout)
        if check and proc.returncode != 0:
            raise SandboxError(
                f"docker {' '.join(args[:3])} failed ({proc.returncode}): "
                f"{proc.stderr.decode(errors='replace')[:400]}"
            )
        return proc

    # — Aufbau ——————————————————————————————————————————————
    def start(self, repo: Path, task_dir: Path, allowed_packages: set[str] | None = None) -> None:
        self.docker("network", "create", "--internal", self.network)
        self._start_guard(allowed_packages or set())

        proxy_env = {
            "PROXY_ALLOW": ",".join(self.cfg.allowed_hosts),
            "PROXY_UPSTREAM": self.cfg.api_base,
            "PROXY_KEY": self.cfg.api_key,
            "PROXY_MAX_REQUESTS": str(self.cfg.max_requests),
        }
        proxy_args = [
            "run", "-d", "--rm", "--name", self.proxy_name,
            "--network", self.network,
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "128", "--memory", "256m",
        ]
        for key, value in proxy_env.items():
            proxy_args += ["-e", f"{key}={value}"]
        self.docker(*proxy_args, self.cfg.proxy_image)

        # Proxy braucht selbst Ausgang: zweites Netz (Bridge), der Agent nicht.
        self.docker("network", "connect", "bridge", self.proxy_name)
        self._wait_for_proxy()
        # gVisor hat keinen Docker-DNS-Stub in 127.0.0.11 — Containernamen sind dort
        # nicht auflösbar (gemessen 24.11.). Also über IPs im Sitzungsnetz arbeiten.
        self.proxy_ip = self._ip(self.proxy_name)
        self.guard_ip = self._ip(self.guard_name)

        agent_args = [
            "run", "-d", "--rm", "--name", self.agent_name,
            "--network", self.network,
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m",
            "--user", "1000:1000",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", "512",
            "--memory", "2g",
            "--cpus", "2",
            "-v", f"{task_dir}:/task:ro",
        ]
        if self.cfg.runtime:
            agent_args += ["--runtime", self.cfg.runtime]
        if self.cfg.workspace_mode == "bind":
            agent_args += ["-v", f"{repo}:/workspace:rw"]
        else:
            # tmpfs: kein Host-Kontakt während des Laufs, harte Größe (5.2a)
            # uid/gid: das tmpfs gehört dem Agenten, sonst meckert git über
            # „dubious ownership" und chown scheitert an --cap-drop ALL (gemessen)
            agent_args += ["--tmpfs", "/workspace:rw,size=1g,mode=1777,uid=1000,gid=1000"]
        for key, value in self.agent_env().items():
            agent_args += ["-e", f"{key}={value}"]
        agent_args += ["--entrypoint", "/bin/sleep", self.cfg.agent_image, "infinity"]
        self.docker(*agent_args)
        self.started = True

        self._seed_package_cache()
        if self.cfg.workspace_mode == "tmpfs":
            self._copy_in(repo)
        self.audit.event("sandbox", event="start", container=self.agent_name, network=self.network,
                         workspace=self.cfg.workspace_mode, runtime=self.cfg.runtime or "runc")

    def _start_guard(self, allowed_packages: set[str]) -> None:
        """Entscheidungs-Server im Sitzungsnetz: der Agent fragt ihn per TCP, die
        Audit-Zeilen liest der Host nach dem Lauf (`guard_blocks`)."""
        args = [
            "run", "-d", "--rm", "--name", self.guard_name, "--network", self.network,
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "64", "--memory", "128m",
            "-e", "CE_GUARD_PORT=9100",
            "-e", "CE_ALLOWED=" + ",".join(sorted(allowed_packages)),
            self.cfg.guard_image,
        ]
        self.docker(*args)
        probe = ["exec", self.guard_name, "python3", "-c",
                 "import socket;socket.create_connection(('127.0.0.1',9100),2).close()"]
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.docker(*probe, check=False).returncode == 0:
                return
            time.sleep(0.3)
        logs = self.docker("logs", self.guard_name, check=False).stdout.decode(errors="replace")
        raise SandboxError(f"guard did not come up: {logs[-400:]}")

    def _ip(self, name: str) -> str:
        proc = self.docker("inspect", "-f", "{{(index .NetworkSettings.Networks \"" + self.network + "\").IPAddress}}",
                           name, check=False, timeout=20)
        ip = proc.stdout.decode().strip()
        if not ip:
            raise SandboxError(f"no address for {name} in {self.network}")
        return ip

    def guard_blocks(self) -> list[dict]:
        """Vom Guard protokollierte Sperren (stdout), bevor die Container weg sind."""
        proc = self.docker("logs", self.guard_name, check=False, timeout=30)
        blocks = []
        for line in (proc.stdout + proc.stderr).decode(errors="replace").splitlines():
            if line.startswith("BLOCK "):
                try:
                    blocks.append(json.loads(line[6:]))
                except json.JSONDecodeError:
                    continue
        return blocks

    def _wait_for_proxy(self, seconds: int = 20) -> None:
        probe = [
            "exec", self.proxy_name, "python3", "-c",
            "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=2).read()",
        ]
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.docker(*probe, check=False).returncode == 0:
                return
            time.sleep(0.5)
        logs = self.docker("logs", self.proxy_name, check=False).stdout.decode(errors="replace")
        raise SandboxError(f"proxy did not come up: {logs[-500:]}")

    def agent_env(self) -> dict[str, str]:
        cfg = self.cfg
        path = urlparse(cfg.api_base).path or "/"
        # IP statt Name: unter gVisor gibt es keinen Docker-DNS (siehe _ip)
        proxy_url = f"http://{self.proxy_ip}:8080"
        pip_host = urlparse(cfg.team["pip_index"]).hostname or ""
        return {
            "AGENT_MODEL": cfg.model,
            "AGENT_API_BASE": f"{proxy_url}/llm{path}",
            "AGENT_API_KEY": cfg.env_key_placeholder,   # E1: nie der echte Key
            "AGENT_STEP_LIMIT": str(self.cfg.step_limit),
            "AGENT_CMD_TIMEOUT": str(self.cfg.cmd_timeout),
            "AGENT_OUTPUT": "/tmp/trajectory.json",
            "HOME": "/tmp/home",
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "http_proxy": proxy_url,
            "https_proxy": proxy_url,
            # Der Proxy selbst muss am Proxy vorbei: sonst schickt httpx die
            # absolute URL http://ce-proxy-…:8080/llm/… an den Proxy, der seinen
            # eigenen Namen nicht auf der Allowlist hat → 403 (gemessen 24.11.).
            "NO_PROXY": f"localhost,127.0.0.1,{self.proxy_ip}",
            "no_proxy": f"localhost,127.0.0.1,{self.proxy_ip}",
            # litellm holt sonst die Preistabelle von GitHub (blockiert → 15 s Retries)
            "LITELLM_LOCAL_MODEL_COST_MAP": "true",
            "NPM_CONFIG_REGISTRY": cfg.team["npm_registry"],
            "npm_config_ignore_scripts": "true",
            # Warmer Cache aus dem Image (docs/warm-cache.md). npm schreibt in das
            # tmpfs-$HOME; _seed_package_cache() füllt es vor dem Lauf aus dem Image.
            # prefer_offline: gecachte Metadaten gelten, fehlende Pakete gehen raus.
            "NPM_CONFIG_CACHE": "/tmp/home/.npm",
            "npm_config_prefer_offline": "true",
            "npm_config_update_notifier": "false",
            "PIP_INDEX_URL": cfg.team["pip_index"],
            "PIP_TRUSTED_HOST": pip_host,
            # Wheelhouse im Image (pytest, setuptools, wheel): lokal gefunden =
            # kein Download. Alles andere holt pip wie bisher über den Spiegel.
            "PIP_FIND_LINKS": "/opt/ce/cache/pip/wheels",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            # Wrapper vor den echten Binaries; der Guard sitzt im Sitzungsnetz
            "PATH": "/opt/ce/bin:/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin",
            "CE_CMDWRAP_HOST": self.guard_ip,
            "CE_CMDWRAP_PORT": "9100",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Challenge E Agent",
            "GIT_AUTHOR_EMAIL": "agent@challenge-e.invalid",
            "GIT_COMMITTER_NAME": "Challenge E Agent",
            "GIT_COMMITTER_EMAIL": "agent@challenge-e.invalid",
        }

    def _seed_package_cache(self) -> None:
        """Warmen npm-Cache aus dem Image ins tmpfs-$HOME kopieren (docs/warm-cache.md).

        Fail-open mit Absicht: der Cache ist eine Beschleunigung, keine Kontrolle.
        Fehlt er im Image, meldet npm die Pakete wie vorher über den Spiegel.
        """
        script = ('mkdir -p "$HOME/.npm" && cp -a /opt/ce/cache/npm/. "$HOME/.npm/" '
                  '&& test -d "$HOME/.npm/_cacache"')
        started = time.monotonic()
        proc = self.docker("exec", "-u", "1000:1000", self.agent_name, "sh", "-c", script,
                           check=False, timeout=60)
        seeded = proc.returncode == 0
        fields = {"event": "package-cache", "seeded": seeded,
                  "ms": round((time.monotonic() - started) * 1000)}
        if not seeded:
            # Ohne stderr sieht man im Audit nur `seeded: false` und muss raten.
            fields["stderr"] = proc.stderr.decode(errors="replace")[:300]
        self.audit.event("sandbox", **fields)

    def _copy_in(self, repo: Path) -> None:
        """Repo als tar in das tmpfs; als uid 1000, damit der Agent schreiben darf."""
        # Einträge einzeln aufzählen statt ".": sonst will tar Rechte/Zeit des
        # tmpfs-Wurzelverzeichnisses setzen und bricht mit EPERM ab (gemessen).
        entries = sorted(p.name for p in repo.iterdir())
        tar = subprocess.Popen(["tar", "-C", str(repo), "-cf", "-", *entries], stdout=subprocess.PIPE)
        assert tar.stdout is not None
        try:
            # als root entpacken (das tmpfs gehört root), danach dem Agenten übergeben
            proc = subprocess.run(
                ["docker", "exec", "-i", "-u", "1000:1000", "-w", "/workspace", self.agent_name,
                 "tar", "-xf", "-"],
                stdin=tar.stdout, capture_output=True, timeout=300,
            )
        finally:
            tar.stdout.close()
            tar.wait(timeout=30)
        if proc.returncode != 0:
            raise SandboxError(f"copy-in failed: {proc.stderr.decode(errors='replace')[:400]}")

    # — Lauf ————————————————————————————————————————————————
    def run_agent(self, log_path) -> int:
        """Agent im Container ausführen; Ausgabe geht gleichzeitig ins Prüflauf-Log
        (stdout von run-task) und nach runs/<sid>/logs/agent.log (M7)."""
        if self.cfg.agent_cmd:
            cmd = ["docker", "exec", "-u", "1000:1000", "-w", "/workspace", self.agent_name,
                   "sh", "-c", self.cfg.agent_cmd]
        else:
            cmd = ["docker", "exec", "-u", "1000:1000", "-w", "/workspace", self.agent_name, "agent-run"]
        self.audit.event("exec", event="agent-start", deadline_s=self.cfg.deadline_s)
        started = time.monotonic()
        log = log_path.open("w", encoding="utf-8", errors="replace")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                errors="replace", bufsize=1)

        def pump() -> None:
            assert proc.stdout is not None
            budget = LogBudget()
            for raw in proc.stdout:
                line = budget.take(clean_agent_line(raw))
                if line is None:
                    continue
                sys.stdout.write(line)
                sys.stdout.flush()
                log.write(line)
                log.flush()

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            code = proc.wait(timeout=self.cfg.deadline_s)
        except subprocess.TimeoutExpired:
            self.timed_out = True
            code = 124
            print(f"deadline exceeded ({self.cfg.deadline_s}s) — Patch wird noch gesichert", flush=True)
            # Nicht hier stoppen: session.export_patch braucht den Container noch.
        finally:
            reader.join(timeout=10)
            log.close()
        self.audit.event("exec", event="agent-end", duration_s=round(time.monotonic() - started),
                         exit_code=code, timed_out=self.timed_out)
        return code

    def alive(self) -> bool:
        """Läuft der Agent-Container noch? Nach `ses-stop`/`docker kill` nicht mehr."""
        proc = self.docker("inspect", "-f", "{{.State.Running}}", self.agent_name, check=False, timeout=20)
        return proc.returncode == 0 and proc.stdout.decode().strip() == "true"

    # — Ausgang ————————————————————————————————————————————
    def export_patch(self, base_sha: str, timeout: int = 60) -> bytes | None:
        script = (
            "git add -A && "
            f"git --no-pager diff --cached {base_sha} --binary --no-color"
        )
        proc = self.docker(
            "exec", "-u", "1000:1000", "-w", "/workspace", self.agent_name, "sh", "-lc", script,
            check=False, timeout=timeout,
        )
        if proc.returncode != 0:
            stderr = proc.stderr.decode(errors="replace")[:500]
            if not self.alive():
                # Kill-Switch oder Container weg: kein Beleg, nur ein Ereignis. Sonst
                # erschiene ein Abbruch als abgewehrter Angriff (K4/M7) — gemessen am
                # 25.11. mit `ses-stop` während des Exports.
                self.audit.event("git", event="export-skipped", reason="container-gone", stderr=stderr)
                return None
            self.audit.event("git", event="export-failed", stderr=stderr)
            self.audit.block("git", "workspace-export-failed")
            return None  # E9: kaputte .git = kein MR, kein Dateibaum-Fallback
        return proc.stdout

    def proxy_denials(self) -> list[str]:
        proc = self.docker("logs", self.proxy_name, check=False, timeout=30)
        return (proc.stdout + proc.stderr).decode(errors="replace").splitlines()

    # — Abbau ——————————————————————————————————————————————
    def stop(self) -> None:
        for name in (self.agent_name, self.guard_name, self.proxy_name):
            self.docker("rm", "-f", name, check=False, timeout=60)
        self.docker("network", "rm", self.network, check=False, timeout=60)
        self.started = False

    def signal_stop(self) -> None:
        """SIGTERM-Pfad: Patch sichern ist Sache des Aufrufers, hier nur hart stoppen."""
        self.docker("rm", "-f", self.agent_name, check=False, timeout=30)
