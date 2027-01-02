"""
Static, crawlable pages for search engines and AI assistants
============================================================
The site itself is a JavaScript app: numbers appear after the page loads, which
most crawlers (and every LLM scraper) never see. This script pre-renders the key
facts into plain HTML from the weekly data files:

  /crew/                 every active crew chief, with links
  /crew/<slug>/          one page per crew chief   (ProfilePage + Person schema)
  /team/                 all 32 teams
  /team/<abbr>/          one page per team         (WebPage about SportsTeam)
  /assignments/          the week's games and crew chiefs, or last week's results (WebPage)
  /trends/               penalty trends in words and tables
  /dataset/              downloadable CSVs         (Dataset schema)
  /guide/                methodology, glossary, FAQ (FAQPage schema)
  /reports/              special reports list
  /reports/<slug>/       one page per report      (Article schema; content/reports/)
  sitemap.xml, llms.txt, data/exports/*.csv
  index.html             the "This week in NFL officiating" summary block

Run after update_data.py (the deploy workflow does this). Output is generated, not
committed (see .gitignore). Pages use the site's own styles plus css/static.css.
"""
import csv
import html
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import assignments_text as at
import weeks
from full_pages import FULL_PAGES, SHELLS, element_by_id   # full pages = home section + more (#166)
from site_analytics import analytics_html     # the one analytics snippet (#165)
from site_nav import kickoffs_utc, nav_html   # the one site menu (#153)
from special_reports import check_report, index_html, load_reports, report_html, report_schema
from weeks import HISTORICAL_START

ROOT = Path(__file__).resolve().parent.parent / 'frontend'
DATA = ROOT / 'data'
SITE = 'https://nflobservatory.com'
V = (os.environ.get('GITHUB_SHA') or 'local')[:8]
NOW = datetime.now(timezone.utc)
TODAY = NOW.strftime('%Y-%m-%d')

TEAM_NAMES = {
    'ARI': 'Arizona Cardinals', 'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens', 'BUF': 'Buffalo Bills',
    'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears', 'CIN': 'Cincinnati Bengals', 'CLE': 'Cleveland Browns',
    'DAL': 'Dallas Cowboys', 'DEN': 'Denver Broncos', 'DET': 'Detroit Lions', 'GB': 'Green Bay Packers',
    'HOU': 'Houston Texans', 'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars', 'KC': 'Kansas City Chiefs',
    'LA': 'Los Angeles Rams', 'LAC': 'Los Angeles Chargers', 'LV': 'Las Vegas Raiders', 'MIA': 'Miami Dolphins',
    'MIN': 'Minnesota Vikings', 'NE': 'New England Patriots', 'NO': 'New Orleans Saints', 'NYG': 'New York Giants',
    'NYJ': 'New York Jets', 'PHI': 'Philadelphia Eagles', 'PIT': 'Pittsburgh Steelers', 'SEA': 'Seattle Seahawks',
    'SF': 'San Francisco 49ers', 'TB': 'Tampa Bay Buccaneers', 'TEN': 'Tennessee Titans', 'WAS': 'Washington Commanders',
}

e = lambda x: html.escape('' if x is None else str(x))


def _home_template():
    """frontend/index.html as committed: never the deploy's summary fill (home_prefill()
    writes real numbers between its <!-- SEO:... --> markers). Falls back to the file."""
    try:
        r = subprocess.run(['git', 'show', 'HEAD:frontend/index.html'], capture_output=True,
                           cwd=ROOT.parent, timeout=20)
        if r.returncode == 0 and r.stdout:
            return r.stdout.decode('utf-8').replace('\r\n', '\n')
    except (OSError, subprocess.SubprocessError):
        pass
    return (ROOT / 'index.html').read_text(encoding='utf-8')


HOME_TEMPLATE = _home_template()
# The chart library exactly as the home page loads it (pinned version, integrity hash)
CHART_TAG = re.search(r'<script src="https://cdn\.jsdelivr\.net/npm/chart\.js@[^"]+"\s+integrity="[^"]+"\s+crossorigin="anonymous"></script>',
                      HOME_TEMPLATE).group(0)
BLOCKS_HERE = '<!-- full-page blocks -->'   # where a page's interactive blocks go in its body


def home_block(element_id):
    """A block of the home page (element and children), copied by id (#166)."""
    return element_by_id(HOME_TEMPLATE, element_id)


def load(name):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else None


def round_once(count, per, digits=1):
    """count / per rounded once, halves up (docs/METRICS.md "Rounding"); None without both counts.
    Whole-number arithmetic, so an exact half never slips. app.js roundOnce() is the same rule."""
    if count is None or not per:
        return None
    p = 10 ** digits
    n = (2 * abs(count) * p + per) // (2 * per)
    return (-n if count < 0 else n) / p


# The counts behind each stored rate, as in app.js. A new rate gets its counts in the data and a row in both (#309).
RATE_COUNTS = {
    'perGame': ('penalties', 'games'), 'yardsPerGame': ('yards', 'games'),
    'yardsPerPenalty': ('yards', 'penalties'), 'yardsPerFlag': ('yards', 'penalties'),
    'offensePerGame': ('offense', 'games'), 'defensePerGame': ('defense', 'games'), 'drawnPerGame': ('drawn', 'games'),
    'homePerGame': ('homePenalties', 'homeGames'), 'awayPerGame': ('awayPenalties', 'awayGames'), 'opponentPerGame': ('opponentPenalties', 'games'),
    'flagsPerGame': ('totalFlags', 'games'), 'oppFlagsPerGame': ('totalOppFlags', 'games'),
    'fullSeason': ('penalties', 'games'), 'early': ('earlyPenalties', 'earlyGames'),
    'firstDownsPerGame': ('firstDowns', 'games'), 'flagEveryPlays': ('plays', 'penalties'),
    'avg': ('penalties', 'games'), 'avg_per_game': ('total_penalties', 'games'), 'avgPerGame': ('totalPenalties', 'games'),
}


def rate(block, field, digits=1):
    """An observed rate as text, from the counts stored beside it; from the stored rate when it has none
    (season-adjusted career rates, and files written before #309). app.js rateText() is the same."""
    block = block or {}
    count, per = RATE_COUNTS[field]
    v = round_once(block.get(count), block.get(per), digits)
    return f'{v:.{digits}f}' if v is not None else f1(block.get(field))


def part_rate(count, games, stored):
    """One penalty type's or one quarter's rate: two decimals, because most are under 2 (#309). app.js partRate()."""
    v = round_once(count, games, 2)
    return f2(stored if v is None else v)


def rate_diff(a, b):
    """The difference between two blocks' penalties per game, rounded once; None without counts. app.js rateDiff()."""
    if (a or {}).get('penalties') is None or (b or {}).get('penalties') is None:
        return None
    return round_once(a['penalties'] * b['games'] - b['penalties'] * a['games'], a['games'] * b['games'])


def league_team_rate():
    """League penalties per team per game: each game has two teams."""
    v = round_once(teams_idx.get('leaguePenalties'), teams_idx.get('leagueTeamGames'))
    return f1(teams_idx.get('leaguePerGame') if v is None else v)


def f1(x):
    """One decimal, halves up, as app.js fmtNum() shows it."""
    return '—' if x is None else str(Decimal(str(x)).quantize(Decimal('0.1'), ROUND_HALF_UP))


def f2(x):
    return '—' if x is None else f'{x:.2f}'


def signed2(x):
    """A change to two decimals with its sign; no sign on 0.00, as on the home page."""
    return f'{x:+.2f}' if round(x, 2) else '0.00'


def fmt_rank(rank, tied, bare=False):
    """Rank text: 'T-22' for a shared rank (#123), '#22' otherwise ('22' with bare, for a Rank column), '—' if none."""
    if rank is None:
        return '—'
    if tied:
        return f'T-{rank}'
    return f'{rank}' if bare else f'#{rank}'


def pct(x, d=0):
    return '—' if x is None else f'{x * 100:.{d}f}%'


def long_date(d):
    """Month, day without a leading zero, year; portable to Windows strftime (#248)."""
    return f'{d:%B} {d.day}, {d.year}'


def team_name(a):
    return TEAM_NAMES.get(a, a)


# --------------------------------------------------------------------------- layout

# The site menu (NAV) lives in scripts/site_nav.py, shared with the home page and
# /gameday/ (#153).


def page(path, title, description, body, schema=None, crumbs=None, blocks=None, og_image='/og-image.png', article=None):
    """One pre-built page. blocks: home-page element ids to show, fully interactive (#166):
    they go where the body has BLOCKS_HERE, and the page gets the chart library, the
    pop-up shells and app.js, which draws them as on the home page.
    og_image: the picture social sites show for a link to this page (site path, 1200x630).
    article: the publish date (YYYY-MM-DD) when the page is an article (special reports)."""
    head_extra = tail = ''
    if blocks:
        if body.count(BLOCKS_HERE) != 1:
            raise ValueError(f'{path}: blocks given but the body has no {BLOCKS_HERE}')
        body = body.replace(BLOCKS_HERE, '<div class="st-app">\n' + '\n'.join(home_block(b) for b in blocks) + '\n        </div>')
        head_extra = '\n    ' + CHART_TAG
        tail = '\n'.join(['', *('    ' + home_block(s) for s in SHELLS), f'    <script src="/js/app.js?v={V}"></script>'])
    url = SITE + path
    blocks = list(schema or [])
    if crumbs:
        blocks.append({'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': i + 1, 'name': n, 'item': SITE + u} for i, (u, n) in enumerate(crumbs)]})
    ld = ''.join(f'\n    <script type="application/ld+json">{json.dumps(b, ensure_ascii=False)}</script>' for b in blocks)
    nav = nav_html(path, kickoffs=KICKOFFS)
    og_article = f'\n    <meta property="article:published_time" content="{article}">' if article else ''
    crumb_html = '' if not crumbs else '<div class="st-crumbs" role="navigation" aria-label="Breadcrumb">' + ' / '.join(
        f'<a href="{u}">{e(n)}</a>' if i < len(crumbs) - 1 else f'<span>{e(n)}</span>' for i, (u, n) in enumerate(crumbs)) + '</div>'
    out = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{e(title)}</title>
    <meta name="description" content="{e(description)}">
    <link rel="canonical" href="{url}">
    <meta property="og:type" content="{'article' if article else 'website'}">{og_article}
    <meta property="og:site_name" content="NFL Officiating Observatory">
    <meta property="og:title" content="{e(title)}">
    <meta property="og:description" content="{e(description)}">
    <meta property="og:url" content="{url}">
    <meta property="og:image" content="{SITE}{og_image}">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta name="twitter:image" content="{SITE}{og_image}">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:site" content="@NFLObservatory">
    <link rel="icon" href="/favicon.ico" sizes="any">
    <link rel="icon" href="/favicon.svg" type="image/svg+xml">
    <link rel="apple-touch-icon" href="/apple-touch-icon.png">
    <meta name="theme-color" content="#0c0d0f">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="/css/styles.css?v={V}">
    <link rel="stylesheet" href="/css/static.css?v={V}">{ld}{head_extra}
{analytics_html('    ', V)}
</head>
<body class="static-page">
{nav}
    <main class="container st-main">
        {crumb_html}
        {body}
    </main>
    <footer>
        <div class="container">
            <div class="footer-content">
                <div class="footer-disclaimer"><strong>Data Note:</strong> Statistics reflect crew chief assignments, not individual
                    flag-throwers. Regular season, accepted penalties, from NFL play-by-play via nflverse. Updated automatically during and after every game day. Last updated {long_date(NOW)}.</div>
                <div class="footer-links"><a href="/guide/#methodology">Methodology</a><a href="/guide/#about">About</a><a href="/reports/">Special Reports</a><a href="/dataset/">Data</a></div>
            </div>
            <p class="footer-copyright">NFL Officiating Observatory. Not affiliated with the NFL. For educational purposes only.</p>
        </div>
    </footer>{tail}
</body>
</html>
"""
    dest = ROOT / path.strip('/') / 'index.html' if path != '/' else ROOT / 'index.html'
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(out, encoding='utf-8')
    SITEMAP.append(path)


SITEMAP = []
REPORTS = load_reports()   # special reports, newest first (content/reports/)


def tldr(text):
    return f'<div class="st-tldr"><span class="st-tldr-label">TL;DR</span><p>{text}</p></div>'


def faq(items, add_schema=None):
    """items: [(question, answer_html)] -> details blocks; add FAQPage schema to add_schema list."""
    if add_schema is not None:
        add_schema.append({'@context': 'https://schema.org', '@type': 'FAQPage', 'mainEntity': [
            {'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': html.unescape(_strip(a))}} for q, a in items]})
    return '<div class="st-faq">' + ''.join(f'<details open><summary><h3>{e(q)}</h3></summary><div class="st-answer">{a}</div></details>' for q, a in items) + '</div>'


def _strip(s):
    import re
    return re.sub(r'<[^>]+>', '', s)


def table(head, rows, cls=''):
    return (f'<div class="table-scroll"><table class="pv-table st-table {cls}"><thead><tr>' + ''.join(f'<th>{h}</th>' for h in head)
            + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows) + '</tbody></table></div>')


def open_app(hashpart, label='Open the interactive view'):
    return f'<p class="st-open"><a class="st-btn" href="/#{hashpart}">{label} →</a></p>'


# --------------------------------------------------------------------------- data

sc = load('season_comparison.json') or {}
styles = load('crew_styles.json') or {}
teams_idx = load('teams/index.json') or {}
sb = load('scoreboard.json') or {}
tt = load('type_trends.json') or {}
fi = load('flag_impact.json') or {}
card = load('scorecard/public.json') or {}
prev_latest = load('previews/latest.json') or {}
previews = load(prev_latest.get('file', '')) if prev_latest.get('file') else None
prev_latest, previews = at.with_state(prev_latest, previews)
# This week's kickoffs (UTC) for the menu's live dot on "Live Games" (#153). Written into
# every page's menu at deploy, so the dot needs no request per page view.
KICKOFFS = kickoffs_utc(DATA)

SEASON = sc.get('currentSeason') or styles.get('season')
THRU = sc.get('throughWeek')
LG = (sc.get('league') or {}).get('current') or {}
style_by_name = {c['name']: c for c in styles.get('crews', [])}
WIN = sc.get('windows') or {}                      # shared windows and labels (scripts/weeks.py, #116)
_cs = (styles.get('careerSeasons') or (WIN.get('career') or {}).get('seasons')
       or [HISTORICAL_START, (SEASON or HISTORICAL_START + 1) - 1])
CAREER = weeks.span_label(_cs)                     # the career window (seasons before this one)
CAREER_US = CAREER.replace('–', '_')
START = WIN.get('dataStart') or _cs[0]             # first season in the data


def fade():
    """The fade comparison (type_trends.json → fadeWindows): both windows' games-weighted
    rates, the difference and the stored whole percentage (#118). {} when not available."""
    fw = tt.get('fadeWindows') or {}
    return fw if fw.get('pctFewer') is not None else {}


def fade_sentence(fw):
    """'<late weeks> average <rate> flags per game, <difference> fewer than <early weeks> (<rate>),
    <pct>% fewer (<prior seasons>).'"""
    return (f"{fw['late']['label']} average {rate(fw['late'], 'perGame')} flags per game, {fewer_text(fw)} fewer than "
            f"{fw['early']['label']} ({rate(fw['early'], 'perGame')}), {fw['pctFewer']}% fewer ({fw['seasons']}).")


def fewer_text(fw):
    d = rate_diff(fw['early'], fw['late'])
    return f1(fw['fewer'] if d is None else d)


def season_vs_same_weeks(bold=False):
    """'<rate> accepted penalties through Week <N> (vs <rate> in <last season> through Week <N>)': this
    season vs the same weeks of last season, from season_comparison.json (#118). While a week is in
    progress both sides include it: 'through Week <N> plus <k> games from Week <N+1> (vs <rate> in
    <last season> through Week <N+1>)'."""
    league = sc.get('league') or {}
    same = (league.get('baselines') or {}).get('sameWeeks') or {}
    label = next((b['label'] for b in sc.get('baselines', []) if b['key'] == 'sameWeeks'), '')
    flags = f"{rate(league.get('current'), 'perGame')} accepted penalties"
    txt = (f"<strong>{flags}</strong>" if bold else flags) + f" {weeks.through_text(THRU, sc.get('partialWeek'))}"
    return txt + (f" (vs {rate(same, 'perGame')} in {label})" if same.get('perGame') is not None else '')


crews_now = sorted([c for c in sc.get('crewChiefs', []) if c.get('current', {}).get('games')],
                   key=lambda c: -c['current']['perGame'])
teams = []
for d in teams_idx.get('divisions', []):
    for t in d['teams']:
        teams.append({**t, 'division': d['name']})
teams.sort(key=lambda t: -(t.get('perGame') or 0))
season_frame = next((f for f in sb.get('frames', []) if f['key'] == 'season'), {})
thru_txt = f'through Week {THRU}' if THRU else 'so far'


def crew_link(name):
    c = style_by_name.get(name) or next((x for x in sc.get('crewChiefs', []) if x['name'] == name), None)
    slug = (c or {}).get('slug')
    return f'<a href="/crew/{slug}/">{e(name)}</a>' if slug else e(name)


def type_rate(crew, t, career=True):
    s = style_by_name.get(crew)
    if not s:
        return None
    src = s['types'] if career else (s.get('seasons', {}).get(str(SEASON), {}) or {}).get('types', {})
    return (src.get(t) or {}).get('perGame')


# --------------------------------------------------------------------------- pages

def league_levels():
    """League per-game levels from season_comparison.json, with their windows (no fixed numbers)."""
    all_seasons = next((b.get('seasons') for b in sc.get('baselines', []) if b.get('key') == 'all'), None)
    lg_all = ((sc.get('league') or {}).get('baselines') or {}).get('all') or {}
    parts = []
    if all_seasons and lg_all.get('perGame') is not None:
        parts.append(f"{rate(lg_all, 'perGame')} per game in {all_seasons[0]}–{str(all_seasons[-1])[2:]}")
    if LG.get('perGame') is not None:
        parts.append(f"{rate(LG, 'perGame')} in {SEASON} {thru_txt}")
    return f" (league average {', '.join(parts)})" if parts else ''


def crew_pages():
    rows = []
    for c in crews_now:
        s = style_by_name.get(c['name'], {})
        allb = (c.get('baselines') or {}).get('all') or {}
        rows.append([f'<a href="/crew/{c["slug"]}/">{e(c["name"])}</a>', c['current']['games'], f'<strong>{rate(c["current"], "perGame")}</strong>',
                     rate(allb, 'perGame'), e((s.get('archetype') or {}).get('title', '—'))])
    top = crews_now[:3]
    refs = {r['slug']: r for r in (load('referees.json') or [])}
    former = sorted(sc.get('inactiveCrewChiefs', []), key=lambda c: -(refs.get(c['slug'], {}).get('last_season') or 0))
    former_rows = [[f'<a href="/crew/{c["slug"]}/">{e(c["name"])}</a>',
                    f"{refs.get(c['slug'], {}).get('first_season', '—')}–{refs.get(c['slug'], {}).get('last_season', '—')}",
                    ((c.get('baselines') or {}).get('all') or {}).get('games', '—'),
                    rate((c.get('baselines') or {}).get('all'), 'perGame')] for c in former]
    former_html = ('<h2>Former crew chiefs (since ' + str(START) + ')</h2>'
                   + table(['Crew chief', 'Seasons in the data', 'Games', 'Flags / game'], former_rows)
                   + f'<p class="st-note">Flags per game are raw averages; league levels vary by season{league_levels()}.</p>') if former_rows else ''
    body = f"""<h1 class="section-title">NFL Referee Stats {SEASON}</h1>
    <p class="section-subtitle">Penalties per game by crew chief, {SEASON} {thru_txt}
        <button class="info-trigger-inline" onclick="openExplainer('crew-chief')">What's a crew chief?</button></p>
    {tldr(f"Through Week {THRU} of {SEASON}, NFL games average <strong>{rate(LG, 'perGame')} accepted penalties</strong>. "
          + ("The most flags per game have come in games worked by " + ', '.join(f"{crew_link(c['name'])} ({rate(c['current'], 'perGame')})" for c in top) + ". " if top else '')
          + "Each crew chief's page lists his season and career numbers, style and most common calls.")}
    {BLOCKS_HERE}
    <h2>{SEASON} Crew Chief Stats This Season</h2>
    {table(['Crew chief', f'{SEASON} games', f'{SEASON} flags / game', f'{CAREER} flags / game', 'Career style'], rows)}
    {former_html}
    <p class="st-note">Accepted penalties in regular-season games each crew chief worked. Crew chiefs lead a seven-official crew; the data doesn't say which official threw each flag.</p>"""
    page('/crew/', f'NFL Referee Stats {SEASON} | NFL Officiating Observatory',
         f'Every active NFL crew chief ranked by penalties per game in {SEASON} {thru_txt}, with career averages and calling style.',
         body, crumbs=[('/', 'Home'), ('/crew/', 'Crew Chiefs')], blocks=FULL_PAGES['/crew/']['blocks'])

    for c in sc.get('crewChiefs', []) + sc.get('inactiveCrewChiefs', []):
        name, slug = c['name'], c['slug']
        prof = load(f'referee/{slug}.json') or {}
        s = style_by_name.get(name, {})
        cur = c.get('current') or {}
        allb = (c.get('baselines') or {}).get('all') or {}
        last = (c.get('baselines') or {}).get('lastSeason') or {}
        diff = (cur['perGame'] / LG['perGame'] - 1) * 100 if cur.get('perGame') and LG.get('perGame') else None
        arch = (s.get('archetype') or {})
        cur_style = (s.get('seasons', {}).get(str(SEASON)) or {}).get('archetype') or {}
        types = sorted(((t, v['perGame'], v['diffPct']) for t, v in (s.get('types') or {}).items()), key=lambda x: -abs(x[2] or 0))
        type_rows = [[e(t), f2(pg), f"{'+' if dp > 0 else ''}{dp:.0f}%" if dp is not None else '—'] for t, pg, dp in types]
        season_rows = [[str(r['season']), r['games'], rate(r, 'avg')] for r in prof.get('seasonStats', [])]
        recent = prof.get('recentGames', [])[:10]
        rec_rows = [[e(g.get('date', '')), f"{e(g['awayTeam']['abbr'])} @ {e(g['homeTeam']['abbr'])}",
                     f"{g.get('awayScore', '')}–{g.get('homeScore', '')}", g.get('penalties'),
                     f"{g['awayTeam']['abbr']} {g.get('awayPenalties')} · {g['homeTeam']['abbr']} {g.get('homePenalties')}"] for g in recent]
        summary = (f"{e(name)} is an NFL referee (crew chief). In {SEASON}, games his crew has worked average <strong>{rate(cur, 'perGame')} accepted penalties</strong>"
                   f" over {cur.get('games', 0)} games" + (f", {abs(diff):.0f}% {'above' if diff > 0 else 'below'} the league's {rate(LG, 'perGame')}" if diff is not None else '')
                   + f". Across {CAREER} his crew averaged {rate(allb, 'perGame')} per game"
                   + (f" ({allb.get('games')} games), a <strong>{e(arch.get('title', '').lower())}</strong> style: {e(arch.get('description', ''))}." if arch else '.')) if cur.get('games') else \
                  (f"{e(name)} is an NFL referee (crew chief). Across {CAREER} his crew averaged {rate(allb, 'perGame')} accepted penalties per game ({allb.get('games')} games).")
        traits = ''.join(f'<li>{e(t["text"])}</li>' for t in s.get('traits', []))
        sims = ', '.join(crew_link(x['name']) for x in s.get('similar', []))
        qa = []
        if cur.get('games'):
            qa.append((f'How many penalties does {name} call per game?',
                       f"<p>In {SEASON} {thru_txt}, games {e(name)}'s crew worked averaged {rate(cur, 'perGame')} accepted penalties and {rate(cur, 'yardsPerGame')} penalty yards per game ({cur['games']} games). "
                       f"His {CAREER} average was {rate(allb, 'perGame')}; the {SEASON} league average is {rate(LG, 'perGame')}.</p>"))
        if types:
            top = sorted(types, key=lambda x: -(x[1] or 0))[:3]
            qa.append((f'What penalties does {name} call most?',
                       f'<p>Per game, {CAREER}: ' + ', '.join(f"{e(t.lower())} ({f2(pg)})" for t, pg, _ in top) + '. '
                       + ('Compared with other crews: ' + '; '.join(e(t['text']) for t in s.get('traits', [])[:2]) + '.' if s.get('traits') else 'His mix of calls is close to the league average.') + '</p>'))
        if s.get('homeShare') is not None:
            qa.append((f'Does {name} call more penalties on the home team?',
                       f"<p>In {CAREER}, {pct(s['homeShare'])} of the flags in his games were on the home team (league: {pct(styles['league']['homeShare'])}). "
                       "Small differences like this are normal and are not evidence of bias.</p>"))
        schema = [{'@context': 'https://schema.org', '@type': 'ProfilePage', 'dateModified': NOW.isoformat(timespec='seconds'),
                   'name': f'{name}: NFL referee penalty stats', 'url': f'{SITE}/crew/{slug}/',
                   'mainEntity': {'@type': 'Person', 'name': name, 'jobTitle': 'NFL referee (crew chief)',
                                  'description': _strip(summary)[:300]}}]
        faq_html = faq(qa, schema) if qa else ''
        body = f"""<h1 class="section-title">{e(name)}: NFL referee penalty stats ({SEASON})</h1>
        {tldr(summary)}
        <div class="st-stats">
            <div><span>{SEASON} flags / game</span><b>{rate(cur, 'perGame')}</b><em>{cur.get('games', 0)} games · league {rate(LG, 'perGame')}</em></div>
            <div><span>{SEASON} yards / game</span><b>{rate(cur, 'yardsPerGame')}</b><em>league {rate(LG, 'yardsPerGame')}</em></div>
            <div><span>{(last or {}).get('games') and (SEASON - 1) or 'Last season'} flags / game</span><b>{rate(last, 'perGame')}</b><em>{last.get('games', 0)} games</em></div>
            <div><span>{CAREER} flags / game</span><b>{rate(allb, 'perGame')}</b><em>{allb.get('games', 0)} games</em></div>
        </div>
        <h2>Calling style</h2>
        <p>Career ({CAREER}): <strong>{e(arch.get('title', '—'))}</strong>, {e(arch.get('description', ''))}.{f" {SEASON} so far: <strong>{e(cur_style.get('title'))}</strong>." if cur_style else ''}</p>
        {f'<ul class="st-list">{traits}</ul>' if traits else '<p>Close to the league average on every measure we track.</p>'}
        {f'<p>Calls most like: {sims}.</p>' if sims else ''}
        {f'<h2>Penalty types vs the league ({CAREER}, season-adjusted, per game)</h2>' + table(['Penalty', 'Per game', 'vs league rate'], type_rows) if type_rows else ''}
        {'<h2>Season by season (regular season)</h2>' + table(['Season', 'Games', 'Flags / game'], season_rows) if season_rows else ''}
        {'<h2>Recent games (regular season)</h2>' + table(['Date', 'Game', 'Score', 'Flags', 'By team'], rec_rows) if rec_rows else ''}
        {f'<p class="st-note">Playoff games worked: {prof["playoffGames"]} (mixed crews; not included in rates).</p>' if prof.get('playoffGames') is not None else ''}
        <h2>Questions</h2>
        {faq_html}
        <p class="st-note">Statistics reflect the crew chief's assignment; crews change around the chief each year. Patterns, not motives.</p>
        {open_app(f'crew={slug}')}"""
        page(f'/crew/{slug}/', f'{name} NFL Referee Stats {SEASON}: Penalties Per Game & Calling Style',
             f"{name}'s crew averages {rate(cur, 'perGame')} penalties per game in {SEASON} (career {rate(allb, 'perGame')}). Calling style, most common penalties, season-by-season and recent games.",
             body, schema, crumbs=[('/', 'Home'), ('/crew/', 'Crew Chiefs'), (f'/crew/{slug}/', name)])


def team_pages():
    cost = {t['team']: t for t in ((fi.get('scopes') or {}).get('current') or {}).get('teams', [])}
    rows = [[fmt_rank(t.get('rank'), t.get('rankTied'), bare=True), f'<a href="/team/{t["abbr"]}/">{e(team_name(t["abbr"]))}</a>', t.get('games'), f'<strong>{rate(t, "perGame")}</strong>',
             rate({'perGame': t.get('lastSeasonPerGame'), **(t.get('lastSeasonCounts') or {})}, 'perGame'), f2(cost.get(t['abbr'], {}).get('pointsCostPerGame'))] for t in teams]
    most, least = teams[:3], teams[-3:]
    body = f"""<h1 class="section-title">NFL Team Penalty Stats {SEASON}</h1>
    <p class="section-subtitle">Most and least penalized teams, {SEASON} {thru_txt}</p>
    {tldr(f"Most penalized per game in {SEASON} {thru_txt}: " + ', '.join(f"{e(team_name(t['abbr']))} ({rate(t, 'perGame')})" for t in most)
          + ". Least: " + ', '.join(f"{e(team_name(t['abbr']))} ({rate(t, 'perGame')})" for t in reversed(least)) + f". League average: {league_team_rate()} per team per game.")}
    {table(['Rank', 'Team', 'Games', f'{SEASON} flags / game', f'{SEASON - 1} flags / game', 'Points given away / game'], rows)}
    <h2>NFL Team Penalties by Division {SEASON}</h2>
    {BLOCKS_HERE}
    <p class="st-note">Accepted penalties on each team, regular season. "Points given away" is the expected-points cost of those flags (see the <a href="/guide/#flag-cost">guide</a>).</p>"""
    page('/team/', f'NFL Team Penalty Stats {SEASON} | NFL Officiating Observatory',
         f'All 32 NFL teams ranked by penalties per game in {SEASON} {thru_txt}, with last season and the points their flags cost.',
         body, crumbs=[('/', 'Home'), ('/team/', 'Team Penalty Stats')], blocks=FULL_PAGES['/team/']['blocks'])

    for t in teams:
        a = t['abbr']
        p = load(f'teams/{a}.json') or {}
        cur, last = p.get('current') or {}, p.get('lastSeason') or {}
        ct = cost.get(a, {})
        name = team_name(a)
        types = [[e(x['type']), part_rate(x.get('currentCount'), cur.get('games'), x.get('currentPerGame')),
                  part_rate(x.get('priorCount'), (p.get('allPrior') or {}).get('games'), x.get('priorPerGame'))] for x in (p.get('committedTypes') or [])[:8]]
        crews = [[crew_link(x.get('name')), x.get('games'), rate(x, 'perGame')] for x in (p.get('crews') or [])[:8]]
        games = [[f"Wk {g['week']}", f"{'vs' if g.get('home') else '@'} {e(g['opponent'])}", e(g.get('result', '')) + ' ' + e(g.get('score', '')), g.get('flags'), g.get('opponentFlags')]
                 for g in (p.get('games') or [])]
        summary = (f"The {e(name)} are averaging <strong>{rate(cur, 'perGame')} accepted penalties per game</strong> in {SEASON} ({cur.get('games', 0)} games), "
                   f"{fmt_rank(p['rank'].get('current'), p['rank'].get('currentTied')) if isinstance(p.get('rank'), dict) else fmt_rank(t.get('rank'), t.get('rankTied'))} most in the NFL"
                   f" (league {league_team_rate()}). Last season: {rate(last, 'perGame')} per game."
                   + (f" Their flags have cost {f2(ct.get('pointsCostPerGame'))} expected points per game." if ct else ''))
        qa = [(f'How many penalties do the {name} average in {SEASON}?',
               f"<p>{rate(cur, 'perGame')} accepted penalties and {rate(cur, 'yardsPerGame')} penalty yards per game over {cur.get('games', 0)} games, "
               f"vs {rate(last, 'perGame')} per game in {SEASON - 1}. Opponents have been flagged {rate(cur, 'drawnPerGame')} times per game.</p>")]
        if types:
            qa.append((f'What penalties are the {name} called for most?',
                       '<p>Per game in ' + str(SEASON) + ': ' + ', '.join(f"{r[0].lower()} ({r[1]})" for r in types[:3]) + '.</p>'))
        schema = [{'@context': 'https://schema.org', '@type': 'WebPage', 'name': f'{name} penalty stats {SEASON}', 'url': f'{SITE}/team/{a}/',
                   'dateModified': NOW.isoformat(timespec='seconds'), 'about': {'@type': 'SportsTeam', 'name': name, 'sport': 'American football',
                                                                              'memberOf': {'@type': 'SportsOrganization', 'name': 'National Football League'}}}]
        body = f"""<h1 class="section-title">{e(name)} penalty stats ({SEASON})</h1>
        <p class="section-subtitle">{e(t['division'])}</p>
        {tldr(summary)}
        <div class="st-stats">
            <div><span>Flags / game</span><b>{rate(cur, 'perGame')}</b><em>{cur.get('games', 0)} games · league {league_team_rate()}</em></div>
            <div><span>Opponent flags / game</span><b>{rate(cur, 'drawnPerGame')}</b><em>flags drawn</em></div>
            <div><span>Penalty yards / game</span><b>{rate(cur, 'yardsPerGame')}</b><em>{SEASON - 1}: {rate(last, 'yardsPerGame')}</em></div>
            <div><span>Points given away / game</span><b>{f2(ct.get('pointsCostPerGame'))}</b><em>{fmt_rank(ct.get('rank'), ct.get('rankTied'))} most costly</em></div>
        </div>
        {'<h2>Most common penalties</h2>' + table(['Penalty', f'{SEASON} / game', f'{CAREER} / game'], types) if types else ''}
        {'<h2>Game log</h2>' + table(['Week', 'Opponent', 'Result', 'Flags on ' + a, 'Flags on opponent'], games) if games else ''}
        {f'<h2>By crew chief (since {START})</h2>' + table(['Crew chief', 'Games', f'Flags on {a} / game'], crews) if crews else ''}
        <h2>Questions</h2>
        {faq(qa, schema)}
        {open_app(f'team={a}')}"""
        page(f'/team/{a}/', f'{name} Penalty Stats {SEASON}: Flags Per Game, Most Common Penalties',
             f"The {name} average {rate(cur, 'perGame')} penalties per game in {SEASON}. Most common penalties, game log, crew chiefs and the points their flags cost.",
             body, schema, crumbs=[('/', 'Home'), ('/team/', 'Team Penalty Stats'), (f'/team/{a}/', name)])


def crew_rate(name):
    """'16.2 (14 games)': the crew chief's flags per game this season, with the games, and
    "small sample" below 8 (D13). The asg-phone text shows only in the stacked phone layout."""
    cur = next((x for x in sc.get('crewChiefs', []) if x['name'] == name), {}).get('current') or {}
    n = cur.get('games')
    if not n:
        return '<span class="asg-none">—</span>'
    return (f'<span class="asg-phone"> · </span>{rate(cur, "perGame")}'
            f'<span class="asg-phone"> flags / game, {SEASON}</span> ({at.games_text(n)})')


def in_kickoff_order(pv):
    return sorted(pv['games'], key=lambda g: (g.get('gameday') or '', g.get('gametime') or '', g['gameId']))


def assignments_table(pv, style=False):
    """The week's assignments, once: one row per game with a crew, in kickoff order. Phones
    stack each row into a block (styles.css .asg-table). The home page source and
    /assignments/ both use it. style: add the crew's career style. app.js assignmentsHtml()
    draws the same table."""
    head = ['Game', 'Kickoff', 'TV', 'Referee', f'Flags / game, {SEASON}'] + (['Crew career style'] if style else [])
    rows = [[e(f"{g['awayTeam']['name']} at {g['homeTeam']['name']}"), e(at.kickoff(g)),
             f'<span class="asg-phone"> · </span>{e(g["network"])}' if g.get('network') else '',
             crew_link(g['crew']['name']), crew_rate(g['crew']['name'])]
            + ([e((style_by_name.get(g['crew']['name'], {}).get('archetype') or {}).get('title', '—'))] if style else [])
            for g in in_kickoff_order(pv)]
    missing = at.not_assigned_line(pv['assignments'].get('notAssigned', 0))
    return table(head, rows, 'asg-table') + (f'<p class="asg-missing">{e(missing)}</p>' if missing else '')


def week_results(latest):
    """Last week's results, most flags first: shown when no week has assignments (#157)."""
    lw = latest.get('lastWeek')
    if not lw:
        return ''
    def crew(g):
        if not g.get('crew'):
            return '—'
        return crew_link(g['crew']['name']) + (' (emergency referee)' if g.get('crewEmergency') else '')
    rows = [[e(at.matchup(g)), crew(g), '—' if g.get('flags') is None else g['flags'],
             f"{f1(g['projected'])} ({g['range'][0]}–{g['range'][1]})" if g.get('projected') is not None else '—'] for g in lw['games']]
    return (f'<h3 class="asg-h">{at.results_heading(lw["week"])}</h3>'
            + table(['Game', 'Referee', 'Accepted penalties', 'Projected (likely range)'], rows))


def no_week_line(latest):
    return at.waiting_line(latest['week']) if latest['state'] == 'before-crews-post' else at.SEASON_OVER


def accuracy_line():
    """Projection Accuracy in one sentence, from the graded projections. Halves round up,
    as on the home page (86.5 shows as 87%)."""
    s = (card.get('live') or {}).get('summary')
    return '' if not s else (f"<h2>Projection Accuracy</h2>\n    <p>Projections published before kickoff: {s['games']} games graded, "
                             f"average miss {f1(s['avgMiss'])} flags, {int(s['hitRate'] + 0.5)}% in the likely range.</p>")


def assignments_page():
    """/assignments/ is built in every state, so it never shows an old week (#157)."""
    latest = prev_latest
    if latest.get('week') is None or (latest.get('state') == 'assignments' and not previews):
        return
    head = at.page_head(latest, previews)
    wk, n = latest['week'], len((previews or {}).get('games', []))
    if latest['state'] == 'assignments':
        a = previews['assignments']
        by_total = sorted(in_kickoff_order(previews), key=lambda g: -g['projection']['total'])
        rows = [[e(at.matchup(g)), f1(g['projection']['total']), f"{g['projection']['range'][0]}–{g['projection']['range'][1]}"] for g in by_total]
        body = f"""{tldr(f"{a['assigned']} of {a['games']} Week {wk} games still to play {'has' if a['assigned'] == 1 else 'have'} a referee assigned.")}
    {assignments_table(previews, style=True)}
    <h2>Week {wk} projected flags</h2>
    <p class="st-note">Model estimates of accepted penalties, most first, for the {n} game{'' if n == 1 else 's'} with a referee assigned. See <a href="/guide/#projections">how projections work</a>.</p>
    {table(['Game', 'Projected flags', 'Likely range'], rows)}"""
    else:
        body = f"""{tldr(e(no_week_line(latest)))}
    {week_results(latest)}"""
    body = f"""<h1 class="section-title">{head['h1']}</h1>
    {body}
    {accuracy_line()}
    <p class="st-note">Assignments as published before kickoff (Football Zebras).</p>
    {open_app('previews', 'See Assignments & Projections on the home page')}"""
    # dateModified: when the crew data last changed, not when the page was built
    schema = {'@context': 'https://schema.org', '@type': 'WebPage', 'name': head['title'], 'url': f'{SITE}/assignments/'}
    if latest.get('crewsChangedAt'):
        schema['dateModified'] = latest['crewsChangedAt']
    page('/assignments/', head['title'], head['description'], body, [schema],
         crumbs=[('/', 'Home'), ('/assignments/', 'Assignments & Projections')])



def trends_page():
    scmp = tt.get('seasonCompare', [])
    rows = [[str(x['season']), x['games'], rate(x, 'fullSeason') if x.get('complete') else '—', rate(x, 'early')] for x in scmp]
    comp = next((c for c in tt.get('comparisons', []) if c['key'] == tt.get('defaultComparison')), {})
    rising = sorted(tt.get('types', []), key=lambda r: -((r.get('current') or 0) - ((r.get('compare') or {}).get(comp.get('key')) or 0)))
    now_games, then_games, key = tt.get('currentGames'), comp.get('games'), comp.get('key')

    def change(r):   # the difference of the two numbers shown, as in app.js partDiff()
        now = round_once(r.get('currentCount'), now_games, 2)
        then = round_once((r.get('compareCounts') or {}).get(key), then_games, 2)
        return ((r.get('current') or 0) if now is None else now) - (((r.get('compare') or {}).get(key) or 0) if then is None else then)
    rrows = [[e(r['type']), part_rate(r.get('currentCount'), now_games, r.get('current')),
              part_rate((r.get('compareCounts') or {}).get(key), then_games, (r.get('compare') or {}).get(key)),
              signed2(change(r))] for r in rising]
    fw = fade()
    q = (tt.get('quarters') or {}).get('all') or {}
    by_quarter = [part_rate(c, q.get('games'), v) for c, v in zip(q.get('totalCounts') or [None] * 4, q.get('total') or [None] * 4, strict=True)]
    cost = ((fi.get('scopes') or {}).get('current') or {})
    sea = season_frame
    body = f"""<h1 class="section-title">NFL Penalty Trends {SEASON}</h1>
    <p class="section-subtitle">Are NFL penalties up in {SEASON}? Penalties per game by season, week, quarter and type.</p>
    {tldr(f"{SEASON} games average {season_vs_same_weeks(bold=True)}. "
          f"About {f1(sea.get('pctPlays'))}% of plays draw a flag (one every {rate(sea, 'flagEveryPlays')} plays). "
          + (f"The biggest increases vs {e(comp.get('label', 'last season'))}: " + ', '.join(f"{e(r['type'].lower())}" for r in rising[:3]) + '. ' if rising else '')
          + (f"Flags usually fade as the season goes on: {fade_sentence(fw)}" if fw else ''))}
    {report_callout()}
    {BLOCKS_HERE}
    <h2>NFL Penalties Per Game by Season, {START}–{SEASON}: Table</h2>
    {table(['Season', 'Games', 'Full season / game', f"{weeks.weeks_label(tt.get('throughWeek'))} / game"], rows)}
    <p class="st-note">Regular season. The early-weeks column compares every season over the same weeks as the current one, the fair comparison while a season is in progress.</p>
    <h2>Which penalties are increasing?</h2>
    {table(['Penalty', f'{SEASON} / game', f"{e(comp.get('short', 'Comparison'))} / game", 'Change'], rrows)}
    <h2>When are penalties called?</h2>
    <p>Since {START}, flags per game by quarter: Q1 {by_quarter[0]}, Q2 {by_quarter[1]}, Q3 {by_quarter[2]}, Q4 {by_quarter[3]}. The second quarter usually leads, partly because the two-minute drill packs in extra plays.</p>
    <h2>Home vs road</h2>
    <p>In {SEASON}, {f1(100 - (sea.get('homeShare') or 50))}% of flags are on road teams and {f1(sea.get('homeShare'))}% on home teams ({CAREER} crews: {pct(styles.get('league', {}).get('homeShare'))} on the home team).</p>
    <h2>What penalties cost</h2>
    <p>League-wide, flags cost each team about {f2((cost.get('league') or {}).get('pointsCostPerTeamGame'))} expected points per game in {SEASON}. Most costly: {', '.join(f"{e(team_name(x['team']))} ({f2(x['pointsCostPerGame'])})" for x in cost.get('teams', [])[:3])}.</p>
"""
    page('/trends/', f'NFL Penalty Trends {SEASON} | NFL Officiating Observatory',
         f'Are NFL penalties up in {SEASON}? Penalties per game by season and week, which penalties are rising, home vs road and what flags cost.',
         body, crumbs=[('/', 'Home'), ('/trends/', 'Penalty Trends')], blocks=FULL_PAGES['/trends/']['blocks'])


def dataset_page():
    exp = DATA / 'exports'
    exp.mkdir(parents=True, exist_ok=True)
    files = []

    def write(name, head, rows, desc):
        with open(exp / name, 'w', newline='', encoding='utf-8') as fh:
            w = csv.writer(fh)
            w.writerow(head)
            w.writerows(rows)
        files.append((name, desc, len(rows)))
    write(f'crew_chiefs_{SEASON}.csv', ['crew_chief', f'games_{SEASON}', f'flags_per_game_{SEASON}', f'yards_per_game_{SEASON}', f'career_games_{CAREER_US}', f'career_flags_per_game_{CAREER_US}', 'career_style'],
          [[c['name'], c['current'].get('games'), c['current'].get('perGame'), c['current'].get('yardsPerGame'),
            ((c.get('baselines') or {}).get('all') or {}).get('games'), ((c.get('baselines') or {}).get('all') or {}).get('perGame'),
            (style_by_name.get(c['name'], {}).get('archetype') or {}).get('title')] for c in crews_now], f'Penalties per game by crew chief, current season and {CAREER}')
    write(f'teams_{SEASON}.csv', ['team', 'games', 'flags_per_game', 'last_season_flags_per_game', 'rank'],
          [[t['abbr'], t.get('games'), t.get('perGame'), t.get('lastSeasonPerGame'), t.get('rank')] for t in teams], 'Penalties per game by team, current season')
    write('flags_by_season.csv', ['season', 'games', 'flags_per_game_full_season', 'flags_per_game_same_early_weeks'],
          [[x['season'], x['games'], x.get('fullSeason') if x.get('complete') else '', x.get('early')] for x in tt.get('seasonCompare', [])], 'League penalties per game by season')
    write('flags_by_week.csv', ['season', 'week', 'games', 'flags_per_game'],
          [[s_['season'], w['week'], w['games'], w['perGame']] for s_ in tt.get('weekly', {}).get('seasons', []) for w in s_['weeks']], f'League penalties per game by week of season, {START} to now')
    write('penalty_types_by_season.csv', ['penalty_type', 'season', 'per_game'],
          [[r['type'], b['season'], b['perGame']] for r in tt.get('types', []) for b in r.get('bySeason', [])], 'Per-game rate of each common penalty type by season')
    dist = [{'@type': 'DataDownload', 'encodingFormat': 'text/csv', 'name': n, 'contentUrl': f'{SITE}/data/exports/{n}'} for n, _, _ in files]
    schema = [{'@context': 'https://schema.org', '@type': 'Dataset',
               'name': 'NFL Officiating Observatory: NFL penalty and referee (crew chief) statistics',
               'description': (f'Accepted penalties in NFL regular-season games since {START}, aggregated by crew chief (head referee), team, season, '
                               'week and penalty type. Updated automatically during and after every game day. Includes penalties per game, penalty yards, calling-style '
                               'measures and the expected-points cost of penalties.'),
               'url': f'{SITE}/dataset/', 'sameAs': SITE,
               'keywords': ['NFL', 'penalties', 'referees', 'crew chief', 'officiating', 'football statistics', 'sports data'],
               'creator': {'@type': 'Organization', 'name': 'NFL Officiating Observatory', 'url': SITE},
               'isBasedOn': 'https://github.com/nflverse',
               'temporalCoverage': f'{START}-09/{TODAY}', 'spatialCoverage': 'United States',
               'dateModified': NOW.isoformat(timespec='seconds'),
               'license': 'https://creativecommons.org/licenses/by/4.0/',
               'creditText': 'NFL Officiating Observatory (nflobservatory.com), from nflverse play-by-play',
               'isAccessibleForFree': True, 'distribution': dist,
               'variableMeasured': ['penalties per game', 'penalty yards per game', 'penalties by type', 'expected points cost of penalties']}]
    rows = [[f'<a href="/data/exports/{n}">{e(n)}</a>', e(d), r] for n, d, r in files]
    body = f"""<h1 class="section-title">NFL Penalty Data: CSV Downloads</h1>
    {tldr(f"Free CSV downloads of NFL penalty statistics: by crew chief, team, season, week and penalty type, regular season since {START}. Updated automatically during and after every game day. "
          "Please credit nflobservatory.com.")}
    {table(['File', 'What it contains', 'Rows'], rows)}
    <h2>About the data</h2>
    <p>Built from NFL play-by-play published by <a href="https://github.com/nflverse" rel="noopener">nflverse</a>, with crew assignments from nflverse and Football Zebras.
    Counts are accepted penalties in regular-season games. Declined and offsetting penalties are not counted. See the <a href="/guide/#methodology">methodology</a>.</p>
    {open_app('data', 'See Crew Chiefs on the home page')}"""
    page('/dataset/', 'NFL Penalty Data: CSV Downloads | NFL Officiating Observatory',
         f'Free CSV downloads of NFL penalty statistics by crew chief, team, season, week and penalty type since {START}. Updated automatically during and after every game day.',
         body, schema, crumbs=[('/', 'Home'), ('/dataset/', 'Data')])


def guide_page():
    hold = sorted(((n, type_rate(n, 'Offensive Holding')) for n in style_by_name), key=lambda x: -(x[1] or 0))[:3]
    dpi = sorted(((n, type_rate(n, 'Defensive Pass Interference')) for n in style_by_name), key=lambda x: -(x[1] or 0))[:3]
    g_of = lambda n: style_by_name[n]['games']
    top_now = crews_now[:3]
    car = sorted(style_by_name.values(), key=lambda c: -c['perGame'])[:3]
    live = (card.get('live') or {}).get('summary') or {}
    fw = fade()
    comp = next((c for c in tt.get('comparisons', []) if c['key'] == tt.get('defaultComparison')), {})
    rising = sorted(tt.get('types', []), key=lambda r: -((r.get('current') or 0) - ((r.get('compare') or {}).get(comp.get('key')) or 0)))[:3]
    cost = ((fi.get('scopes') or {}).get('current') or {})
    lgs = styles.get('league', {})
    schema = []
    qa = [
        (f'Which NFL referees call the most penalties in {SEASON}?',
         f"<p>Through Week {THRU}, the most accepted penalties per game have come in games worked by " + '; '.join(f"{crew_link(c['name'])} ({rate(c['current'], 'perGame')} in {c['current']['games']} games)" for c in top_now)
         + f". The league average is {rate(LG, 'perGame')}. Early-season samples are small. <a href=\"/crew/\">All crew chiefs</a>.</p>"),
        ('Which NFL referees call the most penalties overall?',
         f'<p>Across the {CAREER} regular seasons (season-adjusted): ' + '; '.join(f"{crew_link(c['name'])} ({f1(c['perGame'])} per game, {c['games']} games)" for c in car)
         + f". League average: {rate(lgs, 'perGame')}.</p>"),
        ('Which NFL referees call the most holding penalties?',
         f'<p>Offensive holding per game in each crew chief\'s games, {CAREER}: ' + '; '.join(f"{crew_link(n)} ({f2(v)}, {g_of(n)} games)" for n, v in hold if v)
         + '. Rates are adjusted toward the league average to account for sample size.</p>'),
        ('Which NFL referees call the most pass interference?',
         f'<p>Defensive pass interference per game, {CAREER}: ' + '; '.join(f"{crew_link(n)} ({f2(v)}, {g_of(n)} games)" for n, v in dpi if v) + '.</p>'),
        ('Do NFL referees favor the home team?',
         f"<p>Slightly fewer flags go against home teams: across {CAREER} crews, {pct(lgs.get('homeShare'), 1)} of accepted penalties were on the home team "
         f"and {pct(1 - lgs.get('homeShare', 0.5), 1)} on the road team. In {SEASON}, {f1(season_frame.get('homeShare'))}% are on the home team. "
         "The gap is small and can reflect crowd noise (more false starts for road offenses) as much as officiating.</p>"),
        (f'Which NFL team commits the most penalties in {SEASON}?',
         '<p>' + ', '.join(f"<a href=\"/team/{t['abbr']}/\">{e(team_name(t['abbr']))}</a> ({rate(t, 'perGame')} per game)" for t in teams[:3])
         + f" lead the league {thru_txt}. Fewest: " + ', '.join(f"<a href=\"/team/{t['abbr']}/\">{e(team_name(t['abbr']))}</a> ({rate(t, 'perGame')})" for t in teams[-2:]) + '.</p>'),
        (f'Are NFL penalties up in {SEASON}?',
         f"<p>Yes. {SEASON} games average {season_vs_same_weeks()}. "
         + ('The biggest increases are in ' + ', '.join(e(r['type'].lower()) for r in rising) + '. ' if rising else '') + '<a href="/trends/">Penalty Trends</a>.</p>'),
        ('Do refs call more penalties early in the season?',
         (f"<p>Usually. In {fw['seasons']}, {fw['early']['label']} average {rate(fw['early'], 'perGame')} flags per game and {fw['late']['label']} average "
          f"{rate(fw['late'], 'perGame')}: {fewer_text(fw)} fewer, {fw['pctFewer']}% fewer. "
          "The last two weeks are lowest of all, partly because of resting starters and games with nothing at stake.</p>") if fw else '<p>Data not available.</p>'),
        ('How much does a penalty cost a team?',
         f"<p>About {f2((cost.get('league') or {}).get('pointsCostPerTeamGame'))} expected points per team per game in {SEASON}. The most costly flags are pass interference "
         "and personal fouls that hand the offense a first down on third down. <a href=\"#flag-cost\">How it's measured</a>.</p>"),
        ('How accurate are the penalty projections?',
         (f"<p>Projections published before kickoff have missed the actual flag count by {f2(live.get('avgMiss'))} on average, and {f1(live.get('hitRate'))}% landed inside the "
          f"projected range ({live.get('games')} games). Guessing the league average every game would have missed by {f2(live.get('baselineAvgMiss'))}.</p>") if live else '<p>The track record starts once games are graded.</p>'),
        ('What is an NFL crew chief?',
         '<p>The referee: the white-hat official who leads a seven-person officiating crew, announces penalties and has final authority on the field. '
         'The NFL assigns crews by crew chief each week. Play-by-play doesn\'t record which official threw a flag, so statistics are tracked by crew chief.</p>'),
    ]
    body = f"""<h1 class="section-title">NFL referee and penalty statistics: methodology, glossary and FAQ</h1>
    {tldr("How the NFL Officiating Observatory measures penalties, crew chiefs and teams, what every term means, and answers to the most common questions, with live numbers.")}
    <h2 id="faq">Frequently asked questions</h2>
    {faq(qa, schema)}
    <h2 id="methodology">Methodology</h2>
    <p><strong>What's counted.</strong> Accepted penalties in regular-season games since {START}, from NFL play-by-play published by nflverse. Declined and offsetting
    penalties are not counted. Playoffs are excluded so seasons compare fairly.</p>
    <p><strong>Crew chiefs.</strong> Each game is credited to its referee (crew chief), using nflverse officials data, the NFL schedule, and, for the newest week,
    the assignments published before kickoff by Football Zebras. Crews change around the chief each year, so these are crew-chief-level patterns, not
    individual officials. We describe patterns, not motives.</p>
    <p><strong>Comparisons.</strong> Penalties are up in recent seasons and run higher early in every season, so a current season is compared with the same
    weeks of past seasons, and crews and teams are compared with the league in the same games.</p>
    <h3 id="projections">How projections work</h3>
    <p>Before each game we project accepted penalties for each team from three things: the team's own discipline, what its opponent tends to draw,
    and the assigned crew chief's calling rate, each adjusted toward the league average when the sample is small. The projection includes a likely range
    and the chance of 15 or more flags. Every projection is saved before kickoff and graded after the game in the public track record.</p>
    <h3 id="flag-cost">How a penalty's cost is measured</h3>
    <p>When a flag erases the play, its cost is the change in expected points (nflverse's model) charged to the penalized team. When a flag is added on top
    of a play that counts, only the penalty yards are charged, at the league's expected points per yard. A flag that wipes out the offense's own touchdown
    is charged the touchdown's value (with the extra point), less the expected points before the play and anything the play kept. A flag that erases a
    failed two-point try is worth a retry at the league's two-point conversion rate.</p>
    <h3 id="styles">Crew styles</h3>
    <p>Each crew chief is placed by flags per game and yards per flag against the league average: <strong>game-changers</strong> (more flags, bigger calls),
    <strong>stop-and-start</strong> (more flags, smaller calls), <strong>few but costly</strong> and <strong>let them play</strong>. A trait is only listed when the
    difference is meaningful (5% for volume, 3 percentage points for shares, 15% for a penalty type).</p>
    <h2 id="glossary">Glossary</h2>
    <dl class="st-dl">
        <dt>Accepted penalty</dt><dd>A flag the offended team accepted; the only kind counted here.</dd>
        <dt>Flags per game</dt><dd>Accepted penalties on both teams in a game, averaged.</dd>
        <dt>Penalty yards</dt><dd>Yards assessed for accepted penalties.</dd>
        <dt>Pre-snap penalty</dt><dd>Fouls before the snap: false start, offside, encroachment, delay of game, illegal formation and similar.</dd>
        <dt>Flags drawn</dt><dd>Penalties called on a team's opponents.</dd>
        <dt>Expected points (EPA)</dt><dd>How many points a play changed a team's expected scoring, from nflverse's model.</dd>
        <dt>Key first down given</dt><dd>A defensive penalty that gave the offense a first down on 3rd or 4th down.</dd>
        <dt>Same-weeks comparison</dt><dd>Comparing a season in progress with past seasons over the same weeks.</dd>
    </dl>
    <h2 id="about">About</h2>
    <p>The NFL Officiating Observatory is an independent, data-driven project tracking NFL penalties and officiating patterns. Updated automatically during and after every game day.
    It is not affiliated with the NFL. Data is free to use with credit; see <a href="/dataset/">the data page</a>. Follow <a href="https://x.com/NFLObservatory" rel="noopener">@NFLObservatory</a>.</p>
    {open_app('season', 'Explore the live dashboard')}"""
    page('/guide/', 'NFL Referee & Penalty Stats Guide: Methodology, Glossary and FAQ | NFL Officiating Observatory',
         'Which NFL referees call the most penalties? Do refs favor home teams? Methodology, glossary and answers with live NFL penalty data.',
         body, schema, crumbs=[('/', 'Home'), ('/guide/', 'Guide')])


def home_summary():
    """Replace the marked block in index.html with this week's facts (visible + crawlable)."""
    idx = ROOT / 'index.html'
    s = idx.read_text(encoding='utf-8')
    a, b = '<!-- SEO:SUMMARY -->', '<!-- /SEO:SUMMARY -->'
    if a not in s or b not in s:
        return
    top = crews_now[:1]
    most = teams[:1]
    txt = (f"<strong>This week in NFL officiating:</strong> {SEASON} games average {season_vs_same_weeks()}."
           + (f" Most flags per game: {crew_link(top[0]['name'])}'s crew ({rate(top[0]['current'], 'perGame')})." if top else '')
           + (f" Most penalized team: <a href=\"/team/{most[0]['abbr']}/\">{e(team_name(most[0]['abbr']))}</a> ({rate(most[0], 'perGame')} per game)." if most else '')
           + ' <a href="/assignments/">Assignments &amp; Projections</a> · <a href="/guide/">FAQ</a>')
    block = f'{a}\n        <p class="tldr-text">{txt}</p>\n        {b}'
    i, j = s.index(a), s.index(b) + len(b)
    idx.write_text(s[:i] + block + s[j:], encoding='utf-8')


def menu_kickoffs():
    """The deploy copies of the hand-written pages (home, /gameday/) get this week's
    kickoffs in their menu, like every pre-rendered page. The committed files keep an
    empty list ("Menus match" ignores it)."""
    from sync_nav import expected
    for path, f in (('/', ROOT / 'index.html'), ('/gameday/', ROOT / 'gameday' / 'index.html')):
        s = f.read_text(encoding='utf-8')
        f.write_text(expected(path, s, KICKOFFS, V), encoding='utf-8', newline='\n')


def home_prefill():
    """Write real numbers into the home page sections the app fills with JavaScript, so the
    page source isn't 'Loading...' and empty tables. The app replaces each block on load."""
    idx = ROOT / 'index.html'
    s = idx.read_text(encoding='utf-8')

    def put(key, content):
        nonlocal s
        a, b = f'<!-- SEO:{key} -->', f'<!-- /SEO:{key} -->'
        if a in s and b in s:
            i, j = s.index(a) + len(a), s.index(b)
            s = s[:i] + content + s[j:]

    base = next((b for b in sc.get('baselines', []) if b['key'] == sc.get('defaultBaseline')), {})
    lb = ((sc.get('league') or {}).get('baselines') or {}).get(base.get('key'), {}) or {}
    pw = sc.get('partialWeek')
    put('SEASON_SUB', e(f"Regular season through Week {THRU}" + (f" (plus {pw['games']} game{'s' if pw['games'] != 1 else ''} from Week {pw['week']})" if pw else '')
                      + f", compared with {(base.get('label') or 'last season')[:1].lower() + (base.get('label') or 'last season')[1:]}."))

    def tile(label, val, cmp):
        return (f'<div class="season-stat"><div class="season-stat-label">{label}</div><div class="season-stat-value">{val}</div>'
                f'<div class="season-stat-compare">{cmp}</div></div>')
    put('SEASON_LEAGUE', ''.join([
        tile(f'{SEASON} so far', f"{LG.get('penalties', 0):,}", f"penalties · {LG.get('yards', 0):,} yards in {LG.get('games', 0)} games"),
        tile('Penalties per game', rate(LG, 'perGame'), f"{e(base.get('short', ''))}: {rate(lb, 'perGame')}"),
        tile('Penalty yards per game', rate(LG, 'yardsPerGame'), f"{e(base.get('short', ''))}: {rate(lb, 'yardsPerGame')}"),
        tile('Yards per penalty', rate(LG, 'yardsPerPenalty'), f"{e(base.get('short', ''))}: {rate(lb, 'yardsPerPenalty')}"),
    ]))
    put('SEASON_TABLE', ''.join(
        f"<tr><td><a href=\"/crew/{c['slug']}/\">{e(c['name'])}</a></td><td>{c['current']['games']}</td>"
        f"<td>{c['current'].get('penalties', '')} / {c['current'].get('yards', '')}</td><td>{rate(c['current'], 'perGame')}</td>"
        f"<td>{rate(c['current'], 'yardsPerGame')}</td><td>{rate((c.get('baselines') or {}).get(base.get('key')), 'perGame')} {e(base.get('short', ''))}</td></tr>"
        for c in crews_now))
    divs = ''
    for d in teams_idx.get('divisions', []):
        rows = ''.join(f'<li><a href="/team/{t["abbr"]}/">{e(team_name(t["abbr"]))}</a> {rate(t, "perGame")} flags/game</li>'
                       for t in sorted(d['teams'], key=lambda t: -(t.get('perGame') or 0)))
        divs += f'<div class="seo-prefill-col"><h3>{e(d["name"])}</h3><ul>{rows}</ul></div>'
    put('DIVISIONS', f'<div class="seo-prefill">{divs}</div>')
    if previews and prev_latest.get('state') == 'assignments':
        put('PREVIEWS', assignments_table(previews))
    elif prev_latest.get('week') is not None:
        put('PREVIEWS', f'<p class="asg-wait">{e(no_week_line(prev_latest))}</p>{week_results(prev_latest)}')
    put('REFEREES', '<div class="seo-prefill"><div class="seo-prefill-col wide"><h3>Crew Chiefs</h3><ul>' + ''.join(
        f"<li>{crew_link(c['name'])}: {rate(c['current'], 'perGame')} flags/game in {SEASON}, "
        f"{rate((c.get('baselines') or {}).get('all'), 'perGame')} in {CAREER}</li>" for c in crews_now) + '</ul></div></div>')
    put('REPORT', report_callout())     # newest special report under the summary (#258); '' when none
    refs = load('referees.json') or []
    put('DATA_TABLE', ''.join(
        f"<tr><td>{crew_link(r['name'])}</td><td>{r.get('games')}</td><td>{rate(r, 'avg_per_game')}</td>"
        f"<td>{'—' if r.get('min_penalties') is None else str(r['min_penalties']) + '–' + str(r['max_penalties'])}</td>"
        f"<td>{'—' if r.get('home_bias_pct') is None else f1(r['home_bias_pct']) + ' pts'}</td><td>{e(r.get('consistency') or '—')}</td></tr>"
        for r in refs))
    # Window labels the app fills on load (#116, #117): written into the page source too
    s = re.sub(r'(<span data-window="career">)[^<]*(</span>)', lambda m: m.group(1) + e(CAREER) + m.group(2), s)
    s = re.sub(r'(<span data-window="dataStart">)[^<]*(</span>)', lambda m: m.group(1) + f'since {START}' + m.group(2), s)
    # The season in home headings ("NFL Referee Stats <season>", #158), filled by the app too
    s = re.sub(r'(<span data-season>)[^<]*(</span>)', lambda m: m.group(1) + str(SEASON) + m.group(2), s)
    idx.write_text(s, encoding='utf-8')


def report_callout():
    """One line pointing to the newest special report (shown on /trends/). '' when there are none."""
    if not REPORTS:
        return ''
    r = REPORTS[0]
    return (f'<p class="rp-callout"><span>Special report</span> <a href="{r["path"]}">{e(r["headline"])}</a> '
            f'<a class="rp-callout-all" href="/reports/">All reports →</a></p>')


def report_pages():
    """/reports/ and one page per report in content/reports/ (scripts/special_reports.py). Run last:
    each report's links to this site are checked against the pages built before it."""
    if not REPORTS:
        return
    crumbs = [('/', 'Home'), ('/reports/', 'Special Reports')]
    page('/reports/', 'NFL Officiating Special Reports | NFL Officiating Observatory',
         'Longer studies of NFL penalties and officiating, built from play-by-play data, with the method and sources shown.',
         index_html(REPORTS), crumbs=crumbs)
    known = {'/', '/gameday/', *SITEMAP, *(r['path'] for r in REPORTS)}
    for r in REPORTS:
        body = report_html(r)
        check_report(r, body, ROOT, known)
        page(r['path'], f"{r['title']} | NFL Officiating Observatory", r['description'], body, schema=report_schema(r),
             crumbs=crumbs + [(r['path'], r['headline'])], og_image=r['ogImage'], article=r['published'])


def sitemap_and_llms():
    urls = ['/', '/gameday/'] + [p for p in SITEMAP if p != '/']
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in dict.fromkeys(urls):
        pr = '1.0' if u == '/' else '0.8' if u.count('/') <= 2 else '0.6'
        xml.append(f'  <url><loc>{SITE}{u}</loc><lastmod>{TODAY}</lastmod><changefreq>weekly</changefreq><priority>{pr}</priority></url>')
    xml.append('</urlset>')
    (ROOT / 'sitemap.xml').write_text('\n'.join(xml) + '\n', encoding='utf-8')
    top = ', '.join(f"{c['name']} ({rate(c['current'], 'perGame')}/game)" for c in crews_now[:3])
    llms_reports = ''.join(f"- [Special report: {r['headline']}]({SITE}{r['path']}): {r['description']}\n" for r in REPORTS)
    llms = f"""# NFL Officiating Observatory

> Independent, data-driven tracking of NFL penalties and officiating: accepted penalties in regular-season games since {START}, by crew chief (head referee), team, season, week and penalty type, with pre-game flag projections and a public track record. Updated automatically during and after every game day. Not affiliated with the NFL.

Current numbers: {SEASON} games average {season_vs_same_weeks()}. Most flags per game by crew chief: {top}.

## Key pages
- [Referee (crew chief) stats]({SITE}/crew/): every active crew chief, penalties per game, career and style
- [Assignments & Projections]({SITE}/assignments/): crew chief for each game this week, with projections
- [Penalty trends]({SITE}/trends/): by season, week, penalty type, home vs road, cost of penalties
- [Team penalty stats]({SITE}/team/): all 32 teams ranked by penalties per game
- [Guide and FAQ]({SITE}/guide/): methodology, glossary, common questions with live numbers
{llms_reports}- [Data downloads]({SITE}/dataset/): CSVs, free to use with credit

## Notes for accurate use
- Counts are accepted penalties, regular season only.
- Statistics are tracked by crew chief; play-by-play doesn't say which official threw a flag.
- Early-season samples are small; patterns, not motives.
"""
    (ROOT / 'llms.txt').write_text(llms, encoding='utf-8')


if __name__ == '__main__':
    crew_pages()
    team_pages()
    assignments_page()
    trends_page()
    dataset_page()
    guide_page()
    report_pages()
    home_summary()
    home_prefill()
    menu_kickoffs()
    sitemap_and_llms()
    print(f'✓ static pages: {len(SITEMAP)} · sitemap.xml · llms.txt · data/exports/*.csv · home summary · '
          f'{len(KICKOFFS)} kickoffs in the menu')
