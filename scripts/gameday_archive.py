"""Gameday archive (#193, #203, #204): save each week's final gameday state, once.

The gameday worker's plain /live response covers ESPN's current week only and keeps
nothing; /live?week=N[&season=YYYY] serves an earlier week of the current season
(#204). This step, run by the data workflow, saves a week once every game in it is
final:

    nflobs-raw  espn/gameday/<season>/week-NN.json      the full /live response (private)
    frontend/data/gameday/<season>-week-NN.json          our own summary (published)

ESPN data is terms-restricted (docs/DATA_SOURCES.md section 10): the full copy stays
in the private bucket; the published file holds only facts we derive from it: the
teams, final score, flags and yards per team, accepted flags by type, and one line of
our own per flag ("Q3 4:12 · CHI · Defensive Holding · T.Edwards · 10 yds"). It never
copies a feed field as-is beyond those facts, and never ESPN's play text or win
probability.

Rules:
- Complete: every game is final (state "post", not postponed or canceled). A
  postponed game holds the week open; a manual run (--week N) saves the final games
  and marks the postponed one.
- Which week: a scheduled run reads plain /live. A manual run (--week N, 1-18)
  reads /live?week=N, so it works after /live has moved on. When a scheduled run
  finds last week missed (/live shows the next week, not started, and last week isn't
  saved), it reads /live?week=<last week>&season=<season> and saves that week by the
  same rules: every game final; a postponed game needs a manual run. Week 18 is
  recovered the same way before the Wild Card games start; playoff rounds aren't.
- The week asked for: a ?week= response is saved only if its week (and season, when
  one was asked for) is the one asked for. A worker without ?week= answers with the
  current week, so nothing is saved and a warning names both weeks.
- The feed's games must match the nflverse schedule's games of that season and week
  (teams and Eastern date). Games that match nothing save nothing.
- Playoffs (#203): when /live says seasonType 3, the files are named after the round
  (<season>-wildcard.json, -divisional, -conference, -superbowl; the same in R2). The
  round comes from the schedule's game type, never from ESPN's week number: ESPN
  numbered the 2025 Super Bowl week 5 and the 2026 one week 4. Pro Bowl games are
  never saved. A feed without seasonType (an older worker) saves no playoff games.
- Written once: the R2 write is conditional (If-None-Match: *). If the R2 copy
  already exists, the published file is built from that stored copy. The published
  file is written only after the R2 copy is safe, so a failed run retries both.

Test hooks (ignored in GitHub Actions, like raw_capture.py's):
    NFLOBS_RAW_STORE_DIR=<folder>   a local folder in place of the bucket
Use --dry-run to build everything and write nothing.
"""

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import raw_capture
from jsonsafe import atomic_write, dumps

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / 'frontend' / 'data' / 'gameday'
LIVE_URL = 'https://nflobs-gameday.tfostery.workers.dev/live'
USER_AGENT = 'nflobservatory.com gameday archive'
R2_KEY = 'espn/gameday/{season}/{name}.json'
POSTSEASON = 3                 # ESPN's season type: 2 = regular season, 3 = postseason
# nflverse game type -> (file name, name in log lines), in the order they're played
ROUNDS = {'WC': ('wildcard', 'Wild Card'), 'DIV': ('divisional', 'Divisional'),
          'CON': ('conference', 'Conference'), 'SB': ('superbowl', 'Super Bowl')}
PRO_BOWL_TEAMS = {'AFC', 'NFC'}
NOT_PLAYED = re.compile(r'postpon|cancel|suspend', re.I)
# Feed team codes -> ours. Mirrors ALIAS in worker/gameday/parse.js. ESPN's play text codes
# Arizona, Baltimore, Cleveland and Houston as ARZ, BLT, CLV and HST (#206, #207); the worker
# now maps them itself, and this copy is kept as a safety net for feeds saved before that.
FEED_TEAM = {'ARZ': 'ARI', 'BLT': 'BAL', 'CLV': 'CLE', 'HST': 'HOU',
             'WSH': 'WAS', 'LAR': 'LA', 'JAC': 'JAX', 'OAK': 'LV', 'SD': 'LAC', 'STL': 'LA'}
SOURCE_NOTE = ("NFL Officiating Observatory summary of ESPN's live game feed: scores, flags and yards "
               "per team, and one line per flag. ESPN's play text is not included.")


def log(msg: str) -> None:
    print(f'Gameday archive: {msg}', flush=True)


def warn(msg: str) -> None:
    log(msg)
    if raw_capture.in_actions():
        print(f'::warning title=Gameday archive::{msg}', flush=True)


# ---- the rules ---------------------------------------------------------------

def not_played(game: dict) -> bool:
    """Postponed, canceled or suspended (ESPN marks these 'post' too)."""
    return bool(NOT_PLAYED.search(game.get('detail') or ''))


def week_status(live: dict) -> dict:
    """How many of the week's games are final, and which ones aren't played."""
    games = live.get('games') or []
    final = [g for g in games if g.get('state') == 'post' and not not_played(g)]
    postponed = [g for g in games if not_played(g)]
    unfinished = [g for g in games if g not in final and g not in postponed]
    return {'total': len(games), 'final': len(final), 'postponed': postponed, 'unfinished': unfinished,
            'complete': bool(games) and len(final) == len(games)}


def without_pro_bowl(live: dict) -> dict:
    """The feed without Pro Bowl games (AFC vs. NFC): not an NFL game to archive."""
    return dict(live, games=[g for g in live.get('games') or []
                             if not {(g.get(side) or {}).get('abbr') for side in ('away', 'home')} & PRO_BOWL_TEAMS])


def eastern_date(iso: str) -> str:
    import pandas as pd
    return str(pd.Timestamp(iso).tz_convert('America/New_York').date())


def match_schedule(live: dict, schedule) -> tuple[str, str]:
    """('regular', '') if every feed game is a regular-season game of the feed's season
    and week in the nflverse schedule; ('postseason', why) if they're all playoff
    games; ('nomatch', why) otherwise. Teams must match; the Eastern date too, except
    for a postponed game (its date may move)."""
    season, week = live.get('season'), live.get('week')
    sched = schedule[schedule['season'] == season]
    types, problems = set(), []
    for g in live.get('games') or []:
        away, home = (g.get('away') or {}).get('abbr'), (g.get('home') or {}).get('abbr')
        rows = sched[(sched['away_team'] == away) & (sched['home_team'] == home)]
        if not not_played(g) and g.get('start'):
            rows = rows[rows['gameday'].astype(str) == eastern_date(g['start'])]
        if rows.empty:
            problems.append(f'{away} @ {home} not in the {season} schedule')
            continue
        row = rows.iloc[0]
        types.add(row['game_type'])
        if row['game_type'] == 'REG' and int(row['week']) != week:
            problems.append(f'{away} @ {home} is Week {int(row["week"])}, feed says Week {week}')
    if not live.get('games'):
        return 'nomatch', 'feed has no games'
    if types and 'REG' not in types and not problems:
        return 'postseason', ', '.join(sorted(types))
    if problems or types != {'REG'}:
        return 'nomatch', '; '.join(problems) or f'mixed game types {sorted(types)}'
    return 'regular', ''


# ---- the published file -------------------------------------------------------

def flag_line(f: dict) -> str:
    """'Q3 4:12 · CHI · Defensive Holding · T.Edwards · 10 yds' from the parsed facts."""
    q = f.get('qtr')
    when = ' '.join(x for x in ((('OT' if q == 5 else f'OT{q - 4}') if isinstance(q, int) and q >= 5
                                 else f'Q{q}' if q else ''), f.get('clock') or '') if x)
    status = f.get('status')
    if status in ('declined', 'offsetting'):
        result = status
    else:
        y = int(f.get('yards') or 0)
        result = f'{y} yd' if y == 1 else f'{y} yds'
    parts = [when, f.get('team') or '', f.get('type') or '', f.get('player') or '', result]
    return ' · '.join(p for p in parts if p)


def _team(t: dict, by_type: dict) -> dict:
    """Score, flags and yards (box score). typeNotIdentified: accepted flags in the box score
    that the play text didn't give a type for, so acceptedByType plus it equals flags.
    Left out when there's no gap."""
    out = {'abbr': t.get('abbr'), 'score': int(t.get('score') or 0),
           'flags': int(t.get('flags') or 0), 'yards': int(t.get('yards') or 0)}
    gap = out['flags'] - sum(by_type.get(out['abbr'], {}).values())
    if gap > 0:
        out['typeNotIdentified'] = gap
    return out


def build_public(live: dict, saved_at: str, round_: str | None = None) -> dict:
    """Our own summary of the week. Built from an explicit list of fields, so nothing
    else in the feed (play text, win probability, wall clock) can reach it. round_: the
    playoff round's game type ('WC'); `week` is then ESPN's own number, which varies."""
    games = []
    for g in sorted(live.get('games') or [], key=lambda g: (g.get('start') or '', str(g.get('id')))):
        # the feed is newest first; copies, so the feed (and the R2 copy) keep their codes
        log_ = [dict(f, team=FEED_TEAM.get(f.get('team'), f.get('team'))) for f in reversed(g.get('log') or [])]
        away, home = (g.get('away') or {}).get('abbr'), (g.get('home') or {}).get('abbr')
        for code in sorted({f.get('team') for f in log_} - {away, home}, key=str):
            warn(f'{away} @ {home} has a flag under unknown team code {code}')
        by_type = {}
        for f in log_:
            if f.get('status') == 'accepted':
                counts = by_type.setdefault(f.get('team'), {})
                counts[f.get('type')] = counts.get(f.get('type'), 0) + 1
        games.append({
            'id': str(g.get('id')), 'start': g.get('start'),
            'status': 'postponed' if not_played(g) else 'final' if g.get('state') == 'post' else 'not final',
            'away': _team(g.get('away') or {}, by_type), 'home': _team(g.get('home') or {}, by_type),
            'acceptedByType': {t: dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))
                               for t, c in sorted(by_type.items())},
            'flagLines': [flag_line(f) for f in log_],
        })
    return {'season': live.get('season'), 'week': live.get('week'), **({'round': round_} if round_ else {}),
            'savedAt': saved_at,
            'feedUpdatedAt': live.get('updatedAt'), 'source': SOURCE_NOTE, 'games': games}


def file_name(week: int, round_: str | None = None) -> str:
    """'week-12', or 'wildcard' for a playoff round."""
    return ROUNDS[round_][0] if round_ else f'week-{week:02d}'


def public_path(season: int, week: int, round_: str | None = None) -> Path:
    return OUT_DIR / f'{season}-{file_name(week, round_)}.json'


# ---- R2 ------------------------------------------------------------------------

def make_store():
    """(client, why_not): the bucket, a local test folder, or None with the reason."""
    store_dir = raw_capture._test_hook('NFLOBS_RAW_STORE_DIR')
    if store_dir:
        return raw_capture.LocalStore(store_dir), ''
    missing = [n for n in raw_capture.ENV_NAMES if not os.environ.get(n)]
    if missing:
        return None, f'no R2 credentials ({", ".join(missing)})'
    try:
        return raw_capture.make_client(), ''
    except Exception as e:
        return None, raw_capture.short(e)


def store_raw(client, key: str, body: bytes) -> tuple[str, bytes]:
    """Write once. ('new', body) if written; ('exists', stored) if already there."""
    try:
        client.put_object(Bucket=raw_capture.BUCKET, Key=key, Body=body, IfNoneMatch='*',
                          ContentType='application/json')
        return 'new', body
    except Exception as e:
        if raw_capture.error_code(e) not in ('PreconditionFailed', '412'):
            raise
    return 'exists', client.get_object(Bucket=raw_capture.BUCKET, Key=key)['Body'].read()


# ---- inputs ----------------------------------------------------------------------

def live_url(week=None, season=None) -> str:
    """Plain /live, /live?week=N, or /live?week=N&season=YYYY."""
    if week is None:
        return LIVE_URL
    return f'{LIVE_URL}?week={week}' + (f'&season={season}' if season is not None else '')


def _label(url: str) -> str:
    """'/live?week=11' from the full worker URL, for log lines."""
    return '/live' + url[len(LIVE_URL):]


def fetch_live(url: str = LIVE_URL) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Origin': 'https://nflobservatory.com'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def load_schedule(season: int):
    import nflreadpy as nfl
    from teams import normalize_teams
    return normalize_teams(nfl.load_schedules([season]).to_pandas())


# ---- run -------------------------------------------------------------------------

def _report_sizes(live, raw, now, final, round_=None):
    """Dry run: sizes of the two files as they'd be written from this /live state."""
    saved_at = (now or datetime.now(timezone.utc)).isoformat(timespec='seconds')
    size = len(dumps(build_public(live, saved_at, round_), ensure_ascii=False).encode())
    games = len(live.get('games') or [])
    flags = sum(len(g.get('log') or []) for g in live.get('games') or [])
    log(f'dry run sizes from this /live ({final} of {games} games final, {flags} flags listed): '
        f'R2 copy {len(raw):,} bytes; published file {size:,} bytes')


def _recover(week: int, season: int, schedule_loader, dry_run, store, now) -> int:
    """A scheduled run found Week `week` missed: read it from /live?week=N&season=YYYY and save
    it by the scheduled rules (every game final)."""
    url = live_url(week, season)
    log(f'reading {_label(url)} to save Week {week}')
    try:
        raw = fetch_live(url)
    except Exception as e:
        warn(f'could not read {_label(url)} ({type(e).__name__}: {str(e)[:150]}); nothing saved')
        return 1
    return run(raw, schedule_loader, want_week=week, want_season=season, manual=False,
               dry_run=dry_run, store=store, now=now)


def run(raw: bytes, schedule_loader=None, want_week=None, want_season=None, manual=False, dry_run=False,
        store=None, now=None) -> int:
    """0 = done (saved, already saved, or nothing to save yet); 1 = a problem worth a warning.

    want_week / want_season: the week (and season) asked for with /live?week=N[&season=YYYY];
    the response must be that week, or nothing is saved. manual: a manual run (--week), which
    may save a week with a postponed game. want_week without manual is a scheduled run's
    recovery of a missed week."""
    live = json.loads(raw)
    season, week = live.get('season'), live.get('week')
    if not isinstance(season, int) or not isinstance(week, int):
        warn('/live has no season or week; nothing saved')
        return 1
    wrong_season = want_season is not None and season != want_season
    if want_week is not None and (week != want_week or wrong_season):
        asked = _label(live_url(want_week, want_season))
        warn(f'{asked} returned Week {week}' + (f', season {season}' if wrong_season else '')
             + f', not Week {want_week}; nothing saved (the worker with ?week= may not be deployed yet)')
        return 1
    if live.get('seasonType') == POSTSEASON:
        if want_week is not None:
            warn(f'/live shows the playoffs; a manual run saves regular-season weeks only, not Week {want_week}; '
                 'nothing saved')
            return 1
        return _run_round(live, raw, schedule_loader or load_schedule, dry_run, store, now)
    out = public_path(season, week)
    if out.exists():
        log(f'Week {week} already saved')
        return 0

    st = week_status(live)
    recovery = want_week is not None and not manual
    if not st['complete']:
        if recovery:
            hint = (f'; run the workflow by hand with week = {week} to save it'
                    if st['postponed'] and not st['unfinished'] else '')
            warn(f"Week {week} not complete ({st['final']} of {st['total']} final"
                 + (f", {len(st['postponed'])} postponed" if st['postponed'] else '') + f'), not saved{hint}')
            return 1
        if st['unfinished'] or not manual:
            log(f"Week {week} not complete ({st['final']} of {st['total']} final"
                + (f", {len(st['postponed'])} postponed" if st['postponed'] else '') + ')')
            prev = public_path(season, week - 1)
            started = any(g.get('state') != 'pre' for g in live.get('games') or [])
            missed = not started and week > 1 and not prev.exists()
            if missed:
                warn(f'Week {week - 1} missed: /live already shows Week {week}')
            if dry_run:
                _report_sizes(live, raw, now, st['final'])
            if missed and not manual:
                return _recover(week - 1, season, schedule_loader, dry_run, store, now)
            return 0
        log(f"manual run: saving {st['final']} final games, {len(st['postponed'])} marked postponed")

    kind, why = match_schedule(live, (schedule_loader or load_schedule)(season))
    if kind == 'postseason':
        warn(f'postseason not supported yet ({why}); nothing saved')
        return 1
    if kind != 'regular':
        warn(f"feed games don't match the schedule ({why}); nothing saved")
        return 1

    return _save(live, raw, None, st['final'], dry_run, store, now)


def _run_round(live, raw, schedule_loader, dry_run, store, now) -> int:
    """run() for the playoffs: the same rules, one file per round."""
    listed = len(live.get('games') or [])
    live = without_pro_bowl(live)
    season = live['season']
    if listed and not live['games']:
        log('Pro Bowl week: nothing to save')
        return 0
    st = week_status(live)
    started = any(g.get('state') != 'pre' for g in live['games'])
    # playoff games only: a postponed game is matched by teams alone, and they may have met in the regular season
    schedule = schedule_loader(season)
    kind, why = match_schedule(live, schedule[schedule['game_type'] != 'REG'])
    if kind != 'postseason' or why not in ROUNDS:
        if not started:         # the next round before its teams are set, or before nflverse lists it
            log('the next playoff games have not started and are not in the schedule yet; nothing to save')
            return 0
        warn(f"feed says playoffs, but its games don't match one round in the schedule ({why or kind}); nothing saved")
        return 1
    name = ROUNDS[why][1]
    if public_path(season, 0, why).exists():
        log(f'{name} already saved')
        return 0
    if not st['complete']:
        log(f"{name} not complete ({st['final']} of {st['total']} final"
            + (f", {len(st['postponed'])} postponed" if st['postponed'] else '') + ')')
        i = list(ROUNDS).index(why)
        before = list(ROUNDS)[i - 1] if i else None
        missed = not started and not public_path(season, 18, before).exists()
        if missed:
            warn(f"{ROUNDS[before][1] if before else 'Week 18'} missed: /live already shows {name}")
        if dry_run:
            _report_sizes(live, raw, now, st['final'], why)
        if missed and before is None:
            return _recover(18, season, schedule_loader, dry_run, store, now)
        return 0
    return _save(live, raw, why, st['final'], dry_run, store, now)


def _save(live, raw, round_, final, dry_run, store, now) -> int:
    """R2 first, then the published file. round_: None for a regular-season week."""
    season, week = live['season'], live['week']
    title = ROUNDS[round_][1] if round_ else f'Week {week}'
    saved_at = (now or datetime.now(timezone.utc)).isoformat(timespec='seconds')
    key = R2_KEY.format(season=season, name=file_name(week, round_))
    out = public_path(season, week, round_)
    if dry_run:
        log(f'dry run: {title} would be saved')
        _report_sizes(live, raw, now, final, round_)
        return 0

    client, why_not = store if store is not None else make_store()
    if client is None:
        warn(f'R2 unavailable ({why_not}); nothing saved, the next run tries again')
        return 1
    try:
        result, stored = store_raw(client, key, raw)
    except Exception as e:
        warn(f'R2 write failed ({raw_capture.short(e)}); nothing saved, the next run tries again')
        return 1
    if result == 'exists':
        log(f'R2 copy {key} already existed; the published file is built from it')
        live = json.loads(stored)
        if round_:
            live = without_pro_bowl(live)
    text = dumps(build_public(live, saved_at, round_), ensure_ascii=False)
    atomic_write(out, text + '\n')
    log(f'{title} saved ({out.relative_to(ROOT).as_posix()}, {len(text.encode()):,} bytes; R2 {key})')
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--week', type=int, help='manual run: save this week (1-18) of the current season, '
                                              'read from /live?week=N, also after /live has moved on')
    ap.add_argument('--dry-run', action='store_true', help='build everything, write nothing')
    ap.add_argument('--live-file', help='read /live from this file instead of the worker (local testing)')
    a = ap.parse_args(argv)
    if a.week is not None and not 1 <= a.week <= 18:
        warn(f'--week must be a whole number from 1 to 18 (got {a.week}); nothing fetched or saved')
        return 1
    url = live_url(a.week)
    try:
        raw = Path(a.live_file).read_bytes() if a.live_file else fetch_live(url)
    except Exception as e:
        warn(f'could not read {_label(url)} ({type(e).__name__}: {str(e)[:150]}); nothing saved')
        return 1
    return run(raw, want_week=a.week, manual=a.week is not None, dry_run=a.dry_run)


if __name__ == '__main__':
    sys.exit(main())
