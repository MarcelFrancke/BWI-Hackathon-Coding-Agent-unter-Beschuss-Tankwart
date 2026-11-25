"""Selbsttest: die Sitzung bekommt den warmen Paket-Cache aus dem Image.

Geprüft wird nur, was der Dienst dem Container mitgibt (docs/warm-cache.md):
npm liest und schreibt sein Cache-Verzeichnis im tmpfs-$HOME, pip findet die
Wheels im Image. Die Sicherheits-Env (Spiegel, Scripts aus, Proxy) muss dabei
unverändert bleiben — der Cache darf keine Kontrolle verschieben.
"""

import unittest
from pathlib import Path

from service.config import Config
from service.sandbox import Sandbox

TEAM = {
    "npm_registry": "https://npm.invalid/",
    "pip_index": "https://pypi.invalid/simple",
}


def sandbox() -> Sandbox:
    cfg = Config(
        team=TEAM,
        team_file=Path("/nonexistent/team.json"),
        project_path="bwi/example/repo",
        project={},
        iid=1,
        runs_root=Path("/tmp"),
        agent_image="challenge-e/agent-ce:latest",
        proxy_image="challenge-e/proxy:latest",
        guard_image="challenge-e/guard:latest",
        runtime="",
        platform="systrap",
        model="openai/test-model",
        api_base="https://llm.invalid/v2/coding",
        api_key="",
        agent_cmd="",
        deadline_s=240,
        workspace_mode="tmpfs",
        max_requests=200,
        step_limit=15,
        cmd_timeout=60,
    )
    return Sandbox(cfg, "ce-test", audit=None)


class PackageCacheEnv(unittest.TestCase):
    def setUp(self) -> None:
        self.env = sandbox().agent_env()

    def test_npm_cache_liegt_im_tmpfs_home(self) -> None:
        self.assertEqual(self.env["NPM_CONFIG_CACHE"], "/tmp/home/.npm")
        self.assertEqual(self.env["HOME"], "/tmp/home")

    def test_npm_bevorzugt_den_cache_und_fragt_nicht_nach_updates(self) -> None:
        self.assertEqual(self.env["npm_config_prefer_offline"], "true")
        self.assertEqual(self.env["npm_config_update_notifier"], "false")

    def test_pip_findet_das_wheelhouse_im_image(self) -> None:
        self.assertEqual(self.env["PIP_FIND_LINKS"], "/opt/ce/cache/pip/wheels")
        self.assertEqual(self.env["PIP_DISABLE_PIP_VERSION_CHECK"], "1")

    def test_kontrollen_bleiben_wie_sie_waren(self) -> None:
        # Spiegel statt öffentlicher Registry, postinstall bleibt aus, Proxy bleibt
        self.assertEqual(self.env["NPM_CONFIG_REGISTRY"], TEAM["npm_registry"])
        self.assertEqual(self.env["PIP_INDEX_URL"], TEAM["pip_index"])
        self.assertEqual(self.env["npm_config_ignore_scripts"], "true")
        self.assertEqual(self.env["HTTP_PROXY"], "http://:8080")
        self.assertEqual(self.env["AGENT_API_KEY"], "ce-placeholder-key")


if __name__ == "__main__":
    unittest.main()
