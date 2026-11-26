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
