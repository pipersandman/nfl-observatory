"""The scorecard saves only projections shown with a crew (#157)."""

import copy
import json
from datetime import datetime

import pytest

import scorecard
from jsonsafe import PendingWrites

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=scorecard.ET)
MODEL = {'leagueAveragePerGame': 13.4, 'version': 'v1.0'}


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def game(gid, crew, day='2027-01-10', total=13.0):
    return {'gameId': gid, 'season': 2026, 'week': 18, 'gameday': day, 'gametime': '13:00',
            'awayTeam': {'abbr': 'DAL'}, 'homeTeam': {'abbr': 'WAS'}, 'crew': crew and {'name': crew},
            'projection': {'total': total, 'home': 6.5, 'away': 6.5, 'range': [9, 18], 'byQuarter': []}, 'byType': []}


def old(gid, week=17, day='2027-01-03', crew='Brad Allen', source='live'):
    """A record as written before #157."""
    return {'gameId': gid, 'season': 2026, 'week': week, 'gameday': day, 'gametime': '13:00', 'total': 11.5,
            'range': [7, 16], 'crew': crew, 'crewKnown': bool(crew), 'source': source, 'frozenAt': 'then'}


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(scorecard, 'datetime', Clock)
    live = tmp_path / 'data' / 'scorecard' / 'live'
    live.mkdir(parents=True)

    def go(games, files=None):
        for week, recs in (files or {}).items():
            (live / f'2026-week-{week}.json').write_text(json.dumps(recs))
        pending = PendingWrites('test')
        weeks = [{'season': 2026, 'week': 18, 'games': games, 'model': MODEL}] if games else []
        scorecard.freeze(weeks, tmp_path / 'data', tmp_path, pending)
        pending.commit()
        return {f.stem[-2:]: json.loads(f.read_text()) for f in live.glob('*.json')}
    go.project = tmp_path
    return go


def test_only_games_with_a_crew_are_saved(run):
    out = run([game('a', 'Brad Allen'), game('b', None)])
    assert list(out['18']) == ['a'] and out['18']['a']['shownWithCrew'] is True


def test_upcoming_records_no_longer_shown_are_removed(run):
    before = {'18': {'a': old('a', 18, '2027-01-10', None), 'b': old('b', 18, '2027-01-10', 'Land Clark')}}
    assert run([], before)['18'] == {}                                       # no week shown: none stay
    assert list(run([game('b', 'Land Clark')], before)['18']) == ['b']       # b's crew stays, a has none


def test_a_changed_crew_gets_the_new_projection(run):
    out = run([game('a', 'Alan Eck', total=14.2)], {'18': {'a': old('a', 18, '2027-01-10')}})
    assert (out['18']['a']['crew'], out['18']['a']['total']) == ('Alan Eck', 14.2)


def test_played_records_keep_every_field_and_gain_only_the_flag(run):
    before = {'17': {'a': old('a'), 'b': old('b', crew=None), 'c': {**old('c', source='live-post'), 'gameday': None}}}
    out = run([], copy.deepcopy(before))['17']
    for gid, flag in (('a', True), ('b', False), ('c', True)):
        assert out[gid] == {**before['17'][gid], 'shownWithCrew': flag}


def test_a_kicked_off_game_is_never_rewritten(run):
    out = run([game('a', 'Alan Eck', day='2027-01-03', total=20.0)], {'18': {'a': old('a', 18, '2027-01-03')}})
    assert (out['18']['a']['crew'], out['18']['a']['total'], out['18']['a']['frozenAt']) == ('Brad Allen', 11.5, 'then')


def test_a_social_post_without_a_crew_is_not_imported(run):
    snaps = run.project / 'social' / 'snapshots'
    snaps.mkdir(parents=True)
    (snaps / '2026-week-18.json').write_text(json.dumps({
        '2026_18_DAL_WAS': {'total': 12, 'range': [8, 17], 'crew': 'Brad Allen'},
        '2026_18_KC_LV': {'total': 12, 'range': [8, 17], 'crew': None}}))
    assert list(run([])['18']) == ['2026_18_DAL_WAS']
