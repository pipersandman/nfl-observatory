"""Special reports (content/reports/, scripts/special_reports.py): every report has what its
page needs, and its links to this site point at pages the site has."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import special_reports as sr  # noqa: E402

REPORTS = sr.load_reports()
SITE_PAGES = {'/', '/gameday/', '/assignments/', '/crew/', '/trends/', '/team/', '/guide/', '/dataset/', '/reports/'}
# one page per team and per crew chief, built from the data files of the same name
SITE_PAGES |= {f'/team/{p.stem}/' for p in (ROOT / 'frontend' / 'data' / 'teams').glob('*.json') if p.stem != 'index'}
SITE_PAGES |= {f'/crew/{p.stem}/' for p in (ROOT / 'frontend' / 'data' / 'referee').glob('*.json')}


def test_there_is_at_least_one_report():
    assert REPORTS


@pytest.mark.parametrize('r', REPORTS, ids=lambda r: r['slug'])
def test_report_is_complete(r):
    for key in ('headline', 'title', 'description', 'dek', 'published', 'ogImage', 'keyFinding'):
        assert r.get(key), f'{r["slug"]}: meta.json needs "{key}"'
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['published'])
    assert len(r['description']) <= 200, 'search and social sites cut longer descriptions'
    assert (ROOT / 'frontend' / r['ogImage'].lstrip('/')).is_file(), 'share image missing'
    html = sr.report_html(r)
    assert '{{include' not in html, 'an {{include ...}} was not filled in'
    assert html.count('<h1') == 1


@pytest.mark.parametrize('r', REPORTS, ids=lambda r: r['slug'])
def test_report_links(r):
    html = sr.report_html(r)
    for href in re.findall(r'href="([^"]*)"', html):
        if href.startswith('/'):
            assert href.split('#')[0] in SITE_PAGES | {x['path'] for x in REPORTS}, f'no such page: {href}'
        else:
            assert href.startswith('https://'), f'not a full https link: {href}'
    # links to other sites open in a new tab; links to this site don't
    assert not re.search(r'<a href="https?://[^"]+"(?! target="_blank" rel="noopener")', html)
    assert not re.search(r'<a [^>]*href="/[^"]*"[^>]*target=', html)


def test_wording_rule():
    """CLAUDE.md, data rule 5: describe, don't accuse."""
    for r in REPORTS:
        text = re.sub(r'<[^>]+>', ' ', sr.report_html(r)).lower()
        for word in ('lenient', 'biased', 'rigged', 'cost them the game'):
            assert word not in text, f'{r["slug"]}: "{word}"'
