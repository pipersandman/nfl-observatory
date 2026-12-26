"""Gameday worker request helpers (#204): previewKey() and liveRequest() in worker/gameday/parse.js,
run through Node via tests/gameday_worker_run.mjs. No network."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which('node')
NOV = '2026-11-28T12:00:00Z'      # in season: the current season is 2026
JAN = '2027-01-10T12:00:00Z'      # January: still the 2026 season
WEEK_ERROR = 'week must be a whole number from 1 to 18'


@pytest.fixture(scope='module')
def run(tmp_path_factory):
    if not NODE:
        pytest.skip('node not found (install Node LTS; scripts/check.py needs it too)')
    tmp = tmp_path_factory.mktemp('worker')
    # a .mjs copy, so Node loads it as a module without a package.json
    shutil.copy(ROOT / 'worker' / 'gameday' / 'parse.js', tmp / 'parse.mjs')

    def go(cases):
        path = tmp / 'cases.json'
        path.write_text(json.dumps(cases), encoding='utf-8')
        r = subprocess.run([NODE, str(ROOT / 'tests' / 'gameday_worker_run.mjs'), str(tmp / 'parse.mjs'), str(path)],
                           capture_output=True, text=True, encoding='utf-8')
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)
    return go


def req(run, query, now=NOV):
    return run([{'liveRequest': query, 'now': now}])[0]


@pytest.mark.parametrize('away, home, key', [('WSH', 'LAR', 'WAS@LA'), ('ARZ', 'KC', 'ARI@KC'),
                                             ('KC', 'ARZ', 'KC@ARI'), ('GB', 'DET', 'GB@DET')])
def test_preview_key_uses_our_team_codes(run, away, home, key):
    """One team-code map: the codes the worker's old map handled (WSH, LAR), plus ARZ from #207."""
    assert run([{'previewKey': {'away': away, 'home': home}}])[0] == key


def test_no_week_is_the_plain_live(run):
    assert req(run, '') == {'week': None}
    assert req(run, 'foo=1') == {'week': None}


def test_week_request(run):
    assert req(run, 'week=11') == {
        'week': 11, 'season': 2026,
        'scoreboardQuery': '?seasontype=2&week=11&dates=2026',
        'cachePath': '/live?week=11&season=2026'}


@pytest.mark.parametrize('week', ['1', '18'])
def test_week_bounds_accepted(run, week):
    assert req(run, f'week={week}')['week'] == int(week)


def test_default_season_in_january_is_the_year_before(run):
    r = req(run, 'week=18', JAN)
    assert (r['season'], r['scoreboardQuery']) == (2026, '?seasontype=2&week=18&dates=2026')


def test_current_season_given_explicitly_is_accepted(run):
    assert req(run, 'week=11&season=2026') == req(run, 'week=11')
    assert req(run, 'week=18&season=2026', JAN)['season'] == 2026


@pytest.mark.parametrize('season, now', [('2025', NOV), ('2027', NOV), ('2027', JAN), ('2025', JAN),
                                         ('26', NOV), ('abcd', NOV), ('', NOV)])
def test_any_other_season_is_rejected(run, season, now):
    """Only the current season is served for now (Ty, 2026-11-28)."""
    assert req(run, f'week=11&season={season}', now) == {'error': 'only the current season (2026) is available'}


def test_season_without_week_is_rejected(run):
    assert 'error' in req(run, 'season=2026')


@pytest.mark.parametrize('week', ['0', '19', '1.5', '11abc', '-1', '', ' 11', '+11'])
def test_bad_week_is_rejected(run, week):
    assert req(run, f'week={week}') == {'error': WEEK_ERROR}
