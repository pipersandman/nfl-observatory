"""Gameday archive (#193, #203): the week-complete rule, the schedule match, the per-flag
line, what the published file may hold, the write-once R2 copy, and playoff rounds."""

import json

import gameday_archive as ga
import pandas as pd
import pytest
import raw_capture

SEASON = 2026


def flag(team='CHI', type_='Defensive Holding', player='T.Edwards', yards=10, status='accepted',
         qtr=3, clock='4:12'):
    return {'id': '1-0', 'seq': 1, 'qtr': qtr, 'clock': clock, 'wall': '2026-11-22T19:01:02Z',
            'team': team, 'player': player, 'type': type_, 'yards': yards, 'status': status,
            'noPlay': False, 'wpCost': 0.031, 'wpMethod': 'play value', 'tdErased': False}


def game(gid, away, home, start, state='post', detail='Final', log=None):
    return {'id': gid, 'name': f'{away} @ {home}', 'start': start, 'state': state, 'detail': detail,
            'period': 4, 'clock': '0:00', 'network': 'CBS',
            'home': {'abbr': home, 'score': 24, 'flags': 6, 'yards': 50, 'source': 'boxscore'},
            'away': {'abbr': away, 'score': 17, 'flags': 5, 'yards': 41, 'source': 'boxscore'},
            'flags': 11, 'yards': 91, 'log': log or [], 'costliest': None,
            'preview': {'crew': 'Shawn Hochuli', 'projected': 12.1}}


def live(games, week=12, season=SEASON):
    return {'updatedAt': '2026-12-01T06:00:00.000Z', 'week': week, 'season': season, 'live': False,
            'games': games, 'costliest': [], 'wpModel': 'ESPN live win probability', 'source': 'ESPN'}


def schedule(rows):
    return pd.DataFrame(rows, columns=['season', 'game_type', 'week', 'gameday', 'away_team', 'home_team'])


# Week 12: Thursday, Saturday (late season) and Monday; times in UTC, dates in Eastern
WEEK12 = [
    game('1', 'GB', 'LA', '2026-11-26T01:00Z'),       # Wednesday 8 PM ET = Nov 25 in Eastern
    game('2', 'CHI', 'DET', '2026-11-26T18:00Z',
         log=[flag(team='DET', type_='Face Mask', player='D.Reed', yards=15, qtr=4, clock='1:29'),
              flag(team='CHI', status='declined', yards=0, qtr=2, clock='0:16'),
              flag(qtr=1, clock='14:05')]),
    game('3', 'DEN', 'PIT', '2026-11-28T21:30Z'),     # a Saturday game
    game('4', 'CAR', 'TB', '2026-12-01T01:15Z'),      # Monday night = Nov 30 in Eastern
]
SCHED12 = schedule([
    (SEASON, 'REG', 12, '2026-11-25', 'GB', 'LA'), (SEASON, 'REG', 12, '2026-11-26', 'CHI', 'DET'),
    (SEASON, 'REG', 12, '2026-11-28', 'DEN', 'PIT'), (SEASON, 'REG', 12, '2026-11-30', 'CAR', 'TB'),
])


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    d = tmp_path / 'gameday'
    monkeypatch.setattr(ga, 'OUT_DIR', d)
    monkeypatch.setattr(ga, 'ROOT', tmp_path)
    return d


@pytest.fixture
def store(tmp_path):
    return raw_capture.LocalStore(tmp_path / 'r2'), ''


def run(feed, sched=SCHED12, **kw):
    return ga.run(json.dumps(feed).encode(), schedule_loader=lambda s: sched, **kw)


# ---- the "week complete" rule --------------------------------------------------

def test_one_game_still_live_is_not_complete():
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='in', detail='Q4 2:10')
    st = ga.week_status(live(games))
    assert not st['complete'] and st['final'] == 3 and st['total'] == 4


def test_all_final_is_complete():
    assert ga.week_status(live(WEEK12))['complete']


def test_saturday_game_counts_like_any_other():
    games = [dict(g) for g in WEEK12]
    games[2] = game('3', 'DEN', 'PIT', '2026-11-28T21:30Z', state='pre', detail='11/28 - 4:30 PM EST')
    assert not ga.week_status(live(games))['complete']        # Saturday game not played yet
    assert ga.week_status(live(WEEK12))['complete']           # once final, the week can close


def test_postponed_game_holds_the_week_open():
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='post', detail='Postponed')
    st = ga.week_status(live(games))
    assert not st['complete'] and len(st['postponed']) == 1 and not st['unfinished']


def test_empty_feed_is_not_complete():
    assert not ga.week_status(live([]))['complete']


# ---- regular season only ---------------------------------------------------------

def test_week_18_game_in_january_saves(out_dir, store):
    feed = live([game('9', 'DAL', 'NYG', '2027-01-10T18:00Z')], week=18)
    sched = schedule([(SEASON, 'REG', 18, '2027-01-10', 'DAL', 'NYG')])
    assert run(feed, sched, store=store) == 0
    assert (out_dir / f'{SEASON}-week-18.json').exists()


def test_wild_card_game_does_not_save(out_dir, store, capsys):
    feed = live([game('9', 'DAL', 'NYG', '2027-01-16T21:30Z')], week=1)
    sched = schedule([(SEASON, 'REG', 18, '2027-01-10', 'DAL', 'NYG'),
                      (SEASON, 'WC', 19, '2027-01-16', 'DAL', 'NYG')])
    assert run(feed, sched, store=store) == 1
    assert 'postseason not supported yet' in capsys.readouterr().out
    assert not out_dir.exists() and not (store[0].root).exists()


def test_games_not_in_schedule_do_not_save(out_dir, store, capsys):
    sched = schedule([(SEASON, 'REG', 12, '2026-11-25', 'GB', 'LA')])
    assert run(live(WEEK12), sched, store=store) == 1
    assert "feed games don't match the schedule" in capsys.readouterr().out
    assert not out_dir.exists()


def test_wrong_week_in_schedule_does_not_save(out_dir, store, capsys):
    sched = SCHED12.assign(week=11)
    assert run(live(WEEK12), sched, store=store) == 1
    assert "don't match" in capsys.readouterr().out


def test_wednesday_night_game_matches_on_eastern_date():
    assert ga.match_schedule(live(WEEK12), SCHED12) == ('regular', '')


# ---- the per-flag line ---------------------------------------------------------------

def test_flag_line_format():
    assert ga.flag_line(flag()) == 'Q3 4:12 · CHI · Defensive Holding · T.Edwards · 10 yds'


def test_flag_line_variants():
    assert ga.flag_line(flag(player=None, type_='Delay of Game', yards=5, qtr=1, clock='9:00')) == \
        'Q1 9:00 · CHI · Delay of Game · 5 yds'
    assert ga.flag_line(flag(status='declined', yards=0)) == 'Q3 4:12 · CHI · Defensive Holding · T.Edwards · declined'
    assert ga.flag_line(flag(status='offsetting', yards=0)).endswith('· offsetting')
    assert ga.flag_line(flag(qtr=5, clock='8:30', yards=1)) == 'OT 8:30 · CHI · Defensive Holding · T.Edwards · 1 yd'


# ---- the published file ------------------------------------------------------------------

def test_published_file_has_no_play_text_or_probabilities():
    feed = live([dict(g) for g in WEEK12])
    secret = 'PENALTY on CHI-T.Edwards, Defensive Holding, 10 yards, enforced at DET 30 - No Play.'
    for g in feed['games']:
        g['text'] = secret
        for f in g['log']:
            f['text'] = secret
    out = ga.build_public(feed, '2026-12-01T06:00:00+00:00')
    text = json.dumps(out)
    assert 'PENALTY on' not in text and 'enforced at' not in text
    for banned in ('"text"', '"wpCost"', '"wpMethod"', '"wall"', '"costliest"', '"preview"', '"network"'):
        assert banned not in text
    g = out['games'][1]
    assert set(g) == {'id', 'start', 'status', 'away', 'home', 'acceptedByType', 'flagLines'}
    assert set(g['home']) <= {'abbr', 'score', 'flags', 'yards', 'typeNotIdentified'}


def test_published_game_summary():
    out = ga.build_public(live(WEEK12), 'x')
    g = next(g for g in out['games'] if g['id'] == '2')
    # oldest first; declined listed but not counted
    assert g['flagLines'] == ['Q1 14:05 · CHI · Defensive Holding · T.Edwards · 10 yds',
                              'Q2 0:16 · CHI · Defensive Holding · T.Edwards · declined',
                              'Q4 1:29 · DET · Face Mask · D.Reed · 15 yds']
    assert g['acceptedByType'] == {'CHI': {'Defensive Holding': 1}, 'DET': {'Face Mask': 1}}
    assert g['home'] == {'abbr': 'DET', 'score': 24, 'flags': 6, 'yards': 50, 'typeNotIdentified': 5}
    assert g['status'] == 'final'


def test_type_not_identified_chi_at_det():
    """2026 Week 12, CHI at DET: box score 4 accepted for CHI, 3 typed from the play text."""
    g = game('2', 'CHI', 'DET', '2026-11-26T18:00Z',
             log=[flag(team='CHI', type_='Face Mask', yards=15),
                  flag(team='CHI', type_='Defensive Offside', yards=5),
                  flag(team='CHI', type_='Defensive Pass Interference', yards=5),
                  flag(team='CHI', status='declined', yards=0)]
                 + [flag(team='DET', type_='False Start', yards=5)] * 9)
    g['away'].update(flags=4, yards=25)
    g['home'].update(flags=9, yards=45)
    out = ga.build_public(live([g]), 'x')['games'][0]
    assert out['away']['typeNotIdentified'] == 1
    assert sum(out['acceptedByType']['CHI'].values()) + out['away']['typeNotIdentified'] == out['away']['flags']
    assert 'typeNotIdentified' not in out['home']                  # no gap: left out
    assert sum(out['acceptedByType']['DET'].values()) == out['home']['flags']


def test_arz_flags_filed_under_ari(capsys):
    """#206, 2026 Week 1, ARI at LAC: the play text codes Arizona as ARZ; box score ARI 8."""
    g = game('9', 'ARI', 'LAC', '2026-09-13T20:05Z',
             log=[flag(team='ARZ', type_='False Start', yards=5),
                  flag(team='ARZ', type_='Offensive Holding', yards=10),
                  flag(team='ARZ', type_='Offensive Holding', yards=10),
                  flag(team='ARZ', status='declined', yards=0),
                  flag(team='LAC', type_='Face Mask', yards=15)])
    g['away'].update(flags=8, yards=60)
    g['home'].update(flags=1, yards=15)
    feed = live([g], week=1)
    out = ga.build_public(feed, 'x')
    assert 'ARZ' not in json.dumps(out)
    gm = out['games'][0]
    assert set(gm['acceptedByType']) == {'ARI', 'LAC'}
    assert gm['acceptedByType']['ARI'] == {'Offensive Holding': 2, 'False Start': 1}
    assert sum(' · ARI · ' in line for line in gm['flagLines']) == 4
    assert gm['away']['typeNotIdentified'] == 8 - 3
    assert all(f['team'] == 'ARZ' for f in feed['games'][0]['log'][:4])   # the feed is untouched
    assert 'unknown team code' not in capsys.readouterr().out


def test_feed_codes_map_like_the_worker():
    g = game('9', 'WAS', 'LA', '2026-11-29T21:25Z',
             log=[flag(team='WSH', type_='False Start', yards=5), flag(team='LAR', type_='Face Mask', yards=15)])
    gm = ga.build_public(live([g]), 'x')['games'][0]
    assert set(gm['acceptedByType']) == {'WAS', 'LA'}


@pytest.mark.parametrize('feed_code, ours', [('ARZ', 'ARI'), ('BLT', 'BAL'), ('CLV', 'CLE'), ('HST', 'HOU')])
def test_play_text_codes_filed_under_our_codes(feed_code, ours, capsys):
    """#207: codes seen after "PENALTY on" in ESPN's play text in 2026 Week 1."""
    g = game('9', ours, 'LAC', '2026-09-13T20:05Z', log=[flag(team=feed_code, type_='False Start', yards=5)])
    gm = ga.build_public(live([g], week=1), 'x')['games'][0]
    assert gm['acceptedByType'] == {ours: {'False Start': 1}}
    assert f' · {ours} · ' in gm['flagLines'][0]
    assert 'unknown team code' not in capsys.readouterr().out


def test_unknown_flag_team_warns_and_still_saves(out_dir, store, capsys, monkeypatch):
    monkeypatch.setattr(raw_capture, 'in_actions', lambda: True)
    games = [dict(g) for g in WEEK12]
    games[1] = game('2', 'CHI', 'DET', '2026-11-26T18:00Z', log=[flag(team='XYZ')])
    assert run(live(games), store=store) == 0
    text = capsys.readouterr().out
    assert 'Gameday archive: CHI @ DET has a flag under unknown team code XYZ' in text
    assert '::warning title=Gameday archive::CHI @ DET has a flag under unknown team code XYZ' in text
    assert ga.public_path(SEASON, 12).exists()


# ---- saving -------------------------------------------------------------------------------

def test_complete_week_saves_both_files(out_dir, store, capsys):
    assert run(live(WEEK12), store=store) == 0
    assert 'Week 12 saved' in capsys.readouterr().out
    pub = json.loads((out_dir / f'{SEASON}-week-12.json').read_text(encoding='utf-8'))
    assert pub['week'] == 12 and len(pub['games']) == 4
    stored = json.loads((store[0].root / f'espn/gameday/{SEASON}/week-12.json').read_bytes())
    assert stored['games'][1]['log'][0]['wpCost'] == 0.031      # the full copy keeps everything


def test_incomplete_week_saves_nothing(out_dir, store, capsys):
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='in', detail='Q2')
    assert run(live(games), store=store) == 0
    assert 'not complete (3 of 4 final)' in capsys.readouterr().out
    assert not out_dir.exists() and not store[0].root.exists()


def test_already_saved_week_is_left_alone(out_dir, store, capsys):
    out_dir.mkdir()
    (out_dir / f'{SEASON}-week-12.json').write_text('{"keep": true}', encoding='utf-8')
    assert run(live(WEEK12), store=store) == 0
    assert 'already saved' in capsys.readouterr().out
    assert json.loads((out_dir / f'{SEASON}-week-12.json').read_text()) == {'keep': True}


def test_r2_copy_is_never_overwritten_and_wins(out_dir, store, capsys):
    key = store[0].root / f'espn/gameday/{SEASON}/week-12.json'
    first = live(WEEK12)
    first['updatedAt'] = 'FIRST'
    key.parent.mkdir(parents=True)
    key.write_bytes(json.dumps(first).encode())
    assert run(live(WEEK12), store=store) == 0
    assert 'already existed' in capsys.readouterr().out
    assert json.loads(key.read_bytes())['updatedAt'] == 'FIRST'
    pub = json.loads((out_dir / f'{SEASON}-week-12.json').read_text(encoding='utf-8'))
    assert pub['feedUpdatedAt'] == 'FIRST'


def test_r2_unavailable_saves_nothing(out_dir, capsys):
    assert run(live(WEEK12), store=(None, 'no R2 credentials')) == 1
    assert 'R2 unavailable' in capsys.readouterr().out
    assert not out_dir.exists()


def test_dry_run_writes_nothing(out_dir, store, capsys):
    assert run(live(WEEK12), store=store, dry_run=True) == 0
    out = capsys.readouterr().out
    assert 'would be saved' in out and 'published file' in out
    assert not out_dir.exists() and not store[0].root.exists()


# ---- playoff rounds (#203) -----------------------------------------------------------------

# game type, ESPN's week number (2025's numbering and 2026's), file name, name in the log
ROUND_CASES = [('WC', 1, 'wildcard', 'Wild Card'), ('DIV', 2, 'divisional', 'Divisional'),
               ('CON', 3, 'conference', 'Conference'), ('SB', 5, 'superbowl', 'Super Bowl'),
               ('SB', 4, 'superbowl', 'Super Bowl')]
PRO_BOWL = game('77', 'NFC', 'AFC', '2027-02-10T01:00Z')


def playoff(week=1, type_='WC', season_type=3, **kw):
    """One playoff game's feed and a schedule that lists it."""
    feed = live([game('9', 'DAL', 'NYG', '2027-01-16T21:30Z', **kw)], week=week)
    if season_type is not None:
        feed['seasonType'] = season_type
    return feed, schedule([(SEASON, 'REG', 18, '2027-01-10', 'DAL', 'NYG'), (SEASON, type_, 19, '2027-01-16', 'DAL', 'NYG')])


@pytest.mark.parametrize('type_, espn_week, slug, name', ROUND_CASES)
def test_each_round_saves_under_its_name(out_dir, store, capsys, type_, espn_week, slug, name):
    feed, sched = playoff(espn_week, type_)
    assert run(feed, sched, store=store) == 0
    assert f'Gameday archive: {name} saved' in capsys.readouterr().out
    assert [p.name for p in out_dir.iterdir()] == [f'{SEASON}-{slug}.json']
    pub = json.loads((out_dir / f'{SEASON}-{slug}.json').read_text(encoding='utf-8'))
    assert pub['round'] == type_ and len(pub['games']) == 1
    assert json.loads((store[0].root / f'espn/gameday/{SEASON}/{slug}.json').read_bytes()) == feed
    assert run(feed, sched, store=store) == 0
    assert f'{name} already saved' in capsys.readouterr().out


def test_regular_week_with_season_type_is_unchanged(out_dir, store):
    assert run(dict(live(WEEK12), seasonType=2), store=store) == 0
    pub = json.loads((out_dir / f'{SEASON}-week-12.json').read_text(encoding='utf-8'))
    assert 'round' not in pub and pub['week'] == 12


@pytest.mark.parametrize('season_type', [None, 2])
def test_playoff_games_without_the_playoff_season_type_do_not_save(out_dir, store, capsys, season_type):
    feed, sched = playoff(season_type=season_type)
    assert run(feed, sched, store=store) == 1
    assert 'postseason not supported yet' in capsys.readouterr().out
    assert not out_dir.exists() and not store[0].root.exists()


def test_playoff_season_type_with_regular_season_games_does_not_save(out_dir, store, capsys):
    assert run(dict(live(WEEK12), seasonType=3), store=store) == 1
    assert "don't match one round" in capsys.readouterr().out
    assert not out_dir.exists() and not store[0].root.exists()


def test_pro_bowl_week_saves_nothing(out_dir, store, capsys):
    assert run(dict(live([PRO_BOWL], week=4), seasonType=3), store=store) == 0
    assert 'Pro Bowl week: nothing to save' in capsys.readouterr().out
    assert not out_dir.exists() and not store[0].root.exists()


def test_pro_bowl_in_the_super_bowl_week_is_left_out(out_dir, store):
    feed, sched = playoff(4, 'SB')
    feed['games'].append(PRO_BOWL)
    for _ in range(2):          # the second time, built from the stored R2 copy
        assert run(feed, sched, store=store) == 0
        path = out_dir / f'{SEASON}-superbowl.json'
        assert [g['id'] for g in json.loads(path.read_text(encoding='utf-8'))['games']] == ['9']
        path.unlink()
    stored = json.loads((store[0].root / f'espn/gameday/{SEASON}/superbowl.json').read_bytes())
    assert len(stored['games']) == 2        # the private copy is the full response


@pytest.mark.parametrize('detail, state', [('Q3 4:00', 'in'), ('Postponed', 'post')])
def test_unfinished_round_saves_nothing(out_dir, store, capsys, detail, state):
    feed, sched = playoff(state=state, detail=detail)
    assert run(feed, sched, store=store) == 0
    out = capsys.readouterr().out
    assert 'Wild Card not complete (0 of 1 final' in out and 'missed' not in out
    assert not out_dir.exists() and not store[0].root.exists()


@pytest.mark.parametrize('type_, before, missed', [('WC', 'week-18', 'Week 18'), ('DIV', 'wildcard', 'Wild Card'),
                                                   ('SB', 'conference', 'Conference')])
def test_missed_round_warning(out_dir, store, capsys, monkeypatch, type_, before, missed):
    monkeypatch.setattr(ga, 'fetch_live', lambda url: b'{}')     # Week 18 is asked for again (tests below)
    feed, sched = playoff(2, type_, state='pre', detail='Sat')
    assert run(feed, sched, store=store) == (1 if type_ == 'WC' else 0)
    assert f'{missed} missed: /live already shows' in capsys.readouterr().out
    out_dir.mkdir()
    (out_dir / f'{SEASON}-{before}.json').write_text('{}', encoding='utf-8')
    assert run(feed, sched, store=store) == 0
    assert 'missed' not in capsys.readouterr().out


def test_next_round_before_its_teams_are_set(out_dir, store, capsys):
    feed = dict(live([game('9', 'TBD', 'TBD', '2027-01-24T21:30Z', state='pre', detail='TBD')], week=2), seasonType=3)
    assert run(feed, store=store) == 0
    assert 'nothing to save' in capsys.readouterr().out and not out_dir.exists()


def test_manual_run_in_the_playoffs_saves_nothing(out_dir, store, capsys):
    feed, sched = playoff()
    assert run(feed, sched, store=store, want_week=1) == 1
    assert 'regular-season weeks only' in capsys.readouterr().out
    assert not out_dir.exists() and not store[0].root.exists()


# ---- manual runs ---------------------------------------------------------------------------

def test_manual_run_for_another_week_saves_nothing(out_dir, store, capsys):
    assert run(live(WEEK12), store=store, want_week=11, manual=True) == 1
    assert ('/live?week=11 returned Week 12, not Week 11; nothing saved '
            '(the worker with ?week= may not be deployed yet)') in capsys.readouterr().out
    assert not out_dir.exists()


def test_manual_run_saves_final_games_and_marks_postponed(out_dir, store):
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='post', detail='Postponed')
    assert run(live(games), store=store) == 0                       # scheduled run waits
    assert not out_dir.exists()
    assert run(live(games), store=store, want_week=12, manual=True) == 0   # manual run saves
    pub = json.loads((out_dir / f'{SEASON}-week-12.json').read_text(encoding='utf-8'))
    assert [g['status'] for g in pub['games']] == ['final', 'final', 'final', 'postponed']


def test_manual_run_still_waits_for_a_live_game(out_dir, store):
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='in', detail='Q3')
    assert run(live(games), store=store, want_week=12, manual=True) == 0
    assert not out_dir.exists()


def test_missed_week_warning_when_feed_rolled_over(out_dir, store, capsys, monkeypatch):
    monkeypatch.setattr(ga, 'fetch_live', lambda url: json.dumps(live(WEEK12)).encode())
    games = [game('1', 'GB', 'LA', '2026-12-03T01:15Z', state='pre', detail='12/2 - 8:15 PM EST')]
    assert run(live(games, week=13), store=store) == 0
    assert 'Week 12 missed: /live already shows Week 13' in capsys.readouterr().out


# ---- past weeks from /live?week=N (#204) -----------------------------------------------------

WEEK11 = [game('11', 'IND', 'HOU', '2026-11-22T18:00Z'), game('12', 'MIN', 'SF', '2026-11-23T01:20Z')]
SCHED11 = schedule([(SEASON, 'REG', 11, '2026-11-22', 'IND', 'HOU'), (SEASON, 'REG', 11, '2026-11-22', 'MIN', 'SF')])
WEEK13_NOT_STARTED = [game('21', 'GB', 'LA', '2026-12-04T01:15Z', state='pre', detail='12/3 - 8:15 PM EST')]


@pytest.fixture
def worker(out_dir, tmp_path, monkeypatch):
    """Patches the worker fetch, the schedule and the store (the NFLOBS_RAW_STORE_DIR hook is off
    in GitHub Actions). Set worker.answers[url] to the feed each URL returns; worker.urls records
    the URLs fetched."""
    class W:
        urls, answers = [], {}
        store = raw_capture.LocalStore(tmp_path / 'r2')

    def fetch(url):
        W.urls.append(url)
        return json.dumps(W.answers[url]).encode()
    monkeypatch.setattr(ga, 'fetch_live', fetch)
    monkeypatch.setattr(ga, 'load_schedule', lambda season: pd.concat([SCHED11, SCHED12]))
    monkeypatch.setattr(ga, 'make_store', lambda: (W.store, ''))
    return W


def r2_week(w, week):
    return w.store.root / f'espn/gameday/{SEASON}/week-{week:02d}.json'


def test_manual_run_for_a_past_week_reads_the_week_url(worker, out_dir, capsys):
    worker.answers[f'{ga.LIVE_URL}?week=11'] = live(WEEK11, week=11)
    assert ga.main(['--week', '11']) == 0
    assert worker.urls == [f'{ga.LIVE_URL}?week=11']
    assert 'Week 11 saved' in capsys.readouterr().out
    assert json.loads((out_dir / f'{SEASON}-week-11.json').read_text(encoding='utf-8'))['week'] == 11
    assert r2_week(worker, 11).exists()


def test_manual_run_old_worker_answers_another_week(worker, out_dir, capsys):
    worker.answers[f'{ga.LIVE_URL}?week=11'] = live(WEEK12, week=12)    # ?week= ignored
    assert ga.main(['--week', '11']) == 1
    assert '/live?week=11 returned Week 12, not Week 11; nothing saved' in capsys.readouterr().out
    assert not out_dir.exists() and not worker.store.root.exists()


def test_scheduled_run_saves_a_missed_week(worker, out_dir, capsys):
    worker.answers[ga.LIVE_URL] = live(WEEK13_NOT_STARTED, week=13)
    worker.answers[f'{ga.LIVE_URL}?week=12&season={SEASON}'] = live(WEEK12, week=12)
    assert ga.main([]) == 0
    assert worker.urls == [ga.LIVE_URL, f'{ga.LIVE_URL}?week=12&season={SEASON}']
    out = capsys.readouterr().out
    assert 'Week 12 missed: /live already shows Week 13' in out and 'Week 12 saved' in out
    assert (out_dir / f'{SEASON}-week-12.json').exists() and r2_week(worker, 12).exists()
    assert not (out_dir / f'{SEASON}-week-13.json').exists()


def test_recovery_old_worker_saves_nothing(worker, out_dir, capsys):
    worker.answers[ga.LIVE_URL] = live(WEEK13_NOT_STARTED, week=13)
    worker.answers[f'{ga.LIVE_URL}?week=12&season={SEASON}'] = live(WEEK13_NOT_STARTED, week=13)
    assert ga.main([]) == 1
    assert (f'/live?week=12&season={SEASON} returned Week 13, not Week 12; nothing saved '
            '(the worker with ?week= may not be deployed yet)') in capsys.readouterr().out
    assert not out_dir.exists() and not worker.store.root.exists()


def test_recovery_wrong_season_saves_nothing(worker, out_dir, capsys):
    worker.answers[ga.LIVE_URL] = live(WEEK13_NOT_STARTED, week=13)
    worker.answers[f'{ga.LIVE_URL}?week=12&season={SEASON}'] = live(WEEK12, week=12, season=SEASON - 1)
    assert ga.main([]) == 1
    assert f'returned Week 12, season {SEASON - 1}, not Week 12; nothing saved' in capsys.readouterr().out
    assert not out_dir.exists() and not worker.store.root.exists()


def test_recovery_with_a_postponed_game_needs_a_manual_run(worker, out_dir, capsys):
    games = [dict(g) for g in WEEK12]
    games[3] = game('4', 'CAR', 'TB', '2026-12-01T01:15Z', state='post', detail='Postponed')
    worker.answers[ga.LIVE_URL] = live(WEEK13_NOT_STARTED, week=13)
    worker.answers[f'{ga.LIVE_URL}?week=12&season={SEASON}'] = live(games, week=12)
    assert ga.main([]) == 1
    assert ('Week 12 not complete (3 of 4 final, 1 postponed), not saved; '
            'run the workflow by hand with week = 12 to save it') in capsys.readouterr().out
    assert not out_dir.exists() and not worker.store.root.exists()


@pytest.mark.parametrize('week', ['0', '19'])
def test_bad_week_is_refused_without_a_fetch(worker, out_dir, capsys, week):
    assert ga.main(['--week', week]) == 1
    assert worker.urls == []
    assert 'week must be a whole number from 1 to 18' in capsys.readouterr().out
    assert not out_dir.exists()


def test_live_url():
    assert ga.live_url() == ga.LIVE_URL
    assert ga.live_url(11) == f'{ga.LIVE_URL}?week=11'
    assert ga.live_url(12, SEASON) == f'{ga.LIVE_URL}?week=12&season={SEASON}'


# ---- Week 18 missed, and /live already on the Wild Card (#203 with #204) --------------------

def week_18(season_type=2):
    feed = live([game('8', 'CHI', 'DET', '2027-01-10T18:00Z')], week=18)
    return feed if season_type is None else dict(feed, seasonType=season_type)


def wild_card_ahead(state='pre'):
    feed = dict(live([game('9', 'DAL', 'NYG', '2027-01-16T21:30Z', state=state, detail='')], week=1), seasonType=3)
    return feed, schedule([(SEASON, 'REG', 18, '2027-01-10', 'CHI', 'DET'), (SEASON, 'WC', 19, '2027-01-16', 'DAL', 'NYG')])


def test_missed_week_18_is_recovered_before_the_wild_card(out_dir, store, capsys, monkeypatch):
    asked = []
    monkeypatch.setattr(ga, 'fetch_live', lambda url: asked.append(url) or json.dumps(week_18()).encode())
    feed, sched = wild_card_ahead()
    assert run(feed, sched, store=store) == 0
    assert asked == [f'{ga.LIVE_URL}?week=18&season={SEASON}']
    out = capsys.readouterr().out
    assert 'Week 18 missed: /live already shows Wild Card' in out and 'Week 18 saved' in out
    assert [p.name for p in out_dir.iterdir()] == [f'{SEASON}-week-18.json']
    assert run(feed, sched, store=store) == 0 and len(asked) == 1       # saved: not asked for again


@pytest.mark.parametrize('answer', [
    dict(wild_card_ahead()[0]),                                                  # a worker that ignores ?week=
    dict(week_18(), games=[game('8', 'CHI', 'DET', '2027-01-10T18:00Z', detail='Postponed')]),
], ids=['old-worker', 'postponed'])
def test_week_18_recovery_that_fails_saves_nothing(out_dir, store, capsys, monkeypatch, answer):
    monkeypatch.setattr(ga, 'fetch_live', lambda url: json.dumps(answer).encode())
    assert run(*wild_card_ahead(), store=store) == 1
    assert 'nothing saved' in (out := capsys.readouterr().out) or 'not saved' in out
    assert not out_dir.exists() and not store[0].root.exists()


def test_week_18_is_not_asked_for_once_the_wild_card_has_started(out_dir, store, monkeypatch):
    monkeypatch.setattr(ga, 'fetch_live', lambda url: pytest.fail('no fetch expected'))
    assert run(*wild_card_ahead('in'), store=store) == 0
