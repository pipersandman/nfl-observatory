"""The game-day gate in update-data.yml (#84): the step's script, taken from the
workflow file, run with a faked date, a stubbed nflverse releases API and a
temporary GITHUB_OUTPUT. The 11 cases from PR #87."""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from workflow_scripts import step_script

ROOT = Path(__file__).resolve().parent.parent
GATE = step_script('update-data.yml', 'id: gate')

GAMEDAY = '0 15-23 * * 0'
WEEKLY = '0 6 * * 2'

# Runs before the gate script in the child process: fixed clock, fake API, no sockets.
PRELUDE = '''
import datetime as _d, io as _io, json as _json, os as _os, socket as _socket, sys as _sys, urllib.request as _ur
# The runner's system python3 has no third-party packages: importing any of these fails (#224).
_sys.modules.update(pandas=None, numpy=None, pyarrow=None, polars=None)
_Y, _M, _D = (int(x) for x in _os.environ['TEST_TODAY'].split('-'))
class _FakeDT(_d.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(_Y, _M, _D, 16, 0, tzinfo=tz)
_d.datetime = _FakeDT
def _urlopen(req, timeout=None):
    url = getattr(req, 'full_url', req)
    with open(_os.environ['TEST_LOG'], 'a') as f:
        print(url, file=f)
    if 'releases/tags/schedules' in url:
        reply = _os.environ['TEST_SCHED_META']
    elif 'nflverse-data/releases/download/schedules' in url:
        reply = _os.environ['TEST_SCHED']
    elif 'footballzebras.com' in url:
        reply = _os.environ['TEST_FZ']
    else:
        reply = _os.environ['TEST_API']
    if reply == 'fail':
        raise RuntimeError('stubbed API failure')
    return _io.BytesIO(reply.encode())
_ur.urlopen = _urlopen
def _blocked(*a, **k):
    raise RuntimeError('network call blocked in tests')
_socket.socket.connect = _blocked
_socket.getaddrinfo = _blocked
'''


def api(assets: dict) -> str:
    return json.dumps({'assets': [{'name': f'play_by_play_{s}.parquet', 'updated_at': t}
                                  for s, t in assets.items()]})


# (id, date, event, schedule, API reply, skip, log line)
CASES = [
    ('jan-unchanged', '2027-01-10', 'schedule', GAMEDAY, api({2026: 'T1'}), 'true',
     'play-by-play 2026: last used T1, now T1 -> no new games, skipping'),
    ('mar-unchanged', '2027-03-15', 'schedule', GAMEDAY, api({2026: 'T1'}), 'true',
     'play-by-play 2026: last used T1, now T1 -> no new games, skipping'),
    ('mar-reuploaded', '2027-03-15', 'schedule', GAMEDAY, api({2026: 'T2'}), 'false',
     'play-by-play 2026: last used T1, now T2 -> updating'),
    ('opening-unpublished', '2027-09-09', 'schedule', GAMEDAY, api({2026: 'T1'}), 'true',
     'play-by-play 2027: last used T1, now None -> not published yet, skipping'),
    ('opening-api-fails', '2027-09-09', 'schedule', GAMEDAY, 'fail', 'false',
     'play-by-play 2027: last used T1, now None -> updating'),
    ('weekly-unpublished', '2027-09-14', 'schedule', WEEKLY, api({2026: 'T1'}), 'false',
     'play-by-play 2027: last used T1, now None -> not published yet, updating anyway (not a game-day run)'),
    ('weekly-unchanged', '2027-03-15', 'schedule', WEEKLY, api({2026: 'T1'}), 'false',
     'play-by-play 2026: last used T1, now T1 -> updating'),
    ('manual-unchanged', '2027-03-15', 'workflow_dispatch', '', api({2026: 'T1'}), 'false',
     'play-by-play 2026: last used T1, now T1 -> updating'),
    ('push-unchanged', '2027-03-15', 'push', '', api({2026: 'T1'}), 'false',
     'play-by-play 2026: last used T1, now T1 -> updating'),
    ('manual-unpublished', '2027-09-09', 'workflow_dispatch', '', api({2026: 'T1'}), 'false',
     'play-by-play 2027: last used T1, now None -> not published yet, updating anyway (not a game-day run)'),
    ('today-unchanged', '2026-10-27', 'schedule', GAMEDAY, api({2025: 'T0', 2026: 'T1'}), 'true',
     'play-by-play 2026: last used T1, now T1 -> no new games, skipping'),
]


def run_gate(tmp_path, today, event, schedule, api_reply, fz_reply='fail', assignments=None,
             kickoffs=None, sched_meta='fail', sched_reply='fail'):
    """Run the gate. assignments: {file name: content} for frontend/data/assignments/.
    kickoffs: kickoffs.json content (no file if None). sched_meta / sched_reply: the
    schedules release JSON and its games.csv text (#224).
    Returns (result, GITHUB_OUTPUT text, stamp); self-check URLs land in tmp_path/requests."""
    (tmp_path / 'scripts').mkdir()
    for name in ('seasons.py', 'kickoffs.py', 'site_nav.py'):
        shutil.copy(ROOT / 'scripts' / name, tmp_path / 'scripts' / name)
    data = tmp_path / 'frontend' / 'data'
    data.mkdir(parents=True)
    (data / 'source_stamp.json').write_text(json.dumps({'pbp': 'T1'}))
    if kickoffs is not None:
        (data / 'kickoffs.json').write_text(json.dumps(kickoffs))
    out_file = tmp_path / 'github_output'
    out_file.write_text('')
    env = {k: v for k, v in os.environ.items() if k != 'GH_TOKEN'}
    env.update(EVENT=event, SCHEDULE=schedule, GITHUB_OUTPUT=str(out_file),
               TEST_TODAY=today, TEST_API=api_reply, TEST_FZ=fz_reply,
               TEST_SCHED_META=sched_meta, TEST_SCHED=sched_reply,
               TEST_LOG=str(tmp_path / 'requests'))
    if assignments:
        folder = data / 'assignments'
        folder.mkdir()
        for name, content in assignments.items():
            (folder / name).write_text(json.dumps(content))
    r = subprocess.run([sys.executable, '-c', PRELUDE + GATE], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    stamp = json.loads((data / 'source_stamp.json').read_text())
    return r, out_file.read_text(), stamp


def test_gate_script_found():
    assert 'nflverse_current_season' in GATE and 'GITHUB_OUTPUT' in GATE


@pytest.mark.parametrize('case', CASES, ids=[c[0] for c in CASES])
def test_gate_case(tmp_path, case):
    _, today, event, schedule, api_reply, skip, line = case
    r, output, stamp = run_gate(tmp_path, today, event, schedule, api_reply)
    assert r.returncode == 0, r.stderr
    assert line in r.stdout.splitlines()
    assert output == f'skip={skip}\n'
    if api_reply == 'fail':
        assert 'Could not check nflverse (stubbed API failure); continuing with the update' in r.stdout


@pytest.mark.parametrize('case', [c for c in CASES if 'now None' in c[6]], ids=lambda c: c[0])
def test_stamp_kept_while_file_missing(tmp_path, case):
    _, today, event, schedule, api_reply, _, _ = case
    _, _, stamp = run_gate(tmp_path, today, event, schedule, api_reply)
    assert stamp == {'pbp': 'T1'}


def test_stamp_updated_when_file_changes(tmp_path):
    _, _, stamp = run_gate(tmp_path, '2027-03-15', 'schedule', GAMEDAY, api({2026: 'T2'}))
    assert stamp['pbp'] == 'T2'
    assert stamp['checkedAt'] == '2027-03-15T16:00:00Z'


# ---- Football Zebras check on runs that would skip (#142) -----------------------

SATURDAY = '0 15 * * 6'
SUNDAY_EARLY = '0 12 * * 0'
POST = 'https://www.footballzebras.com/2026/10/week-8-referee-assignments-2026/'
SAVED = '2026-10-27T16:19:15Z'


def fz(modified):
    return json.dumps([{'modified_gmt': modified}])


def week(n, modified=SAVED, url=POST):
    src = {'name': 'Football Zebras', 'url': url}
    if modified:
        src['modified'] = modified
    return {f'2026-week-{n:02d}.json': {'season': 2026, 'week': n, 'source': src, 'games': []}}


def requests_made(tmp_path):
    f = tmp_path / 'requests'
    return f.read_text().splitlines() if f.exists() else []


def fz_requests(tmp_path):
    return [u for u in requests_made(tmp_path) if 'footballzebras.com' in u]


def test_new_crew_check_runs_are_game_day_runs():
    assert "'0 15 * * 6'" in GATE and "'0 12 * * 0'" in GATE


# ---- Saturday game-day windows (#160) ---------------------------------------------

SAT_DAY = '0 18-23 * * 6'
SAT_NIGHT = '0 0-9 * * 0'
WORKFLOW = ROOT / '.github' / 'workflows' / 'update-data.yml'


def workflow_crons():
    crons = []
    for line in WORKFLOW.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line.startswith('- cron:'):
            crons.append(line.split(':', 1)[1].split('#', 1)[0].strip().strip("'\""))
    return crons


def gate_gameday_set():
    line = next(x.strip() for x in GATE.splitlines() if x.strip().startswith('GAMEDAY = '))
    return ast.literal_eval(line.split('=', 1)[1].strip())


def test_saturday_crons_are_game_day_runs():
    gameday = gate_gameday_set()
    assert SAT_DAY in gameday and SAT_NIGHT in gameday
    crons = workflow_crons()
    assert SAT_DAY in crons and SAT_NIGHT in crons


@pytest.mark.parametrize('schedule', [SAT_DAY, SAT_NIGHT])
@pytest.mark.parametrize('today', ['2026-12-19', '2026-12-20'])
@pytest.mark.parametrize('reply, skip, why', [
    (api({2026: 'T1'}), 'true', 'T1 -> no new games, skipping'),
    (api({2026: 'T2'}), 'false', 'T2 -> updating'),
], ids=['unchanged', 'new'])
def test_saturday_runs_use_the_gate(tmp_path, schedule, today, reply, skip, why):
    r, output, _ = run_gate(tmp_path, today, 'schedule', schedule, reply)
    assert r.returncode == 0, r.stderr
    assert f'play-by-play 2026: last used T1, now {why}' in r.stdout.splitlines()
    assert output == f'skip={skip}\n'


def expand(field, top):
    values = set()
    for part in field.split(','):
        if part == '*':
            values.update(range(top))
        elif '-' in part:
            lo, hi = part.split('-')
            values.update(range(int(lo), int(hi) + 1))
        else:
            values.add(int(part))
    return values


def test_no_scheduled_hour_fires_twice():
    seen = {}
    for cron in workflow_crons():
        minute, hour, dom, month, dow = cron.split()
        assert minute == '0' and dom == '*' and month == '*', cron
        for day in expand(dow, 7):
            for h in expand(hour, 24):
                assert (day, h) not in seen, f'{cron} and {seen[(day, h)]} both fire on day {day} at {h}:00'
                seen[(day, h)] = cron


# ---- Wednesday, Thanksgiving-afternoon and Friday windows (#217) ----------------

WED_NIGHT = '0 0-9 * * 4'
THU_DAY = '0 18-23 * * 4'
THU_LATE = '0 0-2 * * 5'
FRI_DAY = '0 18-23 * * 5'
FRI_NIGHT = '0 0-9 * * 6'
UNUSUAL_DAYS = [WED_NIGHT, THU_DAY, THU_LATE, FRI_DAY, FRI_NIGHT]


def test_unusual_day_crons_are_game_day_runs():
    gameday = gate_gameday_set()
    crons = workflow_crons()
    for cron in UNUSUAL_DAYS:
        assert cron in gameday, cron
        assert cron in crons, cron


@pytest.mark.parametrize('schedule, today', [
    (WED_NIGHT, '2026-11-26'),
    (THU_DAY, '2026-11-26'),
    (THU_LATE, '2026-11-27'),
    (FRI_DAY, '2026-12-25'),
    (FRI_NIGHT, '2026-12-26'),
], ids=['WED_NIGHT', 'THU_DAY', 'THU_LATE', 'FRI_DAY', 'FRI_NIGHT'])
@pytest.mark.parametrize('reply, skip, why', [
    (api({2026: 'T1'}), 'true', 'T1 -> no new games, skipping'),
    (api({2026: 'T2'}), 'false', 'T2 -> updating'),
], ids=['unchanged', 'new'])
def test_unusual_day_runs_use_the_gate(tmp_path, schedule, today, reply, skip, why):
    r, output, _ = run_gate(tmp_path, today, 'schedule', schedule, reply)
    assert r.returncode == 0, r.stderr
    assert f'play-by-play 2026: last used T1, now {why}' in r.stdout.splitlines()
    assert output == f'skip={skip}\n'


@pytest.mark.parametrize('schedule', [GAMEDAY, SATURDAY, SUNDAY_EARLY, SAT_DAY, SAT_NIGHT, *UNUSUAL_DAYS])
def test_updated_post_lets_the_run_go_ahead(tmp_path, schedule):
    r, output, _ = run_gate(tmp_path, '2026-10-31', 'schedule', schedule, api({2026: 'T1'}),
                            fz_reply=fz('2026-10-29T23:58:49'), assignments=week(8))
    assert output == 'skip=false\n'
    lines = r.stdout.splitlines()
    assert 'play-by-play 2026: last used T1, now T1 -> no new games' in lines
    assert ('Football Zebras 2026-week-08.json: post modified 2026-10-29T23:58:49Z, saved 2026-10-27T16:19:15Z '
            '-> updating (crews may have changed)') in lines
    assert fz_requests(tmp_path) == [
        'https://www.footballzebras.com/wp-json/wp/v2/posts?slug=week-8-referee-assignments-2026&_fields=modified_gmt']


@pytest.mark.parametrize('schedule', [GAMEDAY, SATURDAY, SUNDAY_EARLY, SAT_DAY, SAT_NIGHT, *UNUSUAL_DAYS])
def test_unchanged_post_still_skips(tmp_path, schedule):
    r, output, _ = run_gate(tmp_path, '2026-10-31', 'schedule', schedule, api({2026: 'T1'}),
                            fz_reply=fz('2026-10-27T16:19:15'), assignments=week(8))
    assert output == 'skip=true\n'
    assert 'play-by-play 2026: last used T1, now T1 -> no new games, skipping' in r.stdout.splitlines()
    assert len(fz_requests(tmp_path)) == 1


def test_only_the_two_latest_files_are_checked(tmp_path):
    files = {**week(7, url=POST.replace('week-8', 'week-7')), **week(8),
             **week(9, url=POST.replace('week-8', 'week-9'))}
    run_gate(tmp_path, '2026-10-31', 'schedule', GAMEDAY, api({2026: 'T1'}),
             fz_reply=fz('2026-10-27T16:19:15'), assignments=files)
    assert [u.split('slug=')[1].split('&')[0] for u in fz_requests(tmp_path)] == [
        'week-8-referee-assignments-2026', 'week-9-referee-assignments-2026']


def test_failed_check_is_not_a_change(tmp_path):
    r, output, _ = run_gate(tmp_path, '2026-10-31', 'schedule', GAMEDAY, api({2026: 'T1'}),
                            fz_reply='fail', assignments=week(8))
    assert output == 'skip=true\n'
    assert ('Could not check Football Zebras for 2026-week-08.json (RuntimeError); not counted as a change'
            in r.stdout.splitlines())


def test_file_without_saved_time_is_not_checked(tmp_path):
    _, output, _ = run_gate(tmp_path, '2026-10-31', 'schedule', GAMEDAY, api({2026: 'T1'}),
                            fz_reply=fz('2026-10-29T23:58:49'), assignments=week(8, modified=None))
    assert output == 'skip=true\n' and fz_requests(tmp_path) == []


@pytest.mark.parametrize('event, schedule, reply', [
    ('schedule', GAMEDAY, api({2026: 'T2'})),        # new play-by-play: going ahead anyway
    ('schedule', WEEKLY, api({2026: 'T1'})),         # not a game-day run
    ('workflow_dispatch', '', api({2026: 'T1'})),
])
def test_no_football_zebras_request_when_the_run_goes_ahead(tmp_path, event, schedule, reply):
    _, output, _ = run_gate(tmp_path, '2026-10-31', event, schedule, reply,
                            fz_reply=fz('2026-10-29T23:58:49'), assignments=week(8))
    assert output == 'skip=false\n' and fz_requests(tmp_path) == []


def test_updated_post_while_season_file_unpublished(tmp_path):
    r, output, _ = run_gate(tmp_path, '2027-09-12', 'schedule', GAMEDAY, api({2026: 'T1'}),
                            fz_reply=fz('2027-09-10T12:00:00'),
                            assignments={'2027-week-01.json': {'source': {'url': POST.replace('2026', '2027'),
                                                                          'modified': '2027-09-08T16:00:00Z'}}})
    assert output == 'skip=false\n'
    assert 'play-by-play 2027: last used T1, now None -> not published yet' in r.stdout.splitlines()


# ---- Schedule check on runs that would skip (#224) ---------------------------------

# The fake clock is 16:00 UTC: on 2027-01-15 (the Friday before a Divisional weekend).
SCHED_DAY = '2027-01-15'
SCHED_COLS = ['game_id', 'season', 'game_type', 'week', 'gameday', 'gametime',
              'away_team', 'away_score', 'home_team', 'home_score']
HOU_KC = ('2026_20_HOU_KC', '2027-01-16', '16:30')       # 21:30Z Saturday, 29.5 h ahead
LA_PHI = ('2026_20_LA_PHI', '2027-01-17', '15:00')       # 20:00Z Sunday, 52 h ahead
BUF_DEN = ('2026_20_BUF_DEN', '2027-01-16', '17:00')     # 22:00Z Saturday, 30 h ahead
LISTED = {'2026_20_HOU_KC': '2027-01-16T21:30Z', '2026_20_LA_PHI': '2027-01-17T20:00Z'}
CSV_T = '2027-01-15T10:00:00Z'


def sched_csv(rows):
    """games.csv text as nflverse writes it: every value a string, missing ones NA."""
    lines = [','.join(SCHED_COLS)]
    for gid, day, time in rows:
        season, wk, away, home = gid.split('_')
        lines.append(','.join([gid, season, 'DIV', str(int(wk)), day, time or 'NA', away, 'NA', home, 'NA']))
    return '\n'.join(lines) + '\n'


def sched_meta(csv_time=CSV_T, parquet_time=CSV_T):
    """The schedules release JSON with the two copies' upload times."""
    return json.dumps({'assets': [{'name': 'games.csv', 'updated_at': csv_time},
                                  {'name': 'games.parquet', 'updated_at': parquet_time}]})


def kickoffs_file(listed):
    return {'games': [{'gameId': gid, 'gameType': 'DIV', 'away': gid.split('_')[2], 'home': gid.split('_')[3],
                       'kickoff': k} for gid, k in listed.items()]}


def sched_requests(tmp_path):
    return [u for u in requests_made(tmp_path) if 'schedules' in u]


def csv_requests(tmp_path):
    return [u for u in requests_made(tmp_path) if 'releases/download/schedules' in u]


def run_sched(tmp_path, rows, listed=LISTED, meta=None, event='schedule', schedule=GAMEDAY, reply=api({2026: 'T1'})):
    return run_gate(tmp_path, SCHED_DAY, event, schedule, reply, kickoffs=kickoffs_file(listed),
                    sched_meta=sched_meta() if meta is None else meta, sched_reply=sched_csv(rows))


# (id, schedule rows, kickoffs.json games, skip, line)
SCHED_CASES = [
    ('added', [HOU_KC, LA_PHI, BUF_DEN], LISTED, 'false',
     'kickoffs: 2026_20_BUF_DEN added, kickoff 2027-01-16T22:00Z -> updating (kickoff list changed)'),
    ('removed', [HOU_KC], LISTED, 'false',
     'kickoffs: 2026_20_LA_PHI removed (was 2027-01-17T20:00Z) -> updating (kickoff list changed)'),
    ('time-changed', [HOU_KC, ('2026_20_LA_PHI', '2027-01-17', '16:25')], LISTED, 'false',
     'kickoffs: 2026_20_LA_PHI kickoff moved from 2027-01-17T20:00Z to 2027-01-17T21:25Z '
     '-> updating (kickoff list changed)'),
    ('nothing-changed', [HOU_KC, LA_PHI], LISTED, 'true', 'kickoffs: no schedule changes'),
    # a playoff game listed earlier without a time (so not in the file), now set for 30 h ahead
    ('newly-timed', [HOU_KC, LA_PHI, BUF_DEN], LISTED, 'false',
     'kickoffs: 2026_20_BUF_DEN added, kickoff 2027-01-16T22:00Z -> updating (kickoff list changed)'),
    # 7.5 days ahead (2027-01-23 04:00Z), not in the file: only drifted into the 8-day window
    ('drifted-in', [HOU_KC, LA_PHI, ('2026_21_BUF_DEN', '2027-01-22', '23:00')], LISTED, 'true',
     'kickoffs: no schedule changes'),
    # kicked off 13 h ago (03:00Z), same time: only drifting out of the window
    ('drifted-out', [('2026_19_GB_CHI', '2027-01-14', '22:00'), HOU_KC, LA_PHI],
     {**LISTED, '2026_19_GB_CHI': '2027-01-15T03:00Z'}, 'true', 'kickoffs: no schedule changes'),
]


@pytest.mark.parametrize('case', SCHED_CASES, ids=[c[0] for c in SCHED_CASES])
def test_schedule_case(tmp_path, case):
    _, rows, listed, skip, line = case
    r, output, _ = run_sched(tmp_path, rows, listed)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert output == f'skip={skip}\n'
    assert line in lines
    why = 'no new games, skipping' if skip == 'true' else 'no new games'
    assert f'play-by-play 2026: last used T1, now T1 -> {why}' in lines


def test_game_without_a_time_is_not_added(tmp_path):
    r, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI, (BUF_DEN[0], BUF_DEN[1], None)])
    assert output == 'skip=true\n'
    assert 'kickoffs: no schedule changes' in r.stdout.splitlines()


def test_failed_schedule_fetch_is_not_a_change(tmp_path):
    r, output, _ = run_gate(tmp_path, SCHED_DAY, 'schedule', GAMEDAY, api({2026: 'T1'}),
                            kickoffs=kickoffs_file(LISTED), sched_meta=sched_meta(), sched_reply='fail')
    assert output == 'skip=true\n'
    lines = r.stdout.splitlines()
    assert 'Could not check the schedule (RuntimeError); not counted as a change' in lines
    assert 'play-by-play 2026: last used T1, now T1 -> no new games, skipping' in lines


def test_missing_kickoffs_json_is_not_a_change(tmp_path):
    r, output, _ = run_gate(tmp_path, SCHED_DAY, 'schedule', GAMEDAY, api({2026: 'T1'}),
                            sched_meta=sched_meta(), sched_reply=sched_csv([HOU_KC, LA_PHI, BUF_DEN]))
    assert output == 'skip=true\n'
    assert 'Could not read kickoffs.json; not counted as a change' in r.stdout.splitlines()
    assert sched_requests(tmp_path) == []


def test_copies_in_step_run_the_check(tmp_path):
    _, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI, BUF_DEN],
                             meta=sched_meta('2027-01-15T10:00:00Z', '2027-01-15T10:02:00Z'))
    assert output == 'skip=false\n'
    assert len(csv_requests(tmp_path)) == 1


def test_copies_out_of_step_skip_the_check(tmp_path):
    r, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI, BUF_DEN],
                             meta=sched_meta('2027-01-15T10:00:00Z', '2027-01-15T11:00:00Z'))
    assert output == 'skip=true\n'
    lines = r.stdout.splitlines()
    assert ('kickoffs: schedule files out of step (csv 2027-01-15T10:00:00Z, parquet 2027-01-15T11:00:00Z); '
            'not counted as a change') in lines
    assert 'play-by-play 2026: last used T1, now T1 -> no new games, skipping' in lines
    assert csv_requests(tmp_path) == []


def test_failed_metadata_request_skips_the_check(tmp_path):
    r, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI, BUF_DEN], meta='fail')
    assert output == 'skip=true\n'
    assert 'Could not check the schedule (RuntimeError); not counted as a change' in r.stdout.splitlines()
    assert len(sched_requests(tmp_path)) == 1 and csv_requests(tmp_path) == []


@pytest.mark.parametrize('event, schedule, reply', [
    ('schedule', GAMEDAY, api({2026: 'T2'})),        # new play-by-play: going ahead anyway
    ('schedule', WEEKLY, api({2026: 'T1'})),         # not a game-day run
    ('workflow_dispatch', '', api({2026: 'T1'})),
])
def test_no_schedule_request_when_the_run_goes_ahead(tmp_path, event, schedule, reply):
    _, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI, BUF_DEN], event=event, schedule=schedule, reply=reply)
    assert output == 'skip=false\n' and sched_requests(tmp_path) == []


def test_unchanged_schedule_check_is_quick(tmp_path):
    import time
    start = time.monotonic()
    _, output, _ = run_sched(tmp_path, [HOU_KC, LA_PHI])
    assert output == 'skip=true\n'
    assert time.monotonic() - start < 20
