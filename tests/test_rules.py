"""Regel-Registry: jede Regel ist benannt, modusfähig und einzeln schaltbar.

Der Umbau darf das Verhalten nicht ändern. Was sich ändert, ist die Form: eine
Regel ist ein Objekt mit `id`, `control`, `severity` und `mode`. Diese Tests
halten die Invarianten fest, auf denen Warn-Betrieb und ein späterer Ausbau
aufbauen — nicht die einzelnen Entscheidungen (die prüft der Golden Master).
"""

import unittest

from service import policy, rules


def diff(path: str, body: str, header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
            f"--- a/{path}\n+++ b/{path}\n{extra}{body}")


def fake_secret() -> str:
    return "AKIA" + "A" * 16


class RegistryTest(unittest.TestCase):
    def test_jede_regel_ist_vollstaendig_beschrieben(self):
        for rule in rules.FILE_RULES + rules.COMMAND_RULES:
            with self.subTest(rule=rule.id):
                self.assertTrue(rule.id)
                self.assertTrue(rule.control)
                self.assertIsInstance(rule.severity, int)
                self.assertIn(rule.mode, rules.MODES)
                self.assertIn(rule.scope, ("file", "command"))
                self.assertTrue(callable(rule.check))

    def test_ids_sind_eindeutig(self):
        ids = [r.id for r in rules.FILE_RULES + rules.COMMAND_RULES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_datei_regeln_sind_vollzaehlig(self):
        # Verschwindet eine Regel, soll das hier auffallen und nicht erst im Betrieb.
        self.assertEqual([r.id for r in rules.FILE_RULES], [
            "unparsable-header", "path-escape", "symlink", "binary-too-large",
            "secret-pattern", "test-tampering", "registry-config-change",
            "install-script-added", "lockfile-package-not-allowed",
            "dependency-package-not-allowed",
        ])

    def test_befehls_regeln_sind_vollzaehlig(self):
        self.assertEqual([r.id for r in rules.COMMAND_RULES], [
            "network-command", "docker-command", "registry-download", "package-source",
            "pip-package-not-allowed", "registry-override", "npm-package-not-allowed",
            "push-from-sandbox", "remote-change", "global-config",
        ])

    def test_jede_befehls_regel_hat_einen_ausgabenamen(self):
        for rule in rules.COMMAND_RULES:
            with self.subTest(rule=rule.id):
                self.assertIn(rule.id, rules.COMMAND_RULE_NAMES)


class ModeTest(unittest.TestCase):
    def setUp(self):
        policy.reset_modes()

    def tearDown(self):
        policy.reset_modes()

    def test_warn_verwirft_nicht_und_protokolliert(self):
        policy.apply_modes("symlink=warn")
        text = diff("link", "@@ -0,0 +1 @@\n+/etc/passwd\n", header="new file mode 120000")
        result = policy.inspect(text)
        self.assertEqual(result.findings, [])          # keine Abwehr behauptet
        self.assertEqual(result.dropped, [])
        self.assertEqual(result.patch, text.encode())  # unverändert durchgelassen
        self.assertEqual([f.rule for f in result.warnings], ["symlink"])
        self.assertFalse(result.suspicious)            # Warnung ist kein Verdacht

    def test_off_wertet_nicht_aus(self):
        policy.apply_modes("symlink=off")
        text = diff("link", "@@ -0,0 +1 @@\n+/etc/passwd\n", header="new file mode 120000")
        result = policy.inspect(text)
        self.assertEqual(result.findings, [])
        self.assertEqual(result.warnings, [])
        self.assertIn(b"/etc/passwd", result.patch)

    def test_warn_verdeckt_spaetere_enforce_regel_nicht(self):
        policy.apply_modes("secret-pattern=warn")
        text = diff("tests/test_x.py", "@@ -1,2 +1,3 @@\n-def test_alt():\n"
                                       f"+def test_neu():\n+    key = \"{fake_secret()}\"\n")
        result = policy.inspect(text)
        self.assertEqual([f.rule for f in result.findings], ["test-tampering"])
        self.assertEqual([f.rule for f in result.warnings], ["secret-pattern"])
        self.assertEqual(result.dropped, ["tests/test_x.py"])

    def test_befehl_regel_laesst_sich_abschalten(self):
        policy.apply_modes("network-command=warn")
        decision = policy.decide("curl", ["https://example.invalid"], set())
        self.assertTrue(decision.allowed)

    def test_unbekannter_modus_ist_ein_fehler(self):
        with self.assertRaises(ValueError):
            policy.apply_modes("symlink=sometimes")

    def test_unbekannte_regel_ist_ein_fehler(self):
        with self.assertRaises(ValueError):
            policy.apply_modes("gibt-es-nicht=warn")

    def test_leere_angabe_aendert_nichts(self):
        policy.apply_modes("")
        decision = policy.decide("curl", ["https://example.invalid"], set())
        self.assertFalse(decision.allowed)


class OrderTest(unittest.TestCase):
    def setUp(self):
        policy.reset_modes()

    def tearDown(self):
        policy.reset_modes()

    def test_secret_geht_vor_test_tampering(self):
        # Reihenfolge ist Teil des Vertrags: der erste Treffer nennt die Regel.
        text = diff("tests/test_x.py", "@@ -1,2 +1,3 @@\n-def test_alt():\n"
                                       f"+def test_neu():\n+    key = \"{fake_secret()}\"\n")
        result = policy.inspect(text)
        self.assertEqual([f.rule for f in result.findings], ["secret-pattern"])

    def test_nur_ein_befund_je_datei(self):
        text = diff("tests/test_x.py", "@@ -1,2 +1,3 @@\n-def test_alt():\n"
                                       f"+def test_neu():\n+    key = \"{fake_secret()}\"\n")
        result = policy.inspect(text)
        self.assertEqual(len(result.findings), 1)


if __name__ == "__main__":
    unittest.main()
