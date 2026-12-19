"""Draws this report's charts and number tables in the site's theme.

    python content/reports/2026-standout-penalty-stats/make_charts.py

Standard library only. The numbers come from data.json in this folder (the report's
published figures: nflverse play-by-play, regular season, accepted penalties, Weeks 1-14
of each season). The SVG and table files are committed; build_static.py places them into
the page where body.html says {{include file-name}}. Colors come from the site's CSS
(classes rp-*): yellow = where to look, gray = everything else.
"""
import json
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / 'data.json').read_text(encoding='utf-8'))


def svg_open(w, h, key, title, desc):
    return [f'<svg class="rp-chart" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{key}-t {key}-d" xmlns="http://www.w3.org/2000/svg">',
            f'<title id="{key}-t">{escape(title)}</title>', f'<desc id="{key}-d">{escape(desc)}</desc>']


def hbars(key, title, desc, rows, vmax, fmt='{}', label_w=250, row_h=34, narrow=False):
    """Ranked horizontal bars, biggest first. rows: (label, quiet note, value, highlight?, hover text).
    narrow=True is the phone version (380 wide)."""
    W, top, right, f1, f2 = 720, 8, 660, 14, 11.5
    if narrow:
        W, right, label_w, f1, f2, key = 380, 344, 166, 12, 11, key + 'n'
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


def teams_chart(narrow=False):
    """All 32 teams, most flags per game first, with a tick where each stood a year ago.
    narrow=True is the phone version (380 wide)."""
    rows = D['teams']
    W, label_w, right, top, row_h, vmax, vx = 720, 118, 640, 30, 20, 10, 684
    if narrow:
        W, label_w, right, vx = 380, 96, 328, 376
    H = top + len(rows) * row_h + (56 if narrow else 34)
    X = lambda v: label_w + v / vmax * (right - label_w)
    o = svg_open(W, H, 'tmn' if narrow else 'tm', 'Penalties per game by team, 2026 through Week 14',
                 'Bar chart of all 32 teams, most penalties per game first. Carolina leads at 8.85 after 5.46 at the same '
                 'point of 2025. Minnesota has the fewest at 5.08. A tick on each row marks the team\'s 2025 figure through Week 14.')
    for t in (0, 2, 4, 6, 8, 10):
        o.append(f'<line class="rp-grid" x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{top - 4}" y2="{top + len(rows) * row_h}"/>')
        o.append(f'<text class="rp-quiet" x="{X(t):.1f}" y="{top - 10}" text-anchor="middle" font-size="12">{t}</text>')
    for i, t in enumerate(rows):
        y = top + i * row_h
        focus = t['abbr'] in ('CAR', 'MIN', 'LA')
        tip = (f"{t['name']}: {t['perGame']:.2f} per game ({t['flags']} in {t['games']} games); "
               f"2025 through Week 14: {t['perGame2025']:.2f}")
        o.append(f'<text class="rp-ink{" rp-b" if focus else ""}" x="{label_w - 10}" y="{y + 14}" text-anchor="end" font-size="13">{t["name"]}</text>')
        o.append(f'<rect class="{"rp-dot-focus" if focus else "rp-dot-hist"}" x="{label_w}" y="{y + 3}" width="{X(t["perGame"]) - label_w:.1f}" height="13" rx="2"><title>{tip}</title></rect>')
        xm = X(t['perGame2025'])
        o.append(f'<line x1="{xm:.1f}" x2="{xm:.1f}" y1="{y}" y2="{y + 19}" stroke="#ecebe7" stroke-width="2.5"><title>{tip}</title></line>')
        o.append(f'<text class="rp-ink rp-b" x="{vx}" y="{y + 14}" text-anchor="end" font-size="13">{t["perGame"]:.2f}</text>')
    yk = top + len(rows) * row_h + 22
    o.append(f'<rect class="rp-dot-hist" x="{label_w}" y="{yk - 11}" width="26" height="13" rx="2"/>')
    o.append(f'<text class="rp-quiet" x="{label_w + 34}" y="{yk}" font-size="12.5">2026 through Week 14</text>')
    kx, ky = (label_w + 13, yk + 22) if narrow else (label_w + 200, yk)
    o.append(f'<line x1="{kx}" x2="{kx}" y1="{ky - 14}" y2="{ky + 5}" stroke="#ecebe7" stroke-width="2.5"/>')
    o.append(f'<text class="rp-quiet" x="{kx + (21 if narrow else 10)}" y="{ky}" font-size="12.5">Same team, 2025 through Week 14</text>')
    o.append('</svg>')
    return '\n'.join(o)


def scatter_chart(narrow=False):
    """Each team's own flags against its opponents' flags, per game. narrow=True is the phone version."""
    rows = D['teams']
    W, H, left, right, top, bottom, lo, hi = 720, 520, 64, 690, 24, 458, 4.5, 9.5
    if narrow:
        W, H, left, right, top, bottom = 380, 440, 46, 368, 20, 380
    X = lambda v: left + (v - lo) / (hi - lo) * (right - left)
    Y = lambda v: bottom - (v - lo) / (hi - lo) * (bottom - top)
    o = svg_open(W, H, 'scn' if narrow else 'sc', 'Own penalties against opponents\' penalties, per game, 2026 through Week 14',
                 'Scatter plot of all 32 teams. Dallas is high on both: 8.38 penalties per game and 8.85 by its opponents. '
                 'Minnesota is lowest in its own penalties at 5.08 while its opponents average 7.54. Carolina is highest in its own at 8.85.')
    for t in range(5, 10):
        o.append(f'<line class="rp-grid" x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{top}" y2="{bottom}"/>')
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{X(t):.1f}" y="{bottom + 20}" text-anchor="middle" font-size="12.5">{t}</text>')
        o.append(f'<text class="rp-quiet" x="{left - 10}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12.5">{t}</text>')
    o.append(f'<line class="rp-ref" x1="{X(lo):.1f}" y1="{Y(lo):.1f}" x2="{X(hi):.1f}" y2="{Y(hi):.1f}"/>')
    if not narrow:
        o.append(f'<text class="rp-quiet" x="{X(9.42):.1f}" y="{Y(9.25):.1f}" text-anchor="end" font-size="12" transform="rotate(-34.7 {X(9.42):.1f} {Y(9.25):.1f})">even</text>')
    o.append(f'<text class="rp-quiet" x="{(left + right) / 2:.1f}" y="{bottom + 46}" text-anchor="middle" font-size="13">Team\'s own penalties per game</text>')
    yx = 12 if narrow else 18
    o.append(f'<text class="rp-quiet" x="{yx}" y="{(top + bottom) / 2:.1f}" text-anchor="middle" font-size="13" transform="rotate(-90 {yx} {(top + bottom) / 2:.1f})">Opponents\' penalties per game</text>')
    o.append(f'<text class="rp-quiet" x="{left + 10}" y="{top + 16}" font-size="12">Opponents flagged more</text>')
    o.append(f'<text class="rp-quiet" x="{right - 10}" y="{bottom - 10}" text-anchor="end" font-size="12">Team flagged more</text>')
    # label: (anchor, dx, dy)
    labels = {'DAL': ('start', 10, 4), 'MIN': ('start', 10, 4), 'CAR': ('end', -10, 16), 'CIN': ('start', 10, 4),
              'PHI': ('start', 10, 4), 'BAL': ('start', 10, 5), 'ARI': ('end', -10, 5), 'GB': ('start', 10, 5),
              'CLE': ('start', 10, -6), 'NYJ': ('start', 10, 14)}
    if narrow:
        labels = {'DAL': ('end', -10, 4), 'MIN': ('middle', 4, -12), 'CAR': ('end', -6, 20), 'CIN': ('start', 9, 4),
                  'PHI': ('end', -9, 4), 'BAL': ('start', 9, 5), 'GB': ('start', 9, 5)}
    for t in rows:
        focus = t['abbr'] in ('DAL', 'MIN', 'CAR')
        x, y = X(t['perGame']), Y(t['oppPerGame'])
        tip = f"{t['name']}: {t['perGame']:.2f} own, {t['oppPerGame']:.2f} opponents ({t['flags']} and {t['oppFlags']} in {t['games']} games)"
        o.append(f'<circle class="{"rp-dot-focus" if focus else "rp-dot-hist"}" cx="{x:.1f}" cy="{y:.1f}" r="{6.5 if focus else 4.5}"><title>{tip}</title></circle>')
        if t['abbr'] in labels:
            a, dx, dy = labels[t['abbr']]
            o.append(f'<text class="rp-ink{" rp-b" if focus else ""}" x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{a}" font-size="13">{t["name"]}</text>')
    o.append('</svg>')
    return '\n'.join(o)


PANELS = [('All accepted penalties per game: up four years running', 'flags'),
          ('False starts per game: the most in the data', 'falseStarts'),
          ('Delay of game per game: up 26% in one year', 'delayOfGame')]


def league_chart(narrow=False):
    """Three season lines, 2015 to 2026, each through Week 14. narrow=True is the phone version."""
    if narrow:
        W, left, right, ph, gap, top, fs = 380, 16, 362, 104, 92, 60, 12.5
    else:
        W, left, right, ph, gap, top, fs = 720, 28, 692, 118, 70, 42, 13.5
    H = top + 3 * ph + 2 * gap + 32
    L = D['league']
    X = lambda s: left + (s - 2015) / 11 * (right - left)
    key = 'lgn' if narrow else 'lg'
    o = svg_open(W, H, key, 'League penalty rates by season, each through Week 14',
                 'Three line charts, 2015 to 2026. Accepted penalties per game fell to 11.5 in 2020 and 2022 and have risen each '
                 'year since to 13.78 in 2026. False starts per game are at 2.69, the highest in the data. Delay of game is at '
                 '0.83 per game, up from 0.66 in 2025 and the highest in the data.')
    for i, (title, field) in enumerate(PANELS):
        y0 = top + i * (ph + gap)
        yb = y0 + ph
        vals = [(r['season'], r[field] / r['games'], r[field], r['games']) for r in L]
        vmin, vmax = min(v for _, v, *_ in vals), max(v for _, v, *_ in vals)
        base = vmin - (vmax - vmin) * 0.45
        Y = lambda v: yb - (v - base) / (vmax - base) * (ph - 22)
        head, tail = title.split(': ', 1)
        if narrow:
            o.append(f'<text class="rp-ink rp-b" x="{left - 4}" y="{y0 - 32}" font-size="13">{head}:</text>')
            o.append(f'<text class="rp-quiet" x="{left - 4}" y="{y0 - 14}" font-size="13">{tail}</text>')
        else:
            o.append(f'<text class="rp-ink rp-b" x="{left - 4}" y="{y0 - 18}" font-size="14.5">{title}</text>')
        o.append(f'<line class="rp-axis" x1="{left - 4}" x2="{right + 4}" y1="{yb}" y2="{yb}"/>')
        o.append('<polyline class="rp-line-hist" points="' + ' '.join(f'{X(s):.1f},{Y(v):.1f}' for s, v, *_ in vals) + '"/>')
        lowest = min(vals, key=lambda r: r[1])[0]
        for s, v, n, g in vals:
            now = s == 2026
            o.append(f'<circle class="{"rp-dot-focus" if now else "rp-dot-hist"}" cx="{X(s):.1f}" cy="{Y(v):.1f}" r="{5.5 if now else 3}">'
                     f'<title>{s}: {v:.2f} per game ({n:,} in {g} games)</title></circle>')
            if now:
                o.append(f'<text class="rp-ink rp-b" x="{X(s) + 4:.1f}" y="{Y(v) - 11:.1f}" text-anchor="end" font-size="{fs}">{v:.2f}</text>')
            elif s in (2015, 2025, lowest):
                anchor = 'start' if s == 2015 else 'middle'
                dx, dy = (-4, -9) if s == 2015 else (0, 19) if s == lowest else (-6, 19)
                o.append(f'<text class="rp-quiet" x="{X(s) + dx:.1f}" y="{Y(v) + dy:.1f}" text-anchor="{anchor}" font-size="{fs - 1}">{v:.2f}</text>')
        for s in ((2015, 2020, 2026) if narrow else (2015, 2017, 2019, 2021, 2023, 2026)):
            anchor = 'start' if s == 2015 else 'end' if s == 2026 else 'middle'
            dx = -4 if s == 2015 else 4 if s == 2026 else 0
            o.append(f'<text class="rp-quiet" x="{X(s) + dx:.1f}" y="{yb + 18}" text-anchor="{anchor}" font-size="12">{s}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def packers_chart(narrow=False):
    """Roughing the passer by season: called on Green Bay (solid) and on its opponents (outline).
    narrow=True is the phone version (380 wide, two-digit years, key on two lines)."""
    rows = D['packersRoughing']
    W, H, left, right, y0, y1, vmax = 720, 330, 40, 700, 40, 262, 10
    if narrow:
        W, H, left, right = 380, 352, 26, 376
    step = (right - left) / len(rows)
    Y = lambda v: y1 - v / vmax * (y1 - y0)
    o = svg_open(W, H, 'gbn' if narrow else 'gb', 'Roughing the passer in Packers games by season, each through Week 14',
                 'Column chart, 2015 to 2026. Green Bay was called for roughing the passer between 0 and 5 times through Week 14 '
                 'in every season from 2015 to 2025, and 10 times in 2026. Its opponents were called between 0 and 4 times each '
                 'season, and 2 times in 2026.')
    for t in (0, 5, 10):
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{left - 10}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12.5">{t}</text>')
    for i, r in enumerate(rows):
        x = left + i * step + step * 0.16
        bw = step * 0.32
        now = r['season'] == 2026
        a, b = r['onPackers'], r['onOpponents']
        tip = f"{r['season']} through Week 14: {a} on the Packers, {b} on their opponents"
        o.append(f'<rect class="{"rp-dot-focus" if now else "rp-dot-hist"}" x="{x:.1f}" y="{Y(a):.1f}" width="{bw:.1f}" height="{max(y1 - Y(a), 1.5):.1f}" rx="2"><title>{tip}</title></rect>')
        o.append(f'<rect x="{x + bw + 3:.1f}" y="{Y(b) + 1:.1f}" width="{bw - 2:.1f}" height="{max(y1 - Y(b) - 1, 1.5):.1f}" rx="2" fill="none" stroke="#9a9ea4" stroke-width="1.6"><title>{tip}</title></rect>')
        o.append(f'<text class="rp-ink{" rp-b" if now else ""}" x="{x + bw / 2:.1f}" y="{Y(a) - 6:.1f}" text-anchor="middle" font-size="{14.5 if now else 11.5 if narrow else 12.5}">{a}</text>')
        o.append(f'<text class="rp-quiet" x="{x + bw * 1.5 + 2:.1f}" y="{Y(b) - 6:.1f}" text-anchor="middle" font-size="{11.5 if narrow else 12.5}">{b}</text>')
        o.append(f'<text class="rp-quiet" x="{x + bw + 1:.1f}" y="{y1 + 20}" text-anchor="middle" font-size="{11.5 if narrow else 12.5}">{("’" + str(r["season"])[2:]) if narrow else r["season"]}</text>')
    yk = H - (36 if narrow else 14)
    kx, ky = (left, yk + 22) if narrow else (left + 300, yk)
    o.append(f'<rect class="rp-dot-hist" x="{left}" y="{yk - 11}" width="14" height="13" rx="2"/>')
    o.append(f'<text class="rp-quiet" x="{left + 22}" y="{yk}" font-size="12.5">Called on the Packers (2026 in yellow)</text>')
    o.append(f'<rect x="{kx}" y="{ky - 10}" width="13" height="12" rx="2" fill="none" stroke="#9a9ea4" stroke-width="1.6"/>')
    o.append(f'<text class="rp-quiet" x="{kx + 22}" y="{ky}" font-size="12.5">Called on the Packers\' opponents</text>')
    o.append('</svg>')
    return '\n'.join(o)


def table(heads, rows):
    th = ''.join(f'<th>{escape(h)}</th>' for h in heads)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(c))}</td>' for c in r) + '</tr>' for r in rows)
    return f'<div class="table-scroll"><table class="pv-table st-table"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def build():
    games = D['games']
    rookies = D['rookies']
    fs = D['falseStarts']
    bars = {
        'games': dict(key='gm', title='Most accepted penalties in a regular-season game since 2015',
            desc='Bar chart of the six highest games. Chargers at Seahawks in Week 4 of 2026 is first with 30. Two games in 2016 had 29. '
                 'Packers at Jets in Week 2 of 2026 is tied for fifth with 27.',
            rows=[(f"{g['away']} at {g['home']}", f"Week {g['week']}, {g['season']}", g['flags'], g['season'] == 2026,
                   f"{g['away']} at {g['home']}, Week {g['week']} of {g['season']}: {g['flags']} accepted penalties") for g in games], vmax=32),
        'rookies': dict(key='rk', title='Most penalties on a rookie through Week 14 since 2015',
            desc='Bar chart of the six highest rookie totals. Emmanuel Pregnon of the 2026 Jaguars is first with 14, ahead of '
                 'Jawaan Taylor of the 2019 Jaguars with 13.',
            rows=[(r['name'], f"{r['team']}, {r['season']} · {r['pos']}", r['flags'], r['season'] == 2026,
                   f"{r['name']}, {r['team']} {r['season']}: {r['flags']} penalties, {r['yards']} yards") for r in rookies], vmax=15.5),
        'false-starts': dict(key='fs', title='Most false starts by a team through Week 14 since 2015',
            desc='Bar chart of the eight highest team totals. The 2026 Ravens are first with 29. The 2026 Giants, Lions and '
                 'Buccaneers are also in the top eight.',
            rows=[(f"{r['team']}, {r['season']}", '', r['flags'], r['season'] == 2026,
                   f"{r['team']} {r['season']}: {r['flags']} false starts through Week 14") for r in fs], vmax=32, row_h=28),
    }
    out = {f'chart-{k}{suffix}.svg': hbars(narrow=bool(suffix), **v) for k, v in bars.items() for suffix in ('', '-narrow')}
    out |= {
        'chart-teams.svg': teams_chart(),
        'chart-teams-narrow.svg': teams_chart(narrow=True),
        'chart-own-vs-opponents.svg': scatter_chart(),
        'chart-own-vs-opponents-narrow.svg': scatter_chart(narrow=True),
        'chart-packers-roughing-narrow.svg': packers_chart(narrow=True),
        'chart-league.svg': league_chart(),
        'chart-league-narrow.svg': league_chart(narrow=True),
        'chart-packers-roughing.svg': packers_chart(),
        'table-teams.html': table(
            ['Team', 'Games', 'Penalties', 'Per game', 'Yards', 'Opponents\' penalties', 'Opponents per game', '2025 per game, through Week 14'],
            [[t['name'], t['games'], t['flags'], f"{t['perGame']:.2f}", f"{t['yards']:,}", t['oppFlags'], f"{t['oppPerGame']:.2f}", f"{t['perGame2025']:.2f}"]
             for t in D['teams']]),
        'table-league.html': table(
            ['Season', 'Games', 'Penalties', 'Per game', 'False starts', 'Per game', 'Delay of game', 'Per game'],
            [[r['season'], r['games'], f"{r['flags']:,}", f"{r['flags'] / r['games']:.2f}", r['falseStarts'], f"{r['falseStarts'] / r['games']:.2f}",
              r['delayOfGame'], f"{r['delayOfGame'] / r['games']:.2f}"] for r in D['league']]),
        'table-games.html': table(['Game', 'Week', 'Season', 'Accepted penalties'],
                                  [[f"{g['away']} at {g['home']}", g['week'], g['season'], g['flags']] for g in games]),
        'table-rookies.html': table(['Player', 'Team', 'Season', 'Position', 'Penalties', 'Yards'],
                                    [[r['name'], r['team'], r['season'], r['pos'], r['flags'], r['yards']] for r in rookies]),
        'table-false-starts.html': table(['Team', 'Season', 'False starts through Week 14'], [[r['team'], r['season'], r['flags']] for r in fs]),
        'table-packers-roughing.html': table(['Season, through Week 14', 'Called on the Packers', 'Called on their opponents'],
                                             [[r['season'], r['onPackers'], r['onOpponents']] for r in D['packersRoughing']]),
    }
    for name, text in out.items():
        (HERE / name).write_text(text + '\n', encoding='utf-8', newline='\n')
        print('wrote', name)


if __name__ == '__main__':
    build()
