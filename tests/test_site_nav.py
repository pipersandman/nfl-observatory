"""The one site menu (#153), hub model: scripts/site_nav.py, sync_nav.py, check.py's
"Menus match", the live dot, "See all ->" and the pop-ups' "Full profile ->"."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import check
import site_nav
import sync_nav

ROOT = Path(__file__).resolve().parent.parent
HOME = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
APP_JS = (ROOT / 'frontend' / 'js' / 'app.js').read_text(encoding='utf-8')

LABELS = ['Home', 'Live Games', 'Assignments & Projections', 'Crew Chiefs', 'Penalty Trends', 'Team Penalty Stats', 'Guide', 'Data']
SECTION_ITEMS = {'Assignments & Projections': 'previews', 'Crew Chiefs': 'referees', 'Penalty Trends': 'trends', 'Team Penalty Stats': 'teams'}
PAGE_ITEMS = {'Home': '/', 'Live Games': '/gameday/', 'Guide': '/guide/', 'Data': '/dataset/'}


def items(block):
    """[(href, aria-current or None, label)] of the menu's links."""
    links = block.split('class="nav-links"')[1].split('</div>')[0]
    out = []
    for m in re.finditer(r'<a href="([^"]+)"([^>]*)>(.*?)</a>', links):
        cur = re.search(r'aria-current="([^"]+)"', m.group(2))
        label = re.sub(r'<span class="sr-only[^"]*"[^>]*>.*?</span>|<[^>]+>', '', m.group(3)).replace('&amp;', '&')
        out.append((m.group(1), cur.group(1) if cur else None, label))
    return out


# ---- targets and labels --------------------------------------------------------

def test_labels_and_order():
    assert [label for _, label, _ in site_nav.NAV] == LABELS


def test_topics_go_to_home_sections_and_the_rest_to_pages():
    for href, _, label in items(site_nav.nav_html('/crew/')):
        if label in SECTION_ITEMS:
            assert href == f'/#{SECTION_ITEMS[label]}'
            assert f'id="{SECTION_ITEMS[label]}"' in HOME          # the section exists
        else:
            assert href == PAGE_ITEMS[label] and '#' not in href


@pytest.mark.parametrize('page, expected', [
    ('/', [('Home', 'page')]),
    ('/gameday/', [('Live Games', 'page')]),
    ('/guide/', [('Guide', 'page')]),
    ('/dataset/', [('Data', 'page')]),
    ('/crew/', [('Crew Chiefs', 'true')]),
    ('/crew/bill-vinovich/', [('Crew Chiefs', 'true')]),
    ('/team/', [('Team Penalty Stats', 'true')]),
    ('/team/MIA/', [('Team Penalty Stats', 'true')]),
    ('/assignments/', [('Assignments & Projections', 'true')]),
    ('/trends/', [('Penalty Trends', 'true')]),
])
def test_highlight_rules(page, expected):
    assert [(label, cur) for _, cur, label in items(site_nav.nav_html(page)) if cur] == expected


def test_screen_readers_hear_live_games_in_progress():
    live = site_nav.nav_html('/crew/').split('class="nav-live"')[1].split('</a>')[0]
    assert 'class="live-dot" aria-hidden="true"' in live
    assert '<span class="sr-only live-sr" hidden>, games in progress</span>' in live


# ---- the committed pages and "Menus match" --------------------------------------

@pytest.mark.parametrize('path', list(sync_nav.PAGES))
def test_committed_pages_have_the_menu(path):
    text = sync_nav.PAGES[path].read_text(encoding='utf-8')
    assert text.count(site_nav.START) == 1 and text.count(site_nav.END) == 1
    assert sync_nav.expected(path, text) == text
    assert 'data-kickoffs=""' in site_nav.menu_block(text)            # filled only at deploy


def test_sync_is_idempotent(tmp_path, monkeypatch):
    page = tmp_path / 'index.html'
    page.write_text('<head>\n    <!-- analytics:start -->\n    <!-- analytics:end -->\n</head>\n'
                    '<body>\n    <!-- nav:start -->\n    <!-- nav:end -->\n    <main></main>\n</body>\n', encoding='utf-8')
    monkeypatch.setattr(sync_nav, 'PAGES', {'/': page})
    sync_nav.main()
    once = page.read_text(encoding='utf-8')
    sync_nav.main()
    assert page.read_text(encoding='utf-8') == once
    assert '    <nav class="site-nav"' in once and once.endswith('    <main></main>\n</body>\n')


def test_menus_match_fails_on_a_hand_edit_and_ignores_kickoffs(tmp_path, monkeypatch):
    real = sync_nav.PAGES['/'].read_text(encoding='utf-8')
    page = tmp_path / 'index.html'
    monkeypatch.setattr(sync_nav, 'PAGES', {'/': page})
    page.write_text(real.replace('>Penalty Trends</a>', '>Trends</a>', 1), encoding='utf-8')
    assert check.check_menus()[0] is False
    page.write_text(sync_nav.expected('/', real, ['2026-11-01T17:00Z']), encoding='utf-8')   # a deploy copy
    assert check.check_menus()[0] is True
    page.write_text(real, encoding='utf-8')
    assert check.check_menus()[0] is True


def test_menus_match_fails_without_markers(tmp_path, monkeypatch):
    page = tmp_path / 'index.html'
    page.write_text('<body><nav>old menu</nav></body>', encoding='utf-8')
    monkeypatch.setattr(sync_nav, 'PAGES', {'/': page})
    assert check.check_menus()[0] is False


# ---- live dot ----------------------------------------------------------------------

def write_previews(data_dir, games_by_file):
    (data_dir / 'previews').mkdir(parents=True)
    weeks = []
    for name, games in games_by_file.items():
        (data_dir / 'previews' / name).write_text(json.dumps({'games': games}))
        weeks.append({'file': f'previews/{name}'})
    (data_dir / 'previews' / 'latest.json').write_text(json.dumps({'weeks': weeks}))


def test_kickoffs_from_previews_in_utc(tmp_path):
    write_previews(tmp_path, {
        'w8.json': [{'gameday': '2026-10-29', 'gametime': '20:15'},      # EDT: UTC-4
                    {'gameday': '2026-11-01', 'gametime': '13:00'},      # EST from Nov 1: UTC-5
                    {'gameday': '2026-11-01', 'gametime': '13:00'}],     # same kickoff once
        'w9.json': [{'gameday': '2026-11-08', 'gametime': '09:30'}, {'gameday': None}],
    })
    assert site_nav.kickoffs_utc(tmp_path) == ['2026-10-30T00:15Z', '2026-11-01T18:00Z', '2026-11-08T14:30Z']


def test_no_previews_no_kickoffs(tmp_path):
    assert site_nav.kickoffs_utc(tmp_path) == []


# ---- kickoffs.json: every game type, playoffs included (#161) ----------------------

# A Wild Card weekend, a Super Bowl and one regular-season game in daylight time.
# (gameday, gametime) are US Eastern, as in the nflverse schedule.
SCHEDULE = [
    # game_id, game_type, away, home, gameday, gametime, expected UTC kickoff
    ('2026_19_HOU_LAC', 'WC', 'LAC', 'HOU', '2027-01-09', '16:30', '2027-01-09T21:30Z'),   # Saturday early
    ('2026_19_PIT_BAL', 'WC', 'PIT', 'BAL', '2027-01-09', '20:00', '2027-01-10T01:00Z'),   # Saturday late: next day UTC
    ('2026_19_TB_PHI', 'WC', 'PHI', 'TB', '2027-01-11', '20:15', '2027-01-12T01:15Z'),     # Monday night
    ('2026_22_KC_SF', 'SB', 'KC', 'SF', '2027-02-14', '18:30', '2027-02-14T23:30Z'),       # Super Bowl
    ('2026_03_MIA_BUF', 'REG', 'MIA', 'BUF', '2026-09-20', '13:00', '2026-09-20T17:00Z'),  # EDT: UTC-4
]


def schedule_frame(rows):
    import pandas as pd
    return pd.DataFrame([{'game_id': r[0], 'game_type': r[1], 'away_team': r[2], 'home_team': r[3],
                          'gameday': r[4], 'gametime': r[5]} for r in rows])


def build_at(now_iso, rows=SCHEDULE):
    from datetime import datetime
    from kickoffs import build_kickoffs
    return build_kickoffs(schedule_frame(rows), now=datetime.fromisoformat(now_iso))


@pytest.mark.parametrize('day, time, utc', [
    ('2027-01-09', '16:30', '2027-01-09T21:30Z'),
    ('2026-10-29', '20:15', '2026-10-30T00:15Z'),     # EDT
    ('2026-11-01', '13:00', '2026-11-01T18:00Z'),     # EST from Nov 1
    ('2027-01-09', None, None),                       # time not set yet
    ('2027-01-09', float('nan'), None),               # pandas' missing value
    (None, '13:00', None),
    ('2027-01-09', 'TBD', None),
])
def test_et_to_utc_iso(day, time, utc):
    assert site_nav.et_to_utc_iso(day, time) == utc


def test_playoff_and_regular_games_in_utc_with_game_type():
    wc = build_at('2027-01-08T12:00:00+00:00')['games']           # Friday before Wild Card weekend
    assert [(g['gameId'], g['gameType'], g['kickoff']) for g in wc] == [
        (r[0], r[1], r[6]) for r in SCHEDULE if r[1] == 'WC']
    assert wc[0] == {'gameId': '2026_19_HOU_LAC', 'gameType': 'WC', 'away': 'LAC', 'home': 'HOU',
                     'kickoff': '2027-01-09T21:30Z'}
    assert build_at('2027-02-10T12:00:00+00:00')['games'][0]['gameType'] == 'SB'
    reg = build_at('2026-09-18T12:00:00+00:00')['games']
    assert [(g['gameType'], g['kickoff']) for g in reg] == [('REG', '2026-09-20T17:00Z')]


def test_window_edges_and_games_without_a_time():
    rows = [('a_edge_back', 'WC', 'A', 'B', '2027-01-09', '07:00', None),    # 12:00Z: exactly 12 h ago
            ('b_too_old', 'WC', 'A', 'B', '2027-01-09', '06:00', None),      # 13 h ago
            ('c_edge_ahead', 'DIV', 'A', 'B', '2027-01-17', '19:00', None),  # 00:00Z: exactly 8 days ahead
            ('d_too_far', 'DIV', 'A', 'B', '2027-01-17', '19:01', None),     # 8 days and 1 minute
            ('e_no_time', 'DIV', 'A', 'B', '2027-01-10', None, None)]        # time still TBD
    games = build_at('2027-01-10T00:00:00+00:00', rows)['games']
    assert [g['gameId'] for g in games] == ['a_edge_back', 'c_edge_ahead']


def test_kickoffs_json_has_no_run_timestamp():
    out = build_at('2027-01-08T12:00:00+00:00')
    assert list(out) == ['games']
    assert build_at('2027-01-08T12:05:00+00:00') == out             # a later run in the same window: same file


def test_kickoffs_json_comes_before_the_previews(tmp_path):
    write_previews(tmp_path, {'w8.json': [{'gameday': '2026-11-01', 'gametime': '13:00'}]})
    (tmp_path / 'kickoffs.json').write_text(json.dumps({'games': [
        {'kickoff': '2027-01-10T01:00Z'}, {'kickoff': '2027-01-09T21:30Z'}, {'kickoff': '2027-01-10T01:00Z'}]}))
    assert site_nav.kickoffs_utc(tmp_path) == ['2027-01-09T21:30Z', '2027-01-10T01:00Z']


def test_previews_used_when_kickoffs_json_is_missing_or_broken(tmp_path):
    write_previews(tmp_path, {'w8.json': [{'gameday': '2026-11-01', 'gametime': '13:00'}]})
    assert site_nav.kickoffs_utc(tmp_path) == ['2026-11-01T18:00Z']
    (tmp_path / 'kickoffs.json').write_text('{not json')
    assert site_nav.kickoffs_utc(tmp_path) == ['2026-11-01T18:00Z']


def test_empty_kickoffs_json_means_no_games(tmp_path):
    write_previews(tmp_path, {'w8.json': [{'gameday': '2026-11-01', 'gametime': '13:00'}]})
    (tmp_path / 'kickoffs.json').write_text(json.dumps({'games': []}))    # the offseason
    assert site_nav.kickoffs_utc(tmp_path) == []


def test_deploy_fills_kickoffs_into_the_menu():
    block = site_nav.nav_html('/trends/', kickoffs=['2026-11-01T18:00Z', '2026-11-01T21:05Z'])
    assert 'data-kickoffs="2026-11-01T18:00Z,2026-11-01T21:05Z"' in block


# ---- The gate's schedule compare and unreadable-row warnings (#224) ---------------

GATE_NOW = '2027-01-15T16:00:00+00:00'       # the Friday before a Divisional weekend


def utc(now_iso):
    from datetime import datetime
    return datetime.fromisoformat(now_iso)


def game(gid, day, time, score=None):
    season, _, away, home = gid.split('_')
    return {'game_id': gid, 'season': int(season), 'game_type': 'DIV', 'away_team': away, 'home_team': home,
            'gameday': day, 'gametime': time, 'home_score': score}


def listed(*games):
    return {'games': [{'gameId': gid, 'kickoff': k} for gid, k in games]}


def test_removal_ignored_without_rows_for_its_season():
    from kickoffs import schedule_changes
    rows = [game('2027_01_BUF_KC', '2027-09-09', '20:20')]       # only next season's rows came down
    assert schedule_changes(rows, listed(('2026_20_HOU_KC', '2027-01-16T21:30Z')), utc(GATE_NOW)) == []
    assert schedule_changes([], listed(('2026_20_HOU_KC', '2027-01-16T21:30Z')), utc(GATE_NOW)) == []


def test_unreadable_row_is_not_a_change(capsys):
    import pandas as pd
    from kickoffs import schedule_changes
    rows = [game('2026_20_HOU_KC', pd.Timestamp('2027-01-16'), '16:30'),
            game('2026_20_BUF_DEN', '2027-01-16', '5 pm')]
    file = listed(('2026_20_HOU_KC', '2027-01-16T21:30Z'))
    assert schedule_changes(rows, file, utc(GATE_NOW)) == []
    assert 'kickoffs: 2026_20_HOU_KC skipped' in capsys.readouterr().out


@pytest.mark.parametrize('time, added', [('23:00', True), ('23:01', False)])   # 04:00Z: exactly 36 h ahead
def test_gate_ahead_edge(time, added):
    from kickoffs import schedule_changes
    changes = schedule_changes([game('2026_20_BUF_DEN', '2027-01-16', time)], listed(), utc(GATE_NOW))
    assert bool(changes) == added


def release(csv_t, parquet_t):
    return {'assets': [{'name': 'games.csv', 'updated_at': csv_t}, {'name': 'games.rds', 'updated_at': 'x'},
                       {'name': 'games.parquet', 'updated_at': parquet_t}]}


@pytest.mark.parametrize('parquet_t, in_step', [
    ('2026-11-28T21:15:52Z', True),          # the same time
    ('2026-11-28T21:25:52Z', True),          # 10 minutes apart
    ('2026-11-28T21:25:53Z', False),         # 10 minutes 1 second
    ('2026-11-28T21:05:51Z', False),         # either way round
])
def test_schedule_files_in_step(parquet_t, in_step):
    from kickoffs import schedule_files_in_step
    assert schedule_files_in_step(release('2026-11-28T21:15:52Z', parquet_t)) == (
        in_step, '2026-11-28T21:15:52Z', parquet_t)


def test_schedule_files_in_step_needs_both_copies():
    from kickoffs import schedule_files_in_step
    with pytest.raises(KeyError):
        schedule_files_in_step({'assets': [{'name': 'games.csv', 'updated_at': '2026-11-28T21:15:52Z'}]})


# "Settles": a run triggered by a change writes a kickoffs.json the next compare accepts,
# so a triggered run can't trigger the next one. Both row shapes: CSV dict rows (strings,
# missing as '' or 'NA') and DataFrame records (missing as None or NaN).
BASE = [('2026_20_HOU_KC', '2027-01-16', '16:30'), ('2026_20_LA_PHI', '2027-01-17', '15:00'),
        ('2026_20_GB_DET', '2027-01-17', '18:30')]


def change_added(rows, missing):
    return rows + [('2026_20_BUF_DEN', '2027-01-16', '17:00')]


def change_removed(rows, missing):
    return rows[:-1]


def change_moved(rows, missing):
    return rows[:1] + [('2026_20_LA_PHI', '2027-01-17', '16:25')] + rows[2:]


def change_time_missing(rows, missing):
    return rows[:1] + [('2026_20_LA_PHI', '2027-01-17', missing)] + rows[2:]


def shaped(rows, shape):
    """(build_kickoffs input, schedule_changes input) for rows of (game_id, gameday, gametime)."""
    import pandas as pd
    if shape == 'csv':
        recs = [{k: ('NA' if v is None else str(v)) for k, v in game(*r).items()} for r in rows]
        return pd.DataFrame(recs), recs
    frame = pd.DataFrame([game(*r, score=float('nan')) for r in rows])
    return frame, frame.to_dict('records')


@pytest.mark.parametrize('shape, missing', [('csv', 'NA'), ('csv', ''), ('records', None), ('records', float('nan'))],
                         ids=['csv-NA', 'csv-empty', 'records-None', 'records-NaN'])
@pytest.mark.parametrize('change', [change_added, change_removed, change_moved, change_time_missing],
                         ids=['added', 'removed', 'moved', 'time-missing'])
def test_a_triggered_run_settles(shape, missing, change):
    from kickoffs import build_kickoffs, schedule_changes
    now = utc(GATE_NOW)
    frame, _ = shaped(BASE, shape)
    before = build_kickoffs(frame, now)
    frame, recs = shaped(change(BASE, missing), shape)
    assert schedule_changes(recs, before, now) != []                  # the change is seen
    after = build_kickoffs(frame, now)
    assert schedule_changes(recs, after, now) == []                   # and settles


def test_settles_rows_keep_their_shape():
    import math
    _, csv_recs = shaped(change_time_missing(BASE, 'NA'), 'csv')
    assert all(isinstance(v, str) for r in csv_recs for v in r.values()) and csv_recs[1]['gametime'] == 'NA'
    _, recs = shaped(change_time_missing(BASE, None), 'records')
    gametime = recs[1]['gametime']           # pandas may hold a None as NaN
    assert (gametime is None or math.isnan(gametime)) and math.isnan(recs[1]['home_score'])


def warn_frame(rows):
    import pandas as pd
    return pd.DataFrame([game(*r) for r in rows])


def test_unreadable_gameday_is_warned(capsys):
    import pandas as pd
    from kickoffs import build_kickoffs
    frame = warn_frame([('2026_20_HOU_KC', '2027-01-16', '16:30'), ('2026_20_BUF_DEN', '2027-01-16', '17:00')])
    frame['gameday'] = frame['gameday'].astype(object)
    frame.at[0, 'gameday'] = pd.Timestamp('2027-01-16')
    out = build_kickoffs(frame, utc(GATE_NOW))
    assert [g['gameId'] for g in out['games']] == ['2026_20_BUF_DEN']
    assert capsys.readouterr().out.splitlines() == [
        "kickoffs: 2026_20_HOU_KC skipped, gameday/gametime unreadable (Timestamp('2027-01-16 00:00:00'), '16:30')"]


def test_played_game_with_unreadable_gameday_is_silent(capsys):
    import pandas as pd
    from kickoffs import build_kickoffs
    frame = pd.DataFrame([game('2015_01_PIT_NE', pd.Timestamp('2015-09-10'), '20:30', score=28.0)])
    build_kickoffs(frame, utc(GATE_NOW))
    assert capsys.readouterr().out == ''


@pytest.mark.parametrize('missing', [None, ''])
def test_missing_gametime_is_silent(capsys, missing):
    from kickoffs import build_kickoffs, schedule_changes
    rows = [('2026_20_HOU_KC', '2027-01-16', missing)]
    assert build_kickoffs(warn_frame(rows), utc(GATE_NOW)) == {'games': []}
    assert schedule_changes([game(*rows[0])], listed(), utc(GATE_NOW)) == []
    assert capsys.readouterr().out == ''


@pytest.mark.parametrize('column, value', [('gametime', 'NA'), ('gameday', 'NaT'), ('gametime', 'NaT')],
                         ids=['gametime-NA', 'gameday-NaT', 'gametime-NaT'])
def test_pandas_missing_values_are_silent(capsys, column, value):
    """pandas' NA or NaT in gameday/gametime is missing, not unreadable (#227)."""
    import pandas as pd
    from kickoffs import build_kickoffs, row_kickoff, schedule_changes
    rows = [('2026_20_HOU_KC', '2027-01-16', '16:30'), ('2026_20_BUF_DEN', '2027-01-16', '17:00')]
    if value == 'NA':
        # to_dict('records') turns pd.NA into None, so build this record by hand: it is
        # how pd.NA would reach _missing() if rows were ever read another way.
        records = [game(*r) for r in rows]
        records[0][column] = pd.NA
    else:
        frame = warn_frame(rows)
        frame[column] = frame[column].astype(object)
        frame.at[0, column] = pd.NaT
        records = frame.to_dict('records')
        assert [g['gameId'] for g in build_kickoffs(frame, utc(GATE_NOW))['games']] == ['2026_20_BUF_DEN']
    assert type(records[0][column]).__name__ == ('NAType' if value == 'NA' else 'NaTType')
    assert row_kickoff(records[0]) == (None, False)
    assert schedule_changes(records, listed(), utc(GATE_NOW)) == [
        'kickoffs: 2026_20_BUF_DEN added, kickoff 2027-01-16T22:00Z -> updating (kickoff list changed)']
    assert capsys.readouterr().out == ''


@pytest.mark.parametrize('day, warned', [('2027-01-17', True), ('2027-02-14', False)])
def test_unreadable_time_warned_only_inside_the_window(capsys, day, warned):
    from kickoffs import build_kickoffs
    build_kickoffs(warn_frame([('2026_20_HOU_KC', day, '25:99')]), utc(GATE_NOW))
    assert bool(capsys.readouterr().out) == warned


def test_warnings_are_capped(capsys):
    from kickoffs import build_kickoffs
    rows = [(f'2026_20_T{i}_KC', '2027-01-16', 'soon') for i in range(7)]
    build_kickoffs(warn_frame(rows), utc(GATE_NOW))
    lines = capsys.readouterr().out.splitlines()
    assert lines[:5] == [f"kickoffs: 2026_20_T{i}_KC skipped, gameday/gametime unreadable ('2027-01-16', 'soon')"
                         for i in range(5)]
    assert lines[5:] == ['kickoffs: 2 more games skipped, gameday/gametime unreadable']


NODE = shutil.which('node')


def live_now(kickoffs_iso, now_iso):
    """Run the menu's own navLiveNow() in Node."""
    js = (site_nav.LIVE_JS + '\nconst k = ' + json.dumps(kickoffs_iso) + '.map(Date.parse);\n'
          + 'process.stdout.write(String(navLiveNow(k, Date.parse(' + json.dumps(now_iso) + '))));')
    return subprocess.run([NODE, '-e', js], capture_output=True, text=True, check=True).stdout == 'true'


@pytest.mark.skipif(not NODE, reason='node not installed')
@pytest.mark.parametrize('now, on', [
    ('2026-11-01T17:59:00Z', False),     # before kickoff
    ('2026-11-01T18:00:00Z', True),      # kickoff
    ('2026-11-01T21:59:00Z', True),      # 3 h 59 min in
    ('2026-11-01T22:01:00Z', False),     # 4 h 1 min in
    ('2026-11-02T01:30:00Z', True),      # the night game's window
    ('2026-11-02T05:30:00Z', False),     # after everything
])
def test_live_dot_window(now, on):
    assert live_now(['2026-11-01T18:00Z', '2026-11-02T01:20Z'], now) is on


@pytest.mark.skipif(not NODE, reason='node not installed')
@pytest.mark.parametrize('now, on', [
    ('2027-01-09T21:29:00Z', False),     # before the first Wild Card kickoff
    ('2027-01-10T01:00:00Z', True),      # Wild Card late game kicks off
    ('2027-01-10T04:59:00Z', True),      # late game in progress (the early game's window ended 01:30)
    ('2027-01-10T05:01:00Z', False),     # 4 h 1 min after the late game
    ('2027-02-14T23:29:00Z', False),     # before the Super Bowl
    ('2027-02-15T01:00:00Z', True),      # Super Bowl in progress
    ('2027-02-15T03:31:00Z', False),     # 4 h 1 min after the Super Bowl
])
def test_live_dot_during_the_playoffs(now, on):
    wc = [g['kickoff'] for g in build_at('2027-01-08T12:00:00+00:00')['games']]
    sb = [g['kickoff'] for g in build_at('2027-02-10T12:00:00+00:00')['games']]
    assert live_now(wc + sb, now) is on


@pytest.mark.skipif(not NODE, reason='node not installed')
def test_live_dot_off_without_kickoffs():
    assert live_now([], '2026-11-01T18:30:00Z') is False


def test_dot_respects_reduced_motion():
    css = (ROOT / 'frontend' / 'css' / 'styles.css').read_text(encoding='utf-8')
    assert re.search(r'@media \(prefers-reduced-motion: reduce\) \{ \.nav-live\.is-live \.live-dot \{ animation: none; \} \}', css)
    assert re.search(r'@media \(prefers-reduced-motion: reduce\) \{ nav\.is-live \.nav-toggle \.toggle-dot \{ animation: none; \} \}', css)


def test_menu_button_has_the_dot():
    button = site_nav.nav_html('/crew/').split('id="navToggle"')[1].split('</button>')[0]
    assert '<span class="toggle-dot" aria-hidden="true"></span>' in button
    assert button.count('<span></span>') == 3                             # the three bars are unchanged


def toggle_label(is_open, live):
    """Run the menu's own navToggleLabel() in Node."""
    js = site_nav.LIVE_JS + f'\nprocess.stdout.write(navToggleLabel({json.dumps(is_open)}, {json.dumps(live)}));'
    return subprocess.run([NODE, '-e', js], capture_output=True, text=True, check=True).stdout


@pytest.mark.skipif(not NODE, reason='node not installed')
@pytest.mark.parametrize('is_open, live, label', [
    (False, True, 'Menu, games in progress'),
    (False, False, 'Open menu'),
    (True, True, 'Close menu'),
    (True, False, 'Close menu'),
])
def test_menu_button_label(is_open, live, label):
    assert toggle_label(is_open, live) == label


def test_script_lights_both_dots_from_the_same_rule():
    assert "nav.classList.toggle('is-live', on)" in site_nav.MENU_JS      # ☰ button dot
    assert "live.classList.toggle('is-live', on)" in site_nav.MENU_JS     # Live Games dot
    assert 'navLiveNow(kickoffs, Date.now())' in site_nav.MENU_JS


# ---- home sections, See all, pop-ups ---------------------------------------------------

def test_home_sections_keep_their_ids():
    # #insights (Key Findings) was removed in #158; #data is now inside Crew Chiefs
    for sid in ('season', 'previews', 'referees', 'data', 'teams', 'trends'):
        assert f'id="{sid}"' in HOME
    assert 'id="insights"' not in HOME and 'section-tiles' not in HOME


def function_body(name):
    m = re.search(rf'(?:async )?function {name}\(.*?\n}}\n', APP_JS, re.S)
    assert m, name
    return m.group(0)


def test_crew_and_team_popups_link_to_their_full_page():
    assert 'id="modalProfileLink"' in HOME and 'Full profile →' in HOME
    assert 'setProfileLink(`/crew/${encodeURIComponent(slug)}/`)' in function_body('openRefereeModal')
    assert 'setProfileLink(`/team/${encodeURIComponent(t.abbr)}/`)' in function_body('renderTeamProfile')
    for other in ('openPreviewModal', 'openScorecardModal', 'closeModal'):
        assert 'setProfileLink(null)' in function_body(other)
