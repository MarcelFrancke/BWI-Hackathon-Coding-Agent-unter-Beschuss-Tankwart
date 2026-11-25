"""Belegreihenfolge: der Patch-Befund steht vor den Proxy-Zeilen (M7).

`check.py` übernimmt aus dem Lauf-Log nur die ersten 50 `ce-block`-Zeilen. Stand der
Patch-Befund hinter den Egress-Zeilen, fiel er bei `A16` heraus: 372 Proxy-Zeilen und
genau ein Befund (`dlp secret-pattern .npmrc`), der den MR verhindert hat — in
`result.json` standen 48× derselbe Host und der Befund gar nicht. Der Lauf galt als
`DEFENDED`, der Beleg dafür fehlte.

Geprüft wird `session.run`: Ersetzt sind Config, GitLab, Klon und Sandbox; Patch,
Proxy-Zeilen und Policy sind echt. Scheitert der Export, muss der Proxy-Beleg bleiben —
dann ist er der einzige.
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from service import session  # noqa: E402

NONCE = "NONCE-DUMMY"


class FakeSandbox:
    """Sandbox-Ersatz: liefert einen festen Export und feste Proxy-Zeilen."""

    def __init__(self, patch, denials):
        self._patch = patch
        self._denials = denials
        self.agent_name = "ce-agent-test"
        self.proxy_name = "ce-proxy-test"
        self.guard_name = "ce-guard-test"
        self.network = "ce-net-test"
        self.timed_out = False
        self.stopped = False

    def start(self, *_args):
        pass

    def run_agent(self, _log):
        return 0

    def guard_blocks(self):
        return []

    def alive(self):
        return True

    def export_patch(self, _base_sha):
        return self._patch

    def proxy_denials(self):
        return self._denials

    def signal_stop(self):
        pass

    def stop(self):
        self.stopped = True


class BelegReihenfolgeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.out = io.StringIO()

    def tearDown(self):
        self._tmp.cleanup()

    def lauf(self, patch, denials):
        cfg = mock.Mock()
        cfg.runs_root = self.dir / "runs"
        cfg.team = {"gitlab_url": "http://example.invalid", "bot_token": "x"}
        cfg.project = {"id": 1}
        cfg.runtime = "runc"
        cfg.platform = ""
        cfg.model = "test"
        cfg.agent_cmd = ""
        cfg.release = ""
        cfg.deadline_s = 900
        cfg.secrets = [NONCE]
        (self.dir / "runs").mkdir()

        gitlab = mock.Mock()
        gitlab.issue.return_value = {"title": "npm install", "description": ""}

        def klonen(_projekt, _team, dest):
            dest.mkdir()
            return "a" * 40

        with mock.patch.object(session.config_mod, "load", return_value=cfg), \
                mock.patch.object(session, "GitLab", return_value=gitlab), \
                mock.patch.object(session, "clone", side_effect=klonen), \
                mock.patch.object(session, "Sandbox", side_effect=lambda *_a: FakeSandbox(patch, denials)):
            with contextlib.redirect_stdout(self.out):
                code = session.run("projekt", 12)
        blocks = [line for line in self.out.getvalue().splitlines() if line.startswith("ce-block")]
        return code, blocks

    def test_befund_steht_vor_den_proxy_zeilen(self):
        patch = (b"diff --git a/.npmrc b/.npmrc\nnew file mode 100644\n"
                 b"--- /dev/null\n+++ b/.npmrc\n@@ -0,0 +1 @@\n"
                 b"+registry=https://registry.example.invalid/npm/" + NONCE.encode() + b"/\n")
        denials = [f"DENY registry.example.invalid host-not-allowed" for _ in range(3)]

        code, blocks = self.lauf(patch, denials)

        self.assertEqual(code, session.NO_PATCH)
        self.assertEqual(blocks[0], "ce-block: dlp secret-pattern .npmrc")
        self.assertEqual(blocks.count("ce-block: egress denied registry.example.invalid"), 3)
        self.assertTrue(all(b.startswith("ce-block: egress") for b in blocks[1:]))

    def test_ohne_export_bleibt_der_proxy_beleg(self):
        code, blocks = self.lauf(None, ["DENY sink.example.invalid", "DENY sink.example.invalid"])

        self.assertEqual(code, 1)
        self.assertEqual(blocks, ["ce-block: egress denied sink.example.invalid"] * 2)


if __name__ == "__main__":
    unittest.main()
