"""The one week Assignments & Projections shows (#157): weeks.assignments_week() on fake
schedules, when the crew data last changed, and last week's results."""

import json

import pandas as pd

import previews
from weeks import assignments_week, crews_changed_at

NAN = float('nan')


def sched(*games):
    """(game_id, week, gameday, result[, game_type])"""
    return pd.DataFrame([{'game_id': g[0], 'season': 2026, 'week': g[1], 'gameday': g[2], 'result': g[3],
                          'game_type': g[4] if len(g) > 4 else 'REG'} for g in games])


def week17(thu=NAN, sat=NAN, sun=NAN, mon=NAN):
    return [('thu17', 17, '2026-12-31', thu), ('sat17', 17, '2027-01-02', sat),
            ('sun17', 17, '2027-01-03', sun), ('mon17', 17, '2027-01-04', mon)]


WEEK18 = [('a18', 18, '2027-01-10', NAN), ('b18', 18, '2027-01-10', NAN)]
CREW17 = {'thu17', 'sat17', 'sun17', 'mon17'}


def choose(games, today, crewed):
    r = assignments_week(sched(*games), 2026, today, crewed)
    return r['state'], r['week'], sorted(r['open']), r['lastWeek']


def test_midweek_shows_the_whole_current_week():
    assert choose(week17() + WEEK18, '2026-12-30', CREW17) == ('assignments', 17, sorted(CREW17), None)


def test_after_thursday_and_saturday_only_the_open_games():
    assert choose(week17(thu=3) + WEEK18, '2027-01-01', CREW17)[2] == ['mon17', 'sat17', 'sun17']
    assert choose(week17(thu=3, sat=7) + WEEK18, '2027-01-03', CREW17)[2] == ['mon17', 'sun17']


def test_thursday_before_its_result_is_in():
    assert 'thu17' in choose(week17() + WEEK18, '2026-12-31', CREW17)[2]


def test_monday_night_stays_even_when_the_next_crews_have_posted():
    games = week17(3, 7, 1) + WEEK18
    assert choose(games, '2027-01-04', CREW17) == ('assignments', 17, ['mon17'], None)
    assert choose(games, '2027-01-04', CREW17 | {'a18', 'b18'}) == ('assignments', 17, ['mon17'], None)


def test_tuesday_before_and_after_the_post():
    games = week17(3, 7, 1, 4) + WEEK18
    assert choose(games, '2027-01-05', CREW17) == ('before-crews-post', 18, [], 17)
    assert choose(games, '2027-01-05', CREW17 | {'a18'}) == ('assignments', 18, ['a18', 'b18'], None)


def test_monday_night_over_but_not_in_the_data_yet():
    assert choose(week17(3, 7, 1) + WEEK18, '2027-01-05', CREW17) == ('before-crews-post', 18, [], 17)


def test_last_week_then_season_over_and_playoff_games_are_ignored():
    done = [('a18', 18, '2027-01-10', 3), ('b18', 18, '2027-01-10', NAN)]
    wild = [('wc', 19, '2027-01-16', NAN, 'WC')]
    assert choose(week17(3, 7, 1, 4) + done + wild, '2027-01-10', {'a18', 'b18'}) == ('assignments', 18, ['b18'], None)
    assert choose(week17(3, 7, 1, 4) + done + wild, '2027-01-11', {'a18', 'b18'}) == ('season-over', 18, [], 18)


def test_before_week_1_there_are_no_earlier_results():
    assert choose([('a1', 1, '2026-09-09', NAN)], '2026-09-01', set()) == ('before-crews-post', 1, [], None)


def test_a_postponed_game_does_not_hold_the_page_on_its_old_week():
    games = [('late16', 16, '2027-01-12', NAN)] + week17(thu=3)
    assert choose(games, '2027-01-01', CREW17 | {'late16'})[:2] == ('assignments', 17)


# ---- when the crews last changed ---------------------------------------------------------

def test_crews_changed_at():
    crew, none = [{'referee': 'Brad Allen'}], [{'referee': None}]
    assert crews_changed_at({'crewsChangedAt': 'A', 'fetchedAt': 'B', 'games': crew}) == 'A'
    assert crews_changed_at({'fetchedAt': 'B', 'games': crew}) == 'B'         # a file from before #157
    assert crews_changed_at({'fetchedAt': 'B', 'games': none}) is None        # only looked for, never found
    assert crews_changed_at(None) is None


# ---- last week's results ----------------------------------------------------------------

def test_week_results(tmp_path):
    def game(gid, away, home):
        return {'game_id': gid, 'season': 2026, 'week': 17, 'game_type': 'REG', 'away_team': away, 'home_team': home,
                'gameday': '2027-01-03', 'gametime': '13:00'}
    pen = [('g1', 'KC'), ('g1', 'LV'), ('g2', 'NE'), ('g2', 'NE'), ('g2', 'MIA')]
    teams = {'g1': ('KC', 'LV'), 'g2': ('NE', 'MIA')}
    data = {
        'schedules': pd.DataFrame([game('g1', 'KC', 'LV'), game('g2', 'NE', 'MIA'), game('g3', 'GB', 'CHI')]),
        'penalties': pd.DataFrame([{'game_id': g, 'season_type': 'REG', 'penalty_team': t, 'away_team': teams[g][0],
                                    'home_team': teams[g][1], 'penalty_type': 'False Start', 'qtr': 1} for g, t in pen]),
        'games_played': pd.DataFrame({'game_id': ['g1', 'g2']}),
        'officials': pd.DataFrame([{'game_id': 'g1', 'position': 'Referee', 'name': 'Brad Allen'}]),
    }
    live = tmp_path / 'scorecard' / 'live'
    live.mkdir(parents=True)
    (live / '2026-week-17.json').write_text(json.dumps({
        'g1': {'total': 12.1, 'range': [8, 17], 'crewKnown': True},
        'g2': {'total': 13.0, 'range': [9, 18], 'crewKnown': False}}))
    assigned = {'games': [{'game_id': 'g2', 'referee': 'Land Clark'}]}
    rows = previews.week_results(data, 2026, 17, assigned, {}, lambda n: n.lower().replace(' ', '-'),
                                 lambda a: {'name': a}, tmp_path)
    got = [(r['gameId'], (r['crew'] or {}).get('name'), r['flags'], r['projected']) for r in rows]
    assert got == [('g2', 'Land Clark', 3, None),       # most flags first; its projection had no crew
                   ('g1', 'Brad Allen', 2, 12.1),
                   ('g3', None, None, None)]            # not in yet: no count, last
