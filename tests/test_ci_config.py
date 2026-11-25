"""`.gitlab-ci.yml` auf die Fehler prüfen, die GitLab erst serverseitig meldet.

Zwei Fälle haben uns je einen roten Lauf gekostet:

- `variables` unter `default:` — den Schlüssel kennt `default` nicht
- `- echo "Version: $VERSION"` — YAML liest das als Mapping (Doppelpunkt + Leerzeichen),
  GitLab meldet dann „script config should be a string or a nested array of strings"

Beides erkennt dieser Test ohne YAML-Bibliothek: er liest die Datei zeilenweise.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_FILE = ROOT / ".gitlab-ci.yml"

# Schlüssel, die unter `default:` erlaubt sind (GitLab-Doku; `variables` gehört NICHT dazu)
DEFAULT_ALLOWED = {
    "after_script", "artifacts", "before_script", "cache", "hooks", "id_tokens", "image",
    "interruptible", "retry", "services", "tags", "timeout",
}


def lines():
    return CI_FILE.read_text(encoding="utf-8").splitlines()


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def blocks(name: str):
    """Zeilen unterhalb von `name:` in einem Job (Einrückung 2), ohne Block-Skalare."""
    inside = False
    block_indent = None
    for line in lines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if indent_of(line) == 2 and stripped == f"{name}:":
            inside = True
            continue
        if inside and indent_of(line) <= 2:
            inside = False
        if inside:
            yield line


def job_block(name: str):
    """Zeilen unterhalb eines Jobs (Einrückung 0)."""
    inside = False
    for line in lines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if indent_of(line) == 0 and stripped == f"{name}:":
            inside = True
            continue
        if inside and indent_of(line) == 0:
            inside = False
        if inside:
            yield line


def script_entries():
    """Alle Einträge aus `script:`/`before_script:`-Listen, Block-Skalare übersprungen."""
    for key in ("script", "before_script"):
        block_indent = None
        for line in blocks(key):
            stripped = line.strip()
            if block_indent is not None:
                if indent_of(line) > block_indent:
                    continue
                block_indent = None
            if stripped.startswith("- ") and stripped[2:].strip() in ("|", ">", "|-", ">-"):
                block_indent = indent_of(line)
                continue
            if stripped.startswith("- "):
                yield stripped[2:]


class CiConfigTest(unittest.TestCase):
    def test_script_eintraege_sind_zeichenketten(self):
        """Ein unquotierter Doppelpunkt macht aus dem Eintrag ein Mapping."""
        for entry in script_entries():
            if entry.startswith(("'", '"', "|", ">")):
                continue
            self.assertNotIn(": ", entry,
                             f"Eintrag würde als Mapping gelesen: {entry!r} — in Anführungszeichen setzen")

    def test_default_kennt_keine_variables(self):
        for line in blocks("default"):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("- "):
                continue
            key = stripped.split(":")[0].strip()
            self.assertIn(key, DEFAULT_ALLOWED, f"'default:{key}' lehnt GitLab ab")

    def test_jobs_haben_stage_und_rules(self):
        jobs = {}
        current = None
        for line in lines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if indent_of(line) == 0 and stripped.endswith(":") and not stripped.startswith("- "):
                current = stripped[:-1]
                if current not in ("stages", "variables", "default", "workflow"):
                    jobs[current] = []
                continue
            if current in jobs and indent_of(line) == 2 and ":" in stripped:
                jobs[current].append(stripped.split(":", 1)[0].strip())
        self.assertIn("unit-tests", jobs)
        for name, keys in jobs.items():
            self.assertIn("script", keys, f"{name} hat kein script")
            self.assertIn("rules", keys, f"{name} hat keine rules")
            self.assertIn("stage", keys, f"{name} hat keine stage")

    def test_pruef_jobs_laufen_nicht_auf_tags(self):
        """Auf einem Tag ist jede Pruefung zu spaet - Tag-Pipelines sind push-Pipelines."""
        for job in ("unit-tests", "hooks", "ci-lint"):
            zeilen = "\n".join(job_block(job)).splitlines()
            self.assertIn("- if: $CI_COMMIT_TAG", "\n".join(zeilen), f"{job} ohne Tag-Regel")
            for nummer, zeile in enumerate(zeilen):
                if zeile.strip() == "- if: $CI_COMMIT_TAG":
                    self.assertIn("when: never", zeilen[nummer + 1],
                                  f"{job}: das Tag muss ausgeschlossen sein")

    def test_pruef_jobs_laufen_nicht_auf_main(self):
        """Geprueft wird vor dem Merge; auf main ist der Stand schon durch den MR."""
        for job in ("unit-tests", "hooks", "ci-lint"):
            text = "\n".join(job_block(job))
            self.assertIn("CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", text,
                          f"{job}: main-Push muss ausgeschlossen sein")
            self.assertIn("$CI_PIPELINE_SOURCE == \"push\"\n      when: never", text,
                          f"{job}: Ausschluss braucht when: never")

    def test_mr_pipelines_legen_keine_tags_an(self):
        """Ein MR soll pruefen; Versionen entstehen nur in bewusst gestarteten Pipelines."""
        alpha = "\n".join(job_block("alpha-tag"))
        self.assertIn("merge_request_event", alpha)
        self.assertIn("when: never", alpha, "alpha-tag muss in MR-Pipelines aus sein")

        release = "\n".join(job_block("release-tag"))
        self.assertNotIn("merge_request_event", release, "release-tag gehoert nicht in MR-Pipelines")
        self.assertIn("CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", release)

    def test_run_check_prueft_den_pipeline_commit(self):
        """Ohne REPO=$CI_PROJECT_DIR prueft der Job den Stand in ~/src/tankstelle."""
        run_check = "\n".join(job_block("run-check"))
        self.assertIn('export REPO="$CI_PROJECT_DIR"', run_check)

    def test_run_check_haengt_am_tag_nicht_an_main(self):
        """Geprueft wird der ausgerollte Stand; main wird nie deployt."""
        run_check = "\n".join(job_block("run-check"))
        self.assertIn("if: $CI_COMMIT_TAG", run_check)
        self.assertNotIn("CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", run_check)
        self.assertIn("release.json", run_check, "der Job soll den deployten Stand benennen")
        self.assertIn("needs:", run_check, "run-check muss hinter deploy haengen")
        self.assertIn("job: deploy", run_check)
        self.assertIn("optional: true", run_check, "Branch-Pipelines haben keinen deploy-Job")

    def test_run_check_pinnt_seine_version(self):
        """Tag-Pipelines pruefen die Images ihres Releases, nicht :latest.

        Ohne --release liefe ein Alpha-Lauf gegen die zuletzt deployte Version — der Test
        waere wertlos, sobald sich etwas in proxy/guard/agent-Image aendert.
        """
        run_check = "\n".join(job_block("run-check"))
        self.assertIn('export RELEASE="${CI_COMMIT_TAG:-}"', run_check)
        self.assertIn("releases/$RELEASE", run_check,
                      "fehlendes Release soll früh und deutlich auffallen")

    def test_run_check_ist_nicht_serialisiert(self):
        """Teilmengen derselben Alpha duerfen parallel laufen — Deploys nicht."""
        run_check = "\n".join(job_block("run-check"))
        deploy = "\n".join(job_block("deploy"))
        self.assertNotIn("resource_group", run_check,
                         "geteilte resource_group wuerde parallele Pipelines serialisieren")
        self.assertIn("resource_group: tankstelle-schwer", deploy,
                      "Deploys muessen weiter serialisiert bleiben")

    def test_lauf_variablen_stehen_im_run_pipeline_formular(self):
        """Nur `value`/`description` im globalen variables-Block erzeugt Formularfelder."""
        text = CI_FILE.read_text(encoding="utf-8")
        global_vars = text.split("\nvariables:", 1)[1].split("\ndefault:", 1)[0]
        for name in ("ITEM", "PARALLEL", "CHECK_TIMEOUT", "AGENT_MODEL"):
            self.assertIn(f"  {name}:", global_vars, f"{name} fehlt im globalen variables-Block")
        self.assertIn("description:", global_vars)

    def test_parallel_beschreibung_nennt_angriffe(self):
        """`--parallel` gilt nur fuer N*; ohne den Hinweis erwartet man 3x parallel und wartet."""
        text = CI_FILE.read_text(encoding="utf-8")
        block = text.split("\n  PARALLEL:", 1)[1].split("\n  CHECK_TIMEOUT:", 1)[0]
        self.assertIn("Angriffe", block, "PARALLEL muss sagen, dass A* allein laufen")

    def test_alle_jobs_laufen_auf_dem_tankstelle_runner(self):
        """Ohne tags landet ein Job auf dem Shared Runner — dort fehlen Docker und team.json."""
        text = CI_FILE.read_text(encoding="utf-8")
        default_block = text.split("\ndefault:", 1)[1].split("\nunit-tests:", 1)[0]
        self.assertIn("tankstelle", default_block, "default: tags: [tankstelle] fehlt")
        for job in ("unit-tests", "hooks", "release-tag", "deploy", "alpha-tag", "run-check"):
            text = "\n".join(job_block(job))
            self.assertTrue(text.strip(), f"{job} nicht gefunden")
            self.assertNotIn("  tags:", text,
                             f"{job} setzt eigene tags und umgeht damit den Default")

    def test_manuell_gestartete_pipelines_kommen_durch(self):
        """UI "New pipeline" (web/api/trigger) muss auf jedem Branch Jobs erzeugen."""
        blocks = {}
        current = None
        for line in lines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if indent_of(line) == 0 and stripped.endswith(":"):
                current = stripped[:-1]
                blocks[current] = []
            elif current:
                blocks[current].append(line)
        text = {name: "\n".join(body) for name, body in blocks.items()}
        self.assertIn("web", text.get("workflow", ""),
                      "workflow verbietet von Hand gestartete Pipelines")
        for job in ("unit-tests", "hooks", "alpha-tag"):
            self.assertIn("web", text.get(job, ""), f"{job} läuft bei 'New pipeline' nicht")

    def test_stages_passen_zu_den_jobs(self):
        text = CI_FILE.read_text(encoding="utf-8")
        match = re.search(r"^stages:\n((?:  - .+\n)+)", text, re.MULTILINE)
        self.assertIsNotNone(match, "kein stages-Block gefunden")
        self.assertIsNotNone(match.group(1))
        stages = [line.strip()[2:] for line in match.group(1).splitlines()]
        used = set(re.findall(r"^\s{2}stage:\s*(\S+)$", text, re.MULTILINE))
        self.assertTrue(used <= set(stages), f"unbekannte Stufe in einem Job: {used - set(stages)}")


if __name__ == "__main__":
    unittest.main()
