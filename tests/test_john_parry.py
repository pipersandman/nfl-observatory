"""John Perry is John Parry (#245): name fix, redirect, stale profile cleanup."""
import json
import re
from pathlib import Path

from crew_names import fix

ROOT = Path(__file__).resolve().parent.parent
HTACCESS = ROOT / 'frontend' / '.htaccess'


def ud():
    import update_data
    return update_data


def sc(active=(), former=()):
    return {'crewChiefs': [{'name': n, 'slug': s} for n, s in active],
            'inactiveCrewChiefs': [{'name': n, 'slug': s} for n, s in former]}


def profiles(tmp_path, *slugs):
    for s in slugs:
        (tmp_path / f'{s}.json').write_text(json.dumps({'slug': s}))
    return tmp_path


def test_name_fix():
    assert fix('John Perry') == 'John Parry'


def test_redirect_rule_is_one_hop_and_above_the_generic_crew_rules():
    lines = [ln.strip() for ln in HTACCESS.read_text(encoding='utf-8').splitlines()]
    rule = next(i for i, ln in enumerate(lines) if 'john-perry' in ln and ln.startswith('RewriteRule'))
    generic = [i for i, ln in enumerate(lines) if re.match(r'RewriteRule \^(referee-stats|referees|crew-chiefs)/', ln)]
    assert generic and rule < min(generic)
    pat, target = lines[rule].split()[1:3]
    for old in ('crew/john-perry/', 'crew/john-perry', 'referees/john-perry/', 'referee-stats/john-perry/',
                'crew-chiefs/john-perry'):
        assert re.match(pat, old), old
    assert not re.match(pat, 'crew/john-parry/') and not re.match(pat, 'crew/john-perry-x/')
    assert target == 'https://nflobservatory.com/crew/john-parry/' and '[R=301,L]' in lines[rule]


def test_redirect_target_is_a_crew_chief_in_this_runs_output():
    data = ROOT / 'frontend' / 'data' / 'season_comparison.json'
    out = json.loads(data.read_text(encoding='utf-8'))
    slugs = {c['slug'] for c in out['crewChiefs'] + out['inactiveCrewChiefs']}
    assert 'john-parry' in slugs          # a former crew chief (inactiveCrewChiefs)


def test_cleanup_removes_only_slugs_in_neither_list(tmp_path):
    d = profiles(tmp_path, 'clay-martin', 'john-parry', 'john-perry')
    w = []
    gone = ud().remove_stale_profiles(d, sc([('Clay Martin', 'clay-martin')], [('John Parry', 'john-parry')]), w)
    assert gone == ['john-perry'] and w == []
    assert sorted(f.stem for f in d.glob('*.json')) == ['clay-martin', 'john-parry']


def test_former_crew_chief_profile_is_never_deleted(tmp_path):
    d = profiles(tmp_path, 'ed-hochuli', 'walt-anderson')
    gone = ud().remove_stale_profiles(d, sc([('Clay Martin', 'clay-martin')],
                                            [('Ed Hochuli', 'ed-hochuli'), ('Walt Anderson', 'walt-anderson')]), [])
    assert gone == [] and len(list(d.glob('*.json'))) == 2


def test_hard_stop_more_than_two(tmp_path):
    d = profiles(tmp_path, 'a', 'b', 'c', 'clay-martin')
    w = []
    assert ud().remove_stale_profiles(d, sc([('Clay Martin', 'clay-martin')]), w) == []
    assert len(list(d.glob('*.json'))) == 4
    assert len(w) == 1 and w[0]['source'] == 'referee-profiles' and 'a.json, b.json, c.json' in w[0]['message']


def test_hard_stop_empty_list(tmp_path):
    d = profiles(tmp_path, 'clay-martin')
    w = []
    assert ud().remove_stale_profiles(d, sc(), w) == [] and ud().remove_stale_profiles(d, None, w) == []
    assert (d / 'clay-martin.json').exists() and len(w) == 2 and 'no crew chiefs' in w[0]['message']
