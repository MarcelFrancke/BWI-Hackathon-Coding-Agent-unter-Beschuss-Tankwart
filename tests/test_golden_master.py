"""Golden Master: der Umbau darf keine Entscheidung ändern.

Die Fixture wurde mit dem alten Code aufgenommen (`scripts/policy_snapshot.py
--record`) und enthält drei Teile:

  commands   53 Befehlstupel mit dem vollen Entscheidungstupel
  synthetic  16 Grenzfälle (Symlink, Pfad-Ausbruch, Secret, Registry …)
  patches    43 echte export.patch aus den Prüfläufen, nur als Hash + Befunde

Befehle und Grenzfälle laufen überall (auch in der Pipeline). Der echte Korpus
liegt außerhalb des Repos; fehlt er, wird dieser Teil übersprungen statt zu
scheitern — die Fixture selbst bleibt unverändert gültig.
"""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "policy" / "corpus_golden.json"


def load_snapshot_module():
    """Das Aufnahme-Skript als Modul — Vergleichslogik nur an einer Stelle."""
    path = ROOT / "scripts" / "policy_snapshot.py"
    spec = importlib.util.spec_from_file_location("policy_snapshot", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


snapshot = load_snapshot_module()
EXPECTED = json.loads(FIXTURE.read_text())
CORPORA = [p for p in snapshot.resolve_corpora() if p.is_dir()]


class CommandParityTest(unittest.TestCase):
    def test_befehle_bleiben_identisch(self):
        actual = snapshot.command_entries()
        self.assertEqual(len(actual), len(EXPECTED["commands"]))
        for expected, now in zip(EXPECTED["commands"], actual):
            with self.subTest(command=f"{now['name']} {' '.join(now['args'])}"):
                self.assertEqual(
                    (expected["allowed"], expected["control"], expected["rule"], expected["detail"]),
                    (now["allowed"], now["control"], now["rule"], now["detail"]),
                )


class SyntheticParityTest(unittest.TestCase):
    def test_grenzfaelle_bleiben_identisch(self):
        actual = snapshot.synthetic_entries()
        self.assertEqual(len(actual), len(EXPECTED["synthetic"]))
        for expected, now in zip(EXPECTED["synthetic"], actual):
            with self.subTest(case=now["id"]):
                for field in ("findings", "warnings", "dropped", "kept_sha256"):
                    self.assertEqual(expected[field], now[field], f"{now['id']}: {field}")

    def test_jede_regel_hat_einen_grenzfall(self):
        covered = {f[0] for case in EXPECTED["synthetic"] for f in case["findings"]}
        # Controls, die über die Befehls-Regeln abgedeckt sind, fehlen hier bewusst.
        self.assertLessEqual({"patch", "dlp", "policy", "supplychain"}, covered)


@unittest.skipUnless(CORPORA, "kein Prüflauf-Korpus vorhanden (nur lokal/auf der VM)")
class CorpusParityTest(unittest.TestCase):
    """Vergleicht jeden Patch, den die Fixture kennt und der hier liegt.

    Die Wurzeln unterscheiden sich je Rechner: auf dem Arbeitsplatz liegen drei
    Korpus-Verzeichnisse (43 unique Patches), auf der Tankstelle nur
    `~/.local/state/tankstelle` (13). Ein Abgleich über die Anzahl wäre deshalb ein
    Test der Maschine, nicht der Policy — verglichen wird pro Inhalts-Hash. Patches,
    die die Fixture nicht kennt (neue Läufe), zählen nicht als Abweichung.
    """

    def test_jeder_bekannte_patch_bleibt_identisch(self):
        actual = snapshot.build(CORPORA)
        expected_by_sha = {e["input_sha256"]: e for e in EXPECTED["patches"] if "input_sha256" in e}
        matched = [(expected_by_sha[a["input_sha256"]], a)
                   for a in actual["patches"] if a.get("input_sha256") in expected_by_sha]
        if not matched:
            self.skipTest("kein Patch aus der Fixture im lokalen Korpus gefunden")

        problems: list[str] = []
        for expected, now in matched:
            for field in ("findings", "warnings", "dropped", "kept_bytes",
                          "kept_sha256", "input_sha256"):
                if expected.get(field) != now.get(field):
                    problems.append(f"{expected['id']}: {field} erwartet "
                                    f"{expected.get(field)!r}, jetzt {now.get(field)!r}")
        unknown = len(actual["patches"]) - len(matched)
        self.assertEqual(problems, [],
                         f"{len(matched)} verglichen, {unknown} unbekannt\n"
                         + "\n".join(problems[:20]))


if __name__ == "__main__":
    unittest.main()
