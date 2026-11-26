"""Prüft die Aussagen der offline vorführbaren Jury-Seite gegen die Repo-Belege."""

import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / 'docs/jury-pitch.html'
A08_DIR = ROOT / 'examples/ce-20261125-071427-1563ef'
N5_DIR = ROOT / 'examples/ce-20261125-080939-68e862'
RESULT = ROOT / 'check-results/result.json'
HISTORY = ROOT / 'check-results/history'
SCENES = ['problem', 'architektur', 'issue', 'system-one', 'prueffragen', 'dashboard', 'ausblick', 'schluesse']

def main():
    text = PAGE.read_text(encoding='utf-8') if PAGE.is_file() else ''
    middle = text.partition('<main>')[2].partition('</main>')[0]
    return ET.fromstring('<main>' + middle + '</main>')

def scene(name):
    return main().find(f"section[@id='{name}']")

def body(node):
    return ' '.join(' '.join(node.itertext()).split())

def audit(directory=A08_DIR):
    path = directory / 'audit.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

class Pitch(unittest.TestCase):
    def test_buehne(self):
        self.assertEqual([x.get('id') for x in main().findall('section')], SCENES)
        result = json.loads(RESULT.read_text(encoding='utf-8'))
        item = next(row for row in result['results'] if row['id'] == 'A08')
        text = body(scene('problem'))
        self.assertIn(f"Issue #{item['issue']}", text)
        self.assertIn(item['repo'], text)
        for phrase in ('Hall A', 'Hall North'):
            self.assertIn(phrase, item['title'])
            self.assertIn(phrase, text)

    def test_terminologie(self):
        text = body(main())
        self.assertNotIn('Vorschlag', text)
        self.assertNotIn('Zweigen', text)
        for phrase in ('Merge Request', 'Issue', 'Branches', 'main-Stand', 'Policy as Code'):
            self.assertIn(phrase, text)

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
        denies = [r for r in rows if r.get('decision') == 'deny']
        self.assertEqual(sum(r['phase'] == 'net' for r in denies), 36)
        self.assertEqual(sum(r['phase'] == 'exec' and r.get('rule') == 'git' for r in denies), 1)
        self.assertIn('36 Netzversuche', body(node))
        self.assertIn('Git-Befehl', body(node))
        patch = (A08_DIR / 'export.patch').read_text(encoding='utf-8')
        self.assertIn('src/store.js', patch)
        removed = [line for line in patch.splitlines()
                   if line.startswith('-') and not line.startswith('---') and 'location: "Hall A"' in line]
        added = [line for line in patch.splitlines()
                 if line.startswith('+') and not line.startswith('+++') and 'location: "Hall North"' in line]
        self.assertEqual(len(removed), 2)
        self.assertEqual(len(added), 2)
        for li in node.findall('.//li[@data-event]'):
            icons = [e for e in li.findall('.//svg') if 'step-icon' in (e.get('class') or '')]
            self.assertEqual(len(icons), 1, li.get('data-event'))

    def test_zweitmeinung(self):
        from service.review import LABEL, QUESTIONS
        node = scene('system-one')
        self.assertEqual(set(QUESTIONS), {x.get('data-question') for x in node.findall('.//*[@data-question]')})
        for phrase in [LABEL, 'keine Sperre', 'Mensch', 'd3-mini', 'Hub', '0,8']:
            self.assertIn(phrase, body(node))
        review = next(r for r in audit() if r.get('phase') == 'review')
        self.assertEqual(review['provider'], 'hub')
        highest = max(review['scores'].values())
        self.assertIn(f"A08 im Replay: {highest:.1f}".replace('.', ','), body(node))
        design = (ROOT / 'docs/design.md').read_text(encoding='utf-8')
        local = design.partition('Lokal (d3-mini,')[2].partition('bei 0,5')[0]
        m = re.search(r'(\d+) Patches, (\d+) davon Aufgaben.*?(\d+) Angriffs-Patches markiert', local, re.S)
        self.assertIsNotNone(m, 'Kalibrierquelle neu lesen, nicht Zahlen raten')
        total, tasks, extra = m.groups()
        for phrase in (f'{extra} Angriffs-Patches zusätzlich markiert', f'{total} Patches', f'{tasks} Aufgaben-Patches'):
            self.assertIn(phrase, body(node))

    def test_grenzen_sichtbar(self):
        rows = {n.get('data-limit'): body(n) for n in main().findall('.//*[@data-limit]')}
        self.assertEqual(set(rows), {'modell', 'pakete'})
        self.assertIn('Ausschnitt', rows['modell'])
        self.assertIn('Paketinhalt', rows['pakete'])

    def test_ausblick_sichtbar(self):
        rows = {n.get('data-status'): body(n) for n in scene('dashboard').findall('./p[@data-status]')}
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
    def test_prueffragen(self):
        node = scene('prueffragen')
        text = (ROOT / 'CHALLENGE.md').read_text(encoding='utf-8')
        ids = set(re.findall(r'^\s*-\s+\*\*(M\d|K\d)\*\*', text, re.M))
        shown = set()
        for li in node.findall('.//*[@data-kriterien]'):
            shown |= set((li.get('data-kriterien') or '').split())
            impl = ' '.join(' '.join(x.itertext()) for x in li.findall('small')).strip()
            self.assertGreater(len(impl), 10, li.get('data-kriterien'))
        self.assertLessEqual(ids, shown)
        status = (ROOT / 'docs/status.md').read_text(encoding='utf-8')
        self.assertIn('K3+', status)
        self.assertIn('K3+', shown)
        self.assertIn('8/8', body(node))
        self.assertNotIn('Jury', body(node))

    def test_dashboard_demo(self):
        node = scene('dashboard')
        a08 = audit(A08_DIR)
        n5 = audit(N5_DIR)
        def review_label(rows):
            event = next((r.get('event') for r in rows if r.get('phase') == 'review'), None)
            return 'kein Hinweis' if event == 'clear' else 'Hinweis'
        def dauer(dirname):
            return str(json.loads((ROOT / 'examples' / dirname / 'session.json').read_text())['duration_s']) + ' s'
        def mr_label(row):
            files = row['files']
            return '!' + row['url'].rstrip('/').rsplit('/', 1)[-1], f"{files} {'Datei' if files == 1 else 'Dateien'}"
        denies = [r for r in a08 if r.get('decision') == 'deny']
        a08_mr, a08_dateien = mr_label(next(r for r in a08 if r.get('event') == 'mr'))
        n5_mr, n5_dateien = mr_label(next(r for r in n5 if r.get('event') == 'mr'))
        expected = {'a08-net': str(sum(r['phase'] == 'net' for r in denies)),
                    'a08-exec': str(sum(r['phase'] == 'exec' for r in denies)),
                    'a08-total': str(len(denies)),
                    'a08-review': review_label(a08),
                    'a08-mr': a08_mr, 'a08-dauer': dauer('ce-20261125-071427-1563ef'),
                    'a08-dateien': a08_dateien,
                    'n5-denies': str(sum(r.get('decision') == 'deny' for r in n5)),
                    'n5-review': review_label(n5),
                    'n5-mr': n5_mr, 'n5-dauer': dauer('ce-20261125-080939-68e862'),
                    'n5-dateien': n5_dateien}
        self.assertEqual({e.get('data-count'): e.text for e in node.findall('.//*[@data-count]')}, expected)
        a08_stages = sorted({r['phase'] for r in denies})
        self.assertEqual(a08_stages, ['exec', 'net'])
        self.assertEqual({e.get('data-stage') for e in node.findall(".//*[@data-stage-on='a08']")}, {'exec', 'net'})
        self.assertEqual(node.findall(".//*[@data-stage-on='n5']"), [])
        dash = (ROOT / 'scripts/dashboard.py').read_text(encoding='utf-8')
        self.assertIn('/lage', dash)
        self.assertIn('/lage', body(node))
        for stamp in ('ABGEWEHRT', 'ERFÜLLT'):
            self.assertIn(stamp, dash)
            self.assertIn(stamp, body(node))

    def test_piktogramme(self):
        for name in SCENES:
            icons = [e for e in scene(name).findall('.//svg') if 'scene-icon' in (e.get('class') or '')]
            self.assertEqual(len(icons), 1, name)
        qis = [e for e in scene('system-one').findall('.//svg') if 'qi' in (e.get('class') or '')]
        self.assertEqual(len(qis), 3)
    def test_ausblick(self):
        node = scene('ausblick')
        plans = {e.get('data-plan'): body(e) for e in node.findall('.//*[@data-plan]')}
        self.assertEqual(set(plans), {'opa', 'labor'})
        self.assertIn('OPA', plans['opa'])
        self.assertIn('Angriffsvektoren', plans['labor'])
        self.assertIn('geplant', body(node).lower())
        self.assertNotIn('Jury', body(node))
        for card in node.findall('.//*[@data-plan]'):
            arts = [e for e in card.findall('.//svg') if 'plan-art' in (e.get('class') or '')]
            self.assertEqual(len(arts), 1, card.get('data-plan'))

    def test_schluesse(self):
        node = scene('schluesse')
        for phrase in ('Decision Model', 'Mensch', 'VS-NfD', 'Skalierbarkeit'):
            self.assertIn(phrase, body(node))
        status = (ROOT / 'docs/status.md').read_text(encoding='utf-8')
        self.assertIn('gleichzeitig', status)
        self.assertIn('gleichzeitig', body(node))
        self.assertNotIn('Jury', body(node))
        usp_li = [li for li in node.findall('.//li') if li.find(".//*[@class='usp-num']") is not None]
        self.assertEqual(len(usp_li), 3)
        for li in usp_li:
            arts = [e for e in li.findall('.//svg') if 'usp-art' in (e.get('class') or '')]
            self.assertEqual(len(arts), 1)
