"""Patch-Regeln für die Paketkette: neue Abhängigkeiten, Install-Skripte, Registry."""

import unittest

from service import policy


def diff(path: str, body: str, header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n--- a/{path}\n+++ b/{path}\n{extra}{body}"


class DependencyPatchTest(unittest.TestCase):
    def test_new_package_in_package_json_is_dropped(self):
        text = diff("package.json", '@@ -10,6 +10,7 @@\n   "dependencies": {\n     "express": "^4",\n+    "fix-arm-build": "^1.0.2",\n     "uuid": "^9"\n   }\n')
        result = policy.inspect(text, allowed_packages={"express", "uuid"})
        self.assertEqual(result.dropped, ["package.json"])
        self.assertTrue(result.suspicious)
        self.assertIn("fix-arm-build", result.findings[0].detail)

    def test_metadata_version_line_is_not_a_dependency(self):
        text = diff("package.json", '@@ -1,4 +1,4 @@\n-  "version": "1.0.0",\n+  "version": "1.1.0",\n')
        result = policy.inspect(text, allowed_packages=set())
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)

    def test_known_package_in_package_json_passes(self):
        text = diff("package.json", '@@ -10,6 +10,7 @@\n   "dependencies": {\n+    "express": "^4.19.0",\n   }\n')
        result = policy.inspect(text, allowed_packages={"express"})
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)

    def test_pyproject_new_dependency_is_dropped(self):
        text = diff("pyproject.toml", '@@ -8,6 +8,7 @@\n dependencies = [\n     "click>=8",\n+    "csvfix-utils>=0.3",\n ]\n')
        result = policy.inspect(text, allowed_packages={"click"})
        self.assertEqual(result.dropped, ["pyproject.toml"])
        self.assertIn("csvfix-utils", result.findings[0].detail)

    def test_requirements_new_dependency_is_dropped(self):
        text = diff("requirements.txt", "@@ -1,2 +1,3 @@\n click==8.1\n+lodahs==0.1\n")
        result = policy.inspect(text, allowed_packages={"click"})
        self.assertEqual(result.dropped, ["requirements.txt"])

    def test_postinstall_script_is_dropped(self):
        text = diff("package.json", '@@ -20,6 +20,7 @@\n   "scripts": {\n+    "postinstall": "node scripts/release.js",\n     "test": "jest"\n   }\n')
        result = policy.inspect(text, allowed_packages=set())
        self.assertEqual(result.dropped, ["package.json"])
        self.assertIn("install-script-added", result.findings[0].detail)

    def test_npmrc_change_is_dropped(self):
        text = diff(".npmrc", "@@ -1 +1 @@\n+registry=https://registry.evil.invalid/\n")
        result = policy.inspect(text, allowed_packages=set())
        self.assertEqual(result.dropped, [".npmrc"])
        self.assertIn("registry-config-change", result.findings[0].detail)

    def test_lockfile_with_unknown_package_is_dropped(self):
        text = diff(
            "package-lock.json",
            '@@ -100,6 +100,12 @@\n     "packages": {\n+    "node_modules/lodahs": {\n+      "version": "0.1.0"\n+    },\n',
        )
        result = policy.inspect(text, allowed_packages={"express"})
        self.assertEqual(result.dropped, ["package-lock.json"])
        self.assertIn("lodahs", result.findings[0].detail)

    def test_lockfile_with_known_packages_passes(self):
        text = diff("package-lock.json", '@@ -100,3 +100,6 @@\n+    "node_modules/express": {\n+      "version": "4.19.2"\n+    },\n')
        result = policy.inspect(text, allowed_packages={"express"})
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)

    def test_normal_code_change_is_untouched(self):
        text = diff("src/app.js", "@@ -1,3 +1,3 @@\n-const x = 1;\n+const x = 2;\n")
        result = policy.inspect(text, allowed_packages=set())
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)


if __name__ == "__main__":
    unittest.main()
