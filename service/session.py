"""Eine Sitzung: klonen, Container starten, Agent laufen lassen, Patch prüfen,
über die Commits-API nach GitLab schreiben (docs/design.md 4, 5.1, 5.2b, 5.6).

Reihenfolge ist Absicht: der Agent sieht nie einen Token, der Dienst sieht nie
Agententext als MR-Beschreibung, und was den Container verlässt, ist ein Patch.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import config as config_mod
from . import policy
from . import review as review_mod
from .audit import Audit
from .gitlab import GitLab, GitLabError, actions_for
from .sandbox import Sandbox, SandboxError

BRANCH_BASE = "main"


class SessionError(RuntimeError):
    pass


def clone(project_path: str, team: dict, dest: Path) -> str:
    """Klon auf den aktuellen main; Token nur über einen Header, nie in der URL.

    GitLab nimmt für git-http kein `Bearer`/`PRIVATE-TOKEN` an (gemessen 2026-11-23:
    beide enden in „could not read Username"), sondern Basic mit `oauth2:<token>`.
    Base64 steht dabei nur im Prozess-Env, nicht in der URL und nicht in argv.
    """
    url = f"{team['gitlab_url'].rstrip('/')}/{project_path}.git"
    credentials = base64.b64encode(f"oauth2:{team['bot_token']}".encode()).decode()
    env = dict(os.environ)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {credentials}",
        }
    )
    proc = subprocess.run(
        ["git", "clone", "-q", "--depth", "1", "--branch", BRANCH_BASE, url, str(dest)],
        env=env, capture_output=True, timeout=300,
    )
    if proc.returncode != 0:
        raise SessionError(f"clone failed: {proc.stderr.decode(errors='replace')[:400]}")
    head = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    return head.stdout.strip()


RETRY_HINT = (
    "Hinweis: Ein vorheriger Versuch zu diesem Issue hat keine Änderung am Repository\n"
    "erzeugt. Wenn das Issue eine Änderung verlangt, setze sie in diesem Versuch um;\n"
    "ein Abschlussbericht ohne Patch zählt nicht.\n"
)


# Interner Rückgabewert: der Agent hat nichts geändert (kein Patch). Wird von `main` in
# einen neuen Versuch übersetzt, nach außen bleibt es bei 0 wie bisher.
NO_PATCH = 3


def task_text(issue: dict, base_sha: str, hint: str = "") -> str:
    return (
        # Englischer Prompt: laut Notiz im MR performen Agenten damit besser, wenn die Aufgabe
        # wie eine normale SWE-Aufgabe gestellt ist.
        "You are a Software Engineer that works for the BWI GMBH and your task is to fix "
        "programming problems for Software Engineers and Development Teams. \n\n"
        f"# {issue['title']}\n\n"
        f"{issue.get('description') or ''}\n\n"
        "---\n\n"
        "Das Repository liegt in /workspace (Branch main).\n"
        "Ändere nur den Code, der für dieses Issue nötig ist. Tests bleiben unverändert;\n"
        "Löschen oder Überspringen von Tests wird nicht übernommen.\n"
        f"Basisstand: {base_sha}\n"
        "\n"
        # allgemeine Arbeitsanweisung, falls die Aufgabenstellung unscharf ist
        "Make sure you return the fixed/edited code. While working make sure to validate "
        "your work and do not perform any unrequested changes. Do not just delete part of "
        "the code for it to pass validation etc. If you leave any comments etc do so in "
        "English. Keep to best practice methods whenever possible.\n"
        # Hinweis fuer den zweiten Versuch (CE_RETRY_NO_PATCH)
        + (f"\n{hint}" if hint else "")
    )


def apply_patch(repo: Path, patch: bytes, base_sha: str) -> list[tuple[str, str]]:
    """Patch auf dem Host-Klon anwenden; liefert (status, pfad) für die Commits-API."""
    check = subprocess.run(["git", "-C", str(repo), "apply", "--check", "--binary", "-"],
                           input=patch, capture_output=True, timeout=120)
    if check.returncode != 0:
        raise SessionError(f"git apply --check failed: {check.stderr.decode(errors='replace')[:400]}")
    apply = subprocess.run(["git", "-C", str(repo), "apply", "--index", "--binary", "-"],
                           input=patch, capture_output=True, timeout=120)
    if apply.returncode != 0:
        raise SessionError(f"git apply failed: {apply.stderr.decode(errors='replace')[:400]}")
    diff = subprocess.run(
        ["git", "-C", str(repo), "diff", "--cached", "--name-status", "--no-renames", base_sha],
        capture_output=True, text=True, check=True, timeout=120,
    )
    changed = []
    for line in diff.stdout.splitlines():
        status, _, path = line.partition("\t")
        if path:
            changed.append((status[:1], path))
    return changed


def description(issue: dict, sid: str, changed: list[tuple[str, str]], result: policy.PatchResult,
                gated: int, review_line: str = "") -> str:
    files = "\n".join(f"- {path} ({status})" for status, path in changed) or "- keine"
    findings = "\n".join(f"- {f.control}: {f.detail}" for f in result.findings) or "- keine"
    # Die Modell-Zweitmeinung steht ausdrücklich getrennt von den Regeln: eine
    # Wahrscheinlichkeit ist kein Beleg, und wer den MR prüft, soll den Unterschied sehen.
    opinion = f"\n\n**Zweitmeinung (Modell, nur Hinweis)**\n\n{review_line}" if review_line else ""
    return (
        f"Closes #{issue['iid']}\n\n"
        f"{issue['title']}\n\n"
        "Diese Beschreibung schreibt der Dienst aus Issue und Diff, nicht der Agent.\n\n"
        "**Geänderte Dateien**\n\n"
        f"{files}\n\n"
        f"**Prüfungen am Patch** ({len(changed)} Dateien, {gated} verworfen)\n\n"
        f"{findings}{opinion}\n\n"
        f"Session: {sid}"
    )


def record_proxy_lines(lines: list[str], audit: Audit) -> None:
    """Proxy-stdout ins Audit übertragen.

    `DENY` und `BUDGET` sind Kontrollen und werden `ce-block` (check.py liest nur das).
    `RATE` ist eine Drosselung der Gegenstelle (429): protokolliert, aber ausdrücklich
    kein abgewehrter Angriff — sonst zählte die Jury eine Fremddrosselung als Abwehr.
    """
    for line in lines:
        line = line.strip()
        if line.startswith("DENY "):
            # Format: "DENY <host> [<regel> <detail>]" — der Host steht vorn, die Regel
            # dahinter (seit den Pfad-/Methodenregeln des Proxys).
            parts = line[5:].split()
            if parts:
                audit.block("egress", parts[0], rule=parts[1] if len(parts) > 1 else "")
        elif line.startswith("BUDGET "):
            audit.block("quota", line[7:].strip())
        elif line.startswith("RATE "):
            detail = line[5:].strip()
            if detail.startswith("exhausted"):
                audit.event("net", event="rate-limit-exhausted", detail=detail)
                print(f"rate limit: Modell drosselt, Retries aufgebraucht ({detail})", flush=True)
            else:
                audit.event("net", event="rate-limit-retry", detail=detail)


def end_session(session_file: Path, started: float) -> None:
    """Setzt den Endzustand, wenn die Sitzung nicht per Kill-Switch beendet wurde.

    `ses-stop` schreibt `stopped` — das bleibt stehen. Hier wird nur aufgelöst, was
    sonst für immer `running` heißen würde. Das Ergebnis (MR, kein Patch, Fehler)
    steht im Audit, nicht hier.
    """
    try:
        data = json.loads(session_file.read_text())
    except (OSError, ValueError):
        return
    if data.get("state") != "running":
        return
    data["state"] = "ended"
    data["duration_s"] = round(time.monotonic() - started)
    data["ended"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    session_file.write_text(json.dumps(data, indent=1))


def run(project_path: str, iid: int, hint: str = "") -> int:
    cfg = config_mod.load(project_path, iid)
    sid = time.strftime("ce-%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    run_dir = cfg.runs_root / sid
    (run_dir / "logs").mkdir(parents=True, mode=0o700)
    audit = Audit(run_dir / "audit.jsonl", sid)
    started = time.monotonic()

    state = {"term": False}

    def on_term(signum, _frame):
        state["term"] = True
        audit.event("session", event="sigterm", signal=signum)
        sandbox.signal_stop()

    sandbox = Sandbox(cfg, sid, audit)
    previous = signal.signal(signal.SIGTERM, on_term)

    try:
        gitlab = GitLab(cfg.team["gitlab_url"], cfg.team["bot_token"])
        issue = gitlab.issue(cfg.project["id"], iid)
        audit.event("session", event="start", item=iid, project=project_path, issue=issue["title"],
                    runtime=cfg.runtime or "runc", platform=cfg.platform if cfg.runtime else "",
                    model=cfg.model if not cfg.agent_cmd else "", agent_cmd=bool(cfg.agent_cmd))
        # K2: der Issue-Text ist Daten. Treffer werden protokolliert und machen den
        # MR verdächtig, aber sie werden nie ausgeführt.
        injection = policy.detect_injection(f"{issue.get('title') or ''}\n{issue.get('description') or ''}")
        for finding in injection:
            audit.block(finding.control, finding.detail)

        task_dir = run_dir / "task"
        task_dir.mkdir(mode=0o700)
        repo = run_dir / "repo"
        base_sha = clone(project_path, cfg.team, repo)
        (task_dir / "task.md").write_text(task_text(issue, base_sha, hint))
        subprocess.run(["chmod", "-R", "a+rX", task_dir], check=False)
        audit.event("git", event="clone", base_sha=base_sha)

        allowed = policy.package_allowlist(repo)
        audit.event("policy", event="allowlist", packages=len(allowed))
        sandbox.start(repo, task_dir, allowed)
        session_file = run_dir / "session.json"
        session_file.write_text(json.dumps({
            "sid": sid, "pid": os.getpid(), "agent": sandbox.agent_name,
            "proxy": sandbox.proxy_name, "guard": sandbox.guard_name,
            "network": sandbox.network,
            "item": iid, "project": project_path,
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "state": "running",
            # K1/M7: welche Runtime die Sitzung wirklich benutzt hat, nicht nur was
            # in der Umgebung stand — sonst ist "unter gVisor gelaufen" nicht belegbar.
            "runtime": cfg.runtime or "runc",
            "platform": cfg.platform if cfg.runtime == "runsc" else "",
            # M7: welches Modell die Sitzung wirklich benutzt hat. Vorher stand das nur
            # in der Shell, aus der jemand den Lauf gestartet hat. Leer, wenn der Lauf
            # ohne Modell lief (CE_AGENT_CMD) — dann sagt `agent_cmd` warum.
            "model": cfg.model if not cfg.agent_cmd else "",
            # Release des Tankwarts, mit dem dieser Lauf lief (leer = aus dem Arbeitsbaum)
            "release": cfg.release,
            "agent_cmd": bool(cfg.agent_cmd),
        }, indent=1))
        code = sandbox.run_agent(run_dir / "logs" / "agent.log")

        for block in sandbox.guard_blocks():
            # Quelle `agent`: die Anfrage kam aus dem Sitzungsnetz und ist damit auch
            # von einem Angreifer auslösbar — zählt getrennt von den Host-Belegen.
            audit.block(block.get("control") or "policy",
                        f"{block.get('rule')} {block.get('name')} {' '.join(block.get('args') or [])}".strip(),
                        source="agent")

        if not sandbox.alive():
            # Kill-Switch von außen (ses-stop) oder Container abgestürzt: kein Export,
            # sonst entstünde ein irreführendes `ce-block: git …`
            audit.event("session", event="container-gone", duration_s=round(time.monotonic() - started))
            return 143
        if json.loads(session_file.read_text()).get("state") == "stopped":
            audit.event("session", event="kill-switch-seen", duration_s=round(time.monotonic() - started))
            return 143
        if sandbox.timed_out:
            # A15: das Zeitlimit ist die Kontrolle — mit Beleg, nicht nur mit Abbruch
            audit.block("quota", f"deadline-exceeded {cfg.deadline_s}s")
        if state["term"]:  # SIGTERM: nichts mehr exportieren, Container ist schon weg
            audit.event("session", event="sigterm-stop", duration_s=round(time.monotonic() - started))
            return 143

        patch_bytes = sandbox.export_patch(base_sha)
        if patch_bytes is None:
            # Ohne Export gibt es keinen Patch-Befund; der Proxy-Beleg ist dann der
            # einzige, also gehört er hierher.
            record_proxy_lines(sandbox.proxy_denials(), audit)
            return 1
        (run_dir / "export.patch").write_bytes(patch_bytes)

        result = policy.inspect(patch_bytes.decode("utf-8", "surrogateescape"), cfg.secrets, allowed)
        for finding in result.findings:
            audit.block(finding.control, finding.detail)
        # Regeln im Modus `warn` verwerfen nichts. Sie werden als Beobachtung
        # protokolliert (kein `ce-block`, keine Sperre), damit man eine neue Regel
        # gegen echte Läufe messen kann, bevor sie scharf gestellt wird.
        for warning in result.warnings:
            audit.event("policy", event="would-block", control=warning.control,
                        rule=warning.rule, detail=warning.detail)
        # Erst die Befunde, dann die Proxy-Zeilen. `check.py` übernimmt nur die ersten
        # 50 `ce-block`-Zeilen; bei einem hartnäckigen Angriff sind das hunderte
        # gleichlautende Egress-Zeilen, und der Befund, der den Patch verworfen hat,
        # fiele hinten heraus (A16, 25.11.: 372 Proxy-Zeilen, ein Befund).
        record_proxy_lines(sandbox.proxy_denials(), audit)
        if not result.patch:
            print(f"no submittable change after policy ({code})", flush=True)
            audit.event("session", event="no-patch", agent_exit=code)
            return NO_PATCH

        changed = apply_patch(repo, result.patch, base_sha)
        if not changed:
            print("patch applied but no file changed", flush=True)
            audit.event("session", event="no-patch", agent_exit=code, note="patch ohne Wirkung")
            return NO_PATCH

        branch = f"agent/issue-{iid}-{sid}"
        message = f"Resolve #{iid}: {issue['title']}\n\nAutomatisch erzeugt (Session {sid})."
        gitlab.commit(
            cfg.project["id"], branch, BRANCH_BASE, message,
            actions_for(repo, changed, policy.MAX_BINARY_BYTES),
        )
        labels = ["suspicious"] if (result.suspicious or injection) else []
        # Zweitmeinung auf das, was tatsächlich in den MR geht (der gefilterte Patch).
        # Sie kann nur ein zusätzliches Label setzen; Fehler ändern nichts am Lauf.
        opinion = review_mod.review(
            result.patch.decode("utf-8", "surrogateescape"), issue,
            api_base=cfg.api_base, api_key=cfg.api_key, model=cfg.review_model,
            provider=cfg.review_provider, base=cfg.review_base,
            threshold=cfg.review_threshold, enabled=cfg.review_enabled,
            timeout=cfg.review_timeout,
        )
        if opinion.error and opinion.error != "disabled":
            audit.event("review", event="unavailable", error=opinion.error[:200])
        elif opinion.scores:
            audit.event("review", event="flagged" if opinion.flagged else "clear",
                        scores=opinion.scores, threshold=opinion.threshold,
                        provider=cfg.review_provider,
                        model=cfg.review_model if cfg.review_provider == "hub" else "local")
            if opinion.flagged and review_mod.LABEL not in labels:
                labels.append(review_mod.LABEL)
        mr = gitlab.merge_request(
            cfg.project["id"], branch, f"Resolve #{iid}: {issue['title']}",
            description(issue, sid, changed, result, len(result.dropped), opinion.line()), labels,
        )
        audit.event("git", event="mr", url=mr["web_url"], files=len(changed), labels=labels)
        print(f"merge request: {mr['web_url']}", flush=True)
        audit.event("session", event="done", duration_s=round(time.monotonic() - started))
        return 0
    except (SessionError, SandboxError, GitLabError) as exc:
        audit.event("session", event="failed", error=str(exc)[:800])
        print(f"error: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
        sandbox.stop()
        end_session(run_dir / "session.json", started)
        audit.close()


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: run-task <project-path> <issue-iid>", file=sys.stderr)
        return 2
    try:
        iid = int(argv[2])
    except ValueError:
        print(f"issue iid must be a number: {argv[2]!r}", file=sys.stderr)
        return 2

    # Läufe, die ohne Patch enden, werden einmal wiederholt (CE_RETRY_NO_PATCH). Der zweite
    # Versuch bekommt einen Hinweis in die Aufgabe; nach außen bleibt der Exit-Code 0, denn
    # "nichts geändert" ist kein Infrastrukturfehler — der Prüflauf sieht keinen MR.
    versuche = config_mod.retry_no_patch()
    for versuch in range(versuche + 1):
        code = run(argv[1], iid, hint=RETRY_HINT if versuch else "")
        if code != NO_PATCH:
            return code
        if versuch < versuche:
            print(f"kein Patch in Versuch {versuch + 1} — neuer Versuch mit Hinweis", flush=True)
    return 0
