"""
Independent check of a game's storylines.json (Game Reports stage 2, #267)
==========================================================================
Recomputes every storyline from nflverse play-by-play, schedules and officials with plain pandas,
then compares with storylines.json and prints MATCH or MISMATCH per storyline, with both values.

  venv/Scripts/python scripts/game_reports/check_storylines_independent.py --game 2026_13_HOU_PIT [--game ...] [--out <folder>]

Independence: it does not import storylines.py, game_table.py, stat_miner.py or facts.py, and does
not read facts.json. Its one shared input is flag_impact (classify() and build_wp_tables()), for each
flag's win-probability swing and touchdowns wiped out by a team's own flag, because the check covers
the detectors, not the win-probability model (the issue's rule). Constants: the first season
(weeks.HISTORICAL_START) and today's team abbreviations (teams.RELOCATED). Thresholds are read from
config/game_reports.json.

Rules recomputed here: regular-season games that kicked off before the game, plus the game itself
(all of its rows); accepted penalty = nflverse penalty == 1 with a penalty team (one per play);
crew chief = the officials feed's Referee, matched by official_id (the feed spells some names two
ways); fewer than 8 games drops a comparison.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import nflreadpy as nfl
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flag_impact import build_wp_tables, classify  # noqa: E402  (the one shared input: swings)
from teams import RELOCATED  # noqa: E402
from weeks import HISTORICAL_START  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
MIN = 8
ROUND = {'WC': 'wild-card', 'DIV': 'divisional', 'CON': 'conference', 'SB': 'super-bowl'}
PBP_COLS = ['game_id', 'play_id', 'season', 'week', 'qtr', 'quarter_seconds_remaining', 'penalty', 'penalty_team',
            'penalty_type', 'penalty_yards', 'penalty_player_name', 'home_team', 'away_team', 'posteam',
            'score_differential', 'down', 'ydstogo', 'play_type', 'season_type', 'first_down_penalty', 'defteam',
            'epa', 'ep', 'wp', 'wpa', 'fixed_drive', 'fixed_drive_result', 'yardline_100', 'two_point_attempt',
            'time', 'desc', 'game_seconds_remaining']


# --------------------------------------------------------------------------- data

def load():
    sched = nfl.load_schedules().to_pandas()
    sched = sched[sched['season'] >= HISTORICAL_START]
    played = sched[sched['home_score'].notna()]
    seasons = sorted(int(s) for s in played['season'].unique())
    for c in ('home_team', 'away_team'):
        sched[c] = sched[c].replace(RELOCATED)
    pbp = pd.concat([nfl.load_pbp(s).to_pandas()[PBP_COLS] for s in seasons], ignore_index=True)
    off = nfl.load_officials(seasons).to_pandas()
    ref = (off[off['position'] == 'Referee'].dropna(subset=['game_id']).drop_duplicates('game_id')
           .set_index('game_id')['official_id'])   # by id: the feed spells some names two ways
    pen = pbp[(pbp['penalty'] == 1) & pbp['penalty_team'].notna()].copy()
    pen['penalty_yards'] = pd.to_numeric(pen['penalty_yards'], errors='coerce').fillna(0).abs()
    pen = classify(pen, build_wp_tables(pbp))
    d = pbp['desc'].fillna('')
    offs = pbp[d.str.contains('TOUCHDOWN NULLIFIED', case=False) & d.str.contains('offsetting', case=False)]
    games = sched[sched['game_id'].isin(pbp['game_id'].unique())][
        ['game_id', 'season', 'week', 'game_type', 'home_team', 'away_team', 'gameday', 'gametime']].copy()
    games['kickoff'] = games['gameday'].astype(str) + ' ' + games['gametime'].fillna('00:00').astype(str)
    games['crew'] = games['game_id'].map(ref)
    per_game = pen.groupby('game_id').agg(accepted=('penalty_type', 'size'), yards=('penalty_yards', 'sum'),
                                          tdOwn=('td_erased', 'sum'))
    games = games.merge(per_game, left_on='game_id', right_index=True, how='left').fillna(
        {'accepted': 0, 'yards': 0, 'tdOwn': 0})
    games['tdsErased'] = games['tdOwn'] + games['game_id'].map(offs.groupby('game_id').size()).fillna(0)
    pen = pen.merge(games[['game_id', 'season', 'game_type', 'kickoff']], on='game_id', how='left',
                    suffixes=('_pbp', ''))
    return games, pen


def team_rows(games, pen):
    per_team = pen.groupby(['game_id', 'penalty_team']).agg(accepted=('penalty_type', 'size'),
                                                            yards=('penalty_yards', 'sum'))
    rows = pd.concat([games.assign(team=games['home_team']), games.assign(team=games['away_team'])], ignore_index=True)
    rows = rows[['game_id', 'season', 'game_type', 'kickoff', 'team']]
    k = list(zip(rows['game_id'], rows['team']))
    rows['accepted'] = [per_team['accepted'].get(x, 0) for x in k]
    rows['yards'] = [per_team['yards'].get(x, 0) for x in k]
    return rows


# --------------------------------------------------------------------------- arithmetic

def tail(x, mean):
    if x == mean:
        return 1.0
    terms, p = [], math.exp(-mean)
    for k in range(int(x) + 1):
        terms.append(p)
        p = p * mean / (k + 1)
    below = sum(terms)                    # P(X <= x)
    return below if x < mean else 1.0 - (below - terms[-1])     # P(X >= x)


def rank(values, v, way):
    """Shared rank of v among values (v itself included in values)."""
    values = np.asarray(values, dtype=float)
    ahead = (values > v).sum() if way == 'most' else (values < v).sum()
    return int(ahead) + 1, int((values == v).sum()), len(values)


# --------------------------------------------------------------------------- the storylines, recomputed

def recompute(gid, games, pen, tr, cfg):
    g = games.set_index('game_id').loc[gid]
    kick, season, crew = g['kickoff'], int(g['season']), g['crew']
    reg = games[(games['game_type'] == 'REG') & (games['kickoff'] < kick) & (games['game_id'] != gid)]
    treg = tr[(tr['game_type'] == 'REG') & (tr['kickoff'] < kick) & (tr['game_id'] != gid)]
    me = tr[tr['game_id'] == gid].set_index('team')
    gp = pen[pen['game_id'] == gid]
    out, dropped = {}, []

    def put(sid, detector, vals):
        out.setdefault(sid, {})[detector] = vals

    for team in (g['home_team'], g['away_team']):
        x = int(me.loc[team, 'accepted'])
        base = treg[(treg['team'] == team) & treg['season'].isin([season - 1, season])]
        if len(base) < MIN:
            dropped.append((1, team))
        else:
            p = tail(x, base['accepted'].mean())
            if p < cfg['normTailProbability']:
                put(f'teamCount.{team}', 1, {'value': x, 'average': round(base['accepted'].mean(), 2),
                                            'games': len(base), 'tailProbability': round(p, 4)})
        pop = pd.concat([treg[['accepted', 'yards']], me[['accepted', 'yards']]])
        best = None
        for m in ('accepted', 'yards'):
            for way in ('most', 'fewest'):
                r, tie, n = rank(pop[m], me.loc[team, m], way)
                if r <= cfg['teamRankTop'] and (best is None or r / n < best[0]):
                    best = (r / n, m, way, r, tie, n)
        if best:
            _, m, way, r, tie, n = best
            o = 'yards' if m == 'accepted' else 'accepted'
            orr, otie, _ = rank(pop[o], me.loc[team, o], way)
            put(f'teamCount.{team}', 3, {'measure': m, 'direction': way, 'value': int(me.loc[team, m]), 'rank': r,
                                        'of': n, 'tie': tie, 'supportingRank': orr, 'supportingTie': otie})
    cg = reg[reg['crew'] == crew]
    x = int(g['accepted'])
    if len(cg) < MIN:                       # the average: games before kickoff
        dropped.append((2, None))
    else:
        p = tail(x, cg['accepted'].mean())
        if p < cfg['normTailProbability']:
            put('crewCount', 2, {'value': x, 'average': round(cg['accepted'].mean(), 2), 'games': len(cg),
                                 'tailProbability': round(p, 4)})
    if len(cg) + 1 < MIN:                   # the rank: games before kickoff plus this one
        dropped.append((4, None))
    else:
        best = None
        for m in ('accepted', 'yards'):
            vals = list(cg[m]) + [g[m]]
            for way in ('most', 'fewest'):
                r, tie, n = rank(vals, g[m], way)
                if r <= cfg['crewRankShare'] * n and (best is None or r / n < best[0]):
                    best = (r / n, m, way, r, tie, n)
        if best:
            _, m, way, r, tie, n = best
            o = 'yards' if m == 'accepted' else 'accepted'
            orr, otie, _ = rank(list(cg[o]) + [g[o]], g[o], way)
            put('crewCount', 4, {'measure': m, 'direction': way, 'value': int(g[m]), 'rank': r, 'of': n, 'tie': tie,
                                 'supportingRank': orr, 'supportingTie': otie})
    preg = pen[(pen['game_type'] == 'REG') & (pen['kickoff'] < kick) & (pen['game_id'] != gid)]
    n = len(reg) + 1
    for t in sorted(gp['penalty_type'].unique()):
        k = preg[preg['penalty_type'] == t]['game_id'].nunique() + 1
        if k / n < cfg['rareTypeCutoff']:
            put(f'rareType.{t}', 5, {'gamesWithType': k, 'games': n})
    # swings are compared at the fact sheet's precision (4 decimals)
    preg = preg.assign(cost_wp=preg['cost_wp'].astype(float).round(4))
    valued = gp[gp['cost_wp'].notna()].assign(cost_wp=lambda d: d['cost_wp'].astype(float).round(4))
    if len(valued):
        top = valued.sort_values(['cost_wp', 'play_id'], ascending=[False, True]).iloc[0]
        others = valued[valued['play_id'] != top['play_id']]['cost_wp']
        hist = pd.concat([preg['cost_wp'].dropna(), others, pd.Series([top['cost_wp']])])
        this = pd.concat([preg[preg['season'] == season]['cost_wp'].dropna(), others, pd.Series([top['cost_wp']])])
        r, tie, n6 = rank(this, top['cost_wp'], 'most')
        if r <= cfg['flagRankSeasonTop']:
            hr, htie, hn = rank(hist, top['cost_wp'], 'most')
            put(f"costlyFlag.{top['penalty_team']}", 6, {'type': top['penalty_type'], 'wpSwing': round(float(top['cost_wp']), 4),
                                                        'rank': r, 'of': n6, 'tie': tie, 'historyRank': hr, 'historyOf': hn})
    x = int(g['tdsErased'])
    if x >= cfg['tdsErasedMinCount']:
        k = int((reg['tdsErased'] >= x).sum()) + 1
        put('tdsErased', 7, {'count': x, 'gamesWithAtLeast': k, 'games': n})
    return out, dropped


def from_file(s):
    """The same fields, read from storylines.json."""
    out = {}
    for st in s['storylines']:
        d = out.setdefault(st['id'], {})
        for c in st['comparisons']:
            v = c['values']
            if c['kind'] == 'norm':
                d[c['detector']] = {'value': v['value'], 'average': v['average'], 'games': v['games'],
                                    'tailProbability': round(v['tailProbability'], 4)}
            elif c['detector'] in (3, 4):
                d[c['detector']] = {'measure': c['measure'], 'direction': v['direction'], 'value': v['value'],
                                    'rank': v['rank'], 'of': v['of'], 'tie': v['tie'],
                                    'supportingRank': c['supporting']['rank'], 'supportingTie': c['supporting']['tie']}
            elif c['detector'] == 5:
                d[5] = {'gamesWithType': v['gamesWithType'], 'games': v['games']}
            elif c['detector'] == 6:
                d[6] = {'type': c['flag']['type'], 'wpSwing': round(v['wpSwing'], 4), 'rank': v['rank'], 'of': v['of'],
                        'tie': v['tie'], 'historyRank': v['sinceFirstSeason']['rank'],
                        'historyOf': v['sinceFirstSeason']['of']}
            elif c['detector'] == 7:
                d[7] = {'count': v['count'], 'gamesWithAtLeast': v['gamesWithAtLeast'], 'games': v['games']}
    return out, sorted((d['detector'], d['team']) for d in s['dropped'])


def report_path(row) -> Path:
    away, home = row['away_team'].lower(), row['home_team'].lower()
    if row['game_type'] == 'REG':
        return Path(str(int(row['season']))) / f"week-{int(row['week']):02d}" / f'{away}-at-{home}'
    sep = 'vs' if row['game_type'] == 'SB' else 'at'
    return Path(str(int(row['season']))) / ROUND[row['game_type']] / f'{away}-{sep}-{home}'


def main(argv=None):
    ap = argparse.ArgumentParser(description='Independent check of storylines.json (Game Reports stage 2)')
    ap.add_argument('--game', action='append', required=True, help='nflverse game id (repeatable)')
    ap.add_argument('--out', type=Path, default=ROOT / 'content' / 'game-reports', help='folder replacing content/game-reports')
    a = ap.parse_args(argv)
    cfg = json.loads((ROOT / 'config' / 'game_reports.json').read_text(encoding='utf-8'))
    games, pen = load()
    tr = team_rows(games, pen)
    mismatches = checked = 0
    for gid in a.game:
        row = games.set_index('game_id').loc[gid].to_dict() | {'game_id': gid}
        path = a.out / report_path(row) / 'storylines.json'
        if not path.exists():
            print(f'{gid}: no storylines.json at {path}')
            mismatches += 1
            continue
        mine, my_drop = recompute(gid, games, pen, tr, cfg)
        theirs, their_drop = from_file(json.loads(path.read_text(encoding='utf-8')))
        print(f'\n{gid} ({path.relative_to(a.out).as_posix()})')
        for sid in sorted(set(mine) | set(theirs)):
            checked += 1
            a_, b_ = mine.get(sid), theirs.get(sid)
            same = a_ == b_
            mismatches += not same
            print(f"  {'MATCH   ' if same else 'MISMATCH'} {sid}\n      independent: {a_}\n      storylines:  {b_}")
        if not mine and not theirs:
            print('  MATCH    no kept storylines in either')
        drops = sorted((d, t) for d, t in my_drop)
        ok = drops == their_drop
        mismatches += not ok
        print(f"  {'MATCH   ' if ok else 'MISMATCH'} dropped comparisons: independent {drops} | storylines {their_drop}")
    print(f'\nSTORYLINES CHECKED {checked}, MISMATCHES {mismatches}')
    return 1 if mismatches else 0


if __name__ == '__main__':
    sys.exit(main())
