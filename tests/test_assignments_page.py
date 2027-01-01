"""/assignments/ in every state (#157): title, H1, description, dateModified, the plain
"referee:" lines, and the same wording in the app. Text approved by Ty, 2027-01-01."""

import json
import re
from pathlib import Path

import pytest

import assignments_text as at

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / 'frontend' / 'js' / 'app.js').read_text(encoding='utf-8')
INDEX = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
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
    assert ('referee: ' in p['body']) == (lat['state'] == 'assignments')      # no assignment line for an old week
    assert ('Projected flags' in p['body']) == (lat['state'] == 'assignments')
    assert ('Week 17 results: flags by game' in p['body']) == (state == 'before crews post')


def test_a_latest_file_from_before_157_still_works(build):
    old = {'season': 2026, 'week': 18, 'file': 'x', 'weeks': []}
    some = {'season': 2026, 'week': 18, 'assignments': {'assigned': 1, 'games': 2},
            'games': [game(), {**game('g2'), 'crew': None}]}
    lat, pv = at.with_state(old, some)
    p = build(lat, pv)
    assert '1 of 2 games still to play has a referee so far' in p['description'] and p['body'].count('asg-line') == 1
    lat, pv = at.with_state(old, {**some, 'games': [{**game(), 'crew': None}]})
    p = build(lat, pv)
    assert "aren't posted yet" in p['description'] and 'referee: ' not in p['body']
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


def test_lines_are_in_kickoff_order_and_missing_crews_are_counted(build):
    games = [game('late', time='20:20', crew='Alan Eck'), game('early', crew='Brad Allen')]
    body = build(latest('assignments', None), preview(2, games))['body']
    lines = re.findall(r'class="asg-line">(.*?)</span>', body)
    assert [re.sub('<.*?>', '', x) for x in lines] == ['Eagles at Commanders referee: Brad Allen',
                                                       'Eagles at Commanders referee: Alan Eck']
    assert "2 games don&#x27;t have a referee assigned yet." in body


def test_accuracy_rounds_like_the_home_page(monkeypatch):
    import build_static as bs
    monkeypatch.setattr(bs, 'card', {'live': {'summary': {'games': 178, 'avgMiss': 3.38, 'hitRate': 86.5}}})
    assert '178 games graded, average miss 3.4 flags, 87% in the likely range' in bs.accuracy_line()


def test_the_assignments_table_is_always_open(build):
    games = [game('a', crew='Brad Allen'), game('b', crew='Alan Eck')]
    body = build(latest('assignments', None), preview(0, games))['body']
    assert '<h3 class="asg-h">All Week 18 assignments</h3>' in body
    assert body.split('All Week 18 assignments')[1].split('</table>')[0].count('<tr>') == 1 + len(games)   # header + each game
    assert '<details' not in body and '<summary' not in body
    app_list = APP[APP.index('function assignmentsHtml('):APP.index('function noAssignmentsHtml(')]
    assert 'All Week ${pv.week} assignments</h3>' in app_list and '<details' not in app_list


def test_list_lines_carry_this_seasons_rate_with_the_small_sample_rule(build, monkeypatch):
    import build_static as bs
    monkeypatch.setattr(bs, 'sc', {'crewChiefs': [
        {'name': 'Brad Allen', 'current': {'games': 8, 'perGame': 12.77}},
        {'name': 'Alan Eck', 'current': {'games': 7, 'perGame': 14.64}},
        {'name': 'Land Clark', 'current': {'games': 0, 'perGame': None}}]})
    games = [game(c, crew=c) for c in ('Brad Allen', 'Alan Eck', 'Land Clark')]
    body = build(latest('assignments', None), preview(0, games))['body']
    lines = {re.sub('<.*?>', '', x.split('</span>')[0]).split(': ')[1]: re.findall(r'class="asg-rate">(.*?)<', x)
             for x in body.split('class="asg-line">')[1:]}
    assert lines == {'Brad Allen': ['12.8 flags per game this season (8 games)'],            # 8 is enough
                     'Alan Eck': ['14.6 flags per game this season (7 games, small sample)'],
                     'Land Clark': []}                                                       # no games yet: no rate
    assert at.season_rate(16, 1) == '16.0 flags per game this season (1 game, small sample)'
    assert f'const SMALL_SAMPLE_GAMES = {at.SMALL_SAMPLE_GAMES};' in APP
    assert "flags per game this season (${gamesText(c)}${c.games < SMALL_SAMPLE_GAMES ? ', small sample' : ''})" in APP


def test_phones_hide_the_table_with_css_and_show_the_rate():
    css = (ROOT / 'frontend' / 'css' / 'styles.css').read_text(encoding='utf-8')
    wide, phone = css.split('.asg-rate { display: none; }')
    phone = phone[phone.index('@media (max-width: 640px) {'):].split('\n}\n')[0]
    assert '.asg-all { display: none; }' in phone and '.asg-rate { display: block;' in phone
    assert '.asg-all { display: none' not in wide


def test_the_assignments_table_says_referee(build):
    body = build(latest('assignments', None), preview())['body']
    assert '<th>TV</th><th>Referee</th>' in body and 'Crew chief' not in body
    assert '<th>TV</th><th>Referee</th>' in APP


def test_the_results_table_says_referee(build):
    body = build(latest('before-crews-post'), None)['body']
    assert '<th>Game</th><th>Referee</th><th>Accepted penalties</th>' in body and 'Crew chief' not in body
    assert '<th>Game</th><th>Referee</th><th>Accepted penalties</th>' in APP


def test_plain_text_pieces():
    assert at.referee_line(game()) == 'Eagles at Commanders referee: Shawn Hochuli'
    assert at.kickoff(game()) == 'Sun · Jan 10 · 1:00 PM ET'
    assert at.not_assigned_line(1) == "1 game doesn't have a referee assigned yet."
    assert at.not_assigned_line(0) == ''
    assert at.waiting_line(18) == 'Week 18 referee assignments usually post on Tuesday. Check back then.'


def test_the_app_uses_the_same_words():
    assert at.SUBTITLE in INDEX
    for text in ('referee assignments usually post on Tuesday. Check back then.', at.SEASON_OVER, 'results: flags by game',
                 "t have a referee assigned yet.", 'referee: ${crewButton'):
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
