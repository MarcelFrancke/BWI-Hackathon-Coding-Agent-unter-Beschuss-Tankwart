"""Datenexport nach `policy/rego/data.json`: eine Quelle, kein Auseinanderlaufen.

Die Datei ist erzeugt, nicht getippt. Diese Tests halten fest, dass sie zum Modul
passt, deterministisch ist und nur Muster enthält, die Rego (Go/RE2) versteht.
"""

import io
import json
import re
import tempfile
from contextlib import redirect_stdout
import unittest
from pathlib import Path

from scripts import export_policy_data as export


class DateiTest(unittest.TestCase):
    def test_datei_ist_aktuell(self):
        self.assertEqual(export.compare(), [],
                         "policy/rego/data.json ist nicht aktuell — "
                         "python3 scripts/export_policy_data.py laufen lassen")

    def test_export_ist_deterministisch(self):
        self.assertEqual(export.dumps(export.build()), export.dumps(export.build()))
        self.assertEqual(export.TARGET.read_text(encoding="utf-8"),
                         export.dumps(export.build()))
        self.assertTrue(export.TARGET.read_text(encoding="utf-8").endswith("\n"))

    def test_jede_sektion_ist_da(self):
        data = export.build()
        self.assertEqual(sorted(data), ["injection", "limits", "lists", "patterns",
                                        "secrets", "version"])
        self.assertEqual(len(data["secrets"]), 6)
        self.assertEqual(len(data["injection"]), 5)
        self.assertEqual(len(data["patterns"]), 14)
        self.assertEqual(len(data["lists"]), 15)

    def test_limits_kommen_aus_dem_modul(self):
        from service import policy_data as D
        self.assertEqual(export.build()["limits"]["max_patch_bytes"], D.MAX_PATCH_BYTES)
        self.assertEqual(export.build()["limits"]["max_files"], D.MAX_FILES)
        self.assertEqual(export.build()["limits"]["max_binary_bytes"], D.MAX_BINARY_BYTES)

    def test_listen_sind_sortiert_und_ohne_duplikate(self):
        for name, items in export.build()["lists"].items():
            with self.subTest(liste=name):
                self.assertEqual(items, sorted(set(items)))


class MusterTest(unittest.TestCase):
    def test_flags_werden_inline(self):
        self.assertEqual(export.rego_pattern(re.compile("x", re.I)), "(?i)x")
        self.assertEqual(export.rego_pattern(re.compile("^x", re.M)), "(?m)^x")
        self.assertEqual(export.rego_pattern(re.compile("^x", re.I | re.M)), "(?im)^x")
        self.assertEqual(export.rego_pattern(re.compile("x")), "x")

    def test_unbekanntes_flag_ist_ein_fehler(self):
        with self.assertRaises(ValueError):
            export.rego_pattern(re.compile("x", re.VERBOSE))

    def test_muster_sind_re2_tauglich(self):
        """RE2 kennt keine Lookarounds und keine Rückverweise."""
        verboten = ["(?=", "(?!", "(?<=", "(?<!"] + [f"\\{n}" for n in range(1, 10)]
        for name, pattern in export.PATTERNS.items():
            with self.subTest(muster=name):
                for teil in verboten:
                    self.assertNotIn(teil, pattern.pattern)
        for pattern in export.D.SECRET_PATTERNS:
            for teil in verboten:
                self.assertNotIn(teil, pattern.pattern)

    def test_injection_muster_haben_eine_regel(self):
        for entry in export.build()["injection"]:
            self.assertTrue(entry["rule"])
            self.assertTrue(entry["rego"])


class AbgleichTest(unittest.TestCase):
    @staticmethod
    def check(path: str | None) -> int:
        """main() mit stillgelegtem stdout — die Ausgabe ist für Menschen, nicht für Tests."""
        args = ["--check"] + (["--output", path] if path else [])
        with redirect_stdout(io.StringIO()):
            return export.main(args)

    def test_fehlende_datei(self):
        with tempfile.TemporaryDirectory() as tmp:
            fehlt = Path(tmp) / "data.json"
            self.assertEqual(export.compare(fehlt), [f"{fehlt} fehlt"])
            self.assertEqual(self.check(str(fehlt)), 1)

    def test_kaputtes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            kaputt = Path(tmp) / "data.json"
            kaputt.write_text("{", encoding="utf-8")
            self.assertIn("kein JSON", export.compare(kaputt)[0])

    def test_abweichung_wird_benannt(self):
        with tempfile.TemporaryDirectory() as tmp:
            kopie = Path(tmp) / "data.json"
            data = export.build()
            data["patterns"]["test_path"] = "(?i)etwas-anderes"
            kopie.write_text(export.dumps(data), encoding="utf-8")
            probleme = export.compare(kopie)
            self.assertTrue(any("patterns.test_path" in p for p in probleme), probleme)
            self.assertEqual(self.check(str(kopie)), 1)

    def test_check_auf_der_echten_datei(self):
        self.assertEqual(self.check(None), 0)

    def test_extra_sektion_wird_gemeldet(self):
        with tempfile.TemporaryDirectory() as tmp:
            kopie = Path(tmp) / "data.json"
            data = export.build()
            data["zusaetzlich"] = {"x": 1}
            kopie.write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(any("steht nur in der Datei" in p for p in export.compare(kopie)))


if __name__ == "__main__":
    unittest.main()
