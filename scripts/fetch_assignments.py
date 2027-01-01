#!/usr/bin/env python3
"""
Fetch upcoming crew chief assignments from Football Zebras.
===========================================================
1. Find the next NFL week with unplayed games (nflverse schedule).
2. Read the Football Zebras "Assignments" RSS feed and find the post tagged
   "Week N, YYYY" for that week.
3. Fetch that one article and parse "Away at Home" / "Away vs. Home" + referee.
4. Apply manual overrides from data/assignments_overrides.csv.
5. Write frontend/data/assignments/{season}-week-{NN}.json

Playoffs (#190): after Week 18, the same for each round (nflverse game types WC, DIV, CON,
SB), saved as {season}-wild-card.json, -divisional, -conference and -super-bowl. Those
posts have other titles and a crew table per game: the post is found by the round's name
and its date, and the referee is the table's "R" row (not the alternate, "ALT R").

Polite by design: one feed request + one article request per run, an
identifying User-Agent, and no refetch of a complete week unless the post changed.

Crew changes (#142): while any game of a complete week is still to kick off, each
run asks the WordPress API for the post's modified time (~170 bytes) and refetches
the article only when it's newer than the one saved in the file's source block.
Changed crews are logged and kept in the file's "changes" list; a game that has
kicked off never changes crew. Problems from the latest fetch (fewer games than
scheduled, overrides no longer needed, ...) are kept in "warnings";
update_data.py copies both into run_status.json while the week has games to play.
Struck-through names (<del>, <s>, line-through) are the crews before a change and are
dropped before parsing, so the post's current names win (#246).
Marks beside names ("Alex Moore ⇅", "*", "(sub)") are removed before matching.
Only the game -> referee facts are published; no article text is published.
Source credit/link is stored so the site can attribute Football Zebras.
Raw capture (#88): the feed and the article page are kept exactly as received in
the private R2 bucket nflobs-raw (never published), so they can be re-parsed;
see scripts/raw_capture.py. A capture problem is a warning, never exit 2.

Usage:
    python scripts/fetch_assignments.py              # next unplayed week or playoff round
    python scripts/fetch_assignments.py --week 5     # specific week (season the default would pick)
    python scripts/fetch_assignments.py --season 2027 --week 1
    python scripts/fetch_assignments.py --season 2026 --week 10 --force --replace-kicked-off
        # correct a finished week by hand (#246); the workflow never does this

Season (#84): by default the next upcoming games across nflverse's
current season and, when later, the calendar year (scripts/seasons.py). January
finds Week 18 of the season in progress, then the playoff rounds (weeks 19 to 22 in
nflverse); August finds next season's Week 1 once its schedule is out.
    python scripts/fetch_assignments.py --html page.html --week 4   # parse a saved page (testing)

Exit codes (the workflow step is allowed to fail, so these never block the data run):
    0  fetched, week already complete, or not posted yet (normal until 2 days before kickoff)
    2  fetch or parse failed, the post had no games, or the week's first game kicked off
       with no post found
Problems also print a ::warning:: line when running in GitHub Actions.
"""

import argparse
import csv
import json
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import raw_capture
from seasons import nflverse_current_season, schedule_seasons
from weeks import ROUNDS, crews_changed_at, file_stem

SCRIPT_DIR = Path(__file__).parent
PROJECT_DIR = SCRIPT_DIR.parent
OUT_DIR = PROJECT_DIR / 'frontend' / 'data' / 'assignments'
OVERRIDES = PROJECT_DIR / 'data' / 'assignments_overrides.csv'

FEED_URL = 'https://www.footballzebras.com/category/assignments/feed/'
# WordPress API: one post's last-modified time in ~170 bytes (the page is ~200 KB), so a
# complete week can be checked for crew changes every run without refetching the page (#142)
WP_POSTS_API = 'https://www.footballzebras.com/wp-json/wp/v2/posts'
SLUG_RE = re.compile(r'^[a-z0-9-]{1,120}$')
USER_AGENT = 'NFLOfficiatingObservatory/1.0 (+https://nflobservatory.com; weekly crew-assignment check)'
TIMEOUT = 20

# Team nicknames as Football Zebras writes them -> nflverse abbreviations
NICKNAMES = {
    'cardinals': 'ARI', 'falcons': 'ATL', 'ravens': 'BAL', 'bills': 'BUF',
    'panthers': 'CAR', 'bears': 'CHI', 'bengals': 'CIN', 'browns': 'CLE',
    'cowboys': 'DAL', 'broncos': 'DEN', 'lions': 'DET', 'packers': 'GB',
    'texans': 'HOU', 'colts': 'IND', 'jaguars': 'JAX', 'chiefs': 'KC',
    'rams': 'LA', 'chargers': 'LAC', 'raiders': 'LV', 'dolphins': 'MIA',
    'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO', 'giants': 'NYG',
    'jets': 'NYJ', 'eagles': 'PHI', 'steelers': 'PIT', '49ers': 'SF',
    'niners': 'SF', 'seahawks': 'SEA', 'buccaneers': 'TB', 'bucs': 'TB',
    'titans': 'TEN', 'commanders': 'WAS',
}

NAME_FIXES = {
    'Ronald Torbert': 'Ron Torbert',
    'Adrian Hall': 'Adrian Hill',
}

MATCHUP_RE = re.compile(r'^\s*([A-Za-z0-9]+)\s+(at|vs\.?|@)\s+([A-Za-z0-9]+)\s*$', re.IGNORECASE)
ROUND_MATCHUP_RE = re.compile(r'\b([A-Za-z0-9]+)\s+(at|vs\.?|@)\s+([A-Za-z0-9]+)\b', re.IGNORECASE)
NAME_RE = re.compile(r"^[A-Z][a-zA-Z'.\-]+(?:\s+[A-Z][a-zA-Z'.\-]+){1,2}$")
SAFE_NETWORK_RE = re.compile(r"^[A-Za-z0-9 +&./'-]{1,40}$")
TIME_RE = re.compile(r'^\d{1,2}(:\d{2})?\s*[ap]\.?m\.?$', re.IGNORECASE)
# Marks Football Zebras puts beside a name that aren't part of it (#142): "Alex Moore ⇅"
# (swapped crews), asterisks, daggers, "(sub)". Symbols (arrows etc.) are removed by
# Unicode category in clean_name().
MARK_WORDS_RE = re.compile(r'\((?:sub|substitute|replacement)\)', re.IGNORECASE)
MARK_CHARS = set('*†‡§#')

# "Not posted yet" becomes a warning this close to the week's first kickoff. Football
# Zebras usually posts Tuesday ~9am PT; 2 days before a Thursday opener is Tuesday evening.
WARN_BEFORE_KICKOFF = timedelta(days=2)


def problem(problems: list, kind: str, message: str) -> None:
    """Record a 'fail' (exit 2) or 'warn' (exit 0) and show it on the Actions run page."""
    problems.append((kind, message))
    if os.environ.get('GITHUB_ACTIONS'):
        print(f'::warning title=Crew assignments::{message}')


def now_utc() -> datetime:
    """The current time (one place, so tests can fix it)."""
    return datetime.now(timezone.utc)


def game_kickoff(row):
    """A game's kickoff, US Eastern (schedule gameday + gametime), or None."""
    from zoneinfo import ZoneInfo
    t = row.get('gametime') if isinstance(row.get('gametime'), str) and row.get('gametime') else '00:00'
    try:
        return datetime.fromisoformat(f"{row['gameday']} {t}").replace(tzinfo=ZoneInfo('America/New_York'))
    except (TypeError, ValueError):
        return None


def first_kickoff(wk: pd.DataFrame):
    """Earliest kickoff of the week, US Eastern."""
    times = [k for k in (game_kickoff(r) for _, r in wk.iterrows()) if k]
    return min(times) if times else None


def clean_name(line: str) -> str:
    """A referee line without marks that aren't part of the name: "Alex Moore ⇅" ->
    "Alex Moore". Removes symbols (arrows and the like), * † ‡ § #, "(sub)", and
    extra or non-breaking spaces."""
    s = MARK_WORDS_RE.sub(' ', line)
    s = ''.join(' ' if c in MARK_CHARS or unicodedata.category(c) in ('So', 'Sm', 'Sk') else c for c in s)
    return ' '.join(s.split())


def utc_stamp(value) -> str | None:
    """'2026-10-29T23:58:49' (WordPress GMT) or '2026-10-29T23:58:49+00:00' ->
    '2026-10-29T23:58:49Z'. None if it can't be read."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def post_modified(url: str) -> str | None:
    """The post's last-modified time (UTC, '...Z') from the WordPress API, or None if the
    check fails. Not raw-captured: it only decides whether to refetch the page."""
    slug = (url or '').rstrip('/').rsplit('/', 1)[-1]
    if not SLUG_RE.match(slug):
        return None
    try:
        reply = json.loads(http_get(f'{WP_POSTS_API}?slug={slug}&_fields=modified_gmt'))
        return utc_stamp(reply[0]['modified_gmt']) if reply else None
    except Exception as e:
        print(f'   ⚠️  Modified-time check failed ({type(e).__name__})')
        return None


def page_modified(html: str) -> str | None:
    """The article:modified_time meta tag of a fetched page (UTC, '...Z')."""
    m = re.search(r'<meta[^>]+property="article:modified_time"[^>]+content="([^"]+)"', html or '')
    return utc_stamp(m.group(1)) if m else None


# -----------------------------------------------------------------------------
# Schedule helpers
# -----------------------------------------------------------------------------

def load_schedule(seasons: list[int]) -> pd.DataFrame:
    import nflreadpy as nfl
    df = nfl.load_schedules(seasons)
    raw_capture.get('fetch_assignments').capture_frame(
        'nflverse-schedules', f'games_{min(seasons)}-{max(seasons)}', df)
    return df.to_pandas()


def upcoming_weeks(schedule: pd.DataFrame, today=None) -> list[int]:
    """Weeks to cover in one season's schedule: the earliest week with games still to come
    (US Eastern date, so Monday night stays 'upcoming' all evening), plus the next week
    when the current one is already partly played. Playoff rounds count as weeks (nflverse
    numbers them after Week 18, #190). `today` (a date) defaults to today in US Eastern."""
    from zoneinfo import ZoneInfo
    reg = schedule[schedule['game_type'].isin(['REG', *ROUNDS])]
    today_et = (today or datetime.now(ZoneInfo('America/New_York')).date()).isoformat()
    up = reg[reg['result'].isna() & (reg['gameday'].astype(str) >= today_et)]
    if up.empty:
        return []
    weeks = sorted(int(w) for w in up['week'].unique())
    first = weeks[0]
    out = [first]
    if len(up[up['week'] == first]) < len(reg[reg['week'] == first]) and len(weeks) > 1:
        out.append(weeks[1])
    return out


def select_weeks(schedule: pd.DataFrame, seasons: list[int], today=None):
    """(season, weeks) for the first of `seasons` with games still to come, or (None, []).
    In January that's Week 18 or the playoff round of the season in progress; in August,
    once next season's schedule is out, its Week 1."""
    for season in seasons:
        weeks = upcoming_weeks(schedule[schedule['season'] == season], today)
        if weeks:
            return season, weeks
    return None, []


# -----------------------------------------------------------------------------
# Football Zebras
# -----------------------------------------------------------------------------

def http_get(url: str, source: str | None = None, name: str | None = None) -> str:
    """GET a page; with source/name, also keep the exact bytes in raw capture."""
    import requests
    r = requests.get(url, headers={'User-Agent': USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    if source:
        is_xml = 'xml' in (r.headers.get('Content-Type') or '') or source.endswith('feed')
        raw_capture.get('fetch_assignments').capture_bytes(
            source, name, r.content, 'xml' if is_xml else 'html',
            'application/xml' if is_xml else 'text/html', url, encoding=r.encoding)
    return r.text


def find_post_url(feed_xml: str, week: int, season: int):
    """Return (url, published) for the item tagged 'Week N, YYYY'."""
    want_cat = f'week {week}, {season}'
    want_slug = f'week-{week}-referee-assignments-{season}'
    root = ET.fromstring(feed_xml)
    for item in root.iter('item'):
        link = (item.findtext('link') or '').strip()
        cats = [(c.text or '').strip().lower() for c in item.findall('category')]
        if want_cat in cats or want_slug in link:
            return link, (item.findtext('pubDate') or '').strip()
    return None, None


# How each round's post is recognized, in its categories and address ("2025 Wild Card
# Playoffs", ".../kemp-and-martin-are-the-referees-for-the-conference-championships/")
ROUND_WORDS = {'WC': r'wild.?card', 'DIV': r'divisional', 'CON': r'conference.championship', 'SB': r'super.bowl'}
ROUND_POST_DAYS = 30    # a round's post comes out within this long before its first kickoff


def find_round_posts(feed_xml: str, game_type: str, kickoff) -> list[tuple[str, str]]:
    """(url, published) of the assignments-feed posts that name the round and came out in
    the 30 days before its first kickoff, oldest first: the crews are posted before any
    follow-up about them. Playoff titles differ every time, so the titles aren't used."""
    from email.utils import parsedate_to_datetime
    words, found = re.compile(ROUND_WORDS[game_type], re.IGNORECASE), []
    for item in ET.fromstring(feed_xml).iter('item'):
        link, pub = (item.findtext('link') or '').strip(), (item.findtext('pubDate') or '').strip()
        try:
            when = parsedate_to_datetime(pub)
        except (TypeError, ValueError):
            continue
        if (any(words.search(t) for t in [link, *(c.text or '' for c in item.findall('category'))])
                and timedelta(0) <= kickoff - when <= timedelta(days=ROUND_POST_DAYS)):
            found.append((when, link, pub))
    return [(link, pub) for _, link, pub in sorted(found)]


def article_body(html: str):
    """The article's element (falls back to the whole page), without scripts and without
    struck-through text: a revised post strikes the crew chief who was replaced (#246)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    for tag in soup(['script', 'style', 'noscript', 'del', 's', 'strike']) + soup.select('[style*="line-through"]'):
        tag.extract()
    return (soup.select_one('#mvp-content-main') or soup.select_one('.entry-content')
            or soup.select_one('article') or soup)


def parse_round(html: str, known_refs: set[str]) -> list[dict]:
    """A playoff post's games (#190): a heading "NFC Wild Card: Rams at Panthers, 4:30 p.m."
    with its networks, then a crew table. The referee is the first row whose first cell is
    "R"; an alternate's row starts with "ALT". A post with one crew table and no matchup
    heading (the Super Bowl) gives one game with no teams."""
    def crew_chief(table):
        for tr in table.find_all('tr'):
            cells = [clean_name(c.get_text(' ', strip=True)) for c in tr.find_all(['td', 'th'])]
            if cells and cells[0] == 'R':
                for c in cells[1:]:
                    name = NAME_FIXES.get(c, c)
                    if name in known_refs or NAME_RE.match(name):
                        return name
        return None

    games, game, loose = [], None, []
    for el in article_body(html).find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table']):
        if el.name == 'table':
            ref = crew_chief(el)
            if ref and game:
                games.append({**game, 'referee': ref})
                game = None
            elif ref:
                loose.append(ref)
            continue
        parts = list(el.stripped_strings)
        m = ROUND_MATCHUP_RE.search(parts[0]) if parts else None
        if not m or m.group(1).lower() not in NICKNAMES or m.group(3).lower() not in NICKNAMES:
            continue
        time = re.search(r'\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?', parts[0], re.IGNORECASE)
        network = parts[1] if len(parts) > 1 and len(parts[1]) <= 40 and SAFE_NETWORK_RE.match(parts[1]) else None
        game = {'away': NICKNAMES[m.group(1).lower()], 'home': NICKNAMES[m.group(3).lower()],
                'neutral': m.group(2).lower().startswith('v'), 'kickoff': time.group(0) if time else None,
                'network': network}
    if not games and len(loose) == 1:
        return [{'away': None, 'home': None, 'neutral': True, 'referee': loose[0], 'kickoff': None, 'network': None}]
    return games


def article_lines(html: str) -> list[str]:
    """Visible text lines of the article body, current names only (article_body)."""
    text = article_body(html).get_text('\n')
    return [ln.strip() for ln in text.split('\n') if ln.strip()]


def parse_assignments(lines: list[str], known_refs: set[str]) -> list[dict]:
    """
    Walk the text looking for 'Team at Team' (or 'vs.') followed within a few
    lines by a referee name. Works whether the post is a table or plain lines.
    """
    games = []
    i = 0
    while i < len(lines):
        m = MATCHUP_RE.match(lines[i])
        if m and m.group(1).lower() in NICKNAMES and m.group(3).lower() in NICKNAMES:
            away, home = NICKNAMES[m.group(1).lower()], NICKNAMES[m.group(3).lower()]
            neutral = not m.group(2).lower().startswith('at') and m.group(2) != '@'
            referee, kickoff, network = None, None, None
            j = i + 1
            while j < len(lines) and j <= i + 5 and not MATCHUP_RE.match(lines[j]):
                ln = lines[j]
                name = clean_name(ln)
                cand = NAME_FIXES.get(name, name)
                if referee is None and (cand in known_refs or NAME_RE.match(cand)):
                    referee = cand
                elif kickoff is None and TIME_RE.match(ln):
                    kickoff = ln
                elif referee and kickoff and network is None and len(ln) <= 40 and SAFE_NETWORK_RE.match(ln):
                    network = ln   # only plain network names (letters/numbers/+/&/./-/space) are kept
                j += 1
            if referee:
                games.append({'away': away, 'home': home, 'neutral': neutral,
                              'referee': referee, 'kickoff': kickoff, 'network': network})
            i = j
            continue
        i += 1
    return games


def load_overrides(season: int, week: int) -> dict:
    """data/assignments_overrides.csv: game_id,referee  (e.g. 2026_05_TB_DAL,Shawn Smith)"""
    out = {}
    if OVERRIDES.exists():
        with open(OVERRIDES, newline='') as f:
            for row in csv.DictReader(f):
                gid = (row.get('game_id') or '').strip()
                ref = (row.get('referee') or '').strip()
                if gid.startswith(f'{season}_{week:02d}_') and ref:
                    out[gid] = ref
    return out


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

def note(problems: list, notes: list, kind: str, message: str) -> None:
    """Print a problem, record it for the exit code, and keep it in the week file's
    warnings (update_data.py copies those into run_status.json)."""
    print(f'   ⚠️  {message}')
    problem(problems, kind, message)
    notes.append(message)


def process_week(season: int, week: int, schedule: pd.DataFrame, known_refs: set,
                 get_feed, html_override: str | None = None, force: bool = False,
                 replace_kicked_off: bool = False) -> list:
    """Fetch, parse and save one week or playoff round. Returns the problems found: [(kind, message)],
    kind 'fail' (exit 2) or 'warn'.

    A complete week is checked again on every run while any of its games is still to
    kick off: the post is refetched when its modified time is newer than the saved one
    (#142). A game that has kicked off never changes crew here, unless a person asks for
    it with --replace-kicked-off (#246)."""
    problems, notes = [], []
    wk = schedule[schedule['game_type'].isin(['REG', *ROUNDS]) & (schedule['week'] == week)].copy()
    kind = wk['game_type'].iloc[0] if len(wk) else 'REG'
    period = ROUNDS[kind]['name'] if kind in ROUNDS else f'Week {week}'
    stem = file_stem(season, week, kind)
    out_path = OUT_DIR / f'{stem}.json'
    print(f'   Target: {season} {period} ({len(wk)} games)')

    now = now_utc()
    kicked_off = {r['game_id'] for _, r in wk.iterrows() if (k := game_kickoff(r)) and k <= now}
    existing = json.loads(out_path.read_text(encoding='utf-8')) if out_path.exists() else None
    prev_src = (existing or {}).get('source', {})
    known_url = None    # refetch this post directly (no feed request)
    modified = None     # the post's last-modified time, when known
    if existing and not force and not html_override:
        assigned = sum(1 for g in existing.get('games', []) if g.get('referee'))
        if assigned >= len(wk):
            if len(kicked_off) >= len(wk):
                print(f'   ✓ All {assigned} games assigned and kicked off — skipping fetch')
                return problems
            saved = prev_src.get('modified')
            modified = post_modified(prev_src.get('url'))
            if saved and not modified:
                print(f'   ✓ All {assigned} games assigned; update check failed — skipping fetch this run')
                return problems
            if saved and modified <= saved:
                print(f'   ✓ All {assigned} games assigned; post unchanged since {saved} — skipping fetch')
                return problems
            print(f'   ↻ Post modified {modified or "(unknown)"}, saved {saved or "(none)"} — refetching')
            if (prev_src.get('url') or '').startswith('http'):
                known_url = prev_src['url']

    source_url, published = None, None
    parsed = []

    def read(page_html):
        if kind not in ROUNDS:
            return parse_assignments(article_lines(page_html), known_refs)
        found = parse_round(page_html, known_refs)
        if len(found) == 1 and not found[0]['home']:      # no matchup heading: only the one-game round
            if len(wk) != 1:
                return []
            found = [{**found[0], 'away': wk['away_team'].iloc[0], 'home': wk['home_team'].iloc[0]}]
        return found

    try:
        if html_override:
            html = Path(html_override).read_text(encoding='utf-8')
            source_url = html_override
        elif known_url:
            source_url, published = known_url, prev_src.get('published')
            html = http_get(source_url, 'footballzebras-post', stem)
        else:
            kick = first_kickoff(wk)
            if kind in ROUNDS:
                posts = find_round_posts(get_feed(), kind, kick) if kick else []
            else:
                posts = [p for p in [find_post_url(get_feed(), week, season)] if p[0]]
            source_url, published = posts[0] if posts else (None, None)
            if not source_url:
                print(f'   … {period} assignments not posted yet (checked feed)')
                html = None
                # Judge "not posted yet" against the week's first kickoff
                if kick and now >= kick:
                    note(problems, notes, 'fail', f'{period}: first game kicked off {kick:%a %Y-%m-%d %H:%M} ET '
                                                  f'without published assignments')
                elif kick and kick - now <= WARN_BEFORE_KICKOFF:
                    note(problems, notes, 'warn',
                         f'{period} assignments not posted yet, first game {kick:%a %Y-%m-%d %H:%M} ET')
            else:
                # A round can have more than one post: the first that lists crews is the one
                for n, (source_url, published) in enumerate(posts):
                    print(f'   ✓ Found post: {source_url}')
                    html = http_get(source_url, 'footballzebras-post', stem if n == 0 else f'{stem}-{n + 1}')
                    if kind not in ROUNDS or read(html):
                        break
        if html:
            modified = page_modified(html) or modified
            parsed = read(html)
            print(f'   ✓ Parsed {len(parsed)} games from article')
            if not parsed:
                note(problems, notes, 'fail', f'{period}: found the post but parsed 0 games (page layout may have changed)')
    except Exception as e:
        note(problems, notes, 'fail', f'{period}: fetch/parse failed: {type(e).__name__}: {e}')

    by_pair = {}
    for g in parsed:
        by_pair[(g['away'], g['home'])] = g
        by_pair.setdefault((g['home'], g['away']), g)

    overrides = load_overrides(season, week)
    prev_games = {g['game_id']: g for g in (existing or {}).get('games', [])}
    found_at = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    games, changes, missing, posted_by_game = [], [], [], {}
    for _, row in wk.sort_values(['gameday', 'gametime', 'game_id']).iterrows():
        gid, away, home = row['game_id'], row['away_team'], row['home_team']
        g = by_pair.get((away, home))
        prev = prev_games.get(gid) or {}
        posted = g['referee'] if g else None
        posted_by_game[gid] = posted
        if posted and gid in kicked_off and not replace_kicked_off and prev.get('referee') and posted != prev['referee'] and gid not in overrides:
            note(problems, notes, 'warn', f"{period}: {away} @ {home} already kicked off; the post now lists "
                                          f"{posted}, kept {prev['referee']}")
            g, posted = None, None
        ref = overrides.get(gid) or posted or prev.get('referee')
        if parsed and not by_pair.get((away, home)):
            missing.append(f'{away} @ {home}: ' + (f'override ({ref})' if gid in overrides else
                                                   f'kept from earlier fetch ({ref})' if ref else 'no crew'))
        if prev.get('referee') and ref and ref != prev['referee']:
            how = 'override' if gid in overrides else 'footballzebras-update'
            label = 'override' if how == 'override' else f'Football Zebras update, modified {modified or "unknown"}'
            msg = f"Crew change: {away} @ {home}: {prev['referee']} → {ref} ({label})"
            print(f'   ↻ {msg}')
            problem(problems, 'warn', f'{period}: {msg}')
            changes.append({'gameId': gid, 'from': prev['referee'], 'to': ref, 'source': how,
                            'postModified': modified, 'foundAt': found_at})
        games.append({
            'game_id': gid,
            'away': away,
            'home': home,
            'referee': ref,
            'source': 'override' if gid in overrides else ('footballzebras' if g else prev.get('source')),
            'kickoff': g.get('kickoff') if g else prev.get('kickoff'),
            'network': g.get('network') if g else prev.get('network'),
        })

    assigned = sum(1 for g in games if g['referee'])
    scheduled_pairs = {(x['away'], x['home']) for x in games} | {(x['home'], x['away']) for x in games}
    unmatched = [f"{g['away']}@{g['home']}" for g in parsed if (g['away'], g['home']) not in scheduled_pairs]
    if unmatched:
        note(problems, notes, 'warn', f'{period}: parsed but not on schedule: {", ".join(unmatched)}')
    if missing:
        note(problems, notes, 'warn', f'{period}: the post lists {len(wk) - len(missing)} of {len(wk)} scheduled '
                                      f'games; missing {"; ".join(missing)}')
    if parsed:
        for gid, oref in sorted(overrides.items()):
            if posted_by_game.get(gid) == oref:
                note(problems, notes, 'warn', f'{period}: override for {gid} ({oref}) is no longer needed: Football '
                                              f'Zebras now lists the same crew; remove it from data/assignments_overrides.csv')

    # When a game's crew chief was last added, changed or removed (#157): the page's
    # dateModified. A fetch that finds the same crews doesn't move it.
    before = {gid: g['referee'] for gid, g in prev_games.items() if g.get('referee')}
    after = {g['game_id']: g['referee'] for g in games if g['referee']}
    crews_changed = now.isoformat(timespec='seconds') if after != before else crews_changed_at(existing)

    result = {
        'season': season,
        'week': week,
        **({'round': ROUNDS[kind]['slug']} if kind in ROUNDS else {}),
        'gamesScheduled': len(wk),
        'gamesAssigned': assigned,
        'source': {
            'name': 'Football Zebras',
            'url': source_url if source_url and source_url.startswith('http') else prev_src.get('url'),
            'published': published or prev_src.get('published'),
            'modified': modified or prev_src.get('modified'),
        },
        'fetchedAt': now.isoformat(timespec='seconds'),
        'crewsChangedAt': crews_changed,
        'games': games,
        'warnings': notes,
        'changes': (existing or {}).get('changes', []) + changes,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, default=str), encoding='utf-8')

    print(f'   💾 {out_path.relative_to(PROJECT_DIR)}: {assigned}/{len(wk)} games assigned')
    return problems


def main():
    ap = argparse.ArgumentParser(description='Fetch crew chief assignments from Football Zebras')
    ap.add_argument('--season', type=int,
                    help="Season to use (default: the next upcoming games across "
                         "nflverse's current season and, when later, the calendar year)")
    ap.add_argument('--week', type=int, help='Specific week (default: the next unplayed week); '
                                                 'the playoff rounds are weeks 19 to 22')
    ap.add_argument('--html', help='Parse a saved article HTML file instead of fetching (testing)')
    ap.add_argument('--force', action='store_true', help='Refetch even if the week is complete')
    ap.add_argument('--replace-kicked-off', action='store_true',
                    help='Manual corrections only: take the post\'s crews for games that have kicked off too (#246)')
    args = ap.parse_args()

    print('\n🦓 Crew assignments (Football Zebras)')
    print('=' * 60)

    seasons = [args.season] if args.season else schedule_seasons()
    schedule = load_schedule(seasons)
    season, weeks = select_weeks(schedule, seasons)
    if args.week:
        # --week alone: the season the default would pick, else nflverse's current season
        season = args.season or season or nflverse_current_season()
        weeks = [args.week]
    if not weeks:
        print('   No upcoming games. Nothing to do.')
        return 0
    schedule = schedule[schedule['season'] == season]

    problems = []
    known_refs = set(NAME_FIXES.values())
    try:
        import nflreadpy as nfl
        hist_pl = nfl.load_schedules([season - 1, season])
        raw_capture.get('fetch_assignments').capture_frame(
            'nflverse-schedules', f'games_{season - 1}-{season}', hist_pl)
        hist = hist_pl.to_pandas()
        known_refs |= set(hist['referee'].dropna().replace(NAME_FIXES))
    except Exception as e:
        # Parsing still works (any "First Last" line counts as a name), just less strictly
        msg = f'known-referee list failed to load ({type(e).__name__}: {e}); parsing with a shorter list'
        print(f'   ⚠️  {msg}')
        problem(problems, 'warn', msg)

    feed_cache = {}
    def get_feed():   # fetched at most once per run, and only if a week needs it
        if 'xml' not in feed_cache:
            feed_cache['xml'] = http_get(FEED_URL, 'footballzebras-feed', 'assignments_feed')
        return feed_cache['xml']

    for week in weeks:
        problems += process_week(season, week, schedule, known_refs, get_feed, args.html, args.force,
                                 args.replace_kicked_off)

    fails = [m for k, m in problems if k == 'fail']
    if fails:
        print(f'\n   FAILED ({len(fails)}): ' + '; '.join(fails))
        return 2
    return 0


def run():
    """main(), then hand this step's raw captures to update_data.py (same workflow run)."""
    try:
        return main()
    finally:
        raw_capture.get('fetch_assignments').save_handoff()


if __name__ == '__main__':
    sys.exit(run())
