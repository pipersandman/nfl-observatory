"""Shared ranks (scripts/ranks.py, #123): one tie rule for every rank."""

import pandas as pd

from ranks import shared_rank


def test_tie_shares_the_higher_rank_and_skips_the_next():
    r = shared_rank([7.55, 7.36, 7.55, 9.3])
    assert list(r['rank']) == [2, 4, 2, 1]


def test_tied_only_for_tied_entries():
    r = shared_rank([7.55, 7.36, 7.55, 9.3])
    assert list(r['tied']) == [True, False, True, False]


def test_equal_at_two_decimals_but_different_unrounded_is_not_tied():
    # 5.7021 and 5.6959 both show as 5.70; the unrounded value decides
    r = shared_rank([5.6959, 5.7021])
    assert list(r['rank']) == [2, 1]
    assert list(r['tied']) == [False, False]


def test_exact_fractions_tie():
    # 83 flags in 11 games for two teams: the same float, so tied
    r = shared_rank([83 / 11, 83 / 11, 81 / 11])
    assert list(r['rank']) == [1, 1, 3]
    assert list(r['tied']) == [True, True, False]


def test_ranks_per_group_stay_separate():
    values = pd.Series([7.0, 6.0, 6.0, 7.0, 5.0], index=list('abcde'))
    seasons = pd.Series([2025, 2025, 2025, 2026, 2026], index=list('abcde'))
    r = shared_rank(values, groups=seasons)
    assert r['rank'].to_dict() == {'a': 1, 'b': 2, 'c': 2, 'd': 1, 'e': 2}
    # a (2025) and d (2026) share a value but sit in different seasons: not tied
    assert r['tied'].to_dict() == {'a': False, 'b': True, 'c': True, 'd': False, 'e': False}


def test_ascending_and_index_kept():
    r = shared_rank(pd.Series([3.0, 1.0, 2.0], index=['x', 'y', 'z']), ascending=True)
    assert r['rank'].to_dict() == {'x': 3, 'y': 1, 'z': 2}
    assert r['rank'].dtype.kind == 'i'


def test_empty():
    r = shared_rank(pd.Series([], dtype=float))
    assert len(r) == 0
