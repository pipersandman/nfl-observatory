"""
Game Reports stage 1: the fact sheet (facts.json) for one completed game
========================================================================
Every number the later stages may use, from the same nflverse data and code as the rest
of the site (plan section 36, #266). Regular season and playoffs.

  venv/Scripts/python scripts/game_reports/facts.py --game 2026_13_HOU_PIT [--game ...] [--out <folder>]
  venv/Scripts/python scripts/game_reports/facts.py --week <season> <week>

Writes content/game-reports/<season>/week-NN/<away>-at-<home>/facts.json (playoffs:
<season>/<round>/..., the Super Bowl <away>-vs-<home>). --out replaces content/game-reports.

Sections of facts.json (every number has a stable key, e.g. totals.accepted.home, flags.7.wpSwing):
  game        ids, teams, score, week or round, crew chief and where it came from, labels
  flags       every foul: when, down and distance, team, side, player, type, yards, status,
              ballPlaced and spot (kickoff fouls with the ball placed at a spot, read from the text);
              accepted fouls counted by the site also carry what the flag cost (estimates)
  totals      accepted penalties and yards by the site's rule (one per play), per team and
              period; flags thrown (every foul) when status is checked for the season
  wpLine      nflverse win probability per play, home team's side, for the timeline chart
  baselines   as of kickoff (earlier games only): each team's season, the crew chief's season
              and history, the league's season; regular-season games (#84, #117)
  projection  the projection frozen at kickoff (scorecard/live), regular season only
  source      when the data was loaded, the code commit, and agreement with the gameday archive
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flag_impact import offsetting_td_rows  # noqa: E402
from game_reports.files import write_json  # noqa: E402
from game_reports.fouls import archive_agreement, named_count, read_fouls  # noqa: E402
from game_table import game_table, prepare  # noqa: E402
from weeks import HISTORICAL_START  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
CONTENT = ROOT / 'content' / 'game-reports'
DATA = ROOT / 'frontend' / 'data'
CONFIG = ROOT / 'config' / 'game_reports.json'
MIN_GAMES = 8           # a comparison against fewer games is dropped and recorded as dropped (D13; Game Reports only)
ALL_TYPES = ('REG', 'POST')
ROUNDS = {'WC': ('wild-card', 'Wild Card'), 'DIV': ('divisional', 'Divisional Round'),
          'CON': ('conference', 'Conference Championships'), 'SB': ('super-bowl', 'Super Bowl')}
ORD = {1: '1st', 2: '2nd', 3: '3rd', 4: '4th'}
KICK_PLAYS = {'punt', 'kickoff', 'field_goal', 'extra_point'}
# A kicking play that never happened (pre-snap foul, or wiped out by the penalty) is 'no_play';
# its text still says so: "(Punt formation)", "punts 47 yards", "field goal is GOOD, NULLIFIED"
KICK_TEXT = re.compile(r'\((?:Punt|Field Goal|Kick) formation\)|\bpunts\b|\bkicks\b|field goal|extra point|\bonside\b',
                       re.I)


def settings():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


# --------------------------------------------------------------------------- labels

def quarter_label(qtr) -> str:
    q = int(qtr)
    if q <= 4:
        return f'{ORD[q]} quarter'
    return 'OT' if q == 5 else f'{q - 4}OT'


def clock_label(time) -> str | None:
    """nflverse '03:08' -> '3:08'."""
    if not isinstance(time, str) or ':' not in time:
        return None
    mm, ss = time.split(':')
    return f'{int(mm)}:{ss}'


def down_distance(down, togo, yardline_100) -> str | None:
    """'3rd-and-7', '1st-and-goal'; None when there is no down (kickoffs, tries)."""
    if pd.isna(down) or pd.isna(togo):
        return None
    goal = pd.notna(yardline_100) and togo >= yardline_100
    return f"{ORD[int(down)]}-and-{'goal' if goal else int(togo)}"


def unit(team, posteam, defteam, play_type, desc) -> str | None:
    """The unit a foul was on, for describing it (charts and prose): 'special teams' on a punt,
    kickoff, field goal or extra point play (either team), else 'offense' or 'defense' by who had
    the ball. Not the cost model's possessionSide, which stays as flag_impact has it."""
    if play_type in KICK_PLAYS or (isinstance(desc, str) and KICK_TEXT.search(desc)):
        return 'special teams'
    return 'offense' if team == posteam else 'defense' if team == defteam else None


def team_labels(abbr: str) -> dict:
    from update_data import NFL_TEAMS
    name = NFL_TEAMS.get(abbr, {}).get('name', abbr)
    return {'abbr': abbr, 'name': name, 'nickname': name.split()[-1]}


def report_dir(game: dict) -> Path:
    """Relative folder of a game's report (plan section 36)."""
    away, home = game['away']['abbr'].lower(), game['home']['abbr'].lower()
    if game['gameType'] == 'REG':
        return Path(str(game['season'])) / f"week-{game['week']:02d}" / f'{away}-at-{home}'
    slug = ROUNDS[game['gameType']][0]
    return Path(str(game['season'])) / slug / f"{away}-{'vs' if game['gameType'] == 'SB' else 'at'}-{home}"


# --------------------------------------------------------------------------- loading

def load(last_season: int | None = None) -> dict:
    """Every season from the first (HISTORICAL_START) to nflverse's current, as the site's full run loads
    them, so each flag's value uses the same win-probability tables as the site. Nothing in
    frontend/data is written."""
    import update_data
    seasons, sched_seasons = update_data.season_plan(True)
    if last_season:
        seasons = [s for s in seasons if s <= last_season]
        sched_seasons = [s for s in sched_seasons if s <= last_season]
    data = update_data.load_all_data(seasons, sched_seasons, keep_plays=True, publish_wp_tables=False)
    data['loaded_at'] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return context(data)


def context(data: dict) -> dict:
    """What every game's fact sheet reads, computed once (a batch builds many games from it)."""
    season, _, fl, games = prepare(data, season_types=ALL_TYPES)
    sched = data['schedules']
    info = sched.set_index('game_id')
    games = games.merge(sched[['game_id', 'game_type', 'gametime']], on='game_id', how='left')
    games['kickoff'] = games['gameday'].astype(str) + ' ' + games['gametime'].fillna('00:00').astype(str)
    gt = game_table(fl, games, offsetting_td_rows(data.get('offsetting_tds'), ALL_TYPES))
    off = data['officials']
    ref = off[off['position'] == 'Referee'].dropna(subset=['game_id']).drop_duplicates('game_id').set_index('game_id')
    return {'data': data, 'fl': fl, 'games': games, 'gt': gt, 'sched': info, 'ref': ref,
            'offs': offsetting_td_rows(data.get('offsetting_tds'), ALL_TYPES), 'settings': settings()}


# --------------------------------------------------------------------------- pieces

def _num(x, nd=None):
    if x is None or (isinstance(x, float) and np.isnan(x)) or pd.isna(x):
        return None
    return round(float(x), nd) if nd is not None else int(x)


def _flags(plays: pd.DataFrame, fl: pd.DataFrame, season: int, checked_from: int):
    """Every foul on the game's plays, plus fouls the reader couldn't read and plays with two
    accepted fouls. The accepted foul that matches nflverse's columns is the one the site
    counts (countedInTotals); it carries what the flag cost."""
    cost = fl.set_index('play_id')
    flags, unread, multi = [], [], []
    for _, r in plays.iterrows():
        desc = r['desc']
        fouls = read_fouls(desc)
        counted = r['play_id'] in cost.index
        named = named_count(desc)
        if not fouls and not counted and not named:
            continue
        base = {'playId': _num(r['play_id']), 'quarter': int(r['qtr']), 'quarterLabel': quarter_label(r['qtr']),
                'clock': clock_label(r['time']), 'down': _num(r['down']), 'distance': _num(r['ydstogo']),
                'downDistance': down_distance(r['down'], r['ydstogo'], r['yardline_100'])}
        if counted:
            c = cost.loc[r['play_id']]
            team, ptype = c['penalty_team'], str(c['penalty_type'])
            pick = next((i for i, f in enumerate(fouls) if f['status'] == 'accepted' and f['team'] == team
                         and f['type'].lower() == ptype.lower()), None)
            if pick is None:
                pick = next((i for i, f in enumerate(fouls) if f['status'] == 'accepted' and f['team'] == team), None)
            if pick is None:        # not readable from the text: nflverse's columns stand in
                player = c.get('penalty_player_name')
                fouls.append({'team': team, 'player': player if isinstance(player, str) else None, 'type': ptype,
                              'yards': None, 'status': 'accepted', 'readFrom': 'columns',
                              'ballPlaced': False, 'spot': None})
                pick = len(fouls) - 1
        if len(fouls) < named:
            unread.append({'playId': base['playId'], 'quarterLabel': base['quarterLabel'], 'clock': base['clock'],
                           'named': named, 'read': len(fouls), 'text': desc})
        accepted_here = []
        for i, f in enumerate(fouls):
            row = {**base, 'team': f['team'],
                   'unit': unit(f['team'], r['posteam'], r['defteam'], r['play_type'], desc),
                   # cost model only (flag_impact): offense = the team with the ball, kicking plays included
                   'possessionSide': 'offense' if f['team'] == r['posteam'] else 'defense' if f['team'] == r['defteam'] else None,
                   'player': f['player'], 'type': f['type'], 'yards': f['yards'], 'status': f['status'],
                   # kickoff fouls with the ball "placed at" a spot: from the text only; yards stay as recorded (0)
                   'ballPlaced': f['ballPlaced'], 'spot': f['spot'],
                   'readFrom': f.get('readFrom', 'text'), 'countedInTotals': bool(counted and i == pick)}
            if f['status'] != 'accepted' and season < checked_from:
                row['status'] = 'not checked'
            if row['countedInTotals']:
                c = cost.loc[r['play_id']]
                row.update({'yards': _num(c['penalty_yards']),
                            'wpSwing': _num(c.get('cost_wp'), 4), 'wpMethod': c.get('wp_method'),
                            'epaSwing': _num(c['cost_epa'], 2), 'epaMethod': c['cost_method'],
                            'firstDownGiven': bool(c['first_down_given']), 'driveStalled': bool(c['drive_killed']),
                            'tdErased': bool(c['td_erased'])})
            # Any other foul keeps the yards of its own clause (None when it gives none). The play's
            # penalty_yards belong to the counted foul, never to a second one (#267: a placed-ball kickoff
            # foul beside a 15-yard foul took the 15 yards).
            if f['status'] == 'accepted':
                accepted_here.append(row)
            flags.append(row)
        if len(accepted_here) > 1:
            multi.append({'playId': base['playId'], 'quarterLabel': base['quarterLabel'], 'clock': base['clock'],
                          'fouls': [{'team': a['team'], 'type': a['type'], 'countedInTotals': a['countedInTotals']}
                                    for a in accepted_here]})
    for n, row in enumerate(flags):
        row['n'] = n
    return flags, unread, multi


def _periods(n_periods: int) -> list:
    return [quarter_label(q) for q in range(1, n_periods + 1)]


def _totals(flags, unread, multi, offs_game, home, away, n_periods, status_checked):
    counted = [f for f in flags if f['countedInTotals']]
    out = {'accepted': {}, 'yards': {}, 'periods': _periods(n_periods), 'byPeriod': {}, 'types': {},
           'firstDownsGiven': {}, 'tdsErased': {}, 'wpSwing': {}, 'epaSwing': {}}
    for side, team in (('home', home), ('away', away)):
        mine = [f for f in counted if f['team'] == team]
        out['accepted'][side] = len(mine)
        out['yards'][side] = int(sum(f['yards'] or 0 for f in mine))
        out['byPeriod'][side] = [sum(1 for f in mine if f['quarter'] == q) for q in range(1, n_periods + 1)]
        types = pd.Series([f['type'] for f in mine]).value_counts()
        out['types'][side] = {t: int(n) for t, n in sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))}
        out['firstDownsGiven'][side] = sum(f['firstDownGiven'] for f in mine)
        out['tdsErased'][side] = sum(f['tdErased'] for f in mine) + int((offs_game['team'] == team).sum())
        out['wpSwing'][side] = round(sum(f['wpSwing'] or 0 for f in mine), 4)
        out['epaSwing'][side] = round(sum(f['epaSwing'] or 0 for f in mine), 2)
    for k in ('accepted', 'yards', 'firstDownsGiven', 'tdsErased'):
        out[k]['total'] = out[k]['home'] + out[k]['away']
    out['tdsErasedByOffsetting'] = int(len(offs_game))
    if status_checked:
        thrown = {'home': sum(f['team'] == home for f in flags), 'away': sum(f['team'] == away for f in flags)}
        thrown['total'] = len(flags)
        thrown['byStatus'] = {s: sum(f['status'] == s for f in flags) for s in ('accepted', 'declined', 'offsetting')}
        thrown['unreadFouls'] = sum(u['named'] - u['read'] for u in unread)
        out['flagsThrown'] = thrown
    else:
        out['flagsThrown'] = None
        out['flagsThrownNote'] = 'status not checked for this season (statusCheckedFrom)'
    out['multiAcceptedPlays'] = multi
    out['hasMultiAcceptedPlay'] = bool(multi)
    return out


def _avg(rows: pd.DataFrame, per: str) -> dict:
    """Averages per game, or dropped (and recorded as dropped) under MIN_GAMES games.
    per: 'team game' (one team's flags) or 'game (both teams)'."""
    n = int(len(rows))
    if n < MIN_GAMES:
        return {'games': n, 'per': per, 'dropped': True, 'reason': f'fewer than {MIN_GAMES} games'}
    return {'games': n, 'per': per, 'dropped': False, 'acceptedPerGame': round(float(rows['flags'].mean()), 2),
            'yardsPerGame': round(float(rows['yards'].mean()), 1)}


def _baselines(ctx, gid, season, home, away, crew, playoff):
    """As of kickoff: games that kicked off before this one, regular season only (#84, #117)."""
    games, gt, fl = ctx['games'], ctx['gt'], ctx['fl']
    kick = games.loc[games['game_id'] == gid, 'kickoff'].iloc[0]
    reg = gt[(gt['game_type'] == 'REG') & (gt['kickoff'] < kick)]
    this = reg[reg['season'] == season]
    by_team = fl[fl['game_id'].isin(this['game_id'])].groupby(['game_id', 'penalty_team']).agg(
        flags=('penalty_type', 'size'), yards=('penalty_yards', 'sum'))
    out = {'asOfKickoff': kick, 'population': 'regular season', 'minGames': MIN_GAMES,
           'comparedWithRegularSeason': bool(playoff), 'firstSeason': HISTORICAL_START, 'teams': {}}
    for side, team in (('home', home), ('away', away)):
        tg = this[(this['home_team'] == team) | (this['away_team'] == team)][['game_id']]
        rows = tg.assign(flags=[by_team['flags'].get((g, team), 0) for g in tg['game_id']],
                         yards=[by_team['yards'].get((g, team), 0) for g in tg['game_id']])
        out['teams'][side] = {'team': team, **_avg(rows, 'team game')}
    both = 'game (both teams)'
    out['crewSeason'] = {'crewChief': crew, **_avg(this[this['crew'] == crew], both)} if crew else None
    out['crewHistory'] = {'crewChief': crew, **_avg(reg[reg['crew'] == crew], both)} if crew else None
    lg = _avg(this, both)
    if not lg['dropped']:
        lg['acceptedPerTeamGame'] = round(float(this['flags'].sum() / (2 * len(this))), 2)
    out['leagueSeason'] = lg
    return out


def _projection(gid, season, week):
    f = DATA / 'scorecard' / 'live' / f'{season}-week-{week:02d}.json'
    if not f.exists():
        return None
    p = json.loads(f.read_text(encoding='utf-8')).get(gid)
    if not p:
        return None
    return {'estimate': True, 'frozenAtKickoff': True, 'total': p.get('total'), 'home': p.get('home_proj'),
            'away': p.get('away_proj'), 'range': p.get('range'), 'leagueAverage': p.get('leagueAverage')}


def _archive(gid, season, week, flags):
    f = DATA / 'gameday' / f'{season}-week-{week:02d}.json'
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding='utf-8'))
    for g in d.get('games', []):
        if g.get('status') == 'final' and f"{season}_{week:02d}_{g['away']['abbr']}_{g['home']['abbr']}" == gid:
            return {'file': f.relative_to(ROOT).as_posix(), **archive_agreement(flags, g)}
    return None


def _commit():
    if os.environ.get('GITHUB_SHA'):
        return os.environ['GITHUB_SHA'][:12]
    try:
        return subprocess.run(['git', 'rev-parse', '--short=12', 'HEAD'], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return None


# --------------------------------------------------------------------------- the fact sheet

def build(ctx: dict, gid: str) -> dict:
    if gid not in ctx['sched'].index:
        raise ValueError(f'{gid}: not in the schedule')
    s = ctx['sched'].loc[gid]
    if pd.isna(s.get('result')) and pd.isna(s.get('home_score')):
        raise ValueError(f'{gid}: not played yet')
    data = ctx['data']
    plays = data['plays_all'][data['plays_all']['game_id'] == gid]
    if plays.empty:
        raise ValueError(f'{gid}: no play-by-play yet')
    if gid not in ctx['ref'].index:
        raise ValueError(f'{gid}: no crew chief yet (no partial report)')
    season, week, gtype = int(s['season']), int(s['week']), s['game_type']
    home, away = s['home_team'], s['away_team']
    playoff = gtype != 'REG'
    checked_from = int(ctx['settings']['statusCheckedFrom'])
    ref = ctx['ref'].loc[gid]
    n_periods = max(4, int(plays['qtr'].max()))

    game = {'id': gid, 'season': season, 'seasonType': 'POST' if playoff else 'REG', 'gameType': gtype,
            'week': week, 'round': ({'slug': ROUNDS[gtype][0], 'label': ROUNDS[gtype][1]} if playoff else None),
            'label': ROUNDS[gtype][1] if playoff else f'Week {week}',
            'date': str(s['gameday']), 'kickoffET': s.get('gametime'), 'weekday': s.get('weekday'),
            'home': {**team_labels(home), 'score': _num(s['home_score'])},
            'away': {**team_labels(away), 'score': _num(s['away_score'])},
            'periods': n_periods, 'overtimePeriods': n_periods - 4,
            'crewChief': {'name': ref['name'], 'source': ref.get('crew_source')}}
    game['reportPath'] = report_dir(game).as_posix()

    flags, unread, multi = _flags(plays, ctx['fl'][ctx['fl']['game_id'] == gid], season, checked_from)
    offs_game = ctx['offs'][ctx['offs']['game_id'] == gid]
    totals = _totals(flags, unread, multi, offs_game, home, away, n_periods, season >= checked_from)

    wp = plays[plays['wp'].notna() & plays['posteam'].notna()]
    home_wp = np.where(wp['posteam'] == home, wp['wp'], 1 - wp['wp'])
    wp_line = {'team': 'home', 'source': 'nflverse wp', 'estimate': True,
               'points': [{'playId': _num(p), 'quarter': int(q), 'clock': clock_label(t),
                           'gameSecondsRemaining': _num(gs), 'homeWp': round(float(h), 4)}
                          for p, q, t, gs, h in zip(wp['play_id'], wp['qtr'], wp['time'], wp['game_seconds_remaining'], home_wp)]}

    facts = {
        'schema': 1,
        'game': game,
        'flags': flags,
        'totals': totals,
        'unreadFouls': unread,
        'wpLine': wp_line,
        'baselines': _baselines(ctx, gid, season, home, away, ref['name'], playoff),
        'projection': None if playoff else _projection(gid, season, week),
        'source': {'dataLoadedAt': data.get('loaded_at'), 'commit': _commit(), 'nflverse': 'play-by-play, schedules, officials',
                   'statusCheckedFrom': checked_from, 'statusChecked': season >= checked_from,
                   'archiveAgreement': None if playoff else _archive(gid, season, week, flags)},
    }
    return facts


def write(facts: dict, root: Path = CONTENT) -> Path:
    path = Path(root) / facts['game']['reportPath'] / 'facts.json'
    write_json(path, facts)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description='Build facts.json for completed games (Game Reports stage 1)')
    ap.add_argument('--game', action='append', default=[], help='nflverse game id, e.g. 2026_13_HOU_PIT (repeatable)')
    ap.add_argument('--week', nargs=2, type=int, metavar=('SEASON', 'WEEK'), help='every played game of a regular-season week')
    ap.add_argument('--out', type=Path, default=CONTENT, help='folder replacing content/game-reports')
    a = ap.parse_args(argv)
    if not a.game and not a.week:
        ap.error('give --game or --week')
    ctx = load()
    ids = list(a.game)
    if a.week:
        sc = ctx['sched']
        wk = sc[(sc['season'] == a.week[0]) & (sc['week'] == a.week[1]) & (sc['game_type'] == 'REG')]
        ids += [g for g in wk.index if g not in ids]
    failed = 0
    for gid in ids:
        try:
            path = write(build(ctx, gid), a.out)
            print(f'   ✓ {gid}: {path}')
        except ValueError as e:
            failed += 1
            print(f'   … {e}')
    return 1 if failed == len(ids) else 0


if __name__ == '__main__':
    sys.exit(main())
