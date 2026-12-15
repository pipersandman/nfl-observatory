"""
Shared per-game tables: every flag with its cost and crew chief, one row per game, one row per team-game
=======================================================================================================
Moved out of stat_miner.py (#266) so the stat miner and Game Reports (plan section 36)
compute games the same way. Behaviour is unchanged for the miner: it passes the default
season_types (regular season only).

  prepare(data)      -> (season, completed week, flags, games)
  game_table(...)    -> one row per game: totals and splits
  team_games(...)    -> one row per team-game, zero-flag games included

season_types: which nflverse season types to keep ('REG', 'POST'). Schedules use
game_type (REG, WC, DIV, CON, SB); play and game tables use season_type (REG, POST).
"""
import numpy as np
import pandas as pd

from flag_impact import classify
from weeks import completed_week

PRE_SNAP = {'False Start', 'Defensive Offside', 'Neutral Zone Infraction', 'Encroachment', 'Delay of Game',
            'Illegal Formation', 'Illegal Shift', 'Illegal Motion', 'Defensive Delay of Game'}
REGULAR = ('REG',)
POST_GAME_TYPES = ('WC', 'DIV', 'CON', 'SB')


def _schedule_types(season_types):
    """Schedule game_type values for the given season types."""
    return [t for t in season_types if t != 'POST'] + (list(POST_GAME_TYPES) if 'POST' in season_types else [])


def prepare(data, season_types=REGULAR):
    """Every flag (classified by flag_impact) with its game's crew chief, and the games played.
    Returns (current season, latest completed regular-season week, flags, games)."""
    sched = data['schedules']
    reg = sched[sched['game_type'] == 'REG']
    season = int(reg['season'].max())
    done, _ = completed_week(sched, data['games_played'], season)
    kept = sched[sched['game_type'].isin(_schedule_types(season_types))]
    pen = data['penalties']
    if 'season_type' in pen.columns:
        pen = pen[pen['season_type'].isin(season_types)]
    pen = pen[pen['penalty_team'].notna()].copy()
    pen['penalty_yards'] = pd.to_numeric(pen['penalty_yards'], errors='coerce').fillna(0).abs()
    fl = classify(pen, data.get('wp_tables'))
    fl['pre_snap'] = fl['penalty_type'].isin(PRE_SNAP)
    off = data['officials']
    crew = (off[off['position'] == 'Referee'].dropna(subset=['game_id']).drop_duplicates('game_id')
            .set_index('game_id')['name'].to_dict())
    gp = data['games_played']
    if 'season_type' in gp.columns:
        gp = gp[gp['season_type'].isin(season_types)]
    games = gp[['game_id']].drop_duplicates().merge(
        kept[['game_id', 'season', 'week', 'home_team', 'away_team', 'home_score', 'away_score', 'gameday']], on='game_id')
    games['crew'] = games['game_id'].map(crew)
    fl = fl.merge(games[['game_id', 'crew']], on='game_id', how='left')
    return season, done, fl, games


def game_table(fl, games, offs=None):
    """One row per game: totals and splits."""
    g = fl.groupby('game_id')
    t = pd.DataFrame({
        'flags': g.size(), 'yards': g['penalty_yards'].sum(), 'firstDowns': g['first_down_given'].sum(),
        'points': g['cost_epa'].sum(), 'winChances': g['cost_wp'].sum() if 'cost_wp' in fl else np.nan,
        'tdsErased': g['td_erased'].sum(), 'q4': g.apply(lambda d: (d['qtr'] >= 4).sum()),
        'preSnap': g['pre_snap'].sum(),
    })
    out = games.merge(t, left_on='game_id', right_index=True, how='left').fillna({c: 0 for c in t.columns})
    if offs is not None and len(offs):      # touchdowns wiped out by offsetting fouls
        out['tdsErased'] += out['game_id'].map(offs.groupby('game_id').size()).fillna(0)
    by_team = fl.groupby(['game_id', 'penalty_team']).size()
    home = [by_team.get((g, h), 0) for g, h in zip(out['game_id'], out['home_team'])]
    away = [by_team.get((g, a_), 0) for g, a_ in zip(out['game_id'], out['away_team'])]
    out['oneSided'] = np.abs(np.array(home) - np.array(away))     # flag gap between the two teams
    return out


def team_games(fl, games, offs=None):
    """One row per team-game (zero-flag games included): flags, yards, points, first downs, touchdowns wiped out."""
    g = fl.groupby(['game_id', 'penalty_team'])
    t = pd.DataFrame({'flags': g.size(), 'yards': g['penalty_yards'].sum(), 'points': g['cost_epa'].sum(),
                      'firstDowns': g['first_down_given'].sum(), 'tdsErased': g['td_erased'].sum()}).reset_index()
    t = t.rename(columns={'penalty_team': 'team'}).merge(games[['game_id', 'season', 'week', 'home_team', 'away_team', 'crew']], on='game_id')
    # include team-games with zero flags
    allg = pd.concat([games[['game_id', 'season', 'week', 'crew', 'home_team', 'away_team']].assign(team=games['home_team']),
                      games[['game_id', 'season', 'week', 'crew', 'home_team', 'away_team']].assign(team=games['away_team'])])
    t = allg.merge(t.drop(columns=['season', 'week', 'home_team', 'away_team', 'crew']), on=['game_id', 'team'], how='left').fillna(
        {'flags': 0, 'yards': 0, 'points': 0, 'firstDowns': 0, 'tdsErased': 0})
    if offs is not None and len(offs):      # credited to the team that lost the touchdown
        oc = offs.groupby(['game_id', 'team']).size()
        t['tdsErased'] += [oc.get((g_, tm), 0) for g_, tm in zip(t['game_id'], t['team'])]
    t['opponent'] = np.where(t['team'] == t['home_team'], t['away_team'], t['home_team'])
    return t
