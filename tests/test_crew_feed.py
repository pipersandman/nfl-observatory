"""Officials feed first, emergency referees, crew chief changes (#243, #244)."""
import json

import pandas as pd
import pytest

import crew_names
from crew_chief_reconcile import run_warnings
from crew_names import crew_change, fix, is_emergency


@pytest.fixture
def sched():
    return pd.DataFrame({
        'game_id': ['2026_10_SF_DAL', '2026_10_JAX_TEN', '2026_11_A_B', '2026_12_C_D'],
        'old_game_id': ['2026111500', '2026111501', '2026112200', '2026112900'],
        'season': [2026] * 4, 'week': [10, 10, 11, 12], 'game_type': ['REG'] * 4,
        'gameday': ['2026-11-15', '2026-11-15', '2026-11-22', '2026-11-29'],
        'away_team': ['SF', 'JAX', 'A', 'C'], 'home_team': ['DAL', 'TEN', 'B', 'D'],
        'referee': ['Bill Vinovich', 'Alex Moore', 'Clay Martin', None],
        'result': [3, -7, 1, None],
    })


def feed_frame(rows):
    return pd.DataFrame([{'game_id': g, 'official_name': n, 'position': 'Referee', 'season': 2026, 'week': 10}
                         for g, n in rows])


def ud():
    import update_data
    return update_data


# ---------------------------------------------------------------- feed game ids

def test_feed_new_and_old_game_ids_both_match(sched):
    id_map = sched[['game_id', 'old_game_id']]
    off = ud().officials_game_ids(feed_frame([('2026_10_SF_DAL', 'John Hussey'), ('2026111501', 'Barry Anderson'),
                                              ('9999999999', 'Nobody')]), id_map)
    assert list(off['game_id'][:2]) == ['2026_10_SF_DAL', '2026_10_JAX_TEN'] and pd.isna(off['game_id'][2])
    assert list(off['name']) == ['John Hussey', 'Barry Anderson', 'Nobody']


def test_merge_order_and_source_tags(sched, tmp_path):
    (tmp_path / '2026-week-11.json').write_text(json.dumps(
        {'games': [{'game_id': '2026_11_A_B', 'referee': 'Shawn Smith'}]}))
    feed = ud().officials_game_ids(feed_frame([('2026_10_SF_DAL', 'John Hussey'), ('2026_10_JAX_TEN', 'Ronald Torbert')]),
                                   sched[['game_id', 'old_game_id']])
    sched = sched.assign(referee=[None, None, None, None])
    sched.loc[2, 'referee'] = None
    m = ud().merge_crew_chiefs(feed, sched, tmp_path, [])
    by = m[m['position'] == 'Referee'].drop_duplicates('game_id').set_index('game_id')
    assert by.loc['2026_10_SF_DAL', 'name'] == 'John Hussey' and by.loc['2026_10_SF_DAL', 'crew_source'] == 'feed'
    assert by.loc['2026_10_JAX_TEN', 'name'] == 'Ron Torbert'               # NAME_FIXES
    assert by.loc['2026_11_A_B', 'crew_source'] == 'assignments'
    # feed beats the schedule column
    sched2 = sched.assign(referee=['Bill Vinovich', None, 'Clay Martin', None])
    m2 = ud().merge_crew_chiefs(feed, sched2, tmp_path, [])
    by2 = m2[m2['position'] == 'Referee'].drop_duplicates('game_id').set_index('game_id')
    assert by2.loc['2026_10_SF_DAL', 'name'] == 'John Hussey'
    assert by2.loc['2026_11_A_B', ['name', 'crew_source']].tolist() == ['Clay Martin', 'schedule']


# ---------------------------------------------------------------- run warnings

def test_run_warnings_new_difference_only(sched, tmp_path):
    feed = ud().officials_game_ids(feed_frame([('2026_10_SF_DAL', 'John Hussey'), ('2026_10_JAX_TEN', 'Barry Anderson'),
                                              ('2026_11_A_B', 'Carl Chetters')]), sched[['game_id', 'old_game_id']])
    sched = sched.assign(referee=['Bill Vinovich', 'Alex Moore', 'Carl Cheffers', None])
    merged = ud().merge_crew_chiefs(feed, sched, tmp_path, [])
    known = {'2026_10_SF_DAL': {}}
    w = run_warnings(feed, sched, tmp_path, merged, known=known)
    msgs = [x['message'] for x in w]
    assert len(msgs) == 1 and msgs[0].startswith('2026_10_JAX_TEN')       # SF_DAL known, A_B only a NAME_FIXES spelling
    assert all(x['source'] == 'crew-chiefs' for x in w)


def test_known_differences_file_lists_the_18_checked_games():
    known = crew_names.known_differences()
    assert len(known) == 18
    assert {r['checked'] for r in known.values()} == {'2026-12-09'}
    assert known['2024_02_NO_DAL']['checked_against'] == 'Rotowire box score'


# ---------------------------------------------------------------- emergency referees

def test_emergency_referee_not_a_row_but_in_league_totals(monkeypatch):
    games = pd.DataFrame({'game_id': ['g1', 'g2', 'g3'], 'season': [2026] * 3, 'week': [1, 1, 1],
                          'season_type': ['REG'] * 3})
    pen = pd.DataFrame({'game_id': ['g1', 'g1', 'g2', 'g3', 'g3', 'g3'], 'season_type': ['REG'] * 6,
                        'penalty_yards': [5] * 6})
    off = pd.DataFrame({'game_id': ['g1', 'g2', 'g3'], 'position': ['Referee'] * 3,
                        'name': ['Clay Martin', 'Brad Allen', 'Don Willard']})
    sch = pd.DataFrame({'game_id': ['g1', 'g2', 'g3'], 'season': [2026] * 3, 'week': [1] * 3, 'game_type': ['REG'] * 3})
    data = {'penalties': pen, 'games_played': games, 'officials': off, 'schedules': sch}
    out = ud().calculate_season_comparison(data)
    assert [c['name'] for c in out['crewChiefs']] == ['Clay Martin', 'Brad Allen']
    assert out['league']['current']['games'] == 3 and out['league']['current']['penalties'] == 6


def test_is_emergency_and_fix():
    assert is_emergency('Don Willard') and not is_emergency('Clay Martin') and not is_emergency(None)
    assert fix('Walt Coleman IV') == 'Walt Coleman' and fix('Carl Chetters') == 'Carl Cheffers'


# ---------------------------------------------------------------- crew chief changes

def test_crew_change_rules():
    w = []
    assert crew_change('Ronald Torbert', 'Ron Torbert', 'live', 2026, 10, 'g', w) is None   # NAME_FIXES first
    assert crew_change('Brad Allen', 'Bill Vinovich', 'backtest', 2026, 10, 'g', w) is None
    m = crew_change('Brad Allen', 'Bill Vinovich', 'live', 2026, 10, 'g', w)
    assert m == {'projectedFor': 'Brad Allen', 'worked': 'Bill Vinovich',
                 'reason': crew_names.CREW_CHANGE_REASONS[(2026, 10)]}
    assert w == []
    for _ in range(2):   # no reason on file: no reason, one warning however often it's checked
        m = crew_change('Brad Allen', 'Bill Vinovich', 'live', 2026, 11, 'g2', w)
    assert m['reason'] is None and len(w) == 1 and w[0]['message'].startswith('g2:')


def entry(crew='Brad Allen', src='official', pred_crew='Brad Allen', source='live'):
    return {'gameId': '2026_10_SEA_LV', 'season': 2026, 'week': 10,
            'prediction': {'crew': pred_crew, 'source': source, 'total': 12.5, 'range': [9, 16]},
            'outcome': {'crew': crew, 'crewSource': src, 'total': 14, 'hash': 'abc'},
            'grade': {'miss': 1.5, 'inRange': True}, 'corrections': [], 'recordedAt': '2026-11-17T00:00:00+00:00'}


def test_ledger_crew_correction_keeps_prediction_and_grade():
    from history import _mark_crew_change, _update_crew
    old = entry()
    new_out = {'crew': 'Bill Vinovich', 'crewSource': 'feed', 'total': 14, 'hash': 'abc'}
    e, changed = _update_crew(old, new_out)
    assert changed and e['outcome']['crew'] == 'Bill Vinovich' and e['outcome']['crewSource'] == 'feed'
    assert json.dumps(e['prediction'], sort_keys=True) == json.dumps(old['prediction'], sort_keys=True)
    assert e['grade'] == old['grade'] and e['recordedAt'] == old['recordedAt']
    assert e['corrections'][-1]['reason'] == 'crew' and e['corrections'][-1]['previousOutcome']['crew'] == 'Brad Allen'
    e, marked = _mark_crew_change(e, 2026, 10, [])
    assert marked and e['crewChange']['projectedFor'] == 'Brad Allen' and e['crewChange']['worked'] == 'Bill Vinovich'
    # a second run changes nothing
    assert _update_crew(e, new_out) == (e, False)
    assert _mark_crew_change(e, 2026, 10, []) == (e, False)


def test_ledger_schedule_name_never_overrides_recorded_crew():
    from history import _update_crew
    old = entry()
    assert _update_crew(old, {'crew': 'Bill Vinovich', 'crewSource': 'schedule'}) == (old, False)


def test_ledger_emergency_referee_labeled():
    from history import _update_crew
    e, _ = _update_crew(entry(crew='Alex Moore'), {'crew': 'Barry Anderson', 'crewSource': 'feed', 'crewEmergency': True})
    assert e['outcome']['crewEmergency'] is True


# ---------------------------------------------------------------- scorecard

def test_scorecard_marker_and_summary_without_changes():
    from scorecard import _grade_games, summarize
    recs = [{'gameId': 'a', 'season': 2026, 'week': 10, 'away': 'A', 'home': 'B', 'crew': 'Alex Moore',
             'source': 'live', 'total': 10.0, 'range': [7, 13]},
            {'gameId': 'b', 'season': 2026, 'week': 10, 'away': 'C', 'home': 'D', 'crew': 'Clay Martin',
             'source': 'live', 'total': 10.0, 'range': [7, 13]}]
    actuals = {'a': {'total': 16, 'home': 8, 'away': 8}, 'b': {'total': 11, 'home': 5, 'away': 6}}
    rows = _grade_games(recs, actuals, {'a': 'Barry Anderson', 'b': 'Clay Martin'}, [])
    a, b = rows
    assert a['crew'] == 'Barry Anderson' and a['crewEmergency'] is True
    assert a['crewChange']['projectedFor'] == 'Alex Moore' and 'crewChange' not in b
    without = summarize([r for r in rows if not r.get('crewChange')])
    assert without['games'] == 1 and without['avgMiss'] == 1.0
