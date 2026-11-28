"""Gameday parser (#207): ESPN's team codes, the penalty object, fouls with no yard figure
and reversed plays. Runs worker/gameday/parse.js through Node on tests/fixtures/gameday_plays.json."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which('node')


@pytest.fixture(scope='module')
def parsed(tmp_path_factory):
    if not NODE:
        pytest.skip('node not found (install Node LTS; scripts/check.py needs it too)')
    tmp = tmp_path_factory.mktemp('parse')
    # a .mjs copy, so Node loads it as a module without a package.json
    shutil.copy(ROOT / 'worker' / 'gameday' / 'parse.js', tmp / 'parse.mjs')
    r = subprocess.run([NODE, str(ROOT / 'tests' / 'gameday_parse_run.mjs'), str(tmp / 'parse.mjs'),
                        str(ROOT / 'tests' / 'fixtures' / 'gameday_plays.json')],
                       capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def only(flags):
    assert len(flags) == 1, flags
    return flags[0]


@pytest.mark.parametrize('play, ours', [('arz_yard_figure', 'ARI'), ('code_blt', 'BAL'),
                                        ('code_clv', 'CLE'), ('code_hst', 'HOU')])
def test_play_text_codes_map_to_ours(parsed, play, ours):
    """2026 Week 1: the play text codes Arizona, Baltimore, Cleveland and Houston as ARZ, BLT, CLV, HST."""
    assert only(parsed['plays'][play])['team'] == ours


def test_foul_with_no_yard_figure_comes_from_the_object(parsed):
    f = only(parsed['plays']['kickoff_out_of_bounds'])
    assert f == {'team': 'ARI', 'player': 'C.Ryland', 'type': 'Kickoff Out of Bounds', 'yards': 0,
                 'status': 'accepted', 'noPlay': False}


def test_reversed_play_counts_only_the_ruling_that_stood(parsed):
    f = only(parsed['plays']['reversed_no_object'])
    assert (f['team'], f['type'], f['status'], f['yards']) == ('KC', 'Illegal Block Above the Waist', 'declined', 0)
    f = only(parsed['plays']['reversed_with_object'])
    assert (f['team'], f['type'], f['status'], f['yards'], f['noPlay']) == ('GB', 'Defensive Holding', 'accepted', 1, True)


def test_yard_figure_and_object_keep_the_text_result(parsed):
    """Type and status from the object; yards from the text (5, as the box score; the object says 6)."""
    assert only(parsed['plays']['object_yards_differ']) == {
        'team': 'CAR', 'player': 'M.Freeling', 'type': 'False Start', 'yards': 5, 'status': 'accepted', 'noPlay': True}


def test_play_with_no_object_parses_from_text(parsed):
    assert parsed['plays']['no_object'] == [
        {'team': 'CHI', 'player': 'T.Edwards', 'type': 'Defensive Holding', 'yards': 5, 'status': 'accepted', 'noPlay': True},
        {'team': 'NE', 'player': 'M.Judon', 'type': 'Roughing the Passer', 'yards': 0, 'status': 'declined', 'noPlay': True},
    ]


def test_offsetting_object_keeps_the_text_flags(parsed):
    flags = parsed['plays']['offsetting_object']
    assert [(f['team'], f['type'], f['status'], f['yards']) for f in flags] == [
        ('LAC', 'Offensive Holding', 'offsetting', 0), ('KC', 'Illegal Contact', 'offsetting', 0)]


def test_no_team_named_makes_no_flag(parsed):
    """Neither the text nor the object names the team: no flag (the box score still counts it)."""
    assert parsed['plays']['no_team_named'] == []


def test_game_flags_use_the_play_parser(parsed):
    per_play = [f for flags in parsed['plays'].values() for f in flags]
    keep = ('team', 'player', 'type', 'yards', 'status', 'noPlay')
    assert [{k: f[k] for k in keep} for f in parsed['game']] == per_play
