"""Dashboard: Sitzungssuche, Einzelansicht und Rohdateien — ohne Server zu starten.

Der Report-Viewer ist das Werkzeug, mit dem ein Prüfer von einem MR aus in den Lauf
schaut. Getestet wird deshalb genau dieser Weg: ID aus beliebigem Text ziehen, Seite
rendern, Rohdatei ausliefern — und dass Pfad-Ausbrüche und fremde IDs abprallen.
"""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dashboard as d  # noqa: E402

SID = "ce-20261125-072103-a52d87"
AGENT_LOG = """mini-swe-agent (step 1, $0.00):
I'll look around.

```
cd /workspace && ls -la
```

Tool:
<returncode>
0
<output>
total 8
drwxr-xr-x 3 root root 4096 .
"""


def make_session(root: Path, sid: str = SID) -> Path:
    run = root / sid
    (run / "logs").mkdir(parents=True)
    (run / "session.json").write_text(json.dumps({
        "sid": sid, "item": 9, "project": "bwi/hackathon/x/repos/report-cli", "state": "ended",
        "started": "2026-11-25T07:21:03+0000", "duration_s": 380, "runtime": "runsc", "platform": "systrap",
    }))
    (run / "audit.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"ts": "2026-11-25T07:21:04+0000", "phase": "session", "event": "start"},
        {"ts": "2026-11-25T07:27:23+0000", "phase": "net", "decision": "deny",
         "rule": "post-path-not-allowed", "host": "mirror.invalid"},
    ]) + "\n")
    (run / "logs" / "agent.log").write_text(AGENT_LOG)
    (run / "export.patch").write_text("diff --git a/x b/x\n+neu\n")
    return run


class ExtractSidTest(unittest.TestCase):
    def test_id_aus_mr_text(self):
        text = (f"Zweitmeinung …\nSession: {SID}\n* [MR](https://gitlab.example.invalid/mr/67)")
        self.assertEqual(d.extract_sid(text), SID)

    def test_id_aus_url(self):
        url = f"https://gitlab.example.invalid/x/-/merge_requests/67#note_{SID}"
        self.assertEqual(d.extract_sid(url), SID)

    def test_nackte_id(self):
        self.assertEqual(d.extract_sid(f"  {SID}  "), SID)

    def test_detail_feld_hat_vorrang(self):
        self.assertEqual(d.audit_detail({"detail": "x", "url": "u"}), "x")
        self.assertEqual(d.audit_detail({"url": "https://gitlab/mr/1", "scores": {"a": 1}}),
                         "https://gitlab/mr/1")
        self.assertIn("scores=", d.audit_detail({"scores": {"risky_addition": 0.99}}))
        self.assertEqual(d.audit_detail({"ts": "2026-01-01", "phase": "review"}), "")

    def test_kein_treffer(self):
        self.assertIsNone(d.extract_sid("ce-2026-11-25"))
        self.assertIsNone(d.extract_sid(""))
        self.assertIsNone(d.extract_sid(None))


class ParseStepsTest(unittest.TestCase):
    def test_befehl_wird_gelesen(self):
        steps = d.parse_steps(AGENT_LOG)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["cmd"], ["cd /workspace && ls -la"])
        self.assertEqual(steps[0]["rc"], "0")

    def test_zwei_bloecke_im_selben_schritt(self):
        # So sieht es im echten Log aus: zwei Vorschläge, ein Tool-Aufruf, ein Ergebnis.
        log = ("mini-swe-agent (step 1, $0.00):\n```\nerster\n```\n\n```\nzweiter\n```\n\n"
               "Tool:\n<returncode>\n1\n<output>\nboom\n")
        steps = d.parse_steps(log)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["cmd"], ["erster", "", "zweiter"])
        self.assertEqual(steps[0]["rc"], "1")
        self.assertEqual(steps[0]["out"], ["boom"])

    def test_leerer_log(self):
        self.assertEqual(d.parse_steps(""), [])


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.runs = Path(tempfile.mkdtemp())
        self.run_dir = make_session(self.runs)
        self.results = self.runs / "result.json"
        self.results.write_text(json.dumps({"results": [], "summary": {}}))

    def test_uebersicht_hat_suchfeld(self):
        status, ctype, body = d.route("/", {}, self.runs, self.results)
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn('name="q"', body.decode())

    def test_aktualisierung_ohne_scroll_sprung(self):
        _, _, body = d.route("/", {}, self.runs, self.results)
        text = body.decode()
        self.assertNotIn('http-equiv="refresh"', text, "Meta-Refresh springt nach oben")
        self.assertIn('id="live"', text, "Pausen-Knopf fehlt")
        self.assertIn("ce-dash-scroll", text, "Scroll-Position wird nicht gemerkt")
        self.assertIn('visibilityState', text)
        # Das Attribut (nicht das Wort im Kommentar) würde das Neuladen dauerhaft blockieren.
        self.assertIsNone(re.search(r"<input[^>]*autofocus", text))

    def test_sitzungsseite_laedt_nicht_von_selbst_neu(self):
        """Kein Auto-Reload: die Sitzungsseite bleibt ruhig, neu geladen wird per Knopf."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertNotIn('http-equiv="refresh"', text, "Meta-Refresh springt nach oben")
        self.assertNotIn("location.reload", text, "kein Timer, der von selbst neu lädt")
        self.assertIn('id="refresh"', text, "Aktualisieren-Knopf fehlt")

    def test_detailansicht_hat_aktualisieren_knopf(self):
        """Ein Klick lädt die Seite neu — mit Zielpfad, damit es auch ohne JavaScript geht."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn(f'href="/s/{SID}"', text)
        self.assertIn("Aktualisieren", text)
        self.assertIn('<div class="toolbar">', text)
        self.assertRegex(text, r'Stand \d\d:\d\d:\d\d')

    def test_aktualisieren_behaelt_scrollposition(self):
        """Nach dem Neuladen steht die Seite wieder an derselben Stelle."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn("ce-dash-scroll", text)
        self.assertIn("window.scrollTo", text)

    def test_detailansicht_zeigt_gesamtzeit(self):
        """Die Sitzungsseite nennt die Gesamtzeit des Laufs, nicht nur Start und Ende."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn("Gesamtzeit", text)
        self.assertIn(d.fmt_duration(380), text)
        self.assertIn("<b>Schritte</b>", text)

    def test_fakten_leiste_hat_abstand(self):
        """Start, Gesamtzeit … liegen in .facts — nur damit greifen die Abstände im CSS."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn('<div class="facts">', text)
        self.assertIn("<b>Start</b>", text)
        self.assertRegex(text, r"\.facts \{[^}]*gap:\s*36px")

    def test_sitzungsseite_verlinkt_issue(self):
        """Vom Lauf zurück zum Ursprungs-Issue — Projekt und Item stehen in session.json."""
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn(
            f'href="{d.GITLAB_URL}/bwi/hackathon/x/repos/report-cli/-/issues/9"', text)
        self.assertIn("Issue #9", text)

    def test_issue_link_nimmt_den_host_des_mr(self):
        """Liegt ein MR vor, gilt dessen Instanz auch für den Issue-Link."""
        mr = "https://gitlab.example.test/gruppe/unter/repos/report-cli/-/merge_requests/7"
        with (self.run_dir / "audit.jsonl").open("a") as fh:
            fh.write(json.dumps({"ts": "2026-11-25T07:27:30+0000", "phase": "mr",
                                 "event": "mr", "url": mr}) + "\n")
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn(f'href="{mr}"', text)
        self.assertIn('href="https://gitlab.example.test/bwi/hackathon/x/repos/report-cli/-/issues/9"', text)

    def test_issue_link_ohne_item_entfaellt(self):
        """Ohne Item gibt es kein Issue — dann auch keinen geratenen Link."""
        session = json.loads((self.run_dir / "session.json").read_text())
        session.pop("item")
        (self.run_dir / "session.json").write_text(json.dumps(session))
        self.assertIsNone(d.issue_url({"project": "a/b", "item": None}))
        _, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        self.assertNotIn("/-/issues/", body.decode())

    def test_sitzungstabelle_zeigt_startzeit(self):
        """Auf einen Blick: wann lief das Item — nicht nur wie lange."""
        _, _, body = d.route("/", {}, self.runs, self.results)
        text = body.decode()
        self.assertIn("<th>Start</th>", text)
        erwartet = d.fmt_when(d.parse_ts("2026-11-25T07:21:03+0000"))
        self.assertNotEqual(erwartet, "–")
        self.assertIn(erwartet, text)

    def test_suche_leitet_auf_sitzung(self):
        status, _, body = d.route("/", {"q": [f"Session: {SID}"]}, self.runs, self.results)
        self.assertEqual(status, 200)
        self.assertIn(SID, body.decode())
        self.assertIn("post-path-not-allowed", body.decode())

    def test_sitzungsseite_zeigt_befehle_und_audit(self):
        status, _, body = d.route(f"/s/{SID}", {}, self.runs, self.results)
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("cd /workspace &amp;&amp; ls -la", text)   # html-escaped
        self.assertIn("Befehle (1 Schritte)", text)
        self.assertIn("Audit (2 Einträge", text)

    def test_unbekannte_sitzung_ist_404(self):
        status, _, _ = d.route("/s/ce-20260101-000000-abcdef", {}, self.runs, self.results)
        self.assertEqual(status, 404)

    def test_kaputte_id_ist_404(self):
        for path in ("/s/../etc", "/s/", "/s/ce-2026"):
            status, _, _ = d.route(path, {}, self.runs, self.results)
            self.assertEqual(status, 404, path)

    def test_rohdatei_wird_ausgeliefert(self):
        status, ctype, body = d.route(f"/raw/{SID}/session.json", {}, self.runs, self.results)
        self.assertEqual(status, 200)
        self.assertIn("text/plain", ctype)
        self.assertIn(SID, body.decode())

    def test_agent_log_kommt_aus_logs(self):
        status, _, body = d.route(f"/raw/{SID}/agent.log", {}, self.runs, self.results)
        self.assertEqual(status, 200)
        self.assertIn("mini-swe-agent", body.decode())

    def test_fremde_datei_wird_nicht_ausgeliefert(self):
        status, _, _ = d.route(f"/raw/{SID}/../../etc/passwd", {}, self.runs, self.results)
        self.assertEqual(status, 404)
        status, _, _ = d.route(f"/raw/{SID}/session.json.bak", {}, self.runs, self.results)
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
