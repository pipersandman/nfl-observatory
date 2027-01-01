"""The words on Assignments & Projections, by state (#157). Ty approved this text.

build_static.py uses these for /assignments/ and the home page source; app.js draws the
home section with the same wording (tests/test_assignments_page.py compares the two).

States come from previews/latest.json (weeks.assignments_week): 'assignments',
'before-crews-post' and 'season-over'. "assignments" has two texts: every game still to
play has a referee, or some don't yet.

Standard library only.
"""

from datetime import date

MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')

SMALL_SAMPLE_GAMES = 8      # below this a per-game rate is labeled (plan decision D13); app.js has the same

SUBTITLE = 'Who is refereeing each game this week, then projected flags for games with a referee assigned.'

# Playoff rounds (#190): the same table, no projections
ROUND_SUBTITLE = 'Who is refereeing each playoff game.'
ROUND_NOTE = ("Flags per game are from each referee's {season} regular-season games. "
              'Projections cover regular-season games only.')


def period(latest: dict) -> str:
    """'Week 18', or the playoff round's name: 'Wild Card Round', 'Super Bowl LXI'."""
    return latest['round']['name'] if latest.get('round') else f"Week {latest['week']}"


def round_title(latest: dict) -> str:
    """The home section's heading in the playoffs: 'NFL Referee Assignments: Wild Card Round',
    or 'Super Bowl LXI Referee Assignment'."""
    if latest['round']['key'] == 'SB':
        return f'{period(latest)} Referee Assignment'
    return f'NFL Referee Assignments: {period(latest)}'


def round_phrase(latest: dict) -> str:
    """In sentences: 'Wild Card Round referee assignments', 'Super Bowl LXI referee assignment'."""
    return f"{period(latest)} referee assignment{'' if latest['round']['key'] == 'SB' else 's'}"


def nickname(team: dict) -> str:
    """'Eagles' from 'Philadelphia Eagles' (the team's abbreviation if it has no name)."""
    return (team.get('name') or team.get('abbr') or '').split(' ')[-1]


def matchup(game: dict) -> str:
    return f"{nickname(game['awayTeam'])} at {nickname(game['homeTeam'])}"


def full_matchup(game: dict) -> str:
    """'Buffalo Bills at Miami Dolphins'; 'vs.' at a neutral site in the playoffs (the
    Super Bowl; only playoff rounds carry neutralSite here)."""
    return f"{game['awayTeam']['name']} {'vs.' if game.get('neutralSite') else 'at'} {game['homeTeam']['name']}"


def kickoff(game: dict) -> str:
    """'Sun · Jan 3 · 1:00 PM ET', as the app writes it."""
    parts = []
    try:
        d = date.fromisoformat(str(game.get('gameday')))
        parts += [DAYS[d.weekday()], f'{MONTHS[d.month - 1]} {d.day}']
    except ValueError:
        pass
    if game.get('gametime'):
        h, m = (int(x) for x in game['gametime'].split(':')[:2])
        parts.append(f"{(h + 11) % 12 + 1}:{m:02d} {'PM' if h >= 12 else 'AM'} ET")
    return ' · '.join(parts)


def games_text(games: int) -> str:
    """'15 games', with "small sample" below 8 games (D13)."""
    return f"{games} game{'' if games == 1 else 's'}{', small sample' if games < SMALL_SAMPLE_GAMES else ''}"


def waiting_line(week: int) -> str:
    return f'Week {week} referee assignments usually post on Tuesday. Check back then.'


def round_summary(latest: dict, counts: dict) -> str:
    """'6 of 6 Wild Card Round games still to play have a referee assigned.'"""
    if latest['round']['key'] == 'SB':
        return f'{period(latest)} has a referee assigned.'
    name = period(latest).removesuffix('s')      # "Conference Championship games"
    return (f"{counts['assigned']} of {counts['games']} {name} game{'' if counts['games'] == 1 else 's'} still to play "
            f"{'has' if counts['assigned'] == 1 else 'have'} a referee assigned.")


def round_waiting_line(latest: dict) -> str:
    one = latest['round']['key'] == 'SB'
    return f"{round_phrase(latest)} {'isn' if one else 'aren'}'t posted yet. Check back soon."


def not_assigned_line(n: int) -> str:
    return '' if not n else f"{n} game{' doesn' if n == 1 else 's don'}'t have a referee assigned yet."


SEASON_OVER = 'The regular season is over.'


def results_heading(week: int) -> str:
    return f'Week {week} results: flags by game'


def with_state(latest: dict, preview: dict | None) -> tuple[dict, dict | None]:
    """latest.json and its week file, as written since #157. A latest.json from before that
    has no state (the live site keeps it if the previews step fails): only its games with a
    crew chief count, and there are no results to show."""
    if not latest or latest.get('state'):
        return latest, preview
    games = (preview or {}).get('games', [])
    crewed = [g for g in games if g.get('crew')]
    if not crewed:
        return {**latest, 'state': 'before-crews-post', 'lastWeek': None}, None
    counts = {**(preview.get('assignments') or {}), 'assigned': len(crewed), 'games': len(games),
              'notAssigned': len(games) - len(crewed)}
    return {**latest, 'state': 'assignments', 'lastWeek': None}, {**preview, 'games': crewed, 'assignments': counts}


def page_head(latest: dict, preview: dict | None) -> dict:
    """/assignments/ title, H1 and description: the week and season first, in every state."""
    if latest.get('round'):
        return round_head(latest, preview)
    week, season, state = latest['week'], latest['season'], latest['state']
    name = f'Week {week}, {season} NFL Referee Assignments'
    lower = f'Week {week}, {season} NFL referee assignments'
    title = name
    if state == 'assignments':
        a = preview['assignments']
        if a['notAssigned']:
            desc = (f"{lower}: {a['assigned']} of {a['games']} games still to play {'has' if a['assigned'] == 1 else 'have'} "
                    "a referee so far. Kickoff, TV, flags per game and projected flags.")
        else:
            desc = (f"{lower}: who is refereeing each game still to play, with kickoff, TV, the referee's flags per game "
                    "and projected flags.")
    elif state == 'before-crews-post':
        last = (latest.get('lastWeek') or {}).get('week')
        desc = f"{lower} aren't posted yet. They usually post on Tuesday."
        if last:
            desc += f' See who refereed each Week {last} game and its accepted penalties.'
    else:
        title = f'{name} and Results'
        desc = (f'Week {week}, {season} NFL referees: who worked each game and how many accepted penalties it had. '
                f'The {season} regular season is over.')
    return {'title': title, 'h1': name, 'description': desc}


def round_head(latest: dict, preview: dict | None) -> dict:
    """page_head() for a playoff round: 'Wild Card Round Referee Assignments: 2026 NFL
    Playoffs', 'Super Bowl LXI Referee Assignment'. No projected flags."""
    one = latest['round']['key'] == 'SB'
    playoffs = f"{latest['season']} NFL"
    name = round_title(latest) if one else f'{period(latest)} Referee Assignments: {playoffs} Playoffs'
    lower = round_phrase(latest) + ('' if one else f', {playoffs} playoffs')
    if latest['state'] == 'assignments':
        a = preview['assignments']
        if a['notAssigned']:
            desc = (f"{lower}: {a['assigned']} of {a['games']} games still to play {'has' if a['assigned'] == 1 else 'have'} "
                    'a referee so far. Kickoff, TV and flags per game.')
        else:
            desc = (f"{lower}: who is refereeing {'the game' if one else 'each game still to play'}, with kickoff, TV and "
                    "the referee's flags per game.")
    else:
        desc = f"{round_phrase(latest)}{'' if one else f' for the {playoffs} playoffs'} {'isn' if one else 'aren'}'t posted yet."
        last = (latest.get('lastWeek') or {}).get('week')
        if last:
            desc += f' See who refereed each Week {last} game and its accepted penalties.'
    return {'title': name, 'h1': name, 'description': desc}
