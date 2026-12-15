"""scripts/game_table.py (#266): the stat miner's per-game tables, shared with Game Reports."""
import pandas as pd

import game_reports_fixture as fx
from flag_impact import offsetting_td_rows
from game_table import game_table, prepare, team_games


def test_default_is_regular_season_only():
    season, done, fl, games = prepare(fx.data())
    assert fx.POST not in set(games['game_id'])
    assert fx.POST not in set(fl['game_id'])
    assert season == fx.CUR and done == 5          # the latest regular-season week in the fixture (KICK)


def test_playoffs_included_when_asked():
    _, _, fl, games = prepare(fx.data(), season_types=('REG', 'POST'))
    assert fx.POST in set(games['game_id'])
    assert len(fl[fl['game_id'] == fx.POST]) == 2


def test_game_table_counts_one_flag_per_play():
    data = fx.data()
    _, _, fl, games = prepare(data)
    gt = game_table(fl, games, offsetting_td_rows(data['offsetting_tds'])).set_index('game_id')
    # kickoff, defensive holding, pass interference (two fouls on one play count once)
    assert gt.loc[fx.CUR_A, 'flags'] == 3
    assert gt.loc[fx.CUR_A, 'yards'] == 40
    assert gt.loc[fx.CUR_A, 'tdsErased'] == 1          # wiped out by offsetting fouls
    assert gt.loc[fx.CUR_A, 'crew'] == 'Crew One'


def test_team_games_include_zero_flag_teams():
    data = fx.data()
    _, _, fl, games = prepare(data)
    tg = team_games(fl, games, offsetting_td_rows(data['offsetting_tds']))
    sf = tg[(tg['game_id'] == fx.CUR_A) & (tg['team'] == 'SF')].iloc[0]
    assert sf['flags'] == 0 and sf['tdsErased'] == 1 and sf['opponent'] == 'SEA'


def test_offsetting_td_rows_season_types():
    offs = pd.DataFrame([{'game_id': 'g', 'season': 1, 'week': 20, 'season_type': 'POST', 'posteam': 'SF',
                          'defteam': 'DET', 'play_type': 'pass', 'desc': 'TOUCHDOWN NULLIFIED offsetting'}])
    assert offsetting_td_rows(offs).empty
    assert offsetting_td_rows(offs, ('REG', 'POST'))['team'].tolist() == ['SF']
