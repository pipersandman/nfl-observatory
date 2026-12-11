"""Draws this report's two charts as SVG files in the site's theme.

    python content/reports/points-of-emphasis/make_charts.py

Standard library only. The numbers below are the report's published figures
(nflverse play-by-play, all flags thrown, regular season, 2011 to Week 13 of 2026).
The SVGs are committed; build_static.py places them into the page where body.html
says {{include chart-....svg}}. Colors come from the site's CSS (classes rp-*), so
the charts follow the theme: yellow = where to look, gray = history.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (season, rate, flags, games, emphasis season?)
PANELS = [
    ('Taunting, flags per game: the 2021 spike was gone the next year', 'Taunting flags per game', [
        (2011, 0.059, 15, 256, 0), (2012, 0.035, 9, 256, 0), (2013, 0.113, 29, 256, 0), (2014, 0.105, 27, 256, 0),
        (2015, 0.105, 27, 256, 0), (2016, 0.133, 34, 256, 0), (2017, 0.074, 19, 256, 0), (2018, 0.121, 31, 256, 0),
        (2019, 0.035, 9, 256, 0), (2020, 0.043, 11, 256, 0), (2021, 0.210, 57, 272, 1), (2022, 0.074, 20, 271, 0),
        (2023, 0.066, 18, 272, 0), (2024, 0.070, 19, 272, 0), (2025, 0.096, 26, 272, 0), (2026, 0.098, 19, 193, 0)]),
    ('Illegal contact, per 100 passes: rose and fell with and without emphases', 'Illegal contact flags per 100 passes', [
        (2011, 0.460, 93, 256, 0), (2012, 0.393, 81, 256, 0), (2013, 0.255, 54, 256, 0), (2014, 0.696, 146, 256, 1),
        (2015, 0.387, 83, 256, 0), (2016, 0.301, 64, 256, 0), (2017, 0.185, 38, 256, 0), (2018, 0.335, 70, 256, 1),
        (2019, 0.274, 58, 256, 0), (2020, 0.375, 79, 256, 0), (2021, 0.159, 35, 272, 0), (2022, 0.435, 93, 271, 1),
        (2023, 0.585, 128, 272, 0), (2024, 0.387, 83, 272, 0), (2025, 0.662, 139, 272, 0), (2026, 0.531, 80, 193, 1)]),
    ('Offensive formation, shift and motion, per 100 snaps: the 2024 jump stayed', 'Formation, shift and motion flags per 100 snaps', [
        (2011, 0.367, 128, 256, 0), (2012, 0.270, 95, 256, 0), (2013, 0.288, 102, 256, 0), (2014, 0.287, 101, 256, 0),
        (2015, 0.402, 143, 256, 0), (2016, 0.389, 137, 256, 0), (2017, 0.299, 104, 256, 0), (2018, 0.377, 131, 256, 0),
        (2019, 0.414, 145, 256, 0), (2020, 0.296, 104, 256, 0), (2021, 0.341, 126, 272, 0), (2022, 0.327, 119, 271, 0),
        (2023, 0.335, 123, 272, 0), (2024, 0.647, 236, 272, 1), (2025, 0.586, 210, 272, 0), (2026, 0.602, 156, 193, 0)]),
]

# (week, 2019 flags per game, 2019 flags, 2019 games, 2016-18 average per game)
HOLDING = [
    (1, 4.5, 72, 16, 2.89), (2, 4.69, 75, 16, 2.5), (3, 2.94, 47, 16, 3.1), (4, 2.8, 42, 15, 2.76), (5, 3.2, 48, 15, 2.35),
    (6, 3.21, 45, 14, 2.3), (7, 3.5, 49, 14, 2.36), (8, 2.93, 44, 15, 2.5), (9, 3.0, 42, 14, 2.46), (10, 2.85, 37, 13, 2.6),
    (11, 2.79, 39, 14, 1.59), (12, 2.79, 39, 14, 2.38), (13, 2.12, 34, 16, 3.23), (14, 1.62, 26, 16, 2.73),
    (15, 1.81, 29, 16, 2.4), (16, 2.12, 34, 16, 2.48), (17, 1.56, 25, 16, 2.12)]


def what_lasted():
    W, left, right, ph, gap, top = 720, 28, 692, 120, 74, 44
    H = top + 3 * ph + 2 * gap + 34
    X = lambda s: left + (s - 2011) / 15 * (right - left)
    o = [f'<svg class="rp-chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="wl-t wl-d" xmlns="http://www.w3.org/2000/svg">',
         '<title id="wl-t">Some crackdowns fade within a year; others become the new normal</title>',
         '<desc id="wl-d">Three line charts by season, 2011 to 2026. Taunting flags per game spiked to 0.21 in 2021 and fell '
         'back to 0.07 in 2022. Illegal contact flags per 100 passes rose and fell in seasons with and without an emphasis. '
         'Offensive formation, shift and motion flags per 100 snaps jumped to 0.65 in 2024 and stayed near 0.60.</desc>']
    for i, (title, _, rows) in enumerate(PANELS):
        y0 = top + i * (ph + gap)
        yb = y0 + ph
        ymax = max(r[1] for r in rows) * 1.28
        Y = lambda v: yb - v / ymax * ph
        o.append(f'<text class="rp-ink rp-b" x="{left - 4}" y="{y0 - 22}" font-size="14.5">{title}</text>')
        o.append(f'<line class="rp-axis" x1="{left - 4}" x2="{right + 4}" y1="{yb}" y2="{yb}"/>')
        o.append('<polyline class="rp-line-hist" points="' + ' '.join(f'{X(s):.1f},{Y(v):.1f}' for s, v, *_ in rows) + '"/>')
        for s, v, f, g, em in rows:
            tip = f'{s}: {v:.2f} ({f} flags, {g} games)' + (', emphasis season' if em else '')
            o.append(f'<circle class="{"rp-dot-focus" if em else "rp-dot-hist"}" cx="{X(s):.1f}" cy="{Y(v):.1f}" r="{5.5 if em else 3}"><title>{tip}</title></circle>')
            if em:
                o.append(f'<text class="rp-ink rp-b" x="{X(s):.1f}" y="{Y(v) - 11:.1f}" text-anchor="middle" font-size="13.5">{v:.2f}</text>')
        for s, *_ in rows:
            if s % 3 == 1:
                anchor = 'start' if s == 2011 else 'end' if s == 2026 else 'middle'
                dx = -4 if s == 2011 else 4 if s == 2026 else 0
                o.append(f'<text class="rp-quiet" x="{X(s) + dx:.1f}" y="{yb + 18}" text-anchor="{anchor}" font-size="12.5">{s}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def what_lasted_narrow():
    """The same three panels for phone screens (#256): about 380 wide, titles on two lines
    (broken after the colon), years 2011, 2016, 2021 and 2026 only."""
    W, left, right, ph, gap, top = 380, 16, 362, 108, 96, 62
    H = top + 3 * ph + 2 * gap + 30
    X = lambda s: left + (s - 2011) / 15 * (right - left)
    o = [f'<svg class="rp-chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="wln-t wln-d" xmlns="http://www.w3.org/2000/svg">',
         '<title id="wln-t">Some crackdowns fade within a year; others become the new normal</title>',
         '<desc id="wln-d">Three line charts by season, 2011 to 2026. Taunting flags per game spiked to 0.21 in 2021 and fell '
         'back to 0.07 in 2022. Illegal contact flags per 100 passes rose and fell in seasons with and without an emphasis. '
         'Offensive formation, shift and motion flags per 100 snaps jumped to 0.65 in 2024 and stayed near 0.60.</desc>']
    for i, (title, _, rows) in enumerate(PANELS):
        y0 = top + i * (ph + gap)
        yb = y0 + ph
        ymax = max(r[1] for r in rows) * 1.28
        Y = lambda v: yb - v / ymax * ph
        head, tail = title.split(': ', 1)
        o.append(f'<text class="rp-ink rp-b" x="{left - 4}" y="{y0 - 34}" font-size="13">{head}:</text>')
        o.append(f'<text class="rp-quiet" x="{left - 4}" y="{y0 - 16}" font-size="13">{tail}</text>')
        o.append(f'<line class="rp-axis" x1="{left - 4}" x2="{right + 4}" y1="{yb}" y2="{yb}"/>')
        o.append('<polyline class="rp-line-hist" points="' + ' '.join(f'{X(s):.1f},{Y(v):.1f}' for s, v, *_ in rows) + '"/>')
        for s, v, f, g, em in rows:
            tip = f'{s}: {v:.2f} ({f} flags, {g} games)' + (', emphasis season' if em else '')
            o.append(f'<circle class="{"rp-dot-focus" if em else "rp-dot-hist"}" cx="{X(s):.1f}" cy="{Y(v):.1f}" r="{4.5 if em else 2.5}"><title>{tip}</title></circle>')
            if em:
                # 2026 sits at the right edge, next to 2025: its label goes below the dot, right-aligned
                anchor, dx, dy = ('end', 4, 20) if s == 2026 else ('middle', 0, -10)
                o.append(f'<text class="rp-ink rp-b" x="{X(s) + dx:.1f}" y="{Y(v) + dy:.1f}" text-anchor="{anchor}" font-size="12.5">{v:.2f}</text>')
        for s in (2011, 2016, 2021, 2026):
            anchor = 'start' if s == 2011 else 'end' if s == 2026 else 'middle'
            dx = -4 if s == 2011 else 4 if s == 2026 else 0
            o.append(f'<text class="rp-quiet" x="{X(s) + dx:.1f}" y="{yb + 18}" text-anchor="{anchor}" font-size="12">{s}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def holding_2019():
    W, H, left, right, y0, y1, ymax = 720, 372, 40, 590, 54, 300, 6
    X = lambda w: left + (w - 1) / 16 * (right - left)
    Y = lambda v: y1 - v / ymax * (y1 - y0)
    xc = (X(2) + X(3)) / 2
    o = [f'<svg class="rp-chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="h19-t h19-d" xmlns="http://www.w3.org/2000/svg">',
         '<title id="h19-t">The 2019 holding crackdown lasted two weeks</title>',
         '<desc id="h19-d">Offensive holding flags per game by week of the 2019 season against the 2016 to 2018 average. '
         '2019 ran at 4.5 and 4.7 flags a game in Weeks 1 and 2, then dropped to about the earlier average from Week 3 '
         'and below it from Week 13.</desc>']
    for t in (0, 2, 4, 6):
        o.append(f'<line class="rp-grid" x1="{left}" x2="{right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        o.append(f'<text class="rp-quiet" x="{left - 10}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="12.5">{t}</text>')
    for w, *_ in HOLDING:
        o.append(f'<text class="rp-quiet" x="{X(w):.1f}" y="{y1 + 20}" text-anchor="middle" font-size="12.5">{w}</text>')
    o.append(f'<text class="rp-quiet" x="{(left + right) / 2:.1f}" y="{y1 + 44}" text-anchor="middle" font-size="12.5">Week of the 2019 season</text>')
    o.append(f'<line class="rp-ref" x1="{xc:.1f}" x2="{xc:.1f}" y1="{y0 - 34}" y2="{y1}"/>')
    o.append(f'<text class="rp-ink" x="{xc + 9:.1f}" y="{y0 - 24}" font-size="12.5">Referees\' conference call on holding,</text>')
    o.append(f'<text class="rp-ink" x="{xc + 9:.1f}" y="{y0 - 8}" font-size="12.5">Saturday Sept 21, before the Week 3 Sunday games</text>')
    o.append('<polyline class="rp-line-hist" points="' + ' '.join(f'{X(w):.1f},{Y(b):.1f}' for w, _, _, _, b in HOLDING) + '"/>')
    for w, _, _, _, b in HOLDING:
        o.append(f'<circle class="rp-dot-hist" cx="{X(w):.1f}" cy="{Y(b):.1f}" r="2.5"><title>Week {w}, 2016–18 average: {b:.2f} flags per game</title></circle>')
    o.append('<polyline class="rp-line-focus" points="' + ' '.join(f'{X(w):.1f},{Y(r):.1f}' for w, r, *_ in HOLDING) + '"/>')
    for w, r, f, g, _ in HOLDING:
        o.append(f'<circle class="rp-dot-focus" cx="{X(w):.1f}" cy="{Y(r):.1f}" r="3.8"><title>Week {w}, 2019: {r:.2f} flags per game ({f} flags, {g} games)</title></circle>')
        if w <= 2:
            o.append(f'<text class="rp-ink rp-b" x="{X(w) + (-2 if w == 1 else 0):.1f}" y="{Y(r) - 11:.1f}" text-anchor="middle" font-size="13.5">{r:.1f}</text>')
    last = HOLDING[-1]
    o.append(f'<text class="rp-quiet" x="{right + 12}" y="{Y(last[4]) - 2:.1f}" font-size="12.5">2016–18 average</text>')
    o.append(f'<text class="rp-focus rp-b" x="{right + 12}" y="{Y(last[1]) + 9:.1f}" font-size="13.5">2019</text>')
    o.append('</svg>')
    return '\n'.join(o)


def tables():
    """The same numbers as plain tables, shown under each chart behind 'Show the numbers'."""
    head = '<div class="table-scroll"><table class="pv-table st-table"><thead><tr>{}</tr></thead><tbody>{}</tbody></table></div>'
    th = lambda cols: ''.join(f'<th>{c}</th>' for c in cols)
    seasons = [r[0] for r in PANELS[0][2]]
    by = [{r[0]: r for r in p[2]} for p in PANELS]
    rows = ''.join('<tr><td>' + str(s) + ('' if s != 2026 else ' (through Week 13)') + '</td>'
                   + ''.join(f'<td>{b[s][1]:.2f}{" *" if b[s][4] else ""}</td><td>{b[s][2]}</td>' for b in by) + '</tr>' for s in seasons)
    t1 = head.format(th(['Season', 'Taunting / game', 'Flags', 'Illegal contact / 100 passes', 'Flags',
                         'Formation, shift, motion / 100 snaps', 'Flags']), rows)
    rows = ''.join(f'<tr><td>{w}</td><td>{r:.2f}</td><td>{f}</td><td>{g}</td><td>{b:.2f}</td></tr>' for w, r, f, g, b in HOLDING)
    t2 = head.format(th(['Week', '2019 flags / game', '2019 flags', '2019 games', '2016–18 average / game']), rows)
    return t1, t2


if __name__ == '__main__':
    t1, t2 = tables()
    for name, text in [('chart-what-lasted.svg', what_lasted()), ('chart-what-lasted-narrow.svg', what_lasted_narrow()),
                       ('chart-holding-2019.svg', holding_2019()),
                       ('table-what-lasted.html', t1), ('table-holding-2019.html', t2)]:
        (HERE / name).write_text(text + '\n', encoding='utf-8', newline='\n')
        print('wrote', name)
