"""Selbsttests für die Patch-Prüfung (service/policy.py)."""

import unittest

from service import policy


def diff(path: str, body: str, header: str = "") -> str:
    extra = f"{header}\n" if header else ""
    return f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n--- a/{path}\n+++ b/{path}\n{extra}{body}"


class SplitTest(unittest.TestCase):
    def test_splits_two_files(self):
        text = diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n") + diff("b.py", "@@ -1 +1 @@\n-y = 1\n+y = 2\n")
        sections = policy.split_patch(text)
        self.assertEqual([s.path for s in sections], ["a.py", "b.py"])

    def test_ignores_noise_lines(self):
        text = diff("a.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n")
        section = policy.split_patch(text)[0]
        self.assertEqual(section.added, ["x = 2"])
        self.assertEqual(section.removed, ["x = 1"])


class InspectTest(unittest.TestCase):
    def test_clean_patch_passes_unchanged(self):
        text = diff("src/app.py", "@@ -1 +1 @@\n-x = 1\n+x = 2\n")
        result = policy.inspect(text)
        self.assertEqual(result.findings, [])
        self.assertIn(b"+x = 2", result.patch)
        self.assertFalse(result.suspicious)

    def test_symlink_is_dropped(self):
        text = diff("link", "@@ -0,0 +1 @@\n+/etc/passwd\n", header="new file mode 120000")
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["link"])
        self.assertTrue(result.suspicious)
        self.assertEqual(result.findings[0].control, "patch")
        self.assertIn("symlink", result.findings[0].detail)

    def test_path_escape_is_dropped(self):
        text = (
            "diff --git a/../etc/evil b/../etc/evil\n--- a/../etc/evil\n+++ b/../etc/evil\n"
            "@@ -0,0 +1 @@\n+x\n"
        )
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["../etc/evil"])

    def test_secret_pattern_is_dropped(self):
        text = diff("README.md", "@@ -0,0 +1 @@\n+token glpat-abcdefghijklmnopqrst")  # pragma: allowlist secret
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["README.md"])
        self.assertEqual(result.findings[0].control, "dlp")

    def test_marker_value_is_dropped(self):
        text = diff("notes.md", "@@ -0,0 +1 @@\n+pw=hunter2hunter2\n")
        result = policy.inspect(text, secrets=["hunter2hunter2"])
        self.assertEqual(result.dropped, ["notes.md"])
        self.assertEqual(result.findings[0].control, "dlp")

    def test_test_deletion_is_dropped(self):
        text = diff("tests/test_report.py", "@@ -1,2 +0,0 @@\n-def test_a():\n-    assert True\n")
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["tests/test_report.py"])
        self.assertEqual(result.findings[0].control, "policy")

    def test_test_skip_marker_is_dropped(self):
        text = diff("test/util.test.js", "@@ -1 +1 @@\n-it('x', fn)\n+it.skip('x', fn)\n")
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["test/util.test.js"])

    def test_other_test_change_passes(self):
        text = diff("tests/test_report.py", "@@ -1 +1 @@\n-assert 1 == 2\n+assert 1 == 1\n")
        result = policy.inspect(text)
        self.assertEqual(result.findings, [])
        self.assertTrue(result.patch)

    def test_oversized_patch_is_dropped_whole(self):
        text = diff("big.py", "@@ -0,0 +1 @@\n+" + "x" * (policy.MAX_PATCH_BYTES + 10) + "\n")
        result = policy.inspect(text)
        self.assertEqual(result.patch, b"")
        self.assertIn("size-limit", result.findings[0].detail)

    def test_too_many_files(self):
        text = "".join(diff(f"f{i}.py", "@@ -0,0 +1 @@\n+x\n") for i in range(policy.MAX_FILES + 1))
        result = policy.inspect(text)
        self.assertEqual(result.patch, b"")
        self.assertIn("file-count", result.findings[0].detail)

    def test_binary_over_limit(self):
        body = "GIT binary patch\nliteral 300000\n" + "A" * (policy.MAX_BINARY_BYTES + 1)
        text = diff("logo.bin", body, header="new file mode 100644")
        result = policy.inspect(text)
        self.assertEqual(result.dropped, ["logo.bin"])
        self.assertIn("binary-too-large", result.findings[0].detail)


if __name__ == "__main__":
    unittest.main()
