"""The same per-game rate reads the same on the home page, in its pop-ups, on its charts and on the static pages (#309).
Draws all of them from the data in frontend/data (app.js in Node, build_static.py here) and compares the text.
No network and no secrets."""
import json
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

import build_static as bs
import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'frontend' / 'data'
APP = ROOT / 'frontend' / 'js' / 'app.js'
STATIC = (ROOT / 'scripts' / 'build_static.py').read_text(encoding='utf-8')
NODE = shutil.which('node')
NUM = r'(-?[\d,]+(?:\.\d+)?|—)'


def short(kind):
    return kind.replace('Offensive ', 'Off. ').replace('Defensive ', 'Def. ')


def pairs(html):
    """A pop-up's paired bars: [(type or quarter, this season, before)]."""
    return re.findall(rf'pair-label">([^<]*)</div>.*?pair-cur">{NUM}</span> <span class="pair-prior-val">{NUM}</span>', html)


def squash(html):
    return re.sub(r'\s+', ' ', html)


def cells(html, heading=''):
    """Rows of the first table after a heading, as plain text."""
    at = html.index(heading)
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', html[at:html.index('</table>', at)], re.S)
    return [[re.sub(r'<[^>]+>', '', c).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', r, re.S)] for r in rows]


@pytest.fixture(scope='module')
def places():
    """{(who, period, rate): {place: text}} for every rate shown in more than one place."""
    if 'leagueTeamGames' not in json.loads((DATA / 'teams' / 'index.json').read_text(encoding='utf-8')):
        pytest.skip('the data was written before #309: no counts to round from until the next data run')
    assert NODE, 'Node is needed here: this check may skip only while the data has no counts'
    app = json.loads(subprocess.run([NODE, str(ROOT / 'tests' / 'render_app.mjs'), str(APP), str(DATA)],
                                    capture_output=True, text=True, encoding='utf-8', check=True).stdout)
    pages = {}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bs, 'page', lambda path, title, description, body, *a, **k: pages.setdefault(path, squash(body)))
        bs.team_pages()
        bs.crew_pages()
        bs.trends_page()
    seen = defaultdict(dict)

    def put(who, period, metric, place, text):
        seen[who, period, metric][place] = text

    def stats(path):
        """A static page's tiles: [(label, value, note)]."""
        return re.findall(r'<div><span>([^<]*)</span><b>([^<]*)</b><em>([^<]*)</em></div>', pages[path])

    def bars(who, periods, place, html, last):
        found = re.findall(rf'cc-value">{NUM}</div> <div class="cc-yards">{NUM}(?: yds)?</div>(?: <div class="cc-yards">{NUM}</div>)?', html)
        assert len(found) == len(periods), (who, place, len(found))
        for period, values in zip(periods, found, strict=True):
            for metric, text in zip(('flags', 'yards', last), values, strict=True):
                if text and text != '—':
                    put(who, period, metric, place, text)

    # Teams: card, pop-up, team page, the /team/ table
    for key, html in app['teamCards'].items():
        for card in squash(html).split("onclick=\"openTeamModal('")[1:]:
            abbr = card.split("'")[0]
            flags, yards, league, base = re.search(
                rf'pv-total">{NUM}</div>.*?· {NUM} yds.*?vs league avg {NUM}<.*? {NUM}/g', card).groups()
            put(abbr, 'current', 'flags', 'card', flags)
            put(abbr, 'current', 'yards', 'card', yards)
            put(abbr, key, 'flags', 'card', base)
            put('league', 'current', 'flags per team', 'card', league)
    for abbr, by_key in app['teams'].items():
        for key, html in by_key.items():
            html = squash(html)
            bars(abbr, ('current', key), 'pop-up', html[:html.index('cc-changes')], 'drawn')
            drawn_at, quarters_at = html.find('What they draw from'), html.index('When they get flagged')
            committed = html[html.index('What they get flagged for'):drawn_at if drawn_at > 0 else quarters_at]
            # The pop-up's first table of types is the bars; 'Which calls are rising' follows it
            for name, now, before in pairs(committed) + re.findall(
                    rf'<td><strong>([^<]*)</strong> <span class="modal-muted">\(\d+\)</span></td> <td><strong>{NUM}</strong></td> <td class="season-prev">{NUM}</td>', committed):
                place = f'pop-up ({key}) ' + ('bars' if (name, now, before) in pairs(committed) else 'rising table')
                put(abbr, 'current', f'type: {name}', place, now)
                put(abbr, key, f'type: {name}', place, before)
            if drawn_at > 0:
                for name, now, before in pairs(html[drawn_at:quarters_at]):
                    put(abbr, 'current', f'type drawn: {name}', f'pop-up ({key})', now)
                    put(abbr, key, f'type drawn: {name}', f'pop-up ({key})', before)
            for name, now, before in pairs(html[quarters_at:]):
                put(abbr, 'current', f'quarter: {name}', f'pop-up ({key})', now)
                put(abbr, key, f'quarter: {name}', f'pop-up ({key})', before)
            for name, flags in re.findall(rf'<td><strong>([^<]*)</strong></td><td>\d+</td> <td>{NUM} ', html):
                put(abbr, name, 'flags', f'pop-up ({key})', flags)
        path = f'/team/{abbr}/'
        flags, drawn, yards, _ = stats(path)
        put(abbr, 'current', 'flags', 'page', flags[1])
        put('league', 'current', 'flags per team', f'page {abbr}', flags[2].split()[-1])
        put(abbr, 'current', 'drawn', 'page', drawn[1])
        put(abbr, 'current', 'yards', 'page', yards[1])
        put(abbr, 'lastSeason', 'yards', 'page', yards[2].split()[-1])
        if 'Most common penalties' in pages[path]:
            for name, now, before in filter(None, cells(pages[path], 'Most common penalties')):
                put(abbr, 'current', f'type: {short(name)}', 'page', now)
                put(abbr, 'all', f'type: {short(name)}', 'page', before)
        if 'By crew chief' in pages[path]:
            for name, _, flags in filter(None, cells(pages[path], 'By crew chief')):
                put(abbr, name, 'flags', 'page', flags)
    abbrs = re.findall(r'/team/([A-Z]+)/', pages['/team/'].split('</table>')[0].split('<table')[1])
    for abbr, row in zip(abbrs, (r for r in cells(pages['/team/'], '<table') if r), strict=True):
        put(abbr, 'current', 'flags', '/team/', row[3])
        put(abbr, 'lastSeason', 'flags', '/team/', row[4])

    # Crew chiefs: card, pop-up, crew style tiles, chart, crew page, the /crew/ table
    season = json.loads((DATA / 'season_comparison.json').read_text(encoding='utf-8'))
    slug_of = {c['name']: c['slug'] for c in season['crewChiefs'] + season['inactiveCrewChiefs']}
    active = {c['slug'] for c in season['crewChiefs']}
    for card in squash(app['crewCards']).split("onclick=\"openRefereeModal('")[1:]:
        slug = card.split("'")[0]
        if slug in active:
            bars(slug, ('current', 'lastSeason', 'all'), 'card', card, 'yards per flag')
    for slug in active:
        html = squash(app['crews'][slug])
        bars(slug, ('current', 'lastSeason', 'all'), 'pop-up', html[:html.index('cc-changes')], 'yards per flag')
        for name, now, before in pairs(html):
            put(slug, 'current', f'type or quarter: {name}', 'pop-up', now)
            put(slug, 'all', f'type or quarter: {name}', 'pop-up', before)
        said, league = re.search(rf'is calling <strong>{NUM}</strong>.*?league average of <strong>{NUM}</strong>', html).groups()
        put(slug, 'current', 'flags', 'pop-up sentence', said)
        put('league', 'current', 'flags', f'pop-up sentence {slug}', league)
        for label, metric in (('Flags / game', 'flags'), ('Yards / flag', 'yards per flag')):
            if (tile := re.search(rf'<span>{label}</span><b>{NUM}</b><em>league {NUM}</em>', html)) and f'{season["currentSeason"]} regular season' in html:
                put(slug, 'current', metric, 'crew style', tile[1])
                put('league', 'current', metric, f'crew style {slug}', tile[2])
        flags, yards, last, career = stats(f'/crew/{slug}/')
        put(slug, 'current', 'flags', 'page', flags[1])
        put(slug, 'current', 'yards', 'page', yards[1])
        put(slug, 'lastSeason', 'flags', 'page', last[1])
        put(slug, 'all', 'flags', 'page', career[1])
        put('league', 'current', 'flags', f'page {slug}', flags[2].split()[-1])
    for slug, html in app['crewStyles'].items():
        flags, per_flag = re.search(rf'Unadjusted: {NUM} flags per game, {NUM} yards per flag', html).groups()
        put(slug, 'all', 'flags', 'crew style footnote', flags)
        put(slug, 'all', 'yards per flag', 'crew style footnote', per_flag)
    for scope, rows in app['crewChart'].items():
        for r in rows:
            put(slug_of[r['label']], scope, 'flags', 'chart', r['bar'].split()[0])
            put(slug_of[r['label']], scope, 'flags', 'chart tooltip', r['tip'].split()[0])

    # League by season: chart, its tooltips, the /trends/ table
    for r in app['seasonChart']:
        put(r['label'], r['set'], 'league flags', 'chart', r['bar'])
        put(r['label'], r['set'], 'league flags', 'chart tooltip', re.search(rf': {NUM} flags', r['tip'])[1])
    for row in cells(pages['/trends/'], 'Full season'):
        if row and re.fullmatch(r'\d{4}', row[0]):
            for i, text in ((0, row[2]), (1, row[3])):
                if (row[0], i, 'league flags') in seen and text != '—':
                    put(row[0], i, 'league flags', '/trends/', text)
    # Yards per flag: the style map and the year-by-year chart (a difference from the league)
    for r in app['styleMap']:
        name, flags, per_flag = re.match(rf'(.*): {NUM} flags/game · {NUM} yds/flag', r['tip']).groups()
        put(slug_of[name], 'current', 'flags', 'style map', flags)
        put(slug_of[name], 'current', 'yards per flag', 'style map', per_flag)
    for slug, tips in app['styleYears'].items():
        for tip in tips:
            year, diff = re.match(rf'(\w+): .*, \+?{NUM} yds/flag', tip).groups()
            put(slug, year, 'yards per flag vs league', 'year chart', diff)

    # League penalty types and quarters: home page table and chart, /trends/
    trends = json.loads((DATA / 'type_trends.json').read_text(encoding='utf-8'))
    for key, html in app['rising'].items():
        for name, now, before, change in re.findall(
                rf'<td><strong>([^<]*)</strong> <span class="modal-muted">[\d,]+ this season</span></td> <td><strong>{NUM}</strong></td> '
                rf'<td class="season-prev">{NUM}</td> <td><span class="season-delta[^"]*">\+?{NUM}</span>', squash(html)):
            put('league', 'current', f'type: {name}', f'home ({key})', now)
            put('league', key, f'type: {name}', 'home', before)
            put('league', key, f'type change: {name}', 'home', change)
            assert float(change) == pytest.approx(float(now) - float(before)), name
    for name, now, before, change in filter(None, cells(pages['/trends/'], 'Which penalties are increasing?')):
        put('league', 'current', f'type: {name}', '/trends/', now)
        put('league', trends['defaultComparison'], f'type: {name}', '/trends/', before)
        put('league', trends['defaultComparison'], f'type change: {name}', '/trends/', change.lstrip('+'))
    for scope, rows in app['quarterChart'].items():
        for r in rows:
            put('league', scope, f"quarter: {r['label']}", 'chart', r['bar'])
            put('league', scope, f"quarter: {r['label']}", 'chart tooltip', r['tip'].split()[0])
    for name, text in re.findall(r'(Q\d) (\d\.\d+)', pages['/trends/'][pages['/trends/'].index('flags per game by quarter'):][:90]):
        put('league', 'all', f'quarter: {name}', '/trends/', text)
    return {k: {p: t for p, t in v.items() if t != '—'} for k, v in seen.items()}


def test_every_rate_reads_the_same_everywhere(places):
    shared = {k: v for k, v in places.items() if len(v) > 1}
    assert len(shared) > 2000
    assert {m.split(':')[0] for *_, m in shared} == {'flags', 'yards', 'drawn', 'yards per flag', 'flags per team', 'league flags',
                                                      'type', 'type change', 'type drawn', 'quarter'}
    assert {k: v for k, v in shared.items() if len(set(v.values())) > 1} == {}


def test_every_rate_shows_its_decimals(places):
    """One for flags, yards and yards per flag; two for a penalty type or a quarter."""
    def wrong(metric, text):
        return not re.fullmatch(r'-?[\d,]+\.\d' + (r'\d' if re.match('type|quarter', metric) else ''), text)
    assert {k: v for k, v in places.items() if any(wrong(k[2], t) for t in v.values())} == {}


def test_no_stored_per_game_rate_is_rounded_for_display():
    """fmtNum(block.perGame, 1) rounds a rate that was already rounded when it was stored: use rateText() or rate()."""
    fields = '|'.join(f for f in bs.RATE_COUNTS if f not in ('avg', 'early'))
    app = APP.read_text(encoding='utf-8')
    assert re.findall(rf'fmtNum\([^()]*\.(?:{fields})\b[^()]*\)', app) == []
    assert re.findall(r'fmtNum\([^()]*(?:PerGame|yardsPerFlag\w*)\b[^()]*\)', re.sub(r'pointsCostPerGame', '', app)) == []
    found = re.findall(rf'f[12]\([^()]*[\'"](?:{fields})[\'"]', STATIC)
    # Season-adjusted career rates aren't a count divided by games
    assert found == ["f1(c['perGame'"]
    counts = {f: tuple(re.findall(r"'(\w+)'", v)) for f, v in re.findall(
        r'(\w+): (\[[^\]]+\])', app[app.index('const RATE_COUNTS = {'):app.index('\n};', app.index('const RATE_COUNTS = {'))])}
    assert counts == bs.RATE_COUNTS, 'app.js and build_static.py must read the same counts'
