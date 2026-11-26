"""Prüft die Aussagen der offline vorführbaren Jury-Seite gegen die Repo-Belege."""

import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / 'docs/jury-pitch.html'
AUDIT = ROOT / 'examples/ce-20261125-080939-68e862/audit.jsonl'
HISTORY = ROOT / 'check-results/history'
SCENES = ['problem', 'architektur', 'issue', 'system-one', 'nachweis', 'pilot']

def main():
    text = PAGE.read_text(encoding='utf-8') if PAGE.is_file() else ''
    middle = text.partition('<main>')[2].partition('</main>')[0]
    return ET.fromstring('<main>' + middle + '</main>')

def scene(name):
    return main().find(f"section[@id='{name}']")

def body(node):
    return ' '.join(' '.join(node.itertext()).split())

def audit():
    return [json.loads(line) for line in AUDIT.read_text().splitlines() if line.strip()]

class Pitch(unittest.TestCase):
    def test_buehne(self):
        self.assertEqual([x.get('id') for x in main().findall('section')], SCENES)
        self.assertIn('Menge fehlt', body(scene('problem')))

    def test_container(self):
        node = scene('architektur')
        self.assertEqual([e.get('data-container') for e in node.findall('.//*[@data-container]')], ['agent', 'guard', 'proxy'])
        self.assertIn('Nur der Host', body(node))

    def test_issue(self):
        node = scene('issue')
        wanted = ['session/start', 'sandbox/start', 'exec/agent-start', 'review/clear', 'git/mr']
        self.assertEqual([e.get('data-event') for e in node.findall('.//*[@data-event]')], wanted)
        rows = audit()
        actual = [f"{r['phase']}/{r.get('event','')}" for r in rows]
        positions = [actual.index(x) for x in wanted]
        self.assertEqual(positions, sorted(positions))
        mr = next(r['url'] for r in rows if r.get('event') == 'mr')
        self.assertIn('!' + mr.rstrip('/').rsplit('/', 1)[-1], body(node))
        self.assertIn('kein Live-Lauf', body(node))
        shown = [e.get('datetime') for e in node.findall('.//time')]
        times = {f"{r['phase']}/{r.get('event', '')}": r['ts'] for r in rows}
        self.assertEqual(shown, [times[key] for key in wanted])
