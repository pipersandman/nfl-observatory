"""Kickoff times for the menu's live dot (#161): kickoffs.json.

Every game type (REG, WC, DIV, CON, SB) from the schedule, kicking off from 12 hours
before the run to 8 days after it, both ends included. build_static.py reads the file
at deploy (site_nav.kickoffs_utc) and writes the times into every page's menu, so the
dot also lights during the playoffs, which the preview files don't cover.

A game with no kickoff time yet (a playoff time still to be set) is left out rather
than guessed; it gets in on the first run after nflverse lists its time. Flexed times
are picked up the same way. No per-run timestamp: the file only changes when a game
enters or leaves the window or its time changes.

A row whose date or time is present but can't be read is left out too, with a warning
naming the game (#224), so a changed column type in nflverse doesn't go unnoticed.

The workflow gate (update-data.yml, #224) also uses this module on game-day runs that
would skip: schedule_changes() compares the schedule with the committed kickoffs.json,
so a newly listed or newly timed game (a playoff round) lets the run go ahead. Standard
library only, so the gate's system python3 can import it.
"""

import csv
import io
import math
import urllib.request
from datetime import date, datetime, timedelta, timezone

from site_nav import et_to_utc_iso

BACK = timedelta(hours=12)      # a game that started up to this long ago is still listed
AHEAD = timedelta(days=8)       # the next week's games, whatever day the run is on
# The gate counts a game missing from kickoffs.json as "added" only if it kicks off within
# this long. Such a game was already inside the 8-day window when the file was last
# written (the weekly runs rewrite it at most 6.5 days apart), so it can't be window drift.
GATE_AHEAD = timedelta(hours=36)
WARN_CAP = 5                    # named warning lines per call; the rest are counted

# The nflverse release load_schedules() reads (games.parquet); the gate reads its CSV copy.
SCHEDULE_CSV = 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv'
SCHEDULE_RELEASE = 'https://api.github.com/repos/nflverse/nflverse-data/releases/tags/schedules'
SCHEDULE_COLUMNS = ('game_id', 'gameday', 'gametime', 'season')
IN_STEP = timedelta(minutes=10)


def _missing(v) -> bool:
    """None, NaN, pandas' NA or NaT, '', 'NA' or 'TBD' (any case): a value that isn't set (yet)."""
    if v is None:
        return True
    # pandas' NA and NaT, checked by type name so pandas isn't imported (the gate's
    # python3 has no pandas); before any truth test, since bool(pd.NA) raises.
    if type(v).__name__ in ('NAType', 'NaTType') and type(v).__module__.startswith('pandas'):
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and v.strip().upper() in ('', 'NA', 'TBD')


def row_kickoff(row) -> tuple[str | None, bool]:
    """(kickoff, unreadable) for one schedule row (a dict: CSV row or DataFrame record).

    Readable: (UTC ISO string, False), exactly site_nav.et_to_utc_iso()'s answer.
    Missing date or time (None, NaN, pandas' NA or NaT, '', 'NA' or 'TBD'): (None, False).
    Present but unreadable (not a string, such as a pandas Timestamp, or a string that
    won't parse): (None, True)."""
    day, time = row.get('gameday'), row.get('gametime')
    for v in (day, time):
        if not _missing(v) and not isinstance(v, str):
            return None, True
    if _missing(day) or _missing(time):
        return None, False
    kickoff = et_to_utc_iso(day, time)
    return kickoff, kickoff is None


def _day(v) -> date | None:
    if not isinstance(v, str):
        return None
    try:
        return date.fromisoformat(v.strip())
    except ValueError:
        return None


def _warn_unreadable(skipped: list, now: datetime) -> None:
    """Print one line per unreadable row that could be in the window, at most WARN_CAP,
    then a count. A row whose date reads counts if that date is a day of the window; a
    row whose date doesn't read counts if the game has no final score yet."""
    first, last = (now - BACK).date(), (now + AHEAD).date()
    named = []
    for g in skipped:
        d = _day(g.get('gameday'))
        if (_missing(g.get('home_score')) if d is None else first <= d <= last):
            named.append(g)
    for g in named[:WARN_CAP]:
        print(f"kickoffs: {g.get('game_id')} skipped, gameday/gametime unreadable "
              f"({g.get('gameday')!r}, {g.get('gametime')!r})")
    if len(named) > WARN_CAP:
        print(f'kickoffs: {len(named) - WARN_CAP} more games skipped, gameday/gametime unreadable')


def _utc(kickoff: str) -> datetime:
    return datetime.strptime(kickoff, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)


def build_kickoffs(schedules, now: datetime | None = None) -> dict:
    """{"games": [{"gameId", "gameType", "away", "home", "kickoff"}]} for the games in
    the window, sorted by kickoff then gameId. schedules: the pipeline's normalized
    schedule DataFrame (team codes already today's, #105). now: UTC, defaults to the
    time of the call."""
    now = now or datetime.now(timezone.utc)
    start, end = now - BACK, now + AHEAD
    games, skipped = [], []
    for g in schedules.to_dict('records'):
        kickoff, unreadable = row_kickoff(g)
        if unreadable:
            skipped.append(g)
        if kickoff is None:
            continue
        t = _utc(kickoff)
        if not start <= t <= end:
            continue
        games.append({
            'gameId': str(g.get('game_id')),
            'gameType': str(g.get('game_type')),
            'away': str(g.get('away_team')),
            'home': str(g.get('home_team')),
            'kickoff': kickoff,
        })
    _warn_unreadable(skipped, now)
    games.sort(key=lambda x: (x['kickoff'], x['gameId']))
    return {'games': games}


def schedule_changes(rows, listed: dict, now: datetime) -> list[str]:
    """Lines naming each schedule change kickoffs.json doesn't have yet; [] if none.

    rows: schedule rows as dicts (CSV rows or DataFrame records). listed: the parsed
    kickoffs.json. now: UTC. A change is a game kicking off from 12 hours ago to
    GATE_AHEAD ahead that isn't listed (added), a listed game no longer in the schedule
    when the schedule has rows for its season (removed), or a listed game whose schedule
    kickoff differs or is now missing (moved). A game further ahead that isn't listed,
    or a listed game that only left the window, is not a change. Neither is a row that
    can't be read: it is warned about instead."""
    in_file = {str(g.get('gameId')): g.get('kickoff') for g in listed.get('games', [])}
    sched, seasons, skipped, unreadable_ids = {}, set(), [], set()
    for g in rows:
        gid = str(g.get('game_id'))
        seasons.add(str(g.get('season')))
        kickoff, unreadable = row_kickoff(g)
        if unreadable:
            skipped.append(g)
            unreadable_ids.add(gid)
            continue
        sched[gid] = kickoff
    _warn_unreadable(skipped, now)
    start, ahead = now - BACK, now + GATE_AHEAD
    changes = []
    for gid, kickoff in sorted(sched.items()):
        if gid not in in_file and kickoff is not None and start <= _utc(kickoff) <= ahead:
            changes.append(f'kickoffs: {gid} added, kickoff {kickoff} -> updating (kickoff list changed)')
    for gid, old in sorted(in_file.items()):
        if gid in unreadable_ids:
            continue
        if gid not in sched:
            if gid.split('_', 1)[0] in seasons:
                changes.append(f'kickoffs: {gid} removed (was {old}) -> updating (kickoff list changed)')
        elif sched[gid] != old:
            changes.append(f"kickoffs: {gid} kickoff moved from {old} to {sched[gid] or 'no time'} "
                           f'-> updating (kickoff list changed)')
    return changes


def fetch_schedule_rows(url: str = SCHEDULE_CSV, timeout: float = 15) -> list[dict]:
    """The schedule release's CSV copy as csv.DictReader rows (every value a string,
    missing ones 'NA'). Raises if the file has no rows or lacks a needed column."""
    with urllib.request.urlopen(url, timeout=timeout) as r:
        text = r.read().decode('utf-8')
    reader = csv.DictReader(io.StringIO(text))
    absent = [c for c in SCHEDULE_COLUMNS if c not in (reader.fieldnames or [])]
    if absent:
        raise ValueError(f'schedule CSV lacks columns: {", ".join(absent)}')
    rows = list(reader)
    if not rows:
        raise ValueError('schedule CSV has no rows')
    return rows


def schedule_files_in_step(release: dict, tolerance: timedelta = IN_STEP) -> tuple[bool, str, str]:
    """(in_step, csv updated_at, parquet updated_at) from the schedules release JSON:
    in step when games.csv and games.parquet were uploaded within `tolerance` of each
    other. Raises if either asset is missing or its time won't parse."""
    times = {a.get('name'): a.get('updated_at') for a in release.get('assets', [])}
    csv_t, parquet_t = times['games.csv'], times['games.parquet']
    a, b = (datetime.strptime(t, '%Y-%m-%dT%H:%M:%SZ') for t in (csv_t, parquet_t))
    return abs(a - b) <= tolerance, csv_t, parquet_t
