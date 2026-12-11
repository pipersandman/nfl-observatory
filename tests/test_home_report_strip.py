"""The home page points to the newest special report (#258): a one-line strip under the
summary, filled at build time, and a footer link to /reports/."""

import inspect
import re
from pathlib import Path

import build_static

ROOT = Path(__file__).resolve().parent.parent
HOME = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
MARKERS = '<!-- SEO:REPORT --><!-- /SEO:REPORT -->'


def _fill(tmp_path, monkeypatch, reports):
    (tmp_path / 'index.html').write_text(f'<div class="tldr-strip">{MARKERS}</div>', encoding='utf-8')
    monkeypatch.setattr(build_static, 'ROOT', tmp_path)
    monkeypatch.setattr(build_static, 'REPORTS', reports)
    build_static.home_prefill()
    return (tmp_path / 'index.html').read_text(encoding='utf-8')


def test_committed_home_has_an_empty_report_block_in_the_summary_strip():
    assert MARKERS in HOME                       # no headline committed: the build fills it
    strip = HOME.split('<div class="container tldr-strip">')[1].split('</div>')[0]
    assert MARKERS in strip


def test_build_fills_the_newest_report(tmp_path, monkeypatch):
    reports = [{'path': '/reports/newest/', 'headline': 'Newest & best'}, {'path': '/reports/older/', 'headline': 'Older'}]
    out = _fill(tmp_path, monkeypatch, reports)
    block = out.split('<!-- SEO:REPORT -->')[1].split('<!-- /SEO:REPORT -->')[0]
    assert 'class="rp-callout"' in block
    assert '<a href="/reports/newest/">Newest &amp; best</a>' in block
    assert '<a class="rp-callout-all" href="/reports/">All reports' in block
    assert 'Older' not in block


def test_build_writes_nothing_when_there_are_no_reports(tmp_path, monkeypatch):
    assert _fill(tmp_path, monkeypatch, []) == f'<div class="tldr-strip">{MARKERS}</div>'


def test_home_footer_links_special_reports_between_data_and_about():
    footer = HOME.split('<div class="footer-links">')[1].split('</div>')[0]
    hrefs = re.findall(r'<a href="([^"]+)">', footer)
    i = hrefs.index('/reports/')
    assert hrefs[i - 1:i + 2] == ['/dataset/', '/reports/', '/guide/#about']


def test_trends_strip_sits_above_the_charts():
    # /trends/ shows the newest report under the summary, above every chart (#261)
    src = inspect.getsource(build_static.trends_page)
    assert src.index('{report_callout()}') < src.index('{BLOCKS_HERE}')
