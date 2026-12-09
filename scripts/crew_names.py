"""Crew chief names: the one shared place (#243).

NAME_FIXES          one spelling per crew chief, applied to every source
EMERGENCY_REFEREES  stand-ins who worked a game as referee in an emergency; left out
                    of every crew chief list and ranking, named (labeled "emergency
                    referee") only where a single game is shown; their games count in
                    every league total
CREW_CHANGE_REASONS why the crew chief who worked a game differs from the one its
                    published projection was made for, by (season, week) (#244)
KNOWN_DIFFERENCES   data/crew_chief_known_differences.csv: games where the sources
                    disagree and the right crew chief was checked by hand; every other
                    disagreement is a run_status.json warning
"""
import csv
from pathlib import Path

NAME_FIXES = {
    'Ronald Torbert': 'Ron Torbert',
    'Adrian Hall': 'Adrian Hill',
    'Bradley Rogers': 'Brad Rogers',     # nflverse lists his 2019 games under his full first name
    'Carl Chetters': 'Carl Cheffers',    # officials feed, 2021_04_SEA_SF (#239)
    'Walt Coleman IV': 'Walt Coleman',   # officials feed, five 2016 games (#239)
    'John Perry': 'John Parry',          # schedule referee column, 2017_04_OAK_DEN and 2018_11_MIN_CHI (#245)
}

# 2026 Week 10: an FAA ground stop on Friday Nov 13, 2026 forced late reassignments;
# these referees stood in (Anderson 1 game, Heydt 1, Willard 2). Checked by Ty, 2026-12-09.
EMERGENCY_REFEREES = frozenset({'Barry Anderson', 'Duane Heydt', 'Don Willard'})

CREW_CHANGE_REASONS = {
    (2026, 10): 'late referee reassignments after a Nov 13 FAA ground stop, several with mixed crews',
}

KNOWN_DIFFERENCES = Path(__file__).resolve().parent.parent / 'data' / 'crew_chief_known_differences.csv'


def fix(name):
    """One spelling for a crew chief name (None and blanks pass through)."""
    return NAME_FIXES.get(name, name) if isinstance(name, str) else name


def is_emergency(name) -> bool:
    return fix(name) in EMERGENCY_REFEREES


def crew_change(projected_for, worked, source, season, week, game_id, warnings=None):
    """The crewChange marker (#244), or None: a published projection (any source but
    backtest) made for a different crew chief than the one who worked the game, names
    compared after NAME_FIXES. With no CREW_CHANGE_REASONS entry for its week the marker
    has no reason and one run warning is added (once per game, however many callers)."""
    if source == 'backtest' or not projected_for or not worked or fix(projected_for) == fix(worked):
        return None
    marker = {'projectedFor': fix(projected_for), 'worked': fix(worked),
              'reason': CREW_CHANGE_REASONS.get((int(season), int(week)))}
    if marker['reason'] is None and warnings is not None:
        msg = (f"{game_id}: crew chief changed after the projection "
               f"({marker['projectedFor']} -> {marker['worked']}); no reason on file")
        if not any(w.get('message') == msg for w in warnings):
            warnings.append({'source': 'crew-chiefs', 'message': msg})
    return marker


def known_differences(path: Path = KNOWN_DIFFERENCES) -> dict:
    """game_id -> row of the reviewed known-differences file ({} if it's missing)."""
    if not path.exists():
        return {}
    with path.open(encoding='utf-8', newline='') as f:
        return {r['game_id']: r for r in csv.DictReader(f)}
