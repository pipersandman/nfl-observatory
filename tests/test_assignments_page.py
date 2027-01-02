"""/assignments/ in every state (#157): title, H1, description, dateModified, the one
assignments table, and the same wording in the app. Text approved by Ty, 2027-01-01."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import assignments_text as at

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / 'frontend' / 'js' / 'app.js').read_text(encoding='utf-8')
INDEX = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
NODE = shutil.which('node')
NAME = 'Week 18, 2026 NFL Referee Assignments'


def game(gid='g1', day='2027-01-10', time='13:00', crew='Shawn Hochuli', total=13.2):
    return {'gameId': gid, 'gameday': day, 'gametime': time, 'network': 'FOX',
            'awayTeam': {'abbr': 'PHI', 'name': 'Philadelphia Eagles'},
            'homeTeam': {'abbr': 'WAS', 'name': 'Washington Commanders'},
            'crew': {'name': crew, 'slug': 'x'}, 'projection': {'total': total, 'range': [9, 18]}}


def preview(missing=0, games=None):
    games = games or [game()]
    return {'season': 2026, 'week': 18, 'games': games,
            'assignments': {'assigned': 16 - missing, 'games': 16, 'notAssigned': missing}}


LAST = {'week': 17, 'games': [{**game(), 'flags': 12, 'projected': 13.2, 'range': [9, 18]}]}


def latest(state, last=LAST, **kw):
    return {'season': 2026, 'week': 18, 'state': state, 'lastWeek': last, 'crewsChangedAt': '2027-01-05T19:05:03+00:00', **kw}


STATES = {
    'all assigned': (latest('assignments', None), preview(), NAME,
                     "Week 18, 2026 NFL referee assignments: who is refereeing each game still to play, with kickoff, TV, "
                     "the referee's flags per game and projected flags."),
    'some assigned': (latest('assignments', None), preview(4), NAME,
                      'Week 18, 2026 NFL referee assignments: 12 of 16 games still to play have a referee so far. Kickoff, TV, '
                      'flags per game and projected flags.'),
    'before crews post': (latest('before-crews-post'), None, NAME,
                          "Week 18, 2026 NFL referee assignments aren't posted yet. They usually post on Tuesday. See who "
                          'refereed each Week 17 game and its accepted penalties.'),
    'season over': (latest('season-over', {**LAST, 'week': 18}), None, NAME + ' and Results',
                    'Week 18, 2026 NFL referees: who worked each game and how many accepted penalties it had. The 2026 regular '
                    'season is over.'),
}


@pytest.mark.parametrize('state', STATES)
def test_title_h1_and_description(state):
    lat, pv, title, desc = STATES[state]
    head = at.page_head(lat, pv)
    assert head == {'title': title, 'h1': NAME, 'description': desc}
    assert head['title'].startswith(head['h1'])


def test_before_week_1_has_no_earlier_results():
    head = at.page_head({**latest('before-crews-post', None), 'week': 1}, None)
    assert head['description'] == "Week 1, 2026 NFL referee assignments aren't posted yet. They usually post on Tuesday."


# ---- the page build_static.py writes -----------------------------------------------------

@pytest.fixture
def build(monkeypatch):
    import build_static as bs

    def go(lat, pv, now=None):
        pages = {}
        monkeypatch.setattr(bs, 'page', lambda path, title, desc, body, schema=None, **kw: pages.update(
            {path: {'title': title, 'description': desc, 'body': body, 'schema': schema}}))
        monkeypatch.setattr(bs, 'prev_latest', lat)
        monkeypatch.setattr(bs, 'previews', pv)
        if now:
            monkeypatch.setattr(bs, 'NOW', now)
        bs.assignments_page()
        return pages['/assignments/']
    return go


@pytest.mark.parametrize('state', STATES)
def test_the_page_is_built_in_every_state(build, state):
    lat, pv, title, desc = STATES[state]
    p = build(lat, pv)
    assert (p['title'], p['description']) == (title, desc)
    assert p['body'].count('<h1') == 1 and f'<h1 class="section-title">{NAME}</h1>' in p['body']
    assert ('asg-table' in p['body']) == (lat['state'] == 'assignments')      # no assignments for an old week
    assert ('Projected flags' in p['body']) == (lat['state'] == 'assignments')
    assert ('Week 17 results: flags by game' in p['body']) == (state == 'before crews post')


def test_a_latest_file_from_before_157_still_works(build):
    old = {'season': 2026, 'week': 18, 'file': 'x', 'weeks': []}
    some = {'season': 2026, 'week': 18, 'assignments': {'assigned': 1, 'games': 2},
            'games': [game(), {**game('g2'), 'crew': None}]}
    lat, pv = at.with_state(old, some)
    p = build(lat, pv)
    assert '1 of 2 games still to play has a referee so far' in p['description'] and p['body'].count('/crew/x/') + p['body'].count('Shawn Hochuli') == 1
    lat, pv = at.with_state(old, {**some, 'games': [{**game(), 'crew': None}]})
    p = build(lat, pv)
    assert "aren't posted yet" in p['description'] and 'asg-table' not in p['body']
    assert at.with_state({}, None) == ({}, None)
    new = latest('assignments', None)
    assert at.with_state(new, some) == (new, some)          # a current file passes through


def test_date_modified_is_the_crew_change_not_the_build(build):
    from datetime import datetime, timezone
    lat, pv, *_ = STATES['all assigned']
    a = build(lat, pv, datetime(2027, 1, 6, tzinfo=timezone.utc))['schema'][0]
    b = build(lat, pv, datetime(2027, 1, 9, tzinfo=timezone.utc))['schema'][0]
    assert a == b and a['@type'] == 'WebPage' and a['dateModified'] == '2027-01-05T19:05:03+00:00'
    c = build({**lat, 'crewsChangedAt': '2027-01-08T20:00:00+00:00'}, pv)['schema'][0]
    assert c['dateModified'] == '2027-01-08T20:00:00+00:00'
    assert 'dateModified' not in build({**lat, 'crewsChangedAt': None}, pv)['schema'][0]      # unknown: left out


# ---- the assignments table: once, on both pages, at every width ----------------------------

CREWS = {'Brad Allen': 8, 'Alan Eck': 7, 'Land Clark': 0}      # games this season
SEASON_DATA = {'currentSeason': 2026, 'crewChiefs': [
    {'name': n, 'slug': n.lower().replace(' ', '-'), 'current': {'games': k, 'perGame': 12.77 if k else None}}
    for n, k in CREWS.items()]}
TIMES = {'Alan Eck': '20:20', 'Brad Allen': '13:00', 'Land Clark': '16:25'}
ORDER = ['Brad Allen', 'Land Clark', 'Alan Eck']               # by kickoff


def three_games():
    games = [{**game(c, time=TIMES[c], crew=c), 'network': None if c == 'Land Clark' else 'FOX'} for c in TIMES]
    for g in games:
        g['crew']['slug'] = g['crew']['name'].lower().replace(' ', '-')
    return games


def app_html(pv):
    """assignmentsHtml(pv) as app.js draws it on the home page, run in Node."""
    def fn(name):
        i = APP.index(f'function {name}(')
        return APP[i:APP.index('\n}', i) + 2]
    js = (APP[APP.index('const WEEKDAY_SHORT'):].split('\n')[0] + '\n' + APP[APP.index('const SMALL_SAMPLE_GAMES'):].split('\n')[0]
          + '\n' + APP[APP.index('const rateText'):].split('\n')[0]
          + '\n' + APP[APP.index('const RATE_COUNTS = {'):APP.index('\n};', APP.index('const RATE_COUNTS = {')) + 3]
          + '\n' + '\n'.join(fn(n) for n in ('esc', 'fmtNum', 'roundOnce', 'rateValue', 'fmtKickoff', 'crewButton', 'assignmentsHtml'))
          + f'\nconst state = {{ season: {json.dumps(SEASON_DATA)} }};\nprocess.stdout.write(assignmentsHtml({json.dumps(pv)}));')
    return subprocess.run([NODE, '-e', js], capture_output=True, text=True, encoding='utf-8', check=True).stdout


@pytest.fixture(params=['/assignments/', 'home page source', 'home page app'])
def block(request, build, monkeypatch):
    """The section's HTML on each page, for a preview."""
    import build_static as bs
    monkeypatch.setattr(bs, 'sc', SEASON_DATA)
    monkeypatch.setattr(bs, 'SEASON', 2026)
    monkeypatch.setattr(bs, 'style_by_name', {})
    if request.param == 'home page app':
        if not NODE:
            pytest.skip('node not installed')
        return app_html
    if request.param == 'home page source':
        return bs.assignments_table
    return lambda pv: build(latest('assignments', None), pv)['body']


def cells(html):
    body = html.split('asg-table')[1].split('<tbody>')[1].split('</tbody>')[0]
    return [[re.sub('<.*?>', '', c).strip() for c in re.findall(r'<td>(.*?)</td>', row)][:5] for row in body.split('</tr>')[:-1]]


def test_each_assignment_appears_once(block):
    """Fails if the assignments are on a page twice. CSS can only hide or show what's in the
    page, so one copy in the HTML (with the table never hidden) is one copy at every width."""
    html = block(preview(0, three_games()))
    assert html.count('asg-table') == 1
    for name in CREWS:
        assert html.count(f'>{name}</a>') + len(re.findall(rf'<td>{name}</td>', html)) == 1, name
    assert 'referee: ' not in html and 'All Week' not in html and '<ul' not in html and '<details' not in html
    css = (ROOT / 'frontend' / 'css' / 'styles.css').read_text(encoding='utf-8')
    hidden = [sel for sel, rules in re.findall(r'([^{}]+)\{([^{}]*)\}', re.sub(r'/\*.*?\*/', '', css, flags=re.S))
              if 'asg-' in sel and 'display: none' in rules]
    assert [x.strip() for x in hidden] == ['.asg-phone', '.pv-table.asg-table td:nth-child(6), .asg-none']


def test_table_cells(block):
    rows = cells(block(preview(0, three_games())))
    game_name = 'Philadelphia Eagles at Washington Commanders'
    assert [r[0] for r in rows] == [game_name] * 3
    assert [r[3] for r in rows] == ORDER                                       # kickoff order
    assert [r[2] for r in rows] == ['· FOX', '', '· FOX']                      # no network: an empty cell, no dash
    assert [r[4] for r in rows] == ['· 12.8 flags / game, 2026 (8 games)', '—',
                                    '· 12.8 flags / game, 2026 (7 games, small sample)']     # below 8 (D13)


def test_missing_crews_are_counted_and_headers(block):
    html = block(preview(2, three_games()))
    assert "2 games don't have a referee assigned yet." in html.replace('&#x27;', "'")
    assert '<th>Game</th><th>Kickoff</th><th>TV</th><th>Referee</th><th>Flags / game, 2026</th>' in html


def test_phones_stack_the_table():
    css = (ROOT / 'frontend' / 'css' / 'styles.css').read_text(encoding='utf-8')
    wide, phone = css.split('.asg-phone { display: none; }')
    phone = phone[phone.index('@media (max-width: 640px) {'):].split('\n}\n')[0]
    assert '.pv-table.asg-table, .pv-table.asg-table tbody, .pv-table.asg-table tr { display: block; }' in phone
    assert 'white-space: normal' in phone and '.asg-phone { display: inline; }' in phone
    assert f'const SMALL_SAMPLE_GAMES = {at.SMALL_SAMPLE_GAMES};' in APP


def test_accuracy_rounds_like_the_home_page(monkeypatch):
    import build_static as bs
    monkeypatch.setattr(bs, 'card', {'live': {'summary': {'games': 178, 'avgMiss': 3.38, 'hitRate': 86.5}}})
    assert '178 games graded, average miss 3.4 flags, 87% in the likely range' in bs.accuracy_line()


def test_the_results_table_says_referee(build):
    body = build(latest('before-crews-post'), None)['body']
    assert '<th>Game</th><th>Referee</th><th>Accepted penalties</th>' in body and 'Crew chief' not in body
    assert '<th>Game</th><th>Referee</th><th>Accepted penalties</th>' in APP


def test_plain_text_pieces():
    assert at.games_text(1) == '1 game, small sample' and at.games_text(8) == '8 games'
    assert at.kickoff(game()) == 'Sun · Jan 10 · 1:00 PM ET'
    assert at.not_assigned_line(1) == "1 game doesn't have a referee assigned yet."
    assert at.not_assigned_line(0) == ''
    assert at.waiting_line(18) == 'Week 18 referee assignments usually post on Tuesday. Check back then.'


def test_the_app_uses_the_same_words():
    assert at.SUBTITLE in INDEX
    for text in ('referee assignments usually post on Tuesday. Check back then.', at.SEASON_OVER, 'results: flags by game',
                 "t have a referee assigned yet."):
        assert text in APP, text
    assert 'Crew TBA' not in APP


# ---- the saved crew file: crewsChangedAt -------------------------------------------------

def test_crews_changed_at_moves_only_when_a_crew_does(tmp_path, monkeypatch):
    import fetch_assignments as fa
    import test_assignments as ta
    from datetime import datetime, timezone

    monkeypatch.setattr(fa, 'OUT_DIR', tmp_path)
    monkeypatch.setattr(fa, 'PROJECT_DIR', tmp_path)
    monkeypatch.setattr(fa, 'load_overrides', lambda *a: {})
    monkeypatch.setattr(fa, 'find_post_url', lambda *a: (ta.POST_URL, ta.PUBLISHED))
    path = tmp_path / '2026-week-08.json'

    def fetch(hour, lines):
        monkeypatch.setattr(fa, 'now_utc', lambda: datetime(2026, 10, 28, hour, tzinfo=timezone.utc))
        monkeypatch.setattr(fa, 'http_get', lambda *a, **k: ta.page(lines))
        fa.process_week(2026, 8, ta.SCHEDULE, {w[4] for w in ta.WEEK8}, lambda: '<rss/>', force=True)
        d = json.loads(path.read_text(encoding='utf-8'))
        return d['crewsChangedAt'], d['fetchedAt']

    first, _ = fetch(10, ta.LINES)
    assert first == '2026-10-28T10:00:00+00:00'
    same, fetched = fetch(11, ta.LINES)
    assert same == first and fetched == '2026-10-28T11:00:00+00:00'      # looked again, same crews
    swapped = [{'Clay Martin': 'Brad Allen', 'Brad Allen': 'Clay Martin'}.get(x, x) for x in ta.LINES]
    assert swapped != ta.LINES
    assert fetch(12, swapped)[0] == '2026-10-28T12:00:00+00:00'
