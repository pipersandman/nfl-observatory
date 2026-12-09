#!/usr/bin/env python3
"""Crew chief per game: compare the sources (#239).

    venv/Scripts/python scripts/crew_chief_reconcile.py            (2015 to now)
    venv/Scripts/python scripts/crew_chief_reconcile.py --out <file>

For every played regular-season game it lists the crew chief from:
  (a) the nflverse officials feed (position "Referee"), names as published
  (b) the schedule's `referee` column, names as published
  (c) the published assignments in frontend/data/assignments/ (2026 Week 4 on)
  (d) what the pipeline uses: update_data.merge_crew_chiefs, the same function
      load_all_data calls (first "Referee" row per game, as scoreboard.py takes it)

and writes reports/crew-chief-reconcile.md: every game where any two non-blank
sources disagree, plus counts. Read-only: nothing in frontend/data is written.
reports/ is local only (.gitignore).
"""

import argparse
import difflib
import json
import sys
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from crew_names import NAME_FIXES, fix, known_differences  # noqa: E402

SOURCES = ('officials', 'schedule', 'assignments', 'pipeline')
LABELS = {'officials': '(a) nflverse officials', 'schedule': '(b) schedule referee',
          'assignments': '(c) assignments', 'pipeline': '(d) pipeline uses'}


def _blank(v):
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == ''


def classify(row: dict, name_fixes: dict) -> str | None:
    """Kind of disagreement for one game, or None when all non-blank sources agree.

    - 'officials feed lists more than one': (a) has two or more different Referee names
    - 'fixed by NAME_FIXES': the names differ only by a NAME_FIXES spelling
    - 'spelling': close names (similarity 0.8 or more), not covered by NAME_FIXES
    - 'different person': anything else
    """
    if row.get('officials_multi'):
        return 'officials feed lists more than one'
    names = {s: str(row[s]).strip() for s in SOURCES if not _blank(row.get(s))}
    if len(set(names.values())) <= 1:
        return None
    fixed = {name_fixes.get(n, n) for n in names.values()}
    if len(fixed) == 1:
        return 'fixed by NAME_FIXES'
    vals = sorted(fixed)
    close = all(difflib.SequenceMatcher(None, x.lower(), y.lower()).ratio() >= 0.8
                for i, x in enumerate(vals) for y in vals[i + 1:])
    return 'spelling' if close else 'different person'


def assignment_names(folder: Path) -> dict:
    """game_id -> referee from the saved assignment files (later weeks' files win)."""
    out = {}
    for f in sorted(folder.glob('*-week-*.json')):
        for g in json.loads(f.read_text(encoding='utf-8')).get('games', []):
            if g.get('referee'):
                out[g['game_id']] = g['referee']
    return out


def build_table(games: pd.DataFrame, officials_raw: pd.DataFrame, assignments: dict,
                merged: pd.DataFrame) -> pd.DataFrame:
    """One row per game with the four names. `officials_raw` and `merged` carry game_id,
    name and position; `games` carries game_id, season, week, gameday, away_team,
    home_team, referee (the schedule column)."""
    refs = officials_raw[(officials_raw['position'] == 'Referee') & officials_raw['game_id'].notna()]
    first = refs.drop_duplicates('game_id').set_index('game_id')['name']
    multi = set(refs.groupby('game_id')['name'].nunique().loc[lambda s: s > 1].index)
    mrefs = merged[(merged['position'] == 'Referee') & merged['game_id'].notna()]
    used = mrefs.drop_duplicates('game_id').set_index('game_id')['name']
    t = games[['game_id', 'season', 'week', 'gameday', 'away_team', 'home_team', 'referee']].copy()
    t = t.rename(columns={'referee': 'schedule'})
    t['officials'] = t['game_id'].map(first)
    t['officials_all'] = t['game_id'].map(
        refs.groupby('game_id')['name'].agg(lambda s: ' / '.join(dict.fromkeys(s))))
    t['officials_multi'] = t['game_id'].isin(multi)
    t['assignments'] = t['game_id'].map(assignments)
    t['pipeline'] = t['game_id'].map(used)
    return t


def _cell(v):
    return '—' if _blank(v) else str(v).replace('|', '\\|')


def render(t: pd.DataFrame, name_fixes: dict, seasons: str) -> str:
    t = t.copy()
    t['kind'] = [classify(r, name_fixes) for r in t.to_dict('records')]
    bad = t[t['kind'].notna()].sort_values(['season', 'week', 'gameday', 'game_id'])
    order = ['different person', 'spelling', 'officials feed lists more than one', 'fixed by NAME_FIXES']
    n = len(t)
    lines = [f'# Crew chief per game: sources compared ({seasons})', '',
             'Played regular-season games. A game is listed when any two non-blank sources disagree.',
             'Names are shown exactly as each source has them. "—" = that source has no name for the game.', '',
             '(c) assignments exist only from 2026 Week 4 (saved weekly since then).', '',
             '## Counts', '',
             '| | Games |', '|---|---|',
             f'| Played regular-season games | {n} |']
    for s in SOURCES:
        lines.append(f'| {LABELS[s]}: no name | {int(t[s].map(_blank).sum())} |')
    lines.append(f'| Listed below (any disagreement) | {len(bad)} |')
    for k in order:
        lines.append(f'| … {k} | {int((bad["kind"] == k).sum())} |')
    lines.append('')
    head = ('| Season | Week | Date | Away | Home | ' + ' | '.join(LABELS[s] for s in SOURCES) + ' | Game ID |')
    sep = '|' + '---|' * (6 + len(SOURCES))
    for k in order:
        part = bad[bad['kind'] == k]
        if part.empty:
            continue
        lines += [f'## {k[0].upper() + k[1:]} ({len(part)})', '', head, sep]
        for r in part.to_dict('records'):
            a = r['officials_all'] if r['officials_multi'] else r['officials']
            lines.append(f"| {r['season']} | {r['week']} | {r['gameday']} | {r['away_team']} | {r['home_team']} | "
                         + ' | '.join(_cell(a if s == 'officials' else r[s]) for s in SOURCES)
                         + f" | {r['game_id']} |")
        lines.append('')
    return '\n'.join(lines) + '\n'


def run_warnings(feed: pd.DataFrame, sched: pd.DataFrame, assignments_dir: Path,
                 merged: pd.DataFrame, known: dict | None = None) -> list[dict]:
    """run_status.json warnings for every data update (#243): each played regular-season
    game where the sources disagree (beyond NAME_FIXES spellings) and that isn't in
    data/crew_chief_known_differences.csv. `feed` has the schedule's game_id
    (officials_game_ids); `merged` is merge_crew_chiefs' result."""
    known = known_differences() if known is None else known
    games = sched[(sched['game_type'] == 'REG') & sched['result'].notna()]
    t = build_table(games, feed, assignment_names(assignments_dir), merged)
    out = []
    for r in t.to_dict('records'):
        kind = classify(r, NAME_FIXES)
        if kind is None or kind == 'fixed by NAME_FIXES' or r['game_id'] in known:
            continue
        names = ', '.join(f'{s} {r[s]}' for s in SOURCES if not _blank(r.get(s)))
        out.append({'source': 'crew-chiefs', 'message': f"{r['game_id']}: crew chief sources differ ({kind}): {names}"})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=str(SCRIPT_DIR.parent / 'reports' / 'crew-chief-reconcile.md'))
    args = ap.parse_args(argv)

    import nflreadpy as nfl
    import update_data as ud
    from teams import normalize_teams
    from weeks import HISTORICAL_START

    seasons = list(range(HISTORICAL_START, ud.CURRENT_SEASON + 1))
    sched = normalize_teams(nfl.load_schedules(seasons).to_pandas())
    id_map = sched[['game_id', 'old_game_id']].drop_duplicates()

    # (a) the feed with the schedule's game_id, names as published; (d) exactly the
    # pipeline's steps (load_all_data)
    off = ud.officials_game_ids(nfl.load_officials(seasons).to_pandas(), id_map)
    unmapped = int((off['position'].eq('Referee') & off['game_id'].isna()).sum())
    folder = ud.DATA_DIR / 'assignments'
    warnings = []
    merged = ud.merge_crew_chiefs(off, sched, folder, warnings)

    games = sched[(sched['game_type'] == 'REG') & sched['result'].notna()]
    t = build_table(games, off, assignment_names(folder), merged)
    text = render(t, ud.NAME_FIXES, f'{seasons[0]}–{seasons[-1]}')
    feed_games = t['officials'].map(lambda v: not _blank(v))
    mismatch = t[feed_games & (t['officials'].map(fix) != t['pipeline'])]
    text += (f'\nCheck: the pipeline\'s crew chief (d) matches the officials feed (a) for '
             f'{int(feed_games.sum()) - len(mismatch)} of the {int(feed_games.sum())} games the feed covers'
             + (f'; differs for {", ".join(mismatch["game_id"])}' if len(mismatch) else '') + '.\n')
    if unmapped:
        text += f'\nNote: {unmapped} "Referee" rows in the officials feed match no schedule game.\n'
    for w in warnings:
        text += f'\nWarning: {w}\n'
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding='utf-8')
    print(f'Wrote {out} ({len(t)} games)')


if __name__ == '__main__':
    main()
