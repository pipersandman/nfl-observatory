"""crew_chief_reconcile.py (#239): which games are listed, and as what kind."""
import pandas as pd

from crew_chief_reconcile import build_table, classify, render

FIXES = {'Ronald Torbert': 'Ron Torbert'}


def row(officials=None, schedule=None, assignments=None, pipeline=None, multi=False):
    return {'officials': officials, 'schedule': schedule, 'assignments': assignments,
            'pipeline': pipeline, 'officials_multi': multi}


def test_agreeing_and_blank_sources_are_not_listed():
    assert classify(row('Carl Cheffers', 'Carl Cheffers', None, 'Carl Cheffers'), FIXES) is None
    assert classify(row(None, 'Shawn Smith', float('nan'), 'Shawn Smith'), FIXES) is None
    assert classify(row(), FIXES) is None


def test_kinds():
    assert classify(row('Ronald Torbert', 'Ron Torbert', None, 'Ron Torbert'), FIXES) == 'fixed by NAME_FIXES'
    assert classify(row('Carl Chetters', 'Carl Cheffers', None, 'Carl Chetters'), FIXES) == 'spelling'
    assert classify(row('Clay Martin', 'Alex Kemp', None, 'Clay Martin'), FIXES) == 'different person'
    # Only the assignments disagree: still listed
    assert classify(row(None, 'Shawn Smith', 'Alex Moore', 'Shawn Smith'), FIXES) == 'different person'
    assert classify(row('Clay Martin', None, None, 'Clay Martin', multi=True), FIXES) == \
        'officials feed lists more than one'


def test_build_table_and_render():
    games = pd.DataFrame({'game_id': ['G1', 'G2', 'G3'], 'season': [2024] * 3, 'week': [12] * 3,
                          'gameday': ['2024-11-25'] * 3, 'away_team': ['BAL', 'A', 'C'],
                          'home_team': ['LAC', 'B', 'D'], 'referee': ['Alex Kemp', 'Brad Allen', None]})
    off = pd.DataFrame({'game_id': ['G1', 'G2', 'G3', 'G3', None], 'position': ['Referee'] * 5,
                        'name': ['Clay Martin', 'Brad Allen', 'Tra Blake', 'Land Clark', 'X Y']})
    merged = off.copy()
    t = build_table(games, off, {'G1': 'Alex Kemp'}, merged)
    assert t.set_index('game_id').loc['G1', 'pipeline'] == 'Clay Martin'
    assert bool(t.set_index('game_id').loc['G3', 'officials_multi'])
    text = render(t, FIXES, '2024')
    assert '| 2024 | 12 | 2024-11-25 | BAL | LAC | Clay Martin | Alex Kemp | Alex Kemp | Clay Martin | G1 |' in text
    assert 'Tra Blake / Land Clark' in text
    assert '| G2 |' not in text          # all sources agree
    assert '| Listed below (any disagreement) | 2 |' in text
