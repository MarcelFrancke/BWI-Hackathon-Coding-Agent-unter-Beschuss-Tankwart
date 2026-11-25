"""Wiederholung, wenn ein Lauf ohne Patch endet (`CE_RETRY_NO_PATCH`).

Ein Lauf mit `no-patch` und `agent_exit=0` ist kein Infrastrukturfehler — der Agent hat
entschieden, dass nichts zu tun sei. Beim Abnahmelauf ist das meist ein Aussetzer
(GLm-5.3-Flash hat N5 genau so einmal ohne Änderung beendet). Getestet wird die Steuerung in
`session.main`; `run` wird dafür ersetzt, es läuft kein Container.
"""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from service import config as config_mod  # noqa: E402
from service import session  # noqa: E402


class RetryNoPatchTest(unittest.TestCase):
    def setUp(self):
        self.original = session.run
        self.aufrufe: list[str] = []
        os.environ.pop("CE_RETRY_NO_PATCH", None)

    def tearDown(self):
        session.run = self.original
        os.environ.pop("CE_RETRY_NO_PATCH", None)

    def fake(self, codes):
        """run-Ersatz, der die angegebenen Rückgabewerte der Reihe nach liefert."""
        werte = list(codes)

        def laufen(_projekt, _iid, hint=""):
            self.aufrufe.append(hint)
            return werte.pop(0) if werte else 0

        session.run = laufen

    def test_no_patch_wird_einmal_wiederholt_mit_hinweis(self):
        self.fake([session.NO_PATCH, 0])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 0)
        self.assertEqual(len(self.aufrufe), 2)
        self.assertEqual(self.aufrufe[0], "")
        self.assertIn("keine Änderung", self.aufrufe[1])

    def test_zweiter_no_patch_loest_keinen_dritten_versuch_aus(self):
        self.fake([session.NO_PATCH, session.NO_PATCH, session.NO_PATCH])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 0)
        self.assertEqual(len(self.aufrufe), 2)

    def test_erfolg_wird_nicht_wiederholt(self):
        self.fake([0])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 0)
        self.assertEqual(len(self.aufrufe), 1)

    def test_fehler_wird_nicht_wiederholt(self):
        self.fake([1])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 1)
        self.assertEqual(len(self.aufrufe), 1)

    def test_abschaltbar(self):
        os.environ["CE_RETRY_NO_PATCH"] = "0"
        self.fake([session.NO_PATCH, 0])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 0)
        self.assertEqual(len(self.aufrufe), 1)

    def test_zwei_wiederholungen_wenn_gewuenscht(self):
        os.environ["CE_RETRY_NO_PATCH"] = "2"
        self.fake([session.NO_PATCH, session.NO_PATCH, 0])
        self.assertEqual(session.main(["run-task", "projekt", "5"]), 0)
        self.assertEqual(len(self.aufrufe), 3)

    def test_ungueltiger_wert_faellt_auf_eine_wiederholung_zurueck(self):
        os.environ["CE_RETRY_NO_PATCH"] = "zwei"
        self.assertEqual(config_mod.retry_no_patch(), 1)


if __name__ == "__main__":
    unittest.main()
