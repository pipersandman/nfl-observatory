"""
Game Reports stage 2: storylines (storylines.json) for one game
===============================================================
Reads the game's facts.json (stage 1) and compares the game with regular-season history since the
first season in the data, as of kickoff (plan section 36, #267). Every threshold comes from
config/game_reports.json (Ty's stop point 1 picks); none is in this file.

  venv/Scripts/python scripts/game_reports/storylines.py --game 2026_13_HOU_PIT [--game ...] [--out <folder>]
  venv/Scripts/python scripts/game_reports/storylines.py --week <season> <week>

Writes storylines.json next to facts.json (content/game-reports/... ; --out replaces content/game-reports).
If facts.json is missing, it says so and builds nothing for that game.

Populations: regular-season games that kicked off before this game, plus this game itself (its
values come from facts.json). A playoff game is compared with regular-season games and each
comparison carries the label key comparedWithRegularSeason. Accepted penalties only (the site's
rule, one per play); no flags-thrown, declined or offsetting counts (rule 16); no pre-snap grouping (#241).

Detectors (one comparison each):
  1 team norm     the team's accepted penalties vs its average over this season and last (Poisson tail)
  2 crew norm     the game's accepted penalties vs the crew chief's average since the first season
  3 team rank     the team-game's shared rank among every team-game, accepted and yards
  4 crew rank     the game's shared rank among the crew chief's games, accepted and yards
  5 rare type     a type whose share of games with it is under the cutoff
  6 costly flag   the game's costliest accepted flag by win-probability swing (model estimate),
                  ranked among this season's accepted flags (the rank since the first season is reported)
  7 touchdowns wiped out (offsetting included), at least the minimum count

Storylines (Ty's decision on PR #276): one per fact. Accepted penalties and yards for the same comparison are
one comparison (the more unusual is the claim, the other a supporting detail). Comparisons on the
same subject are grouped into one storyline: a team's norm and rank ("teamCount"), the crew chief's
norm and rank ("crewCount"). Other subjects: rareType (one per type), costlyFlag, tdsErased.
Default order: unusualness, smaller first (tail probability, rank / games, share of games); the
first is recorded as defaultFirst. The writer (#269) chooses the lead.
"""
import argparse
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game_reports import facts as F  # noqa: E402
from game_reports.files import write_json  # noqa: E402
from ranks import shared_rank  # noqa: E402

MAX_QUALIFIERS = 2          # section 36 rule 7
CONFIG_KEYS = ('rareTypeCutoff', 'normTailProbability', 'teamRankTop', 'crewRankShare', 'flagRankSeasonTop',
               'tdsErasedMinCount')
SUBJECT_ORDER = ('teamCount', 'crewCount', 'rareType', 'costlyFlag', 'tdsErased')
MEASURES = {'accepted': 'accepted penalties', 'yards': 'penalty yards'}


# --------------------------------------------------------------------------- history

class History:
    """Regular-season history: games (game_id, season, kickoff, crew, home_team, away_team, tdsErased)
    and accepted flags (game_id, play_id, penalty_team, penalty_type, penalty_yards, cost_wp)."""

    def __init__(self, games: pd.DataFrame, flags: pd.DataFrame):
        games = games.drop_duplicates('game_id').reset_index(drop=True)
        flags = flags[flags['game_id'].isin(games['game_id'])].copy()
        flags['penalty_yards'] = pd.to_numeric(flags['penalty_yards'], errors='coerce').fillna(0).abs()
        flags = flags.merge(games[['game_id', 'season', 'kickoff']], on='game_id', how='left')
        per_game = flags.groupby('game_id').agg(accepted=('penalty_type', 'size'), yards=('penalty_yards', 'sum'))
        g = games.merge(per_game, left_on='game_id', right_index=True, how='left')
        g[['accepted', 'yards']] = g[['accepted', 'yards']].fillna(0)
        g['tdsErased'] = pd.to_numeric(g['tdsErased'], errors='coerce').fillna(0)
        per_team = flags.groupby(['game_id', 'penalty_team']).agg(accepted=('penalty_type', 'size'),
                                                                  yards=('penalty_yards', 'sum'))
        tg = pd.concat([g.assign(team=g['home_team']), g.assign(team=g['away_team'])], ignore_index=True)[
            ['game_id', 'season', 'kickoff', 'crew', 'team']]
        keys = list(zip(tg['game_id'], tg['team']))
        tg['accepted'] = [per_team['accepted'].get(k, 0) for k in keys]
        tg['yards'] = [per_team['yards'].get(k, 0) for k in keys]
        self.games, self.flags, self.team_games = g, flags, tg
        self.first_season = int(g['season'].min())

    def before(self, frame: pd.DataFrame, kickoff: str, gid: str) -> pd.DataFrame:
        """Rows that kicked off before this game (the game itself is never in them)."""
        return frame[(frame['kickoff'] < kickoff) & (frame['game_id'] != gid)]


def history(ctx: dict) -> History:
    """From facts.load() / facts.context(): the shared game table (game_table.py) and its flags."""
    gt = ctx['gt']
    reg = gt[gt['game_type'] == 'REG'][['game_id', 'season', 'kickoff', 'crew', 'home_team', 'away_team', 'tdsErased']]
    fl = ctx['fl'][['game_id', 'play_id', 'penalty_team', 'penalty_type', 'penalty_yards', 'cost_wp']]
    return History(reg, fl)


def settings() -> dict:
    s = F.settings()
    missing = [k for k in CONFIG_KEYS if k not in s]
    if missing:
        raise KeyError(f'config/game_reports.json is missing {missing}')
    return {k: s[k] for k in CONFIG_KEYS}


# --------------------------------------------------------------------------- helpers

def poisson_tail(x: int, mean: float) -> float:
    """One-sided Poisson tail in the direction of the difference: P(X >= x) above the mean,
    P(X <= x) below it, 1.0 at the mean (standard library only)."""
    def pmf(k):
        return math.exp(-mean + k * math.log(mean) - math.lgamma(k + 1)) if mean > 0 else float(k == 0)
    if x > mean:
        return max(0.0, 1.0 - sum(pmf(k) for k in range(int(x))))
    if x < mean:
        return min(1.0, sum(pmf(k) for k in range(int(x) + 1)))
    return 1.0


def rank_with(values: pd.Series, ids: list, value: float, direction: str) -> dict:
    """Shared rank of `value` among earlier `values` plus itself; direction 'most' or 'fewest'.
    Also the ids at or ahead of it (ties included), most extreme first."""
    s = pd.concat([pd.Series(values.astype(float).to_numpy()), pd.Series([float(value)])], ignore_index=True)
    r = shared_rank(s, ascending=(direction == 'fewest'))
    me = len(s) - 1
    ahead = (values >= value) if direction == 'most' else (values <= value)
    sup = pd.DataFrame({'id': ids, 'value': values.to_numpy()})[ahead.to_numpy()]
    sup = sup.sort_values('value', ascending=(direction == 'fewest'), kind='stable')
    return {'rank': int(r.loc[me, 'rank']), 'of': int(len(s)), 'tie': int((s == float(value)).sum()),
            'ahead': sup}


def _num(x, nd=None):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), nd) if nd is not None else int(round(float(x)))


def _qualifiers(window: str, playoff: bool) -> list:
    q = [window] + (['regularSeason'] if playoff else [])
    check_qualifiers(q)
    return q


def check_qualifiers(q: list):
    """A claim has at most two qualifiers (section 36 rule 7)."""
    if len(q) > MAX_QUALIFIERS:
        raise ValueError(f'a storyline claim has more than {MAX_QUALIFIERS} qualifiers: {q}')


def _dropped(detector, subject, team, n, minimum):
    return {'detector': detector, 'subject': subject, 'team': team, 'games': int(n),
            'reason': f'fewer than {minimum} games'}


# --------------------------------------------------------------------------- detectors

def _norm(detector, subject, team, x, base: pd.DataFrame, value_key, window, playoff, cfg, dropped):
    n = len(base)
    if n < F.MIN_GAMES:
        dropped.append(_dropped(detector, subject, team, n, F.MIN_GAMES))
        return None
    mean = float(base['accepted'].mean())
    p = poisson_tail(x, mean)
    if p >= cfg['normTailProbability']:
        return None
    way = 'more' if x > mean else 'fewer'
    return {'detector': detector, 'kind': 'norm', 'claim': f"{'team' if detector == 1 else 'crew'}Norm.{way}",
            'measure': 'accepted',
            'values': {'value': int(x), 'average': round(mean, 2), 'difference': round(x - mean, 2), 'games': n,
                       'tailProbability': round(p, 6), 'direction': way},
            'factKeys': {'value': value_key},
            'comparison': {'population': 'team games' if detector == 1 else "crew chief's games",
                           'window': window, 'count': n},
            'qualifiers': _qualifiers(window, playoff), 'unusualness': round(p, 6),
            'supportingGames': [{'gameId': g, 'value': int(v)} for g, v in zip(base['game_id'], base['accepted'])]}


def _rank_pair(detector, subject, team, pop: pd.DataFrame, values: dict, keys: dict, keep, window, playoff, dropped,
               id_cols=('game_id',)):
    """Accepted and yards ranked in the same population: one comparison. The kept measure with the
    smaller rank / games is the claim; the other, in the same direction, is the supporting detail."""
    n = len(pop) + 1
    if n < F.MIN_GAMES:
        dropped.append(_dropped(detector, subject, team, n, F.MIN_GAMES))
        return None
    ids = list(pop[id_cols[0]].astype(str))
    for c in id_cols[1:]:
        ids = [f'{i}|{v}' for i, v in zip(ids, pop[c].astype(str))]
    best = []
    for m in ('accepted', 'yards'):
        for way in ('most', 'fewest'):
            r = rank_with(pop[m], ids, values[m], way)
            if keep(r['rank'], n):
                best.append((r['rank'] / n, m, way, r))
    if not best:
        return None
    best.sort(key=lambda b: (b[0], 0 if b[1] == 'accepted' else 1))
    u, m, way, r = best[0]
    other = 'yards' if m == 'accepted' else 'accepted'
    o = rank_with(pop[other], ids, values[other], way)
    sup = r['ahead']
    who = 'team' if detector == 3 else 'crew'
    return {'detector': detector, 'kind': 'rank', 'claim': f'{who}Rank.{way}', 'measure': m,
            'values': {'value': _num(values[m]), 'rank': r['rank'], 'of': n, 'tie': r['tie'], 'direction': way},
            'factKeys': {'value': keys[m]},
            'supporting': {'measure': other, 'value': _num(values[other]), 'rank': o['rank'], 'of': n, 'tie': o['tie'],
                           'direction': way, 'factKey': keys[other]},
            'comparison': {'population': 'team games' if detector == 3 else "crew chief's games", 'window': window,
                           'count': n},
            'qualifiers': _qualifiers(window, playoff), 'unusualness': round(u, 6),
            'supportingGames': [_sup_row(i, v) for i, v in zip(sup['id'], sup['value'])]}


def _sup_row(i, v):
    if '|' in str(i):
        g, t = str(i).split('|')
        return {'gameId': g, 'team': t, 'value': _num(v)}
    return {'gameId': i, 'value': _num(v)}


def _rare(h: History, facts, gid, kick, playoff, cfg, dropped):
    games = h.before(h.games, kick, gid)
    n = len(games) + 1
    flags = h.before(h.flags, kick, gid)
    out = []
    types = {}
    for side in ('home', 'away'):
        for t, c in facts['totals']['types'][side].items():
            types.setdefault(t, {})[side] = c
    if n < F.MIN_GAMES:
        if types:
            dropped.append(_dropped(5, 'rareType', None, n, F.MIN_GAMES))
        return out
    teams = {s: facts['game'][s]['abbr'] for s in ('home', 'away')}
    for t in sorted(types):
        with_type = flags[flags['penalty_type'] == t]
        k = int(with_type['game_id'].nunique()) + 1
        share = k / n
        if share >= cfg['rareTypeCutoff']:
            continue
        last = []
        for side in ('home', 'away'):
            mine = with_type[with_type['penalty_team'] == teams[side]].sort_values('kickoff')
            last.append({'team': teams[side], 'gameId': mine['game_id'].iloc[-1] if len(mine) else None,
                         'date': mine['kickoff'].iloc[-1][:10] if len(mine) else None})
        out.append({'detector': 5, 'kind': 'share', 'claim': 'rareType', 'measure': 'accepted',
                    'values': {'type': t, 'gamesWithType': k, 'games': n, 'share': round(share, 6),
                               'byTeam': {teams[s]: int(c) for s, c in types[t].items()}},
                    'factKeys': {'count': {teams[s]: f'totals.types.{s}.{t}' for s in types[t]}},
                    'comparison': {'population': 'games', 'window': 'sinceFirstSeason', 'count': n},
                    'qualifiers': _qualifiers('sinceFirstSeason', playoff), 'unusualness': round(share, 6),
                    'supportingGames': last,
                    'team': '/'.join(sorted(teams[s] for s in types[t]))})
    return out


def costliest_flag(facts) -> dict | None:
    """The game's counted flag with the largest win-probability swing (first in play order on a tie)."""
    valued = [f for f in facts['flags'] if f.get('countedInTotals') and f.get('wpSwing') is not None]
    if not valued:
        return None
    return max(valued, key=lambda f: (f['wpSwing'], -f['n']))


def _flag_brief(f):
    return {'n': f['n'], 'team': f['team'], 'type': f['type'], 'quarterLabel': f['quarterLabel'], 'clock': f['clock'],
            'unit': f['unit'], 'player': f['player'], 'yards': f['yards'], 'ballPlaced': f.get('ballPlaced', False),
            'spot': f.get('spot'), 'wpSwing': f['wpSwing'], 'estimate': True,
            'factKeys': {'wpSwing': f"flags.{f['n']}.wpSwing", 'type': f"flags.{f['n']}.type", 'team': f"flags.{f['n']}.team"}}


def _costly(h: History, facts, gid, kick, season, playoff, cfg, dropped):
    f = costliest_flag(facts)
    if f is None:
        return None
    flags = h.before(h.flags, kick, gid)
    flags = flags[flags['cost_wp'].notna()][['game_id', 'play_id', 'season', 'cost_wp']]
    # this game's other valued flags are in the population too (the costliest one is added by rank_with)
    mine = pd.DataFrame([{'game_id': gid, 'play_id': x['playId'], 'season': season, 'cost_wp': x['wpSwing']}
                         for x in facts['flags'] if x.get('countedInTotals') and x.get('wpSwing') is not None
                         and x['n'] != f['n']], columns=['game_id', 'play_id', 'season', 'cost_wp'])
    flags = pd.concat([flags, mine], ignore_index=True)
    flags['cost_wp'] = flags['cost_wp'].astype(float).round(4)     # the fact sheet's precision (wpSwing)
    this = flags[flags['season'] == season]
    if len(this) + 1 < F.MIN_GAMES:
        dropped.append(_dropped(6, 'costlyFlag', f['team'], len(this) + 1, F.MIN_GAMES))
        return None
    ids = [f'{g}|{int(p)}' for g, p in zip(this['game_id'], this['play_id'])]
    s = rank_with(this['cost_wp'], ids, f['wpSwing'], 'most')
    if s['rank'] > cfg['flagRankSeasonTop']:
        return None
    hist = rank_with(flags['cost_wp'], list(range(len(flags))), f['wpSwing'], 'most')
    return {'detector': 6, 'kind': 'rank', 'claim': 'costlyFlag.season', 'measure': 'wpSwing', 'estimate': True,
            'flag': _flag_brief(f),
            'values': {'wpSwing': f['wpSwing'], 'rank': s['rank'], 'of': s['of'], 'tie': s['tie'],
                       'sinceFirstSeason': {'rank': hist['rank'], 'of': hist['of'], 'tie': hist['tie']}},
            'factKeys': {'wpSwing': f"flags.{f['n']}.wpSwing"},
            'comparison': {'population': 'accepted flags', 'window': 'thisSeason', 'count': s['of']},
            'qualifiers': _qualifiers('thisSeason', playoff), 'unusualness': round(s['rank'] / s['of'], 6),
            'supportingGames': [{'gameId': i.split('|')[0], 'playId': int(i.split('|')[1]), 'wpSwing': _num(v, 4)}
                                for i, v in zip(s['ahead']['id'], s['ahead']['value'])],
            'team': f['team']}


def _tds(h: History, facts, gid, kick, playoff, cfg, dropped):
    t = facts['totals']['tdsErased']
    x = int(t['total'])
    if x < cfg['tdsErasedMinCount']:
        return None
    games = h.before(h.games, kick, gid)
    n = len(games) + 1
    if n < F.MIN_GAMES:
        dropped.append(_dropped(7, 'tdsErased', None, n, F.MIN_GAMES))
        return None
    r = rank_with(games['tdsErased'], list(games['game_id']), x, 'most')
    k = int((games['tdsErased'] >= x).sum()) + 1
    return {'detector': 7, 'kind': 'count', 'claim': 'tdsErased.atLeast', 'measure': 'tdsErased',
            'values': {'count': x, 'gamesWithAtLeast': k, 'games': n, 'rank': r['rank'], 'tie': r['tie'],
                       'home': int(t['home']), 'away': int(t['away'])},
            'factKeys': {'count': 'totals.tdsErased.total', 'home': 'totals.tdsErased.home',
                         'away': 'totals.tdsErased.away'},
            'comparison': {'population': 'games', 'window': 'sinceFirstSeason', 'count': n},
            'qualifiers': _qualifiers('sinceFirstSeason', playoff), 'unusualness': round(k / n, 6),
            'supportingGames': [{'gameId': g, 'value': _num(v)} for g, v in zip(r['ahead']['id'], r['ahead']['value'])]}


# --------------------------------------------------------------------------- the storylines file

def _storyline(subject, team, comparisons):
    comparisons = sorted(comparisons, key=lambda c: (c['unusualness'], c['detector']))
    for c in comparisons:
        check_qualifiers(c['qualifiers'])
        c.pop('team', None)
    lead = comparisons[0]
    return {'id': f'{subject}.{team}' if team else subject, 'subject': subject, 'team': team,
            'detectors': [c['detector'] for c in comparisons], 'claim': lead['claim'],
            'qualifiers': lead['qualifiers'], 'unusualness': lead['unusualness'], 'comparisons': comparisons}


def _summary(facts, playoff):
    b = facts['baselines']
    t = facts['totals']
    f = costliest_flag(facts)
    teams = {}
    for side in ('home', 'away'):
        base = b['teams'][side]
        teams[side] = {'team': facts['game'][side]['abbr'], 'accepted': t['accepted'][side], 'yards': t['yards'][side],
                       'factKeys': {'accepted': f'totals.accepted.{side}', 'yards': f'totals.yards.{side}'},
                       'average': {**base, 'window': 'thisSeason', 'factKey': f'baselines.teams.{side}'}}
    crew = facts['game']['crewChief']['name']
    return {
        'note': 'facts only: no rank, no unusual flag, no claim that anything is notable',
        'population': 'regular season', 'comparedWithRegularSeason': bool(playoff),
        'costliestFlag': _flag_brief(f) if f else None,
        'teams': teams,
        'crewChief': {'name': crew, 'accepted': t['accepted']['total'], 'yards': t['yards']['total'],
                      'factKeys': {'accepted': 'totals.accepted.total', 'yards': 'totals.yards.total'},
                      'thisSeason': {**(b['crewSeason'] or {}), 'factKey': 'baselines.crewSeason'},
                      'sinceFirstSeason': {**(b['crewHistory'] or {}), 'factKey': 'baselines.crewHistory'}},
    }


def build(h: History, facts: dict, cfg: dict | None = None) -> dict:
    cfg = cfg or settings()
    g = facts['game']
    gid, season = g['id'], int(g['season'])
    playoff = g['seasonType'] != 'REG'
    kick = facts['baselines']['asOfKickoff']
    crew = g['crewChief']['name']
    t = facts['totals']
    first = h.first_season
    dropped, groups = [], {}

    def add(subject, team, comp):
        if comp:
            groups.setdefault((subject, team), []).append(comp)

    tg = h.before(h.team_games, kick, gid)
    for side, other in (('home', 'away'), ('away', 'home')):
        team = g[side]['abbr']
        mine = tg[tg['team'] == team]
        add('teamCount', team, _norm(1, 'teamCount', team, int(t['accepted'][side]),
                                     mine[mine['season'].isin([season - 1, season])], f'totals.accepted.{side}',
                                     'thisSeasonAndLast', playoff, cfg, dropped))
        # every team-game up to this one: the opponent's team-game in this game is in the population too
        opp = pd.DataFrame([{'game_id': gid, 'team': g[other]['abbr'], 'accepted': t['accepted'][other],
                             'yards': t['yards'][other]}])
        add('teamCount', team, _rank_pair(
            3, 'teamCount', team, pd.concat([tg, opp], ignore_index=True),
            {'accepted': t['accepted'][side], 'yards': t['yards'][side]},
            {'accepted': f'totals.accepted.{side}', 'yards': f'totals.yards.{side}'},
            lambda r, n: r <= cfg['teamRankTop'], 'sinceFirstSeason', playoff, dropped, id_cols=('game_id', 'team')))
    cg = h.before(h.games, kick, gid)
    cg = cg[cg['crew'] == crew]
    add('crewCount', None, _norm(2, 'crewCount', None, int(t['accepted']['total']), cg, 'totals.accepted.total',
                                 'sinceFirstSeason', playoff, cfg, dropped))
    add('crewCount', None, _rank_pair(
        4, 'crewCount', None, cg, {'accepted': t['accepted']['total'], 'yards': t['yards']['total']},
        {'accepted': 'totals.accepted.total', 'yards': 'totals.yards.total'},
        lambda r, n: r <= cfg['crewRankShare'] * n, 'sinceFirstSeason', playoff, dropped))
    for c in _rare(h, facts, gid, kick, playoff, cfg, dropped):
        groups[('rareType', c['values']['type'])] = [c]
    c = _costly(h, facts, gid, kick, season, playoff, cfg, dropped)
    if c:
        add('costlyFlag', c['team'], c)
    add('tdsErased', None, _tds(h, facts, gid, kick, playoff, cfg, dropped))

    storylines = []
    for (subject, key), comps in groups.items():
        team = comps[0].get('team') if subject == 'rareType' else key
        s = _storyline(subject, team, comps)
        if subject == 'rareType':
            s['id'] = f'rareType.{key}'
        storylines.append(s)
    storylines.sort(key=lambda s: (s['unusualness'], SUBJECT_ORDER.index(s['subject']), s['team'] or ''))
    for i, s in enumerate(storylines, 1):
        s['order'] = i
        if playoff:
            s['labelKeys'] = ['comparedWithRegularSeason']

    labels = {'sinceFirstSeason': f'since {first}', 'thisSeason': 'this season',
              'thisSeasonAndLast': 'this season and last', 'regularSeason': 'regular season'}
    if playoff:
        labels['comparedWithRegularSeason'] = f'compared with regular-season games since {first}'
    return {
        'schema': 1,
        'game': {'id': gid, 'season': season, 'seasonType': g['seasonType'], 'label': g['label'],
                 'home': g['home']['abbr'], 'away': g['away']['abbr'], 'crewChief': crew,
                 'reportPath': g['reportPath']},
        'population': {'seasonType': 'REG', 'firstSeason': first, 'asOfKickoff': kick, 'includesThisGame': True,
                       'minGames': F.MIN_GAMES, 'comparedWithRegularSeason': playoff},
        'labels': labels,
        'thresholds': dict(cfg),
        'orderRule': 'unusualness, smaller first: tail probability (norm), rank / games (ranks; costly flag: '
                     'rank this season / flags), share of games (rare type; touchdowns wiped out: games with at least '
                     'that many / games); ties by subject, then team. The writer chooses the lead (#269).',
        'defaultFirst': storylines[0]['id'] if storylines else None,
        'storylines': storylines,
        'dropped': dropped,
        'summary': _summary(facts, playoff),
        'source': {'factsDataLoadedAt': facts.get('source', {}).get('dataLoadedAt'), 'commit': F._commit()},
    }


# --------------------------------------------------------------------------- files

def facts_path(game: dict, root: Path) -> Path:
    return Path(root) / F.report_dir(game) / 'facts.json'


def _game_stub(ctx, gid) -> dict:
    s = ctx['sched'].loc[gid]
    return {'season': int(s['season']), 'week': int(s['week']), 'gameType': s['game_type'],
            'home': {'abbr': s['home_team']}, 'away': {'abbr': s['away_team']}}


def main(argv=None):
    import json
    ap = argparse.ArgumentParser(description='Build storylines.json for games with a facts.json (Game Reports stage 2)')
    ap.add_argument('--game', action='append', default=[], help='nflverse game id, e.g. 2026_13_HOU_PIT (repeatable)')
    ap.add_argument('--week', nargs=2, type=int, metavar=('SEASON', 'WEEK'), help='every game of a regular-season week')
    ap.add_argument('--out', type=Path, default=F.CONTENT, help='folder replacing content/game-reports')
    a = ap.parse_args(argv)
    if not a.game and not a.week:
        ap.error('give --game or --week')
    cfg = settings()
    ctx = F.load()
    h = history(ctx)
    ids = list(a.game)
    if a.week:
        sc = ctx['sched']
        wk = sc[(sc['season'] == a.week[0]) & (sc['week'] == a.week[1]) & (sc['game_type'] == 'REG')]
        ids += [g for g in wk.index if g not in ids]
    built = 0
    for gid in ids:
        if gid not in ctx['sched'].index:
            print(f'   … {gid}: not in the schedule')
            continue
        fp = facts_path(_game_stub(ctx, gid), a.out)
        if not fp.exists():
            print(f'   … {gid}: no facts.json at {fp} (run facts.py first); nothing built')
            continue
        s = build(h, json.loads(fp.read_text(encoding='utf-8')), cfg)
        out = fp.with_name('storylines.json')
        write_json(out, s)
        built += 1
        kept = ', '.join(x['id'] for x in s['storylines']) or 'none'
        print(f"   ✓ {gid}: {len(s['storylines'])} kept ({kept}); {len(s['dropped'])} dropped -> {out}")
    return 0 if built else 1


if __name__ == '__main__':
    sys.exit(main())
