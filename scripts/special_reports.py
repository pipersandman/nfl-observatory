"""Special reports: one-off articles at /reports/ and /reports/<slug>/
====================================================================
Each report is a folder in content/reports/<slug>/:

  meta.json    headline, description, date, share image, key finding, stat tiles,
               related pages, sources
  body.html    the article text (plain HTML: p, h2, ul, figure, a)
  *.svg/*.html pieces body.html pulls in with {{include file-name}}

build_static.py calls report_pages(), which builds every report and the /reports/
list through the same page() as the rest of the site, so the menu, analytics,
footer and sitemap come along. To add a report: copy a folder, edit the two files,
put a 1200x630 share image at frontend/img/reports/<slug>.png, merge.

Standard library only. The build stops with a clear message if a report links to a
page of this site that doesn't exist, or is missing its share image.
"""
import json
import re
from datetime import date
from html import escape as e
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parent.parent
CONTENT = REPO / 'content' / 'reports'
SITE = 'https://nflobservatory.com'

INCLUDE_RE = re.compile(r'\{\{include ([\w.-]+)\}\}')
HREF_RE = re.compile(r'href="([^"]*)"')
A_EXTERNAL_RE = re.compile(r'<a href="(https?://[^"]+)"')


def long_date(iso):
    d = date.fromisoformat(iso)
    return f'{d:%B} {d.day}, {d.year}'


def load_reports():
    """Every report, newest first."""
    out = []
    for meta in sorted(CONTENT.glob('*/meta.json')):
        r = json.loads(meta.read_text(encoding='utf-8'))
        if r['slug'] != meta.parent.name:
            raise ValueError(f"{meta}: slug '{r['slug']}' must match its folder name")
        r['dir'] = meta.parent
        r['path'] = f"/reports/{r['slug']}/"
        out.append(r)
    return sorted(out, key=lambda r: r['published'], reverse=True)


def _body(r):
    text = (r['dir'] / 'body.html').read_text(encoding='utf-8')
    text = INCLUDE_RE.sub(lambda m: (r['dir'] / m.group(1)).read_text(encoding='utf-8').strip(), text)
    # links to other sites open in a new tab
    return A_EXTERNAL_RE.sub(r'<a href="\1" target="_blank" rel="noopener"', text)


def _share(r):
    url = SITE + r['path']
    text = r.get('shareText') or r['headline']
    x = f"https://twitter.com/intent/tweet?text={quote(text)}&url={quote(url, safe='')}&via=NFLObservatory"
    reddit = f"https://www.reddit.com/submit?url={quote(url, safe='')}&title={quote(r['headline'])}"
    copy = (f"navigator.clipboard.writeText('{url}').then(() => {{ this.textContent = 'Link copied'; "
            f"setTimeout(() => this.textContent = 'Copy link', 2000); }})")
    return (f'<div class="rp-share" aria-label="Share this report"><span>Share</span>'
            f'<a href="{e(x)}" target="_blank" rel="noopener">Post on X</a>'
            f'<a href="{e(reddit)}" target="_blank" rel="noopener">Reddit</a>'
            f'<button type="button" onclick="{e(copy)}">Copy link</button></div>')


def report_html(r):
    """The page body for one report (goes inside the site's page shell)."""
    stats = ''.join(f"<div><span>{e(s['label'])}</span><b>{e(s['value'])}</b><em>{e(s['note'])}</em></div>" for s in r.get('stats', []))
    related = ''.join(f"<a class=\"rp-card\" href=\"{e(x['href'])}\"><strong>{e(x['title'])} →</strong><span>{e(x['text'])}</span></a>"
                      for x in r.get('related', []))
    sources = ''.join(f'<li>{e(outlet)}: <a href="{e(url)}" target="_blank" rel="noopener">{e(what)}</a></li>'
                      for outlet, what, url in r.get('sources', []))
    through = f" · Data through {e(r['dataThrough'])}" if r.get('dataThrough') else ''
    updated = f" · Updated {long_date(r['updated'])}" if r.get('updated') else ''
    return f"""<article class="rp">
        <header class="rp-head">
            <p class="rp-kicker">{e(r.get('kicker', 'Special report'))}</p>
            <h1 class="section-title">{e(r['headline'])}</h1>
            <p class="rp-dek">{e(r['dek'])}</p>
            <p class="rp-meta">NFL Officiating Observatory · <time datetime="{r['published']}">{long_date(r['published'])}</time>{updated}{through}</p>
            {_share(r)}
        </header>
        <div class="st-tldr"><span class="st-tldr-label">KEY FINDING</span><p>{e(r['keyFinding'])}</p></div>
        <div class="st-stats rp-stats">{stats}</div>
        <div class="rp-body">
{_body(r)}
        </div>
        {_share(r)}
        <section class="rp-sources" id="sources"><h2>Sources</h2><ol>{sources}</ol></section>
        <section class="rp-related"><h2>Keep exploring</h2><div class="rp-cards">{related}</div>
            <p class="st-open"><a class="st-btn" href="/reports/">All special reports →</a></p></section>
    </article>"""


def report_schema(r):
    url = SITE + r['path']
    org = {'@type': 'Organization', 'name': 'NFL Officiating Observatory', 'url': SITE + '/'}
    return [{'@context': 'https://schema.org', '@type': 'Article', 'headline': r['headline'], 'description': r['description'],
             'datePublished': r['published'], 'dateModified': r.get('updated') or r['published'], 'image': SITE + r['ogImage'],
             'mainEntityOfPage': url, 'author': org, 'publisher': org}]


def index_html(reports):
    cards = ''.join(
        f"""<a class="rp-index-card" href="{r['path']}">
            <span class="rp-kicker">{e(r.get('kicker', 'Special report'))} · {long_date(r['published'])}</span>
            <strong>{e(r['headline'])}</strong>
            <span>{e(r['description'])}</span>
            <em>Read the report →</em></a>""" for r in reports)
    return f"""<h1 class="section-title">NFL Officiating Special Reports</h1>
    <p class="section-subtitle">Longer studies of NFL penalties and officiating, built from play-by-play data, with the method and sources shown.</p>
    <div class="rp-index">{cards}</div>
    <p class="st-note">For numbers that update every week, see <a href="/trends/">Penalty Trends</a>, <a href="/crew/">Crew Chiefs</a> and <a href="/team/">Team Penalty Stats</a>.</p>"""


def check_report(r, body, frontend, known_paths):
    """Stop the build on a broken link to this site or a missing share image."""
    if not (frontend / r['ogImage'].lstrip('/')).is_file():
        raise ValueError(f"{r['slug']}: share image {r['ogImage']} not found under frontend/")
    for href in HREF_RE.findall(body):
        if not href.startswith('/'):
            continue
        path, _, frag = href.partition('#')
        if path not in known_paths:
            raise ValueError(f"{r['slug']}: link to {href}, but this site has no page {path}")
        if frag and path != '/':            # the home page's sections are checked by its own tests
            target = frontend / path.strip('/') / 'index.html'
            if f'id="{frag}"' not in target.read_text(encoding='utf-8'):
                raise ValueError(f"{r['slug']}: link to {href}, but {path} has no section #{frag}")
