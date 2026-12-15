"""Game Reports stage 1 (#266): the foul reader, the fact sheet, labels, and LF files."""
import json

import pandas as pd
import pytest

import game_reports_fixture as fx
from game_reports import facts as F
from game_reports.files import content_hash, write_json, write_text
from game_reports.fouls import archive_agreement, named_count, read_fouls


@pytest.fixture(scope='module')
def ctx():
    return F.context(fx.data())


# --------------------------------------------------------------------------- the reader

def test_placed_at_kickoff_foul_is_accepted():
    f = read_fouls('PENALTY on LAC-3-C.Dicker, Kickoff Out of Bounds, placed at LAC 40.')
    assert f == [{'team': 'LAC', 'player': 'C.Dicker', 'type': 'Kickoff Out of Bounds', 'yards': None,
                  'status': 'accepted', 'ballPlaced': True, 'spot': 'LAC 40'}]


def test_placed_at_without_a_readable_spot():
    f = read_fouls('PENALTY on LAC-3-C.Dicker, Kickoff Out of Bounds, placed at the spot of the foul.')
    assert (f[0]['ballPlaced'], f[0]['spot'], f[0]['status']) == (True, None, 'accepted')
    assert read_fouls('PENALTY on NE, Kickoff Short of Landing Zone, placed at 50.')[0]['spot'] == 'the 50'
    yards = read_fouls('PENALTY on GB-90-A.B, Defensive Offside, 5 yards, enforced at GB 40.')[0]
    assert (yards['ballPlaced'], yards['spot']) == (False, None)


def test_each_foul_takes_its_own_status():
    text = ('Penalty on DET-36-C.Clark, Disqualification, offsetting. Penalty on TEN-55-J.Latham, Unnecessary '
            'Roughness, offsetting. PENALTY on DET-36-C.Clark, Unsportsmanlike Conduct, 15 yards, enforced at TEN 30.')
    assert [f['status'] for f in read_fouls(text)] == ['offsetting', 'offsetting', 'accepted']


def test_declined_and_no_player():
    f = read_fouls('(3:26) Penalty on GB, Defensive Too Many Men on Field, declined.')
    assert f[0]['status'] == 'declined' and f[0]['player'] is None and f[0]['team'] == 'GB'


def test_replay_reversal_keeps_the_ruling_that_stood():
    text = ('PENALTY on KC-1-A.B, Offensive Holding, 10 yards. The Replay Official reviewed and the play was '
            'REVERSED. 9-Q.B pass incomplete.')
    assert read_fouls(text) == [] and named_count(text) == 0


def test_archive_agreement_lists_differences():
    flags = [{'quarter': 2, 'quarterLabel': '2nd quarter', 'clock': '4:29', 'team': 'CAR', 'type': 'False Start',
              'status': 'declined'},
             {'quarter': 1, 'quarterLabel': '1st quarter', 'clock': '9:00', 'team': 'MIN', 'type': 'Face Mask',
              'status': 'accepted'}]
    game = {'flagLines': ['Q2 4:39 · CAR · False Start · B.Tremayne · 5 yds', 'Q3 1:00 · MIN · Illegal Bat · 5 yds']}
    a = archive_agreement(flags, game)
    assert a['matched'] == 1 and a['agree'] == 0
    assert a['statusDiffers'][0]['archive'].endswith('accepted')
    assert len(a['nflverseOnly']) == 1 and len(a['archiveOnly']) == 1


# --------------------------------------------------------------------------- the fact sheet

def test_flags_statuses_and_totals(ctx):
    f = F.build(ctx, fx.CUR_A)
    t = f['totals']
    assert t['accepted'] == {'home': 3, 'away': 0, 'total': 3}          # the site's rule: one per play
    assert t['yards'] == {'home': 40, 'away': 0, 'total': 40}
    statuses = [(x['team'], x['type'], x['status'], x['countedInTotals']) for x in f['flags']]
    assert ('SF', 'False Start', 'declined', False) in statuses
    assert ('SEA', 'Kickoff Short of Landing Zone', 'accepted', True) in statuses
    assert sum(x['status'] == 'offsetting' for x in f['flags']) == 2
    assert t['flagsThrown']['total'] == 7 and t['flagsThrown']['byStatus'] == {
        'accepted': 4, 'declined': 1, 'offsetting': 2}
    assert t['tdsErased'] == {'home': 0, 'away': 1, 'total': 1}         # offsetting fouls, credited to SF


def test_two_accepted_fouls_on_one_play_are_flagged(ctx):
    t = F.build(ctx, fx.CUR_A)['totals']
    assert t['hasMultiAcceptedPlay'] is True
    play = t['multiAcceptedPlays'][0]
    assert [(x['type'], x['countedInTotals']) for x in play['fouls']] == [
        ('Defensive Pass Interference', True), ('Face Mask', False)]
    assert play['quarterLabel'] == '4th quarter' and play['clock'] == '2:00'


def test_unread_foul_is_recorded(ctx):
    f = F.build(ctx, fx.CUR_A)
    assert [u['playId'] for u in f['unreadFouls']] == [60]
    assert f['totals']['flagsThrown']['unreadFouls'] == 1


def test_kickoff_foul_marks_the_ball_placed_at_a_spot(ctx):
    """From the text, not from yards: the fixture's kickoff foul has 15 yards in nflverse's columns."""
    flags = F.build(ctx, fx.CUR_A)['flags']
    ko = next(x for x in flags if x['type'] == 'Kickoff Short of Landing Zone')
    assert (ko['ballPlaced'], ko['spot'], ko['yards']) == (True, 'SF 40', 15)
    dh = next(x for x in flags if x['type'] == 'Defensive Holding' and x['status'] == 'accepted')
    assert (dh['ballPlaced'], dh['spot']) == (False, None) and dh['yards']
    assert all(set(x) >= {'ballPlaced', 'spot'} for x in flags)


def test_second_foul_never_takes_the_play_yards(ctx):
    """2026_05_CIN_MIA play 560 (as nflverse has it): MIA's placed-ball kickoff foul beside CIN's 15-yard
    Unnecessary Roughness. nflverse's columns name CIN with the kickoff foul's type and the 15 yards; the
    kickoff foul is not counted and has no yards of its own (#267). Plus a made-up "placed at 50" one."""
    f = F.build(ctx, fx.KICK)
    ko = next(x for x in f['flags'] if x['type'] == 'Kickoff Short of Landing Zone')
    assert (ko['team'], ko['status'], ko['countedInTotals']) == ('MIA', 'accepted', False)
    assert (ko['ballPlaced'], ko['spot'], ko['yards']) == (True, 'CIN 40', None)
    ur = next(x for x in f['flags'] if x['type'] == 'Unnecessary Roughness')
    assert (ur['team'], ur['countedInTotals'], ur['yards']) == ('CIN', True, 15)
    mid = next(x for x in f['flags'] if x['type'] == 'Kickoff Out of Bounds')
    assert (mid['countedInTotals'], mid['ballPlaced'], mid['spot'], mid['yards']) == (False, True, 'the 50', None)
    t = f['totals']
    assert t['yards'] == {'home': 10, 'away': 15, 'total': 25}
    assert t['accepted'] == {'home': 1, 'away': 1, 'total': 2}


def test_counted_foul_carries_what_it_cost(ctx):
    pi = next(x for x in F.build(ctx, fx.CUR_A)['flags'] if x['type'] == 'Defensive Pass Interference')
    assert pi['firstDownGiven'] is True and 'epaSwing' in pi and 'wpSwing' in pi
    face = next(x for x in F.build(ctx, fx.CUR_A)['flags'] if x['type'] == 'Face Mask')
    assert 'epaSwing' not in face and face['yards'] == 15


def test_labels_49ers_down_and_distance_quarters(ctx):
    f = F.build(ctx, fx.CUR_A)
    assert f['game']['away']['nickname'] == '49ers' and f['game']['away']['name'] == 'San Francisco 49ers'
    assert f['game']['label'] == 'Week 3'
    dh = next(x for x in f['flags'] if x['type'] == 'Defensive Holding' and x['status'] == 'accepted')
    assert (dh['downDistance'], dh['quarterLabel'], dh['clock']) == ('3rd-and-7', '1st quarter', '10:00')
    fs = next(x for x in f['flags'] if x['type'] == 'False Start')
    assert fs['downDistance'] == '2nd-and-goal'
    ko = next(x for x in f['flags'] if x['type'].startswith('Kickoff'))
    assert ko['downDistance'] is None


def test_unit_special_teams_on_kicking_plays(ctx):
    """A holding foul by the return team on a punt return: unit is special teams; the cost model's
    possessionSide is unchanged (defense: the punting team had the ball)."""
    flags = F.build(ctx, fx.CUR_B)['flags']
    hold = next(x for x in flags if x['type'] == 'Offensive Holding')
    assert (hold['unit'], hold['possessionSide']) == ('special teams', 'defense')
    delay = next(x for x in flags if x['type'] == 'Delay of Game')       # no_play, punt formation
    assert (delay['unit'], delay['possessionSide']) == ('special teams', 'offense')
    dh = next(x for x in flags if x['type'] == 'Defensive Holding')
    assert (dh['unit'], dh['possessionSide']) == ('defense', 'defense')
    assert F.unit('SF', 'SF', 'SEA', 'no_play', '(5:00) (Shotgun) PENALTY on SF-70-B.Line, False Start') == 'offense'


def test_playoff_game_with_two_overtimes(ctx):
    f = F.build(ctx, fx.POST)
    assert f['game']['round'] == {'slug': 'divisional', 'label': 'Divisional Round'}
    assert f['game']['reportPath'] == f'{fx.CUR}/divisional/sf-at-det'
    assert f['game']['periods'] == 6 and f['totals']['periods'][4:] == ['OT', '2OT']
    assert f['totals']['byPeriod'] == {'home': [0, 0, 0, 0, 1, 0], 'away': [0, 0, 0, 0, 0, 1]}
    assert f['projection'] is None
    assert f['baselines']['comparedWithRegularSeason'] is True


def test_super_bowl_path():
    game = {'season': 1, 'week': 22, 'gameType': 'SB', 'home': {'abbr': 'NE'}, 'away': {'abbr': 'SEA'}}
    assert F.report_dir(game).as_posix() == '1/super-bowl/sea-vs-ne'


def test_baselines_are_as_of_kickoff_and_drop_small_samples(ctx):
    b = F.build(ctx, fx.CUR_B)['baselines']
    assert b['teams']['home']['games'] == 1                 # CUR_A only; CUR_B itself is not included
    assert b['teams']['home']['dropped'] is True            # fewer than 8 games
    assert 'acceptedPerGame' not in b['teams']['home']
    assert F.build(ctx, fx.CUR_A)['baselines']['teams']['home']['games'] == 0


def test_minimum_games_boundary():
    rows = pd.DataFrame({'flags': [6] * F.MIN_GAMES, 'yards': [50] * F.MIN_GAMES})
    assert F._avg(rows, 'team game')['dropped'] is False
    assert F._avg(rows.iloc[:-1], 'team game')['dropped'] is True


def test_season_before_the_checked_one_is_not_checked(ctx):
    f = F.build(ctx, fx.OLD)
    fs = next(x for x in f['flags'] if x['type'] == 'False Start')
    assert fs['status'] == 'not checked'
    assert f['totals']['flagsThrown'] is None
    assert f['totals']['accepted']['total'] == 1           # accepted counts are unaffected
    assert f['source']['statusChecked'] is False


def test_config_matches_fixture():
    assert F.settings()['statusCheckedFrom'] == fx.CHECKED


def test_unplayed_or_unknown_game_is_refused(ctx):
    with pytest.raises(ValueError):
        F.build(ctx, 'nope')


# --------------------------------------------------------------------------- LF files

def test_written_files_are_lf(tmp_path, ctx):
    path = F.write(F.build(ctx, fx.CUR_A), tmp_path)
    raw = path.read_bytes()
    assert b'\r\n' not in raw and raw.endswith(b'\n')
    assert json.loads(raw)['game']['id'] == fx.CUR_A


def test_write_text_turns_crlf_into_lf(tmp_path):
    p = tmp_path / 'body.html'
    write_text(p, '<p>a</p>\r\n<p>b</p>\r\n')
    assert p.read_bytes() == b'<p>a</p>\n<p>b</p>\n'


def test_hash_ignores_line_endings_but_not_edits(tmp_path):
    lf, crlf, edit = tmp_path / 'lf.json', tmp_path / 'crlf.json', tmp_path / 'edit.json'
    lf.write_bytes(b'{\n  "a": 1\n}\n')
    crlf.write_bytes(b'{\r\n  "a": 1\r\n}\r\n')
    edit.write_bytes(b'{\n  "a": 2\n}\n')
    assert content_hash(lf) == content_hash(crlf)
    assert content_hash(lf) != content_hash(edit)


def test_write_json_handles_nan(tmp_path):
    p = tmp_path / 'x.json'
    write_json(p, {'v': float('nan'), 'name': 'Niners 49ers'})
    assert json.loads(p.read_text(encoding='utf-8')) == {'v': None, 'name': 'Niners 49ers'}


# --------------------------------------------------------------------------- the real test game

def test_hou_pit_reference_fact_sheet_is_consistent():
    """tests/fixtures/game_reports/: the fact sheet built for the test game (#266). Its totals
    match the site's ledger (checked when it was built); here, its parts agree with each other."""
    from pathlib import Path
    f = json.loads((Path(__file__).parent / 'fixtures' / 'game_reports' / '2026_13_HOU_PIT.facts.json')
                   .read_text(encoding='utf-8'))
    t = f['totals']
    assert t['accepted'] == {'home': 10, 'away': 4, 'total': 14} and t['yards']['total'] == 93
    assert f['game']['crewChief']['name'] == 'Scott Novak'
    counted = [x for x in f['flags'] if x['countedInTotals']]
    assert len(counted) == t['accepted']['total']
    assert sum(x['yards'] for x in counted) == t['yards']['total']
    assert len(f['flags']) == t['flagsThrown']['total']
    assert [x['n'] for x in f['flags']] == list(range(len(f['flags'])))
    assert all(x['unit'] in ('offense', 'defense', 'special teams') for x in f['flags'])
    ko = f['flags'][12]
    assert ko['type'] == 'Kickoff Short of Landing Zone'
    assert (ko['ballPlaced'], ko['spot'], ko['yards']) == (True, 'HOU 40', 0)
    assert all((x['ballPlaced'], x['spot']) == (False, None) for x in f['flags'] if x['n'] != 12)


def test_writing_a_game_touches_only_its_own_facts_json(tmp_path, ctx):
    """--out only changes the root the files are written under: writing one game never deletes or
    changes another game's files, or anything else in its own folder (Ty, #266)."""
    other = tmp_path / str(fx.CUR) / 'week-04' / 'sf-at-sea'
    other.mkdir(parents=True)
    (other / 'facts.json').write_text('{"keep": true}\n', encoding='utf-8')
    mine = tmp_path / str(fx.CUR) / 'week-03' / 'sf-at-sea'
    mine.mkdir(parents=True)
    (mine / 'body.html').write_text('<p>keep</p>\n', encoding='utf-8')
    before = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    path = F.write(F.build(ctx, fx.CUR_A), tmp_path)
    assert path == mine / 'facts.json'
    after = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    assert set(after) == set(before) | {path}
    assert all(after[p] == b for p, b in before.items())
