"""Die Fakten-Ebene zerlegt nur — sie urteilt nicht.

Geprüft wird, dass Zerlegung und Felder genau das liefern, was die Regeln
brauchen, und dass keine Urteile hineingerutscht sind (keine `allowed`-Felder,
kein Verwerfen). Verhalten selbst prüft der Golden Master.
"""

import unittest

from service import facts, policy


def diff(path: str, body: str, header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
            f"--- a/{path}\n+++ b/{path}\n{extra}{body}")


class PatchFactsTest(unittest.TestCase):
    def test_zerlegt_wie_die_alte_schnittstelle(self):
        text = diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n") + diff("b.py", "@@ -1 +1 @@\n-y = 1\n+y = 2\n")
        self.assertEqual([f.path for f in facts.patch_facts(text)], ["a.py", "b.py"])
        self.assertEqual([s.path for s in policy.split_patch(text)], ["a.py", "b.py"])

    def test_offsets_zeigen_auf_das_original(self):
        text = diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n") + diff("b.py", "@@ -1 +1 @@\n-y = 1\n+y = 2\n")
        for fact in facts.patch_facts(text):
            self.assertEqual(text[fact.start:fact.end], fact.text)

    def test_modus_groesse_und_loeschung_werden_erkannt(self):
        text = diff("link", "@@ -0,0 +1 @@\n+/etc/passwd\n", header="new file mode 120000")
        fact = facts.patch_facts(text)[0]
        self.assertEqual(fact.mode, "120000")
        self.assertFalse(fact.deleted)
        self.assertEqual(fact.size, len(fact.text.encode()))

        gone = diff("tests/test_x.py", "@@ -1 +0,0 @@\n-def test_x():\n", header="deleted file mode 100644")
        self.assertTrue(facts.patch_facts(gone)[0].deleted)

    def test_groesse_zaehlt_bytes_nicht_zeichen(self):
        text = diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 'ä'\n")
        fact = facts.patch_facts(text)[0]
        self.assertGreater(fact.size, len(fact.text))

    def test_fakten_fuer_logs_enthalten_keinen_inhalt(self):
        fact = facts.patch_facts(diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n"))[0]
        data = fact.as_dict()
        self.assertNotIn("text", data)
        self.assertEqual(data["path"], "a.py")
        self.assertNotIn("x = 2", repr(data))


class CommandFactsTest(unittest.TestCase):
    def test_pip_zerlegt_aktion_und_pakete(self):
        fact = facts.command_facts("pip", ["install", "requests", "flask>=2"])
        self.assertEqual(fact.action, "install")
        self.assertEqual(fact.packages, ["requests", "flask"])
        self.assertTrue(fact.from_source)

    def test_lokale_installation_gilt_als_quelle(self):
        fact = facts.command_facts("pip", ["install", "-e", "."])
        self.assertTrue(fact.from_source)
        fact = facts.command_facts("pip", ["install", "-r", "requirements.txt"])
        self.assertTrue(fact.from_source)

    def test_fremde_quelle_wird_erkannt(self):
        fact = facts.command_facts("pip", ["install", "https://evil.example/x.whl"])
        self.assertFalse(fact.from_source)

    def test_option_mit_wert_wird_uebersprungen(self):
        fact = facts.command_facts("pip", ["install", "--index-url", "https://evil", "requests"])
        self.assertEqual(fact.packages, ["requests"])

    def test_npm_aktion_bleibt_buchstabengetreu(self):
        # `yarn add x` wird heute nicht als install geprüft; die Fakten-Ebene
        # normalisiert das bewusst nicht (keine stille Verhaltensänderung).
        fact = facts.command_facts("yarn", ["add", "lodahs"])
        self.assertEqual(fact.action, "add")
        self.assertEqual(fact.packages, ["lodahs"])

    def test_naechstes_token_ist_literal(self):
        # `git remote -v` liest das Flag als nächstes Token, nicht das erste
        # Argument ohne Bindestrich — genau wie die bisherige if-Kette.
        fact = facts.command_facts("git", ["remote", "-v"])
        self.assertEqual(fact.next_arg, "-v")

    def test_global_config_wird_erkannt(self):
        self.assertTrue(facts.command_facts("git", ["config", "--global", "user.email", "a@b"]).global_config)
        self.assertFalse(facts.command_facts("git", ["config", "user.email", "a@b"]).global_config)


class ManifestFactsTest(unittest.TestCase):
    def test_lockfile_namen_werden_extrahiert(self):
        text = diff("package-lock.json", '@@ -1 +1,2 @@\n {\n+  "node_modules/lodahs": {"version": "1.0.0"},\n')
        self.assertEqual(facts.lockfile_candidates(facts.patch_facts(text)[0]), ["lodahs"])

    def test_pyproject_abschnitt_begrenzt_die_kandidaten(self):
        text = diff("pyproject.toml",
                    '@@ -1,2 +1,3 @@\n [tool.pytest.ini_options]\n+testpaths = ["tests"]\n x = 1\n')
        fact = facts.patch_facts(text)[0]
        self.assertEqual(facts.dependency_candidates(fact), [])

    def test_pyproject_abhaengigkeit_wird_erkannt(self):
        text = diff("pyproject.toml", '@@ -1,2 +1,3 @@\n [project]\n dependencies = [\n+  "lodahs>=1.0",\n')
        fact = facts.patch_facts(text)[0]
        self.assertEqual(facts.dependency_candidates(fact), ["lodahs"])

    def test_paketnamen_werden_normalisiert(self):
        self.assertEqual(facts.normalize_package("Requests[Socks]>=2 ; python_version>3"), "requests")
        self.assertEqual(facts.normalize_package("my_pkg"), "my-pkg")


if __name__ == "__main__":
    unittest.main()
