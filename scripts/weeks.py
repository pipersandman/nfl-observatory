"""Shared windows and their labels (#116).

One place defines the windows every number uses, and builds their labels from the
data, so no script or page hard-codes a year, window or value:

- regular season:        regular_season()
- last completed week:   completed_week() (plus the partial week, if one is in progress)
- same-weeks comparison: compare_week() (through the partial week when one is in progress, #118)
- prior seasons:         prior_seasons() (every season in the data before the current one)
- last N seasons:        last_n()
- career:                career_window() (= the prior seasons; seasons before this one)
- labels:                span_label() "2015–25", weeks_label() "Weeks 1–7",
                         through_label() "2025 through Week 7", short_through() "2025 Wk 1–7",
                         button_through() "2025 thru Wk 7"
- the block the pages read: windows_block() → season_comparison.json → windows
- the one week the assignments show, and its state: assignments_week() (#157)
"""

import pandas as pd

HISTORICAL_START = 2015   # first season nflverse publishes all seven officials per game

# The fade comparison (flags early in a season vs late): the first and last weeks
# compared. LATE_WEEKS runs to the last regular-season week.
EARLY_WEEKS = (1, 4)
LATE_WEEKS_FROM = 15


def completed_week(schedules, games_played, season):
    """Last regular-season week in which every scheduled game has been played, plus the
    games already played in later (unfinished) weeks: (week, {'week': n, 'games': k} or None)."""
    sched = schedules[(schedules['season'] == season) & (schedules['game_type'] == 'REG')]
    played = set(games_played['game_id'])
    done = 0
    for wk in sorted(sched['week'].unique()):
        if set(sched.loc[sched['week'] == wk, 'game_id']) <= played:
            done = int(wk)
        else:
            break
    extra = sched[(sched['week'] > done) & sched['game_id'].isin(played)]
    partial = {'week': int(extra['week'].min()), 'games': int(len(extra))} if len(extra) else None
    return done, partial


def compare_week(through_week, played_weeks):
    """The last week a same-weeks comparison covers: the last completed week, or the
    latest week with a game already played if a week is in progress (#118). The same
    rule crew chiefs and teams use with their own games."""
    latest = max((int(w) for w in played_weeks), default=0)
    return max(int(through_week), latest)


def through_text(through_week, partial):
    """'through Week 7', or 'through Week 7 plus 1 game from Week 8' while a week is in progress
    ('after 1 game of Week 1' before any week is complete)."""
    games = f"{partial['games']} game{'' if partial['games'] == 1 else 's'}" if partial else ''
    if not through_week:
        return f"after {games} of Week {partial['week']}" if partial else "so far"
    base = f"through Week {through_week}"
    return f"{base} plus {games} from Week {partial['week']}" if partial else base


# ---- the assignments week (#157) and playoff round (#190) ---------------------------

# nflverse game_type -> the round's file name and the name the pages show, in order
ROUNDS = {
    'WC': {'slug': 'wild-card', 'name': 'Wild Card Round'},
    'DIV': {'slug': 'divisional', 'name': 'Divisional Round'},
    'CON': {'slug': 'conference', 'name': 'Conference Championships'},
    'SB': {'slug': 'super-bowl', 'name': 'Super Bowl'},
}


FIRST_SUPER_BOWL_SEASON = 1966


def super_bowl_name(season):
    """'Super Bowl LXI' for the 2026 season. The 50th was written in digits."""
    n = left = int(season) - FIRST_SUPER_BOWL_SEASON + 1
    roman = ''
    for value, letters in ((100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'), (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I')):
        roman += letters * (left // value)
        left %= value
    return f"Super Bowl {'50' if n == 50 else roman}"


def round_block(game_type, season):
    """The previews files' "round": {'key': 'WC', 'slug', 'name'}, with the Super Bowl's number."""
    block = {'key': game_type, **ROUNDS[game_type]}
    return {**block, 'name': super_bowl_name(season)} if game_type == 'SB' else block


def file_stem(season, week, game_type='REG'):
    """'2026-week-17', or '2026-wild-card' for a playoff round."""
    return f"{season}-{ROUNDS[game_type]['slug']}" if game_type in ROUNDS else f'{season}-week-{int(week):02d}'


def _next_round(playoffs):
    """The round after the last one listed: 'WC' before any is, None after the Super Bowl.
    nflverse lists a round's games only once its teams are known."""
    keys = list(ROUNDS)
    listed = [keys.index(t) for t in playoffs['game_type'].unique()]
    i = max(listed) + 1 if listed else 0
    return keys[i] if i < len(keys) else None


def assignments_week(schedule, season, today_et, crewed):
    """The one week Assignments & Projections shows, and its state.

    schedule: schedule rows; the season's regular-season and playoff games. today_et: the
    US Eastern date, 'YYYY-MM-DD' (a Monday-night game stays open all evening).
    crewed: the game ids with a crew chief assigned.

    A game is open while it has no result and isn't from an earlier day. Returns
    {'state', 'week', 'round', 'open', 'lastWeek'}:
      'assignments'        the current week has open games with a crew; else the next week
                           does (its crews have posted). 'open' lists that week's open games
      'before-crews-post'  neither does: 'week' is the one whose crews are awaited
      'season-over'        the Super Bowl is over: 'week' is the last regular-season week
    'round' is None, or the playoff round's game type ('WC', 'DIV', 'CON', 'SB'; #190). After
    Week 18, and between rounds, the next round is awaited even before nflverse lists it.
    'lastWeek' is the week whose results to show when there are no assignments, or None
    (before Week 1, and from the Divisional Round on: playoff results aren't published).
    The current week is the one with the earliest open game, so a game
    moved to a later date doesn't hold the page on its old week."""
    reg = schedule[(schedule['season'] == season) & (schedule['game_type'] == 'REG')]
    if reg.empty:
        return {'state': 'season-over', 'week': None, 'round': None, 'open': [], 'lastWeek': None}
    last = int(reg['week'].max())
    playoffs = schedule[(schedule['season'] == season) & schedule['game_type'].isin(ROUNDS)]
    games = pd.concat([reg, playoffs]) if len(playoffs) else reg
    open_games = games[games['result'].isna() & (games['gameday'].astype(str) >= str(today_et))]
    if open_games.empty:
        nxt = _next_round(playoffs)
        if nxt is None:
            return {'state': 'season-over', 'week': last, 'round': None, 'open': [], 'lastWeek': last}
        return {'state': 'before-crews-post', 'week': last + 1 + list(ROUNDS).index(nxt), 'round': nxt,
                'open': [], 'lastWeek': last if nxt == 'WC' else None}
    kind = {int(w): t if t in ROUNDS else None for w, t in zip(games['week'], games['game_type'])}
    first_day = open_games.assign(day=open_games['gameday'].astype(str)).groupby('week')['day'].min()
    order = [int(w) for w, _ in sorted(first_day.items(), key=lambda x: (x[1], x[0]))]
    for week in order[:2]:
        ids = list(open_games.loc[open_games['week'] == week, 'game_id'])
        if set(ids) & set(crewed):
            return {'state': 'assignments', 'week': week, 'round': kind[week], 'open': ids, 'lastWeek': None}
    if kind[order[0]] not in (None, 'WC'):
        return {'state': 'before-crews-post', 'week': order[0], 'round': kind[order[0]], 'open': [], 'lastWeek': None}
    earlier = [int(w) for w in reg['week'].unique() if w < order[0]]
    return {'state': 'before-crews-post', 'week': order[0], 'round': kind[order[0]], 'open': [],
            'lastWeek': max(earlier) if earlier else None}


def crews_changed_at(assignments):
    """When a week's crews last changed (the page's dateModified), or None with no crews.
    fetch_assignments.py keeps crewsChangedAt; a file written before that has the fetch
    that found its crews."""
    a = assignments or {}
    if a.get('crewsChangedAt'):
        return a['crewsChangedAt']
    return a.get('fetchedAt') if any(g.get('referee') for g in a.get('games', [])) else None


# ---- windows ---------------------------------------------------------------------

def regular_season(df, column='season_type'):
    """Regular-season rows only. Play and game tables use season_type; schedules use
    game_type. A table without the column is returned as it is."""
    return df[df[column] == 'REG'] if column in df else df


def prior_seasons(seasons, season):
    """Every season in `seasons` before `season`, oldest first."""
    return sorted(int(s) for s in seasons if int(s) < int(season))


def last_n(prior, n=3):
    """The last n of the prior seasons (fewer if the data has fewer)."""
    return list(prior)[-n:]


def career_window(seasons, season):
    """Career = every season before the current one: (first, last), or None."""
    prior = prior_seasons(seasons, season)
    return (prior[0], prior[-1]) if prior else None


# ---- labels ----------------------------------------------------------------------

def span_label(seasons):
    """'2015–25' for a range, '2025' for one season."""
    s = sorted(int(x) for x in seasons)
    if not s:
        return ''
    return f"{s[0]}" if s[0] == s[-1] else f"{s[0]}–{str(s[-1])[2:]}"


def weeks_label(last, first=1):
    """'Weeks 1–7', or 'Week 1' when the window is one week."""
    return f"Week {first}" if first == last else f"Weeks {first}–{last}"


def through_label(season, week):
    """'2025 through Week 7'."""
    return f"{season} through Week {week}"


def short_through(season, week, first=1):
    """'2025 Wk 1–7'."""
    return f"{season} Wk {first}–{week}"


def button_through(season, week):
    """'2025 thru Wk 7'."""
    return f"{season} thru Wk {week}"


def baseline_button(key, seasons, week=None):
    """The comparison toggle's button text: '2025 thru Wk 7', 'All of 2025',
    'Last 3 seasons', 'All seasons'."""
    if key == 'sameWeeks':
        return button_through(seasons[0], week)
    if key == 'lastSeason':
        return f"All of {seasons[0]}"
    if key == 'last3':
        return f"Last {len(seasons)} seasons"
    return "All seasons"


def since_label(first):
    """'Since 2015'."""
    return f"Since {first}"


def fade_windows(last_week):
    """The fade comparison's two windows, with labels, for the text and its filter."""
    early, late = EARLY_WEEKS, (LATE_WEEKS_FROM, int(last_week))
    return {'early': {'from': early[0], 'to': early[1], 'label': weeks_label(early[1], early[0])},
            'late': {'from': late[0], 'to': late[1], 'label': weeks_label(late[1], late[0])}}


def windows_block(seasons, season, through_week, partial, same_week=None):
    """Every window the pages name, with its label. Written to
    season_comparison.json → windows; app.js and build_static.py read it.
    same_week: the same-weeks comparison's last week (compare_week()); defaults to through_week."""
    prior = prior_seasons(seasons, season)
    previous = int(season) - 1
    car = career_window(seasons, season)
    l3 = last_n(prior)
    sw = int(same_week) if same_week is not None else int(through_week)
    return {
        'season': int(season),
        'previous': previous,
        'dataStart': int(min(seasons)) if len(seasons) else HISTORICAL_START,
        'throughWeek': int(through_week),
        'partialWeek': partial,
        'weeksLabel': weeks_label(through_week) if through_week else '',
        'sameWeeks': {'label': through_label(previous, sw), 'short': short_through(previous, sw),
                      'button': button_through(previous, sw)} if sw else None,
        'prior': {'seasons': [prior[0], prior[-1]], 'label': span_label(prior)} if prior else None,
        'last3': {'seasons': [l3[0], l3[-1]], 'count': len(l3), 'label': span_label(l3)} if l3 else None,
        'career': {'seasons': list(car), 'label': span_label(car)} if car else None,
    }
