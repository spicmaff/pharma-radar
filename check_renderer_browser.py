"""Offline browser/PDF acceptance checks; no production URLs or model calls.

Browser phase: installed Playwright + Chromium. PDF phase: installed PyMuPDF.
Run against the rendered adapter fixtures, without installing dependencies.
"""
import argparse
import json
import os
import re
import tempfile
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

NAMES = ['capivasertib-result-view', 'olaparib-public-replay-result-view',
         'olaparib-ordinary-deep-result-view', 'archived-demo-view']

STATE = r'''() => ({
 selected:[...document.querySelectorAll('[data-section]')].filter(e=>e.getAttribute('aria-pressed')==='true').map(e=>e.dataset.section),
 panels:[...document.querySelectorAll('[data-panel]')].map(e=>e.hidden),
 details:[...document.querySelectorAll('details')].map(e=>e.open),
 hidden:[...document.querySelectorAll('[data-scope-group],[data-subgroup],.rd-data-row,.rd-detail-row')].map(e=>e.hidden),
 filter:document.getElementById('rd-filter').value,
 count:document.getElementById('rd-match-count').textContent
})'''

CAPTURE_PRINT = r'''() => {
 window.__printAudit=[];
 window.addEventListener('beforeprint',()=>{
  const root=document.querySelector('.rd-app');
  const styles=[];
  for(const selector of ['.rd-print-value','.rd-unknown','.rd-source-note','.rd-print-policy','.rd-catalog-entry','.rd-print-interval','a','.rd-label']){
   const el=[...root.querySelectorAll(selector)].find(e=>e.getClientRects().length&&getComputedStyle(e).display!=='none');
   if(el){const cs=getComputedStyle(el);styles.push({selector,color:cs.color,fontSize:cs.fontSize,background:cs.backgroundColor});}
  }
  const rows=[...root.querySelectorAll('.rd-print-row')];
  window.__printAudit.push({
   media:matchMedia('print').matches,
   panels:[...root.querySelectorAll('[data-panel]')].map(e=>({name:e.dataset.panel,visible:!!e.getClientRects().length&&getComputedStyle(e).display!=='none'})),
   all_groups_open:[...root.querySelectorAll('[data-scope-group]')].every(e=>e.open&&!e.hidden),
   all_rows_visible:rows.every(e=>!e.hidden&&e.getClientRects().length),
   ids:rows.map(e=>e.querySelector('th>b').textContent),
   labels:rows.map(e=>e.querySelector('th').textContent.trim()),
   values:rows.map(e=>e.querySelector('.rd-print-value').textContent.trim()),
   intervals:[...root.querySelectorAll('.rd-print-interval')].map(e=>e.textContent.trim()),
   headings:[...root.querySelectorAll('[data-panel]>h2')].map(e=>e.textContent.trim()),
   source_ids:[...root.querySelectorAll('.rd-source')].map(e=>e.dataset.sourceCode),
   notes:[...root.querySelectorAll('.rd-note-catalog .rd-catalog-entry')].map(e=>e.textContent.trim()),
   source_warnings:[...root.querySelectorAll('.rd-source-group>.rd-source-note')].map(e=>e.textContent.trim()),
   validations:[...root.querySelectorAll('.rd-validation-catalog .rd-catalog-entry')].map(e=>e.textContent.trim()),
   scopes:[...root.querySelectorAll('.rd-scope-table tbody tr')].map(e=>e.textContent.trim()),
   footer:root.querySelector('footer').textContent.trim(),
   print_policy:root.querySelector('.rd-print-policy').textContent.trim(),
   styles
  });
 });
}'''


def browser_phase(args):
    from playwright.sync_api import sync_playwright
    temp = args.out / 'browser-tmp'
    temp.mkdir(parents=True, exist_ok=True)
    os.environ['TMPDIR'] = str(temp)
    tempfile.tempdir = str(temp)
    all_results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.browser, headless=True)
        for name in NAMES:
            path = args.html_dir / (name + '.html')
            if not path.exists():
                raise FileNotFoundError('Required rendered fixture missing: ' + str(path))
            case_out = args.out / name
            case_out.mkdir(exist_ok=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.set_default_timeout(60000)
            errors, requests, layout = [], [], []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('request', lambda r: requests.append(r.url) if r.url.startswith(('http:', 'https:')) else None)
            page.route('http**', lambda route: route.abort())
            start = time.monotonic()
            page.goto(path.resolve().as_uri(), wait_until='load')
            load_seconds = time.monotonic() - start
            assert page.locator('iframe').count() == 0
            assert page.locator('script').count() == 1
            expected_rows = page.locator('.rd-data-row').count()
            for width in [360, 768, 1440]:
                page.set_viewport_size({'width': width, 'height': 1000})
                for section in ['results', 'models', 'economy', 'sources']:
                    button = page.locator('[data-section="' + section + '"]')
                    button.focus()
                    page.keyboard.press('Enter')
                    assert button.get_attribute('aria-pressed') == 'true'
                    visible = page.locator('[data-panel]:visible').count()
                    measure = page.evaluate('''() => ({
                      viewport:innerWidth, scroll:document.documentElement.scrollWidth,
                      focus:getComputedStyle(document.activeElement).outlineStyle,
                      clipped:[...document.querySelectorAll('.rd-tabs button,.rd-section h2,summary')]
                       .filter(e=>e.getClientRects().length&&e.scrollWidth>e.clientWidth+2)
                       .slice(0,10).map(e=>e.textContent.slice(0,100))
                    })''')
                    assert visible == 1, (name, section, 'wrong visible panels')
                    assert measure['scroll'] <= width + 1, (name, width, section, measure)
                    assert measure['focus'] != 'none', (name, width, section, 'keyboard focus missing')
                    assert not measure['clipped'], (name, width, section, measure['clipped'])
                    layout.append({'width': width, 'section': section, **measure})
            page.locator('[data-section="results"]').click()
            first_link = page.locator('#rd-results .rd-data-row a[href^="#source-"]').first
            if first_link.count():
                first_link.click()
                assert page.locator('[data-section="sources"]').get_attribute('aria-pressed') == 'true'
            page.locator('[data-section="results"]').click()
            first_detail = page.locator('#rd-results .rd-detail-row details').first
            if first_detail.count():
                first_detail.locator('summary').click()
                assert first_detail.get_attribute('open') is not None
            page.locator('#rd-filter').fill('NO_MATCH_RENDERER_ACCEPTANCE_62481')
            assert page.evaluate('''() => [...document.querySelectorAll('.rd-data-row')].filter(e=>!e.hidden).length''') == 0
            assert ('0 из ' + str(expected_rows)) in page.locator('#rd-match-count').inner_text()
            page.locator('[data-section="models"]').click()
            before = page.evaluate(STATE)
            page.evaluate(CAPTURE_PRINT)
            page.emulate_media(media='print')
            print_start = time.monotonic()
            page.pdf(path=str(case_out / 'dossier.pdf'), format='A4', print_background=True, prefer_css_page_size=True)
            print_seconds = time.monotonic() - print_start
            page.emulate_media(media='screen')
            after = page.evaluate(STATE)
            captures = page.evaluate('window.__printAudit')
            assert before == after, (name, 'afterprint failed to restore filter / details / panel')
            assert captures and all(c['media'] and c['all_groups_open'] and c['all_rows_visible'] for c in captures)
            assert all(all(p['visible'] for p in c['panels']) for c in captures)
            assert len(captures[-1]['ids']) == expected_rows
            assert not errors, (name, errors)
            assert not requests, (name, requests)
            page.locator('#rd-filter').fill('')
            page.locator('[data-section="results"]').click()
            page.screenshot(path=str(case_out / 'screen-wide.png'), full_page=False)
            page.set_viewport_size({'width': 360, 'height': 1000})
            page.screenshot(path=str(case_out / 'screen-mobile.png'), full_page=False)
            result = {'name': name, 'rows': expected_rows, 'load_seconds': load_seconds,
                      'print_seconds': print_seconds, 'restored': before == after,
                      'layout': layout, 'errors': errors, 'external_requests': requests,
                      'capture': captures[-1]}
            (case_out / 'browser-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
            all_results.append({k: v for k, v in result.items() if k != 'capture'})
            page.close()
            print(json.dumps({'name': name, 'rows': expected_rows, 'load_seconds': round(load_seconds, 2), 'print_seconds': round(print_seconds, 2), 'passed': True}), flush=True)
        browser.close()
    (args.out / 'browser-summary.json').write_text(json.dumps(all_results, ensure_ascii=False, indent=2))


def compact(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def printed_labels(path):
    class Labels(HTMLParser):
        def __init__(self):
            super().__init__(); self.row = False; self.cell = False; self.buffer = []; self.labels = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'tr':
                self.row = attrs.get('class') == 'rd-print-row'
            if self.row and tag == 'th':
                self.cell = True; self.buffer = []

        def handle_data(self, data):
            if self.row and self.cell:
                self.buffer.append(data)

        def handle_endtag(self, tag):
            if tag == 'th' and self.row and self.cell:
                self.labels.append(''.join(self.buffer).strip()); self.cell = False
            if tag == 'tr':
                self.row = False
    parser = Labels(); parser.feed(path.read_text()); return parser.labels


def pdf_phase(args):
    import fitz
    reports = []
    for name in NAMES:
        case_out = args.out / name
        if not (case_out / 'dossier.pdf').exists():
            raise FileNotFoundError('Required browser PDF missing: ' + str(case_out / 'dossier.pdf'))
        capture = json.loads((case_out / 'browser-check.json').read_text())['capture']
        if 'labels' not in capture:
            # Allows a stronger text assertion on already captured, byte-identical HTML.
            capture['labels'] = printed_labels(args.html_dir / (name + '.html'))
        document = fitz.open(case_out / 'dossier.pdf')
        text = '\n'.join(page.get_text() for page in document)
        (case_out / 'dossier.txt').write_text(text)
        plain = compact(text)
        empty, small, outside, white = [], [], [], []
        for number, page in enumerate(document, 1):
            if not page.get_text().strip():
                empty.append(number)
            for block in page.get_text('dict')['blocks']:
                for line in block.get('lines', []):
                    for span in line.get('spans', []):
                        if not span['text'].strip():
                            continue
                        if span['size'] < 7.99:
                            small.append({'page': number, 'text': span['text'][:80], 'size': span['size']})
                        if span['color'] == 0xFFFFFF:
                            white.append({'page': number, 'text': span['text'][:80]})
                        x0, y0, x1, y1 = span['bbox']
                        if x0 < -1 or y0 < -1 or x1 > page.rect.width + 1 or y1 > page.rect.height + 1:
                            outside.append({'page': number, 'text': span['text'][:80], 'bbox': span['bbox']})
        checks = {}
        for key in ['labels', 'values', 'intervals', 'headings', 'notes', 'source_warnings', 'validations', 'scopes']:
            checks[key] = [value[:180] for value in capture[key] if compact(value) not in plain]
        checks['ids'] = [value for value in capture['ids'] if not re.search(r'(?<![A-Za-z0-9])' + re.escape(value) + r'(?![0-9])', text)]
        checks['source_ids'] = [value for value in capture['source_ids'] if not re.search(r'(?<![A-Za-z0-9])' + re.escape(value) + r'(?![0-9])', text)]
        for key in ['footer', 'print_policy']:
            checks[key] = [] if compact(capture[key]) in plain else [capture[key]]
        for page_number, label in [(0, 'first-page'), (len(document) - 1, 'last-page')]:
            document[page_number].get_pixmap(matrix=fitz.Matrix(1.3, 1.3)).save(case_out / (label + '.png'))
        result = {'name': name, 'pages': len(document), 'empty_pages': empty,
                  'small_fonts': small[:20], 'text_outside_page': outside[:20],
                  'white_text': white[:20], 'missing': checks,
                  'all_critical_text_present': not any(checks.values())}
        reports.append(result)
        (case_out / 'pdf-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        assert not empty, (name, 'empty pages', empty)
        assert not small, (name, 'font below 8 pt', small[:5])
        assert not outside, (name, 'text outside page', outside[:5])
        assert not white, (name, 'white text on light print palette', white[:5])
        assert not any(checks.values()), (name, 'missing critical PDF text', {k: v[:3] for k, v in checks.items() if v})
        assert len(document) < 400, (name, 'unreasonably long compact appendix', len(document))
        print(json.dumps({'name': name, 'pages': len(document), 'passed': True}), flush=True)
    (args.out / 'pdf-summary.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['browser', 'pdf', 'all'], default='all')
    parser.add_argument('--html-dir', type=Path, default=Path(__file__).parent / 'fixtures')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--browser')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.phase in {'browser', 'all'}:
        if not args.browser:
            parser.error('--browser is required for browser phase')
        browser_phase(args)
    if args.phase in {'pdf', 'all'}:
        pdf_phase(args)


if __name__ == '__main__':
    main()
