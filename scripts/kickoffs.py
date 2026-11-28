"""Kickoff times for the menu's live dot (#161): kickoffs.json.

Every game type (REG, WC, DIV, CON, SB) from the schedule, kicking off from 12 hours
before the run to 8 days after it, both ends included. build_static.py reads the file
at deploy (site_nav.kickoffs_utc) and writes the times into every page's menu, so the
dot also lights during the playoffs, which the preview files don't cover.

A game with no kickoff time yet (a playoff time still to be set) is left out rather
than guessed; it gets in on the first run after nflverse lists its time. Flexed times
are picked up the same way. No per-run timestamp: the file only changes when a game
enters or leaves the window or its time changes.
"""

from datetime import datetime, timedelta, timezone

from site_nav import et_to_utc_iso

BACK = timedelta(hours=12)      # a game that started up to this long ago is still listed
AHEAD = timedelta(days=8)       # the next week's games, whatever day the run is on


def build_kickoffs(schedules, now: datetime | None = None) -> dict:
    """{"games": [{"gameId", "gameType", "away", "home", "kickoff"}]} for the games in
    the window, sorted by kickoff then gameId. schedules: the pipeline's normalized
    schedule DataFrame (team codes already today's, #105). now: UTC, defaults to the
    time of the call."""
    now = now or datetime.now(timezone.utc)
    start, end = now - BACK, now + AHEAD
    games = []
    for g in schedules.to_dict('records'):
        kickoff = et_to_utc_iso(g.get('gameday'), g.get('gametime'))
        if kickoff is None:
            continue
        t = datetime.strptime(kickoff, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)
        if not start <= t <= end:
            continue
        games.append({
            'gameId': str(g.get('game_id')),
            'gameType': str(g.get('game_type')),
            'away': str(g.get('away_team')),
            'home': str(g.get('home_team')),
            'kickoff': kickoff,
        })
    games.sort(key=lambda x: (x['kickoff'], x['gameId']))
    return {'games': games}
