"""Playoff rounds on Assignments & Projections (#190) and revised posts (#246): finding and
reading last season's four playoff posts, the round shown and its state, and no projection
or scorecard record for a playoff game. No network.

tests/fixtures/fz_playoffs_2025.json holds only the game headings and the referee rows of the
2025 posts, with each post's address, dates and category; the articles are never committed."""

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import assignments_text as at
import fetch_assignments as fa
import previews
import scorecard
import update_data as ud
import weeks
from weeks import ROUNDS, assignments_week

ROOT = Path(__file__).resolve().parent.parent
POSTS = json.loads((Path(__file__).parent / 'fixtures' / 'fz_playoffs_2025.json').read_text(encoding='utf-8'))
ET = ZoneInfo('America/New_York')
NAN = float('nan')

# The 2025 playoffs from the nflverse schedule: type, week, away, home, day, time, the referee who worked it
GAMES = [
    ('WC', 19, 'LA', 'CAR', '2026-01-10', '16:30', 'Clete Blakeman'), ('WC', 19, 'GB', 'CHI', '2026-01-10', '20:00', 'Adrian Hill'),
    ('WC', 19, 'BUF', 'JAX', '2026-01-11', '13:00', 'Brad Allen'), ('WC', 19, 'SF', 'PHI', '2026-01-11', '16:30', 'Alan Eck'),
    ('WC', 19, 'LAC', 'NE', '2026-01-11', '20:00', 'Ron Torbert'), ('WC', 19, 'HOU', 'PIT', '2026-01-12', '20:00', 'Craig Wrolstad'),
    ('DIV', 20, 'BUF', 'DEN', '2026-01-17', '16:30', 'Carl Cheffers'), ('DIV', 20, 'SF', 'SEA', '2026-01-17', '20:00', 'John Hussey'),
    ('DIV', 20, 'HOU', 'NE', '2026-01-18', '15:00', 'Shawn Smith'), ('DIV', 20, 'LA', 'CHI', '2026-01-18', '18:30', 'Shawn Hochuli'),
    ('CON', 21, 'NE', 'DEN', '2026-01-25', '15:00', 'Alex Kemp'), ('CON', 21, 'LA', 'SEA', '2026-01-25', '18:30', 'Clay Martin'),
    ('SB', 22, 'SEA', 'NE', '2026-02-08', '18:30', 'Shawn Smith'),
]
WEEK = {'WC': 19, 'DIV': 20, 'CON': 21, 'SB': 22}


def schedule(today='2026-01-06', upto='SB'):
    """Week 18 and the rounds through `upto`; games before `today` have a result."""
    rows = [('REG', 18, 'DET', 'CHI', '2026-01-04', '16:25', None)]
    rows += [g for g in GAMES if WEEK[g[0]] <= WEEK.get(upto, 18)]
    return pd.DataFrame([{
        'game_id': f'2025_{w}_{a}_{h}', 'season': 2025, 'week': w, 'game_type': t, 'away_team': a, 'home_team': h, 'gameday': d,
        'gametime': tm, 'weekday': '', 'result': 3.0 if d < today else NAN, 'location': 'Neutral' if t == 'SB' else 'Home',
    } for t, w, a, h, d, tm, _ in rows])


def worked(t):
    return {f'2025_{w}_{a}_{h}': ref for g, w, a, h, _, _, ref in GAMES if g == t}


def post_page(t, swap=()):
    p = POSTS[t]
    body = '\n'.join(p['html'])
    for a, b in swap:
        assert a in body
        body = body.replace(a, b)
    return (f'<html><head><meta property="article:modified_time" content="{p["modified"]}"></head>'
            f'<body><div id="mvp-content-main">{body}</div></body></html>')


def item(url, when, *cats):
    return (f'<item><link>{url}</link><pubDate>{format_datetime(when)}</pubDate>'
            + ''.join(f'<category>{c}</category>' for c in ('Assignments', *cats)) + '</item>')


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def feed():
    """The assignments feed, newest first: the four posts, a later follow-up in the same
    category, the year before's Wild Card post, and a college bowl post."""
    items = [item(POSTS[t]['url'], utc(POSTS[t]['published']), POSTS[t]['category']) for t in ('SB', 'CON', 'DIV', 'WC')]
    extra = item('https://www.footballzebras.com/2026/01/4-things-of-note-for-the-championship-weekend-officiating-crews/',
                 utc('2026-01-25T03:15:48'), '2025 Conference Championships')
    old = item('https://www.footballzebras.com/2025/01/wild-card-crews/', utc('2025-01-07T18:00:00'), '2024 Wild Card Playoffs')
    bowls = item('https://www.footballzebras.com/2025/12/bowl-assignments/', utc('2025-12-10T18:00:00'), '2025-26 bowl games')
    return '<rss><channel>' + extra + ''.join(items) + bowls + old + '</channel></rss>'


# ---- the posts -----------------------------------------------------------------------------

@pytest.mark.parametrize('t', ROUNDS)
def test_each_round_finds_its_own_post_first(t):
    kick = min(datetime.fromisoformat(f'{d} {tm}').replace(tzinfo=ET) for g, _, _, _, d, tm, _ in GAMES if g == t)
    assert fa.find_round_posts(feed(), t, kick)[0][0] == POSTS[t]['url']


def test_no_post_for_a_round_not_posted_yet():
    only_week = '<rss><channel>' + item('https://x/week-18-referee-assignments-2025/', utc('2025-12-30T17:00:00'), 'Week 18, 2025') + '</channel></rss>'
    assert fa.find_round_posts(only_week, 'WC', datetime(2026, 1, 10, 16, 30, tzinfo=ET)) == []


@pytest.mark.parametrize('t', ['WC', 'DIV', 'CON'])
def test_posts_give_every_game_and_never_the_alternate(t):
    got = {f"2025_{WEEK[t]}_{g['away']}_{g['home']}": g['referee'] for g in fa.parse_round(post_page(t), set())}
    assert got == worked(t)


def test_networks_and_kickoffs_from_the_headings():
    first = fa.parse_round(post_page('WC'), set())[0]
    assert (first['kickoff'], first['network'], first['neutral']) == ('4:30 p.m.', 'Fox', False)
    assert fa.parse_round(post_page('CON'), set())[0]['kickoff'] == '3 p.m.'      # "3 p.m. ET"


def test_a_heading_without_a_crew_table_gives_no_referee():
    table = POSTS['WC']['html'][2]
    games = fa.parse_round(post_page('WC', [(table, '')]), set())
    assert 'CAR' not in {g['home'] for g in games} and len(games) == 5          # never the next game's crew


# ---- fetching a round ----------------------------------------------------------------------

class Fetch:
    def __init__(self, monkeypatch, tmp_path):
        self.out, self.calls, self.pages = tmp_path, [], {POSTS[t]['url']: post_page(t) for t in POSTS}
        monkeypatch.setattr(fa, 'OUT_DIR', tmp_path)
        monkeypatch.setattr(fa, 'PROJECT_DIR', tmp_path)
        monkeypatch.setattr(fa, 'load_overrides', lambda *a: {})
        monkeypatch.setattr(fa, 'http_get', self.get)
        self.mp, self.modified = monkeypatch, None

    def get(self, url, source=None, name=None):
        self.calls.append(name or 'api')
        return json.dumps([{'modified_gmt': self.modified}]) if 'wp-json' in url else self.pages[url]

    def __call__(self, t, now, **kw):
        self.mp.setattr(fa, 'now_utc', lambda: utc(now))
        self.problems = fa.process_week(2025, WEEK[t], schedule(now[:10]), set(), feed, **kw)
        return json.loads((self.out / f"2025-{ROUNDS[t]['slug']}.json").read_text(encoding='utf-8'))


@pytest.mark.parametrize('t, now', [('WC', '2026-01-06T20:00:00'), ('DIV', '2026-01-13T20:00:00'),
                                    ('CON', '2026-01-20T20:00:00'), ('SB', '2026-01-27T20:00:00')])
def test_each_round_is_saved_under_its_name(monkeypatch, tmp_path, t, now):
    run = Fetch(monkeypatch, tmp_path)
    d = run(t, now)
    assert {g['game_id']: g['referee'] for g in d['games']} == worked(t)
    assert (d['week'], d['round'], d['gamesAssigned']) == (WEEK[t], ROUNDS[t]['slug'], len(worked(t)))
    assert d['source']['url'] == POSTS[t]['url'] and run.problems == [] and len(run.calls) == 1


def test_an_unchanged_round_post_is_not_fetched_again_and_a_revised_one_is(monkeypatch, tmp_path):
    run = Fetch(monkeypatch, tmp_path)
    run('WC', '2026-01-06T20:00:00')
    run.modified = POSTS['WC']['modified'].rstrip('Z')
    run('WC', '2026-01-07T15:00:00')
    assert run.calls == ['2025-wild-card', 'api']
    url = POSTS['WC']['url']
    run.pages[url] = post_page('WC', [('<td>Adrian Hill</td>', '<td><del>Adrian Hill</del> Clay Martin</td>')])
    run.pages[url] = run.pages[url].replace(POSTS['WC']['modified'], '2026-01-09T20:00:00Z')
    run.modified = '2026-01-09T20:00:00'
    d = run('WC', '2026-01-09T21:00:00')
    assert run.calls[2:] == ['api', '2025-wild-card']
    assert [(c['from'], c['to']) for c in d['changes']] == [('Adrian Hill', 'Clay Martin')]


def test_a_teaser_post_without_crews_is_passed_over(monkeypatch, tmp_path):
    run = Fetch(monkeypatch, tmp_path)
    teaser = 'https://www.footballzebras.com/2026/01/wild-card-crews-coming/'
    run.pages[teaser] = '<div id="mvp-content-main"><h3>Crews soon</h3></div>'
    with_teaser = feed().replace('</channel>', item(teaser, utc('2026-01-05T01:00:00'), '2025 Wild Card Playoffs') + '</channel>')
    monkeypatch.setattr(fa, 'now_utc', lambda: utc('2026-01-06T20:00:00'))
    fa.process_week(2025, 19, schedule(), set(), lambda: with_teaser)
    d = json.loads((tmp_path / '2025-wild-card.json').read_text(encoding='utf-8'))
    assert d['gamesAssigned'] == 6 and d['source']['url'] == POSTS['WC']['url']


# ---- #246: struck-through names --------------------------------------------------------------

def b_post(game, *cells):
    return f'<div class="b_post"><div class="b_post-game">{game}</div>' + ''.join(f'<div>{c}</div>' for c in cells) + '</div>'


# The markup of the revised 2026 Week 10 post, four of its games
REVISED = '<div id="mvp-content-main"><p>Emergency referees are listed in <em>italics.</em></p>' + ''.join([
    b_post('Chiefs at Falcons', '<del>Shawn Hochuli</del>', '1 p.m.', '⇅ Alan Eck'),
    b_post('Panthers at Saints', '<del>Shawn Smith</del>', '1 p.m.', '⇅ <em>Duane Heydt</em>'),
    b_post('Steelers at Bengals', '<del>Clete Blakeman</del>', '8:20 p.m.', '⇅ <em>Don Willard</em>', 'NBC', 'Peacock'),
    b_post('Bills at Jets', 'Ron Torbert', '1 p.m.'),
]) + '</div>'


@pytest.mark.parametrize('tag', ['<del>', '<s>', '<strike>', '<span style="text-decoration: line-through">'])
def test_a_revised_post_gives_the_current_names(tag):
    html = REVISED.replace('<del>', tag).replace('</del>', f"</{re.match('<([a-z]+)', tag).group(1)}>")
    got = {g['home']: (g['referee'], g['network']) for g in fa.parse_assignments(fa.article_lines(html), set())}
    assert got == {'ATL': ('Alan Eck', None), 'NO': ('Duane Heydt', None), 'CIN': ('Don Willard', 'NBC'), 'NYJ': ('Ron Torbert', None)}


def test_week_10_is_saved_with_the_crews_who_worked_it():
    d = json.loads((ROOT / 'frontend' / 'data' / 'assignments' / '2026-week-10.json').read_text(encoding='utf-8'))
    ref = {g['home']: g['referee'] for g in d['games']}
    assert (ref['NO'], ref['TEN'], ref['IND'], ref['CIN'], ref['ARI']) == (
        'Duane Heydt', 'Barry Anderson', 'Don Willard', 'Don Willard', 'Land Clark')
    assert len(d['changes']) == 11 and {g['network'] for g in d['games']} == {None, 'Prime', 'Fox', 'NBC', 'ESPN'}


def test_games_that_kicked_off_change_only_when_a_person_asks(monkeypatch, tmp_path):
    run = Fetch(monkeypatch, tmp_path)
    run('WC', '2026-01-06T20:00:00')
    run.pages[POSTS['WC']['url']] = post_page('WC', [('<td>Adrian Hill</td>', '<td>Clay Martin</td>')])
    chi = lambda d: next(g['referee'] for g in d['games'] if g['home'] == 'CHI')
    assert chi(run('WC', '2026-01-11T12:00:00', force=True)) == 'Adrian Hill'
    assert chi(run('WC', '2026-01-11T12:00:00', force=True, replace_kicked_off=True)) == 'Clay Martin'
    assert '--replace-kicked-off' not in (ROOT / '.github' / 'workflows' / 'update-data.yml').read_text(encoding='utf-8')


# ---- which round, in which state ---------------------------------------------------------------

def shown(today, crewed=(), upto='SB'):
    r = assignments_week(schedule(today, upto), 2025, today, set(crewed))
    return r['state'], r['week'], r['round'], len(r['open']), r['lastWeek']


def test_from_week_18_to_the_super_bowl():
    w18 = ['2025_18_DET_CHI']
    assert shown('2026-01-04', w18, 'none') == ('assignments', 18, None, 1, None)                # Week 18 Sunday night
    assert shown('2026-01-05', w18, 'none') == ('before-crews-post', 19, 'WC', 0, 18)            # nflverse hasn't listed the round
    assert shown('2026-01-05', w18, 'WC') == ('before-crews-post', 19, 'WC', 0, 18)
    assert shown('2026-01-06', worked('WC'), 'WC') == ('assignments', 19, 'WC', 6, None)
    assert shown('2026-01-10', worked('WC'), 'WC') == ('assignments', 19, 'WC', 6, None)         # Wild Card Saturday
    assert shown('2026-01-12', [*worked('WC'), *worked('DIV')], 'DIV') == ('assignments', 19, 'WC', 1, None)
    assert shown('2026-01-13', worked('WC'), 'WC') == ('before-crews-post', 20, 'DIV', 0, None)
    assert shown('2026-01-13', worked('DIV'), 'DIV') == ('assignments', 20, 'DIV', 4, None)
    assert shown('2026-01-19', [], 'CON') == ('before-crews-post', 21, 'CON', 0, None)
    assert shown('2026-01-27', worked('SB')) == ('assignments', 22, 'SB', 1, None)               # Super Bowl week
    assert shown('2026-02-09', worked('SB')) == ('season-over', 18, None, 0, 18)


# ---- the files the pages read: no projections --------------------------------------------------

def build(monkeypatch, tmp_path, today, t, missing=0):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(f'{today}T12:00:00').replace(tzinfo=tz)
    monkeypatch.setattr(previews, 'datetime', Clock)
    refs = dict(list(worked(t).items())[missing:])
    (tmp_path / 'assignments').mkdir()
    (tmp_path / 'assignments' / f"2025-{ROUNDS[t]['slug']}.json").write_text(json.dumps({
        'season': 2025, 'week': WEEK[t], 'crewsChangedAt': '2026-01-06T20:00:00+00:00', 'source': {'url': POSTS[t]['url']},
        'games': [{'game_id': g, 'referee': r, 'network': 'Fox'} for g, r in refs.items()]}))
    some = pd.DataFrame({'game_id': ['x']})
    data = {'schedules': schedule(today, t), 'penalties': some, 'games_played': some, 'officials': some}
    out = previews.build_previews(data, lambda n: n.lower().replace(' ', '-'), lambda a: {'name': f'Team {a}'}, {}, tmp_path)
    latest = json.loads((tmp_path / 'previews' / 'latest.json').read_text(encoding='utf-8'))
    return out, latest, json.loads((tmp_path / latest['file']).read_text(encoding='utf-8'))


def test_a_round_is_published_without_projections(monkeypatch, tmp_path):
    out, latest, pv = build(monkeypatch, tmp_path, '2026-01-06', 'WC', missing=1)
    assert out == {'weeks': []} and latest['weeks'] == []
    assert latest['file'] == 'previews/2025-wild-card.json' and latest['round'] == weeks.round_block('WC', 2025)
    assert pv['projections'] is False and 'model' not in pv
    assert pv['assignments'] == {'assigned': 5, 'games': 6, 'notAssigned': 1, 'source': {'url': POSTS['WC']['url']}}
    assert not any('project' in k or k == 'byType' for g in pv['games'] for k in g)
    assert {g['gameId']: g['crew']['name'] for g in pv['games']}.items() <= worked('WC').items()


def test_the_scorecard_never_saves_a_playoff_game(tmp_path):
    from jsonsafe import PendingWrites
    game = {'gameId': '2099_19_A_B', 'gameday': '2099-01-10', 'gametime': '13:00', 'crew': {'name': 'X'}, 'projection': {}}
    pending = PendingWrites('test')
    scorecard.freeze([{'season': 2099, 'week': 19, 'projections': False, 'games': [game]}], tmp_path, tmp_path, pending)
    pending.commit()
    assert not list(tmp_path.rglob('*.json'))


def test_playoff_files_never_fill_in_crew_chiefs(tmp_path):
    """Crew chief numbers keep coming from nflverse (and the weekly files), as before #190."""
    for name, gid in (('2025-wild-card', '2025_19_LA_CAR'), ('2025-week-18', '2025_18_DET_CHI')):
        (tmp_path / f'{name}.json').write_text(json.dumps({'games': [{'game_id': gid, 'referee': 'Brad Allen'}]}))
    sched = schedule('2026-02-20').assign(referee=None)
    officials = pd.DataFrame({'game_id': ['z'], 'name': ['Y'], 'position': ['Referee'], 'season': [2025], 'week': [1]})
    assert set(ud.merge_crew_chiefs(officials, sched, tmp_path, [])['game_id']) == {'z', '2025_18_DET_CHI'}


def test_crew_changes_in_a_round_are_reported_while_it_has_games_left(tmp_path):
    (tmp_path / '2025-wild-card.json').write_text(json.dumps({'season': 2025, 'week': 19, 'warnings': ['Wild Card Round: a warning']}))
    assert [n['message'] for n in ud.assignment_notices(tmp_path, schedule('2026-01-06'))] == ['Wild Card Round: a warning']
    assert ud.assignment_notices(tmp_path, schedule('2026-02-20')) == []


# ---- the pages -----------------------------------------------------------------------------------

APP = (ROOT / 'frontend' / 'js' / 'app.js').read_text(encoding='utf-8')
NODE = shutil.which('node')
SEASON = {'currentSeason': 2025, 'crewChiefs': [
    {'name': r, 'slug': r.lower().replace(' ', '-'), 'current': {'games': 15, 'perGame': 12.0}} for *_, r in GAMES]}


def round_page(t, state='assignments', missing=0, last=None):
    games = [{'gameId': f'2025_{w}_{a}_{h}', 'gameday': d, 'gametime': tm, 'network': 'Fox', 'neutralSite': g == 'SB',
              'awayTeam': {'abbr': a, 'name': f'Team {a}'}, 'homeTeam': {'abbr': h, 'name': f'Team {h}'},
              'crew': {'name': r, 'slug': r.lower().replace(' ', '-')}} for g, w, a, h, d, tm, r in GAMES if g == t][missing:]
    lat = {'season': 2025, 'week': WEEK[t], 'state': state, 'round': weeks.round_block(t, 2025), 'file': None, 'weeks': [],
           'lastWeek': last, 'crewsChangedAt': None}
    n = len(games)
    return lat, {'season': 2025, 'week': WEEK[t], 'projections': False, 'games': games,
                 'assignments': {'assigned': n, 'games': n + missing, 'notAssigned': missing}} if state == 'assignments' else None


@pytest.fixture
def static(monkeypatch):
    import build_static as bs

    def go(lat, pv):
        pages = {}
        monkeypatch.setattr(bs, 'page', lambda path, title, desc, body, schema=None, **kw: pages.update(
            {path: {'title': title, 'description': desc, 'body': body}}))
        for k, v in {'sc': SEASON, 'SEASON': 2025, 'style_by_name': {}, 'prev_latest': lat, 'previews': pv}.items():
            monkeypatch.setattr(bs, k, v)
        bs.assignments_page()
        return pages['/assignments/']
    return go


def app(lat, pv):
    """renderPreviews() as app.js runs it on the home page, in Node with stand-in elements."""
    if not NODE:
        pytest.skip('node not installed')

    def fn(name):
        i = APP.index(f'function {name}(')
        return APP[i:APP.index('\n}', i) + 2]
    load = APP[APP.index('    state.round = week?.'):]
    load = load[:load.index('state.referees')]
    js = '\n'.join([*(APP[APP.index(f'const {c} ='):].split('\n')[0] for c in ('WEEKDAY_SHORT', 'SMALL_SAMPLE_GAMES', 'nickname', 'matchupText')),
                    *(fn(n) for n in ('esc', 'fmtNum', 'fmtKickoff', 'crewButton', 'roundTitle', 'assignmentsHtml',
                                      'noAssignmentsHtml', 'renderPreviews'))]) + f"""
const els = {{}}, document = {{ getElementById: id => els[id] ??= {{}} }};
const week = {json.dumps(pv)}, state = {{ season: {json.dumps(SEASON)}, previewsLatest: {json.dumps(lat)} }};
{load}
renderPreviews();
process.stdout.write(JSON.stringify({{ els, previews: state.previews }}));"""
    r = subprocess.run([NODE, '-e', js], capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# the home heading, the /assignments/ title and H1, and how sentences name it
TITLES = {
    'WC': ('NFL Referee Assignments: Wild Card Round', 'Wild Card Round Referee Assignments: 2025 NFL Playoffs',
           "Wild Card Round referee assignments aren't posted yet."),
    'DIV': ('NFL Referee Assignments: Divisional Round', 'Divisional Round Referee Assignments: 2025 NFL Playoffs',
            "Divisional Round referee assignments aren't posted yet."),
    'CON': ('NFL Referee Assignments: Conference Championships', 'Conference Championships Referee Assignments: 2025 NFL Playoffs',
            "Conference Championships referee assignments aren't posted yet."),
    'SB': ('Super Bowl LX Referee Assignment', 'Super Bowl LX Referee Assignment', "Super Bowl LX referee assignment isn't posted yet.")}
NOTE = "Flags per game are from each referee's 2025 regular-season games. Projections cover regular-season games only."


@pytest.mark.parametrize('t', ROUNDS)
def test_both_pages_list_the_round_once_with_no_projections(static, t):
    lat, pv = round_page(t)
    home, page = app(lat, pv), static(lat, pv)
    assert home['els']['previewsTitle']['textContent'] == TITLES[t][0] == at.round_title(lat)
    assert home['els']['previewsLead']['textContent'] == at.ROUND_SUBTITLE
    assert (page['title'], f'<h1 class="section-title">{TITLES[t][1]}</h1>' in page['body']) == (TITLES[t][1], True)
    assert home['els']['previewGrid']['innerHTML'] == '' and home['previews'] == []      # no tiles, no pop-up
    for html in (home['els']['assignmentsList']['innerHTML'], page['body'].replace('&#x27;', "'")):
        assert html.count('asg-table') == 1 and html.count(NOTE) == 1
        for ref in worked(t).values():
            assert len(re.findall(rf'>{ref}<', html)) == 1, ref
        assert 'rojected flags' not in html and 'referee: ' not in html
        assert ('Team SEA vs. Team NE' in html) == (t == 'SB')


@pytest.mark.parametrize('t', ROUNDS)
def test_before_a_rounds_crews_post(static, t):
    last = {'week': 18, 'games': []} if t == 'WC' else None
    lat, _ = round_page(t, 'before-crews-post', last=last)
    line = at.round_waiting_line(lat)
    assert line == TITLES[t][2] + ' Check back soon.'
    for html in (app(lat, None)['els']['assignmentsList']['innerHTML'], static(lat, None)['body'].replace('&#x27;', "'")):
        assert line in html and 'asg-table' not in html and 'Tuesday' not in html
        assert ('Week 18 results: flags by game' in html) == (t == 'WC')


def test_some_games_without_a_referee(static):
    lat, pv = round_page('WC', missing=2)
    page = static(lat, pv)
    assert '4 of 6 Wild Card Round games still to play have a referee assigned.' in page['body']
    assert page['description'] == ('Wild Card Round referee assignments, 2025 NFL playoffs: 4 of 6 games still to play have a referee so far. '
                                   'Kickoff, TV and flags per game.')
    assert "2 games don't have a referee assigned yet." in app(lat, pv)['els']['assignmentsList']['innerHTML']


def test_round_summary():
    def line(t, n, of):
        return at.round_summary({'round': weeks.round_block(t, 2026)}, {'assigned': n, 'games': of})
    assert line('CON', 1, 2) == '1 of 2 Conference Championship games still to play has a referee assigned.'
    assert line('DIV', 1, 1) == '1 of 1 Divisional Round game still to play has a referee assigned.'
    assert line('SB', 1, 1) == 'Super Bowl LXI has a referee assigned.'


@pytest.mark.parametrize('season, name', [(1966, 'I'), (1969, 'IV'), (2014, 'XLIX'), (2015, '50'), (2016, 'LI'), (2023, 'LVIII'),
                                          (2024, 'LIX'), (2025, 'LX'), (2026, 'LXI'), (2055, 'XC')])
def test_super_bowl_number_comes_from_the_season(season, name):
    assert weeks.super_bowl_name(season) == f'Super Bowl {name}'


def test_round_descriptions():
    def desc(t, state='assignments', last=None):
        lat, pv = round_page(t, state, last=last)
        return at.page_head(lat, pv)['description']
    assert desc('DIV') == ('Divisional Round referee assignments, 2025 NFL playoffs: who is refereeing each game still to play, '
                           "with kickoff, TV and the referee's flags per game.")
    assert desc('SB') == ("Super Bowl LX referee assignment: who is refereeing the game, with kickoff, TV and the referee's "
                          'flags per game.')
    assert desc('WC', 'before-crews-post', {'week': 18, 'games': []}) == (
        "Wild Card Round referee assignments for the 2025 NFL playoffs aren't posted yet. See who refereed each Week 18 game "
        'and its accepted penalties.')
    assert desc('SB', 'before-crews-post') == "Super Bowl LX referee assignment isn't posted yet."


def test_the_home_page_source_names_the_round():
    index = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
    for key in ('PREVIEWS_TITLE', 'PREVIEWS_LEAD'):
        assert index.count(f'<!-- SEO:{key} -->') == index.count(f'<!-- /SEO:{key} -->') == 1

