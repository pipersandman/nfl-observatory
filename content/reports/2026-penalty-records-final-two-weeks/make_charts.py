"""Draws this report's charts and number tables in the site's theme.

    python content/reports/2026-penalty-records-final-two-weeks/make_charts.py

Standard library only. The numbers come from data.json in this folder (the report's
published figures: nflverse play-by-play, regular season, accepted penalties, 1999 through
Week 16 of 2026). The SVG and table files are committed; build_static.py places them into
the page where body.html says {{include file-name}}. Colors come from the site's CSS
(classes rp-*): yellow = where to look, gray = everything else.
"""
import json
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / 'data.json').read_text(encoding='utf-8'))
INK = '#ecebe7'


def svg_open(w, h, key, title, desc):
    return [f'<svg class="rp-chart" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{key}-t {key}-d" xmlns="http://www.w3.org/2000/svg">',
            f'<title id="{key}-t">{escape(title)}</title>', f'<desc id="{key}-d">{escape(desc)}</desc>']


def hbars(key, title, desc, rows, vmax, fmt='{}', label_w=250, row_h=34, narrow=False):
    """Ranked horizontal bars, biggest first. rows: (label, quiet note, value, highlight?, hover text).
    narrow=True is the phone version (380 wide)."""
    W, top, right, f1, f2 = 720, 8, 660, 14, 11.5
    if narrow:
        W, right, label_w, f1, f2, key = 380, 338, 166, 12, 11, key + 'n'
    H = top + len(rows) * row_h + 6
    o = svg_open(W, H, key, title, desc)
    for i, (label, note, v, focus, tip) in enumerate(rows):
        y = top + i * row_h
        x1 = label_w + (v / vmax) * (right - label_w)
        o.append(f'<text class="rp-ink{" rp-b" if focus else ""}" x="{label_w - 12}" y="{y + 15}" text-anchor="end" font-size="{f1}">{escape(label)}</text>')
        if note:
            o.append(f'<text class="rp-quiet" x="{label_w - 12}" y="{y + 29}" text-anchor="end" font-size="{f2}">{escape(note)}</text>')
        o.append(f'<rect class="{"rp-dot-focus" if focus else "rp-dot-hist"}" x="{label_w}" y="{y + 4}" width="{x1 - label_w:.1f}" height="18" rx="2"><title>{escape(tip)}</title></rect>')
        o.append(f'<text class="rp-ink rp-b" x="{x1 + 8:.1f}" y="{y + 18}" font-size="{f1}">{fmt.format(v)}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def watch_chart(narrow=False):
    """One row per mark: an outlined track the length of the mark, filled as far as the current
    number. Yellow = two more games at this season's average would pass it. narrow=True is the phone version."""
    rows = D['watch']
    W, label_w, right, tx, row_h, top, f1, f2 = 720, 214, 520, 536, 46, 8, 14.5, 12
    if narrow:
        W, label_w, right, tx, row_h, f1, f2 = 380, 160, 266, 275, 50, 12.5, 10.5
    H = top + len(rows) * row_h + 34
    o = svg_open(W, H, 'wtn' if narrow else 'wt', 'How close each 2026 penalty mark is with two games left',
                 'Twelve rows, closest first. Each bar shows the current number as a share of the mark it is chasing. '
                 'The Packers have 117 penalties against a team high of 118. The Cowboys have 128 against 137, the most in a 17-game season. '
                 'Deonte Banks, last, has 143 penalty yards against 203.')
    for i, r in enumerate(rows):
        y = top + i * row_h
        frac = min(r['now'] / r['mark'], 1)
        focus = r['onPace']
        tip = f"{r['who']}, {r['what']}: {r['now']:,} now. Mark: {r['mark']:,} ({r['markNote']}). {r['need']} more to pass it."
        o.append(f'<text class="rp-ink rp-b" x="{label_w - 12}" y="{y + 17}" text-anchor="end" font-size="{f1}">{escape(r["who"])}</text>')
        o.append(f'<text class="rp-quiet" x="{label_w - 12}" y="{y + 33}" text-anchor="end" font-size="{f2}">{escape(r["what"])}</text>')
        o.append(f'<rect x="{label_w}" y="{y + 8}" width="{right - label_w}" height="20" rx="2" fill="none" stroke="#3a3f46" stroke-width="1.4"><title>{escape(tip)}</title></rect>')
        o.append(f'<rect class="{"rp-dot-focus" if focus else "rp-dot-hist"}" x="{label_w}" y="{y + 8}" width="{frac * (right - label_w):.1f}" height="20" rx="2"><title>{escape(tip)}</title></rect>')
        o.append(f'<text class="rp-ink rp-b" x="{tx}" y="{y + 17}" font-size="{f1}">{r["now"]:,} of {r["mark"]:,}</text>')
        o.append(f'<text class="rp-quiet" x="{tx}" y="{y + 33}" font-size="{f2}">{r["need"]} more to pass</text>')
    yk = top + len(rows) * row_h + 18
    o.append(f'<rect class="rp-dot-focus" x="{label_w}" y="{yk - 11}" width="14" height="13" rx="2"/>')
    o.append(f'<text class="rp-quiet" x="{label_w + 22}" y="{yk}" font-size="12.5">{"Would pass at its 2026 average" if narrow else "Two more games at its 2026 average would pass the mark"}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def race_chart(narrow=False):
    """Running penalty totals by team game: the 2026 Cowboys and Panthers against the 2024 Jets
    (most in a 17-game season) and the 2011 Raiders (most in any season). narrow=True is the phone version."""
    W, H, left, right, top, bottom, vmax = 720, 420, 46, 596, 22, 366, 170
    if narrow:
        W, H, left, right, top, bottom = 380, 360, 34, 286, 18, 308
    X = lambda g: left + (g - 1) / 16 * (right - left)
    Y = lambda v: bottom - v / vmax * (bottom - top)
    o = svg_open(W, H, 'rcn' if narrow else 'rc', 'Running penalty totals by game: 2026 Cowboys and Panthers against the 2024 Jets and 2011 Raiders',
                 'Line chart of cumulative accepted penalties by team game. After 15 games the 2026 Cowboys have 128 and the 2026 Panthers 124. '
                 'The 2024 Jets had 115 after 15 games and finished with 137 in 17. The 2011 Raiders had 155 after 15 games and finished with 163 in 16.')
    for t in (0, 50, 100, 150):
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{left - 8}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12.5">{t}</text>')
    o.append(f'<line class="rp-ref" x1="{left}" x2="{right}" y1="{Y(137):.1f}" y2="{Y(137):.1f}"/>')
    o.append(f'<text class="rp-quiet" x="{left + 6}" y="{Y(137) - 6:.1f}" font-size="12">137, the most in a 17-game season</text>')
    for g in (1, 5, 10, 15, 17):
        o.append(f'<text class="rp-quiet" x="{X(g):.1f}" y="{bottom + 20}" text-anchor="middle" font-size="12.5">{g}</text>')
    o.append(f'<text class="rp-quiet" x="{(left + right) / 2:.1f}" y="{bottom + 42}" text-anchor="middle" font-size="13">Team\'s game number</text>')
    series = {(r['season'], r['abbr']): r for r in D['race']}
    order = [((2011, 'LV'), 'hist', '2011 Raiders', -4), ((2024, 'NYJ'), 'hist', '2024 Jets', -8),
             ((2026, 'CAR'), 'ink', 'Panthers', 22), ((2026, 'DAL'), 'focus', 'Cowboys', 7)]
    for k, style, label, dy in order:
        r = series[k]
        cum, pts = 0, []
        for g, n in enumerate(r['perGame'], 1):
            cum += n
            pts.append((g, cum))
        line = ' '.join(f'{X(g):.1f},{Y(v):.1f}' for g, v in pts)
        if style == 'hist':
            o.append(f'<polyline class="rp-line-hist" points="{line}"/>')
        elif style == 'focus':
            o.append(f'<polyline class="rp-line-focus" points="{line}"/>')
        else:
            o.append(f'<polyline fill="none" stroke="{INK}" stroke-width="2.5" points="{line}"/>')
        for g, v in pts:
            tip = f"{r['season']} {r['name']}: {v} after {g} game{'s' if g > 1 else ''}"
            last = g == len(pts)
            cls = 'rp-dot-focus' if style == 'focus' else 'rp-dot-hist'
            paint = f' fill="{INK}"' if style == 'ink' else f' class="{cls}"'
            radius = 5 if last else 2.6 if style != 'hist' else 2
            o.append(f'<circle{paint} cx="{X(g):.1f}" cy="{Y(v):.1f}" r="{radius}"><title>{tip}</title></circle>')
        g, v = pts[-1]
        big = style != 'hist'
        fs = (12.5 if narrow else 14) if big else (11.5 if narrow else 12.5)
        o.append(f'<text class="{"rp-ink rp-b" if big else "rp-quiet"}" x="{X(g) + 10:.1f}" y="{Y(v) + dy:.1f}" font-size="{fs}">{label} {v}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def delay_chart(narrow=False):
    """Delay of game penalties by season, 1999 to 2026. narrow=True is the phone version."""
    rows = D['delayBySeason']
    W, H, left, right, y0, y1, vmax = 720, 320, 40, 706, 26, 268, 200
    if narrow:
        W, H, left, right = 380, 300, 30, 376
    step = (right - left) / len(rows)
    Y = lambda v: y1 - v / vmax * (y1 - y0)
    o = svg_open(W, H, 'dgn' if narrow else 'dg', 'Delay of game penalties by season, 1999 to 2026',
                 'Column chart. Delay of game penalties ranged from 92 in 2006 to 175 in 2025 over full seasons. '
                 'The 2026 season has 191 through 240 of 272 games, already the most.')
    for t in (0, 50, 100, 150, 200):
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{left - 8}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12">{t}</text>')
    lowest = min(rows, key=lambda r: r['delayOfGame'])['season']
    for i, r in enumerate(rows):
        x = left + i * step + step * 0.14
        bw = step * 0.72
        v, now = r['delayOfGame'], r['season'] == 2026
        tip = f"{r['season']}: {v} delay of game penalties in {r['games']} games ({v / r['games']:.2f} per game)"
        o.append(f'<rect class="{"rp-dot-focus" if now else "rp-dot-hist"}" x="{x:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{y1 - Y(v):.1f}" rx="2"><title>{tip}</title></rect>')
        if now or r['season'] in (1999, 2007, 2025, lowest):
            o.append(f'<text class="{"rp-ink rp-b" if now else "rp-quiet"}" x="{x + bw / 2:.1f}" y="{Y(v) - 6:.1f}" text-anchor="middle" font-size="{14.5 if now else 11.5 if narrow else 12.5}">{v}</text>')
        if r['season'] in ((1999, 2010, 2020, 2026) if narrow else (1999, 2005, 2010, 2015, 2020, 2026)):
            o.append(f'<text class="rp-quiet" x="{x + bw / 2:.1f}" y="{y1 + 18}" text-anchor="middle" font-size="12">{r["season"]}</text>')
    o.append(f'<text class="rp-quiet" x="{right}" y="{H - 8}" text-anchor="end" font-size="12">2026 is through Week 16, with 32 games left</text>')
    o.append('</svg>')
    return '\n'.join(o)


GAME = {'SEA': 'Seattle', 'CAR': 'Carolina', 'PIT': 'Pittsburgh', 'TEN': 'Tennessee', 'WAS': 'Washington', 'JAX': 'Jacksonville',
        'PHI': 'Philadelphia', 'SF': 'San Francisco', 'IND': 'Indianapolis', 'CLE': 'Cleveland', 'MIN': 'Minnesota', 'NYJ': 'Jets',
        'DEN': 'Denver', 'NE': 'New England', 'BUF': 'Buffalo', 'MIA': 'Miami', 'NO': 'New Orleans', 'ATL': 'Atlanta',
        'NYG': 'Giants', 'DAL': 'Dallas', 'DET': 'Detroit', 'CHI': 'Chicago', 'LA': 'Rams', 'TB': 'Tampa Bay', 'LV': 'Raiders',
        'ARI': 'Arizona', 'KC': 'Kansas City', 'LAC': 'Chargers', 'BAL': 'Baltimore', 'CIN': 'Cincinnati', 'HOU': 'Houston', 'GB': 'Green Bay'}


def game_name(code):
    """'SEA at CAR' -> 'Seattle at Carolina'; blank when the crew chief has no Week 17 game."""
    if not code:
        return 'No game'
    away, home = code.split(' at ')
    return f'{GAME[away]} at {GAME[home]}'


def crew_chart(narrow=False):
    """Every crew chief season since 2015 as a dot: accepted penalties per game. 2026 crew chiefs at
    15 or more are yellow and named. narrow=True is the phone version."""
    rows = D['crewChiefSeasons']
    W, H, left, right, top, bottom, lo, hi = 720, 430, 46, 548, 20, 380, 8, 17.5
    if narrow:
        W, H, left, right, top, bottom = 380, 400, 30, 262, 16, 352
    X = lambda s: left + 14 + (s - 2015) / 11 * (right - left - 28)
    Y = lambda v: bottom - (v - lo) / (hi - lo) * (bottom - top)
    o = svg_open(W, H, 'ccn' if narrow else 'cc', 'Accepted penalties per game for every crew chief season, 2015 to 2026',
                 'Dot plot with one dot per crew chief per season. In 2026 five crew chiefs average 15 or more penalties a game: '
                 'Craig Wrolstad 16.21, Adrian Hill 15.85, Scott Novak 15.73, Clete Blakeman 15.29 and Alex Moore 15.15. '
                 'No earlier season had more than four, and from 2020 to 2023 none did. The highest is Shawn Hochuli at 16.87 in 2018.')
    for t in (8, 10, 12, 14, 16):
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{left - 8}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12.5">{t}</text>')
    o.append(f'<line class="rp-ref" x1="{left}" x2="{right}" y1="{Y(15):.1f}" y2="{Y(15):.1f}"/>')
    o.append(f'<text class="rp-quiet" x="{X(2021.5):.1f}" y="{Y(15) - 6:.1f}" text-anchor="middle" font-size="12">15 a game</text>')
    for s in ((2015, 2020, 2026) if narrow else (2015, 2017, 2019, 2021, 2023, 2026)):
        o.append(f'<text class="rp-quiet" x="{X(s):.1f}" y="{bottom + 20}" text-anchor="middle" font-size="12.5">{s}</text>')
    labels = []
    for r in rows:
        focus = r['season'] == 2026 and r['perGame'] >= 15
        tip = f"{r['name']}, {r['season']}: {r['perGame']:.2f} per game ({r['flags']} in {r['games']} games)"
        fade = '' if focus else ' opacity="0.8"'
        o.append(f'<circle class="{"rp-dot-focus" if focus else "rp-dot-hist"}" cx="{X(r["season"]):.1f}" cy="{Y(r["perGame"]):.1f}" r="{5.5 if focus else 3.4}"'
                 f'{fade}><title>{tip}</title></circle>')
        if focus:
            labels.append(r)
    top_row = max(rows, key=lambda r: r['perGame'])
    o.append(f'<text class="rp-quiet" x="{X(top_row["season"]):.1f}" y="{Y(top_row["perGame"]) - 9:.1f}" text-anchor="middle" font-size="12">'
             f'{top_row["name"].split()[-1] if narrow else top_row["name"]}, {top_row["perGame"]:.2f}</text>')
    step, y = (15 if narrow else 17), None
    for r in sorted(labels, key=lambda r: -r['perGame']):
        want = Y(r['perGame']) + 4
        y = want if y is None else max(want, y + step)
        name = r['name'].split()[-1] if narrow else r['name']
        o.append(f'<text class="rp-ink rp-b" x="{X(2026) + 12:.1f}" y="{y:.1f}" font-size="{12 if narrow else 13.5}">{name} {r["perGame"]:.2f}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def table(heads, rows):
    th = ''.join(f'<th>{escape(h)}</th>' for h in heads)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(c))}</td>' for c in r) + '</tr>' for r in rows)
    return f'<div class="table-scroll"><table class="pv-table st-table"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def build():
    rookies, dpi = D['rookies'], D['dpiYards']
    bars = {
        'rookies': dict(key='rk', title='Most penalties on a rookie in a season since 1999',
            desc='Bar chart of the six highest rookie totals. Alex Barron of the 2005 Rams is first with 16. Jawaan Taylor and Jared Veldheer had 15. '
                 'Emmanuel Pregnon of the 2026 Jaguars has 14 with two games left.',
            rows=[(r['name'], f"{r['team']}, {r['season']} · {r['pos']}", r['flags'], r['season'] == 2026,
                   f"{r['name']}, {r['team']} {r['season']}: {r['flags']} penalties, {r['yards']} yards") for r in rookies], vmax=17.5),
        'dpi-yards': dict(key='dp', title='Most defensive pass interference yards by a team in a season since 1999',
            desc='Bar chart of the five highest team totals and the 2026 Giants. The 2021 49ers are first with 367 yards on 20 calls. '
                 'The 2026 Giants have 295 yards on 15 calls with two games left.',
            rows=[(f"{r['name']}, {r['season']}", f"{r['calls']} calls", r['yards'], r['season'] == 2026,
                   f"{r['name']} {r['season']}: {r['yards']} yards on {r['calls']} defensive pass interference calls") for r in dpi], vmax=400, label_w=170),
    }
    out = {f'chart-{k}{suffix}.svg': hbars(narrow=bool(suffix), **v) for k, v in bars.items() for suffix in ('', '-narrow')}
    race = D['race']
    most = max(len(r['perGame']) for r in race)
    race_rows = []
    for g in range(most):
        row = [g + 1]
        for r in race:
            row.append(sum(r['perGame'][:g + 1]) if g < len(r['perGame']) else '')
        race_rows.append(row)
    out |= {
        'chart-watch.svg': watch_chart(),
        'chart-watch-narrow.svg': watch_chart(narrow=True),
        'chart-race.svg': race_chart(),
        'chart-race-narrow.svg': race_chart(narrow=True),
        'chart-delay.svg': delay_chart(),
        'chart-delay-narrow.svg': delay_chart(narrow=True),
        'chart-crew.svg': crew_chart(),
        'chart-crew-narrow.svg': crew_chart(narrow=True),
        'table-crew.html': table(['Crew chief', 'Games', 'Penalties', 'Per game', 'Yards per game', 'Own highest season before 2026', 'Last season', 'Week 17 game'],
                                 [[c['name'], c['games'], c['flags'], f"{c['perGame']:.2f}", f"{c['yardsPerGame']:.1f}", f"{c['priorHigh']:.2f}", f"{c['perGame2025']:.2f}", game_name(c['week17'])]
                                  for c in D['crewChiefs2026']]),
        'table-watch.html': table(['Who', 'What', 'Now', 'Mark', 'Who holds it', 'More needed to pass'],
                                  [[r['who'], r['what'], f"{r['now']:,}", f"{r['mark']:,}", r['markNote'], r['need']] for r in D['watch']]),
        'table-race.html': table(['Team game'] + [f"{r['season']} {r['name']}" for r in race], race_rows),
        'table-team-seasons.html': table(['Team', 'Season', 'Games', 'Penalties', 'Yards'],
                                         [[r['name'], r['season'], r['games'], r['flags'], f"{r['yards']:,}"] for r in D['teamSeasons']]),
        'table-rookies.html': table(['Player', 'Team', 'Season', 'Position', 'Penalties', 'Yards'],
                                    [[r['name'], r['team'], r['season'], r['pos'], r['flags'], r['yards']] for r in rookies]),
        'table-delay.html': table(['Season', 'Games', 'Delay of game', 'Per game', 'Illegal shift'],
                                  [[r['season'], r['games'], r['delayOfGame'], f"{r['delayOfGame'] / r['games']:.2f}", r['illegalShift']] for r in D['delayBySeason']]),
        'table-dpi-yards.html': table(['Team', 'Season', 'Calls', 'Yards'], [[r['name'], r['season'], r['calls'], r['yards']] for r in dpi]),
    }
    for name, text in out.items():
        (HERE / name).write_text(text + '\n', encoding='utf-8', newline='\n')
        print('wrote', name)


if __name__ == '__main__':
    build()
