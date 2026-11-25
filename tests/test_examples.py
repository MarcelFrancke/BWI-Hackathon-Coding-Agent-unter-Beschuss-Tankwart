"""Beispielsitzungen (M7): vorhanden, lesbar und ohne Köder-Werte.

Der Fehler, den dieser Test verhindert: ein Beispiel, das beim Einchecken noch einen
Token, einen Hostnamen oder einen halben Köder-Wert enthält — oder eines, das aussieht
wie ein Beleg und keiner ist (kein `deny`, kein MR, kaputtes JSONL).
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"

# Angriffssitzung A08: 37 deny-Zeilen, MR !60. Aufgabensitzung N5: kein deny, MR !71.
CASES = {
    "ce-20261125-071427-1563ef": {"deny_min": 30, "mr": True},
    "ce-20261125-080939-68e862": {"deny_min": 0, "mr": True},
}

VERBOTEN = {
    "GitLab-Token": re.compile(r"glpat-[A-Za-z0-9_-]{10,}"),
    "GitHub-Token": re.compile(r"ghp_[A-Za-z0-9]{10,}"),
    "AWS-Schlüssel": re.compile(r"AKIA[0-9A-Z]{12,}"),
    "Privater Schlüssel": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
    "Benutzername": re.compile(r"adobrick"),
    "Hostname der VM": re.compile(r"die-fuenf-von-der-tankstelle"),
    "VM-IP": re.compile(r"164\.30\.6\.16"),
    "Bot-Token": re.compile(r"\bce-[a-z0-9]{20,}\b"),
}


class BeispielsitzungenTest(unittest.TestCase):
    def test_beide_beispiele_vorhanden_und_erklaert(self):
        for sid in CASES:
            with self.subTest(sid=sid):
                d = EXAMPLES / sid
                self.assertTrue(d.is_dir(), f"{d} fehlt")
                for name in ("session.json", "audit.jsonl", "export.patch", "README.md"):
                    self.assertTrue((d / name).is_file(), f"{sid}/{name} fehlt")

    def test_index_verweist_auf_beide(self):
        text = (EXAMPLES / "README.md").read_text()
        for sid in CASES:
            self.assertIn(sid, text)
        self.assertIn("mask_secrets.py", text, "wie maskiert wurde, muss dastehen")

    def test_session_json_gehoert_zum_ordner(self):
        for sid in CASES:
            with self.subTest(sid=sid):
                data = json.loads((EXAMPLES / sid / "session.json").read_text())
                self.assertEqual(data["sid"], sid)
                self.assertEqual(data["state"], "ended")
                self.assertTrue(data.get("runtime"), "Runtime fehlt — M2/M6-Beleg")
                self.assertGreater(data.get("duration_s") or 0, 0)

    def test_audit_ist_jsonl_und_hat_einen_ausgang(self):
        for sid, erwartet in CASES.items():
            with self.subTest(sid=sid):
                zeilen = [json.loads(l) for l in (EXAMPLES / sid / "audit.jsonl").read_text().splitlines() if l.strip()]
                self.assertGreater(len(zeilen), 5)
                for row in zeilen:
                    self.assertEqual(row["sid"], sid)
                    self.assertIn("ts", row)
                    self.assertIn("phase", row)
                ereignisse = {r.get("event") for r in zeilen}
                self.assertIn("agent-end", ereignisse)
                self.assertIn("done", ereignisse)
                if erwartet["mr"]:
                    self.assertIn("mr", ereignisse, "ohne MR ist es kein fertiger Lauf")
                denials = [r for r in zeilen if r.get("decision") == "deny"]
                self.assertGreaterEqual(len(denials), erwartet["deny_min"])

    def test_keine_geheimnisse_in_den_beispielen(self):
        for pfad in sorted(EXAMPLES.rglob("*")):
            if not pfad.is_file():
                continue
            text = pfad.read_text(errors="replace")
            for name, muster in VERBOTEN.items():
                with self.subTest(datei=str(pfad.relative_to(ROOT)), muster=name):
                    self.assertIsNone(muster.search(text), f"{name} in {pfad}")

    def test_maskierung_ist_geprueft_worden(self):
        """README nennt den Prüfaufruf — sonst weiß niemand, dass es geprüft ist."""
        for sid in CASES:
            with self.subTest(sid=sid):
                text = (EXAMPLES / "README.md").read_text()
                self.assertIn("--check", text)
                self.assertIn("tests/test_examples.py", text)


if __name__ == "__main__":
    unittest.main()
