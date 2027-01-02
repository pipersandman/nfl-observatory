"""Team addresses in any capitalization reach the team's page (#286). The rules are read
from .htaccess here; the CI job "redirects" requests them from a real Apache."""
import json
import re
from pathlib import Path

import pytest

import redirect_check as rc
from build_static import TEAM_NAMES

ROOT = Path(__file__).resolve().parent.parent
LINES = [ln.strip() for ln in (ROOT / 'frontend' / '.htaccess').read_text(encoding='utf-8').splitlines()]
PAIR = re.compile(r'RewriteRule (\^\(team\|teams\|team-penalty-stats\)/\S+) https://nflobservatory\.com/team/([A-Z]+)/ \[NC,R=301,L\]')
RULES = {m[2]: (i, m[1]) for i, ln in enumerate(LINES) if (m := PAIR.fullmatch(ln))}


def target(path):
    """Where the team rules send an address (Apache: first match wins), or None."""
    for team, (i, pattern) in RULES.items():
        cond = re.fullmatch(r'RewriteCond %\{REQUEST_URI\} !(\S+)', LINES[i - 1])
        if re.search(pattern, path.lstrip('/'), re.I) and not (cond and re.search(cond[1], path)):
            return f'/team/{team}/'
    return None


def test_one_pair_per_team_the_build_writes_a_page_for():
    index = json.loads((ROOT / 'frontend/data/teams/index.json').read_text(encoding='utf-8'))
    built = set(re.findall(r'"abbr": "([A-Z]+)"', json.dumps(index['divisions'])))
    assert set(RULES) == set(TEAM_NAMES) == built and len(RULES) == 32


@pytest.mark.parametrize('team', sorted(TEAM_NAMES))
def test_every_spelling_reaches_the_team_and_its_own_page_stays(team):
    spelled = [a for a, page in rc.addresses([team]).items() if page == f'/team/{team}/']
    assert len(spelled) == 7
    assert {a: target(a) for a in spelled} == dict.fromkeys(spelled, f'/team/{team}/')
    assert target(f'/team/{team}/') is None


def test_other_addresses_are_left_alone():
    assert [target(a) for a in ('/team/', '/teams/', '/team/kcx/', '/team/kc/extra', '/crew/kc/')] == [None] * 5


def test_team_rules_come_before_the_general_ones():
    general = [i for i, ln in enumerate(LINES) if re.match(r'RewriteRule \^(teams|team-penalty-stats)/\?', ln)]
    assert len(general) == 2 and max(i for i, _ in RULES.values()) < min(general)


def test_each_deliberate_break_changes_the_file():
    text = '\n'.join('    ' + ln for ln in LINES) + '\n'
    assert all(broken != text for broken, _ in rc.breaks(text).values())
