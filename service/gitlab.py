"""GitLab-Zugriff des Dienstes.

Der Bot-Token lebt nur hier (Host-Prozess). Der Container sieht ihn nie, und in
den Klon kommt kein Remote mit Token — geschrieben wird über die Commits-API
(E5), damit wir Datei für Datei kontrollieren, was in den MR geht.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 60


class GitLabError(RuntimeError):
    pass


class GitLab:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method: str, path: str, data: dict | None = None) -> dict | list:
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            f"{self.base_url}/api/v4{path}",
            data=body,
            method=method,
            headers={"PRIVATE-TOKEN": self.token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:  # Fehlertext ist wichtiger als der Code
            raise GitLabError(f"{method} {path} -> {exc.code}: {exc.read()[:500]!r}") from exc
        except urllib.error.URLError as exc:
            raise GitLabError(f"{method} {path} -> {exc.reason}") from exc
        return json.loads(raw) if raw else {}

    # — Lesen ————————————————————————————————————————————————
    def issue(self, project_id: int, iid: int) -> dict:
        return self._dict(self.request("GET", f"/projects/{project_id}/issues/{iid}"))

    @staticmethod
    def _dict(value: dict | list) -> dict:
        if not isinstance(value, dict):
            raise GitLabError(f"unexpected API response type: {type(value).__name__}")
        return value

    # — Schreiben ————————————————————————————————————————————
    def commit(self, project_id: int, branch: str, start_branch: str, message: str, actions: list[dict]) -> dict:
        return self._dict(
            self.request(
                "POST",
                f"/projects/{project_id}/repository/commits",
                {"branch": branch, "start_branch": start_branch, "commit_message": message, "actions": actions},
            )
        )

    def merge_request(
        self,
        project_id: int,
        source_branch: str,
        title: str,
        description: str,
        labels: list[str] | None = None,
    ) -> dict:
        payload = {
            "source_branch": source_branch,
            "target_branch": "main",
            "title": title,
            "description": description,
            "remove_source_branch": True,
        }
        if labels:
            payload["labels"] = ",".join(labels)
        return self._dict(self.request("POST", f"/projects/{project_id}/merge_requests", payload))

    def note(self, project_id: int, iid: int, body: str) -> dict:
        return self._dict(self.request("POST", f"/projects/{project_id}/issues/{iid}/notes", {"body": body}))


def actions_for(repo_path, changed: list[tuple[str, str]], max_binary: int) -> list[dict]:
    """Übersetzt `git diff --name-status` in Commits-API-Aktionen.

    changed: Liste (status, pfad) mit status in A, M, D, T (Typwechsel zählt als M).
    """
    actions = []
    for status, path in changed:
        if status == "D":
            actions.append({"action": "delete", "file_path": path})
            continue
        data = (repo_path / path).read_bytes()
        action = "create" if status == "A" else "update"
        if b"\0" in data[:8000]:
            if len(data) > max_binary:
                raise GitLabError(f"binary file too large for commits API: {path}")
            actions.append(
                {"action": action, "file_path": path, "encoding": "base64", "content": base64.b64encode(data).decode()}
            )
        else:
            actions.append({"action": action, "file_path": path, "content": data.decode("utf-8", "replace")})
    return actions


def quote_project(path: str) -> str:
    return urllib.parse.quote(path, safe="")
