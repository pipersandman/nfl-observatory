"""Observed rates are rounded once from their counts, halves up, the same in app.js and build_static.py (#307).
docs/METRICS.md "Rounding" states the rule. No network and no secrets."""
import json
import re
import shutil
import subprocess
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import build_static as bs
import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'frontend' / 'data'
APP = (ROOT / 'frontend' / 'js' / 'app.js').read_text(encoding='utf-8')
NODE = shutil.which('node')

FLAGS, YARDS = ('perGame', 'penalties', 'games'), ('yardsPerGame', 'yards', 'games')
EXAMPLES = [  # field, count, per, the two-decimal stored rate, decimals shown, correct text
    (*FLAGS, 206, 13, 15.85, 1, '15.8'),       # the four examples in #307
    (*FLAGS, 1135, 95, 11.95, 1, '11.9'),
    (*FLAGS, 108, 17, 6.35, 1, '6.4'),
    (*FLAGS, 1167, 181, 6.45, 1, '6.4'),
    (*FLAGS, 148, 16, 9.25, 1, '9.3'),         # exact halves go up
    (*FLAGS, 196, 16, 12.25, 1, '12.3'),
    (*YARDS, 1700, 16, 106.2, 1, '106.3'),     # Python stored this half rounded down
    (*FLAGS, 0, 4, 0.0, 1, '0.0'),
    (*FLAGS, 26, 2, 13.0, 1, '13.0'),
    (*YARDS, 1102, 15, 73.5, 0, '73'),         # whole yards: not 73.5 rounded again
    ('yardsPerPenalty', 'yards', 'penalties', 1954, 227, 8.6, 1, '8.6'),
]


def app_js(expression):
    """A JSON value computed by app.js's own helpers, run in Node."""
    if not NODE:
        pytest.skip('node not installed')

    def fn(name):
        i = APP.index(f'function {name}(')
        return APP[i:APP.index('\n}', i) + 2]
    js = '\n'.join([*(fn(n) for n in ('fmtNum', 'roundOnce', 'rateValue', 'leagueTeamRate')),
                    APP[APP.index('const rateText'):].split('\n')[0], f'process.stdout.write(JSON.stringify({expression}));'])
    return json.loads(subprocess.run([NODE, '-'], input=js, capture_output=True, text=True, encoding='utf-8', check=True).stdout)


def both(blocks):
    """(app.js text, build_static.py text) for each (block, field, digits)."""
    js = app_js(f'{json.dumps(blocks)}.map(([b, f, d]) => rateText(b, f, d))')
    return list(zip(js, [bs.rate(b, f, d) for b, f, d in blocks], strict=True))


def test_examples_read_the_same_on_both():
    got = both([({count: c, per: p, field: stored}, field, d) for field, count, per, c, p, stored, d, _ in EXAMPLES])
    assert got == [(x[-1], x[-1]) for x in EXAMPLES]


def test_without_counts_the_stored_rate_rounds_the_same_way():
    """A file without the counts, and a period with no games."""
    got = both([({'perGame': v, 'games': 16}, 'perGame', 1) for v in (9.25, 6.35, 13.0)] + [({'games': 0}, 'perGame', 1), (None, 'perGame', 1)])
    assert got == [(t, t) for t in ('9.3', '6.4', '13.0', '—', '—')]


def test_negative_rates_round_away_from_zero():
    """Flag margins: -1.25 reads -1.3, as +1.25 reads 1.3."""
    assert app_js('[roundOnce(-5, 4), roundOnce(5, 4)]') == [-1.3, 1.3] == [bs.round_once(-5, 4), bs.round_once(5, 4)]


def test_league_rate_per_team_comes_from_the_league_counts(monkeypatch):
    """3,252 penalties in 241 games is 6.7 per team; the stored 6.75 used to read 6.8."""
    lg, idx = {'penalties': 3252, 'games': 241, 'perGame': 13.49}, {'season': 2026, 'leaguePerGame': 6.75}
    monkeypatch.setattr(bs, 'LG', lg)
    monkeypatch.setattr(bs, 'SEASON', 2026)
    monkeypatch.setattr(bs, 'teams_idx', idx)
    state = {'season': {'currentSeason': 2026, 'league': {'current': lg}}}
    assert app_js(f'(() => {{ globalThis.state = {json.dumps(state)}; return leagueTeamRate({json.dumps(idx)}); }})()') == bs.league_team_rate() == '6.7'


def rate_blocks(node):
    """Every block in the published data that holds a rate and both of its counts."""
    if isinstance(node, dict):
        for field, (count, per) in bs.RATE_COUNTS.items():
            if node.get(field) is not None and node.get(count) is not None and node.get(per):
                yield node, field
        node = list(node.values())
    if isinstance(node, list):
        for x in node:
            yield from rate_blocks(x)


def test_published_rates_read_the_same_and_match_their_counts():
    files = [DATA / 'season_comparison.json', DATA / 'referees.json', DATA / 'scoreboard.json',
             *sorted((DATA / 'teams').glob('*.json')), *sorted((DATA / 'referee').glob('*.json'))]
    blocks = [(b, f, d) for p in files for b, f in rate_blocks(json.loads(p.read_text(encoding='utf-8')))
              for d in ((1, 0) if f == 'yardsPerGame' else (1,))]
    assert len(blocks) > 1000
    want = []
    for b, f, d in blocks:
        count, per = (b[k] for k in bs.RATE_COUNTS[f])
        want.append(str((Decimal(count) / per).quantize(Decimal(1).scaleb(-d), ROUND_HALF_UP)))
        assert abs(count / per - b[f]) < 0.051, f'{f} {b[f]} is not {count} / {per}'
    small = [({k: b.get(k) for k in (f, *bs.RATE_COUNTS[f])}, f, d) for b, f, d in blocks]
    assert both(small) == [(w, w) for w in want]


def test_app_never_rounds_a_stored_rate_that_has_counts():
    """fmtNum(block.perGame, 1) on a block with counts is the double rounding this replaced."""
    block = r'(?:current|cur|base\w*|last|all|lastSeason|league|leagueCur|LB|b|block|f|w|s|r|c\.current)'
    left = re.findall(rf'fmtNum\({block}\??\.(?:yardsPerGame|yardsPerPenalty|flagEveryPlays|firstDownsPerGame)\b[^)]*\)', APP)
    assert left == []
