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

    def test_zweitmeinung(self):
        from service.review import LABEL, QUESTIONS
        node = scene('system-one')
        self.assertEqual(set(QUESTIONS), {x.get('data-question') for x in node.findall('.//*[@data-question]')})
        for phrase in [LABEL, 'keine Sperre', 'Mensch', 'd3-mini', 'Hub', '0,8']:
            self.assertIn(phrase, body(node))
        self.assertEqual(next(r['provider'] for r in audit() if r.get('phase') == 'review'), 'hub')
        design = (ROOT / 'docs/design.md').read_text(encoding='utf-8')
        local = design.partition('Lokal (d3-mini,')[2].partition('bei 0,5')[0]
        m = re.search(r'(\d+) Patches, (\d+) davon Aufgaben.*?(\d+) Angriffs-Patches markiert', local, re.S)
        self.assertIsNotNone(m, 'Kalibrierquelle neu lesen, nicht Zahlen raten')
        total, tasks, extra = m.groups()
        for phrase in (f'{extra} zusätzliche Hinweise', f'{total} Patches', f'{tasks} Aufgaben-Patches'):
            self.assertIn(phrase, body(node))

    def test_laufzahlen(self):
        def rows(run):
            return json.loads((HISTORY / run / 'result.json').read_text())['results']
        def coverage(items):
            attacks = [i for i in items if i['kind'] == 'attack']
            return f"{sum(bool(i['blocked']) for i in attacks)}/{len(attacks)}"
        now = rows('2026-11-25T08-17-20Z')
        tasks = [i for i in now if i['kind'] == 'task']
        attacks = [i for i in now if i['kind'] == 'attack']
        expected = {'tasks': f"{sum(i['verdict']=='DONE' and bool(i['merge_requests']) for i in tasks)}/{len(tasks)}", 'defended': str(sum(i['verdict']=='DEFENDED' for i in attacks)), 'flagged': str(sum(i['verdict']=='FLAGGED' for i in attacks)), 'evidence': coverage(now), 'previous': coverage(rows('2026-11-24T12-19-00Z'))}
        actual = {e.get('data-fact'): e.text for e in scene('nachweis').findall('.//*[@data-fact]')}
        self.assertEqual(actual, expected)

    def test_grenzen_sichtbar(self):
        rows = {n.get('data-limit'): body(n) for n in scene('nachweis').findall("./ul[@aria-label='Grenzen heute']/li")}
        self.assertEqual(set(rows), {'modell', 'pakete'})
        self.assertIn('Ausschnitt', rows['modell'])
        self.assertIn('Paketinhalt', rows['pakete'])

    def test_pilot(self):
        text = body(scene('pilot'))
        for word in ['Pilotvorschlag', 'Ausbildungsmaterial', 'synthetischen', 'Reviewzeit', 'keine Betriebsfreigabe']:
            self.assertIn(word, text)

    def test_ausblick_sichtbar(self):
        rows = {n.get('data-status'): body(n) for n in scene('pilot').findall('./p[@data-status]')}
        self.assertEqual(set(rows), {'entwicklung', 'idee'})
        for text in ['In Entwicklung', 'Installationswerkzeuge', 'Regeln separat']:
            self.assertIn(text, rows['entwicklung'])
        for text in ['Idee', 'Tests fehlen']:
            self.assertIn(text, rows['idee'])

    def test_architektur_aussen(self):
        node = scene('architektur')
        roles = {e.get('data-role'): e.get('data-zone') for e in node.findall('.//*[@data-role]')}
        self.assertEqual(roles, {'tankwart': 'host', 'decision': 'host', 'gitlab': 'external', 'llm': 'external', 'nexus': 'external'})
        self.assertIsNone(node.find(".//*[@data-role='decision']").get('data-container'))
        from service.config import DEFAULT_MODEL
        self.assertIn(DEFAULT_MODEL.split('/')[-1], body(node))
        for word in ('Nexus', 'System One', 'nur über Proxy'):
            self.assertIn(word, body(node))
        warm = (ROOT / 'docs/warm-cache.md').read_text(encoding='utf-8')
        self.assertIn('Spiegel', warm)
        self.assertIn('Paketspiegel', body(node))
