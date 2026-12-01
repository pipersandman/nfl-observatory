"""
Shared ranks: one rule for every rank on the site (#123, conflict C27).
=======================================================================
- Rank on the unrounded value: rounding is for display only.
- Ties share the higher rank and the next rank is skipped (pandas
  `method='min'`): 7.55, 7.55, 7.36 -> 1, 1, 3.
- `tied` is true only when another entry in the same group has exactly the
  same value. Values equal at two decimals but different unrounded are not tied.
- `groups` ranks each group separately (for example one ranking per season).
"""

import pandas as pd


def shared_rank(values, ascending=False, groups=None) -> pd.DataFrame:
    """Rank `values` (highest first unless `ascending`), with ties shared.

    Returns a DataFrame on the same index as `values` with an integer `rank`
    and a boolean `tied`. Values must be numbers (no missing values)."""
    v = values.astype(float) if isinstance(values, pd.Series) else pd.Series(values, dtype=float)
    if groups is None:
        g = pd.Series(0, index=v.index)
    elif isinstance(groups, pd.Series):
        g = groups
    else:
        g = pd.Series(list(groups), index=v.index)
    rank = v.groupby(g).rank(ascending=ascending, method='min').astype(int)
    tied = pd.DataFrame({'g': g, 'v': v}).duplicated(['g', 'v'], keep=False)
    return pd.DataFrame({'rank': rank, 'tied': tied.astype(bool)}, index=v.index)
