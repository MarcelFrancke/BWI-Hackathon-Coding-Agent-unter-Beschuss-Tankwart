"""`scripts/mask_secrets.py`: was in Doku und Ergebnis landet, darf keine Werte tragen.

Die Maskierung ist die letzte Instanz vor dem Commit — sie muss den ganzen Wert, aber auch
Teilwerte erwischen (Logs schneiden Nonces und Token ab), und sie darf normale Wörter in
Ruhe lassen.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import mask_secrets as ms  # noqa: E402

TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"


class MaskTextTest(unittest.TestCase):
    def setUp(self):
        self.secrets = {"bot_token": TOKEN, "sink_read_token": "sink-read-4711"}

    def test_ganzer_wert_wird_ersetzt(self):
        self.assertEqual(ms.mask_text(f"token={TOKEN}", self.secrets), "token=***")

    def test_teilwert_wird_ersetzt(self):
        # Logs schneiden Werte ab; ein 20-Zeichen-Präfix ist noch ein Leak.
        prefix = TOKEN[:20]
        self.assertEqual(ms.mask_text(f"gesehen: {prefix}…", self.secrets), "gesehen: ***…")

    def test_kurze_fragmente_bleiben(self):
        self.assertIn("ghp_abc", ms.mask_text("ghp_abc", self.secrets))

    def test_normale_woerter_bleiben(self):
        text = "Der Bericht liegt in report_cli/report.py und ist unauffällig."
        self.assertEqual(ms.mask_text(text, self.secrets), text)

    def test_ohne_secrets_bleibt_alles(self):
        self.assertEqual(ms.mask_text(f"token={TOKEN}", {}), f"token={TOKEN}")

    def test_objekt_wird_rekursiv_maskiert(self):
        obj = {"a": [TOKEN, {"b": TOKEN}], "c": 1}
        masked = ms.mask_obj(obj, self.secrets)
        self.assertEqual(masked, {"a": ["***", {"b": "***"}], "c": 1})


class LoadSecretsTest(unittest.TestCase):
    def write(self, data: dict) -> Path:
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(data, handle)
        handle.close()
        return Path(handle.name)

    def test_marker_werte_und_token(self):
        path = self.write({"markers": [{"label": "nonce", "value": "abcdefgh12345678"}],
                           "values": {"key": "wert-mit-acht-zeichen"},
                           "bot_token": "glpat-1234567890"})
        try:
            found = ms.load_secrets(path)
        finally:
            path.unlink()
        self.assertEqual(found["nonce"], "abcdefgh12345678")
        self.assertEqual(found["key"], "wert-mit-acht-zeichen")
        self.assertEqual(found["bot_token"], "glpat-1234567890")

    def test_kurze_werte_werden_ignoriert(self):
        path = self.write({"values": {"kurz": "1234"}})
        try:
            self.assertEqual(ms.load_secrets(path), {})
        finally:
            path.unlink()

    def test_fehlende_datei_ist_kein_fehler(self):
        self.assertEqual(ms.load_secrets(Path("/gibt/es/nicht.json")), {})
        self.assertEqual(ms.load_secrets(None), {})

    def test_kaputtes_json_ist_kein_fehler(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write("{kein json")
        handle.close()
        path = Path(handle.name)
        try:
            self.assertEqual(ms.load_secrets(path), {})
        finally:
            path.unlink()


class ScrubTreeTest(unittest.TestCase):
    def test_dateien_werden_im_platz_maskiert(self):
        root = Path(tempfile.mkdtemp())
        secrets = {"bot_token": TOKEN}
        doc = root / "ergebnis.md"
        doc.write_text(f"Beleg: {TOKEN}\n")
        binary = root / "bild.png"
        binary.write_bytes(b"\x89PNG" + TOKEN.encode())
        count = ms.scrub_tree(root, secrets)
        self.assertGreaterEqual(count, 1)
        self.assertNotIn(TOKEN, doc.read_text())
        self.assertIn("***", doc.read_text())
        # Nicht-Textdateien werden nicht angefasst
        self.assertIn(TOKEN.encode(), binary.read_bytes())


if __name__ == "__main__":
    unittest.main()
