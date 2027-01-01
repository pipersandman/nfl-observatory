"""A tiny made-up season, shaped like update_data.load_all_data(keep_plays=True) (#266).

Games (team abbreviations are real so the labels resolve; scores and plays are invented):
  CUR_A  regular season, a checked season: a kickoff foul "placed at", a declined foul,
         a touchdown wiped out by offsetting fouls, a play with two accepted fouls, a foul
         the reader can't read (SF at SEA, so the 49ers label is covered)
  CUR_B  the same two teams a week later (kicks off after CUR_A: not in CUR_A's baselines),
         with a holding foul on a punt return and a delay of game in punt formation
  KICK   2026_05_CIN_MIA's play 560 as nflverse has it (#267): a placed-ball kickoff foul beside a
         15-yard foul, nflverse's columns naming CIN with the kickoff foul's type and the 15 yards;
         and a made-up play with a "placed at 50" kickoff foul beside a counted holding foul
  POST   a playoff game (Divisional) with two overtime periods
  OLD    a season before statusCheckedFrom, with a declined foul
"""
import numpy as np
import pandas as pd

CHECKED = 2025                      # matches config/game_reports.json
CUR, OLD_SEASON = CHECKED + 1, CHECKED - 1
CUR_A, CUR_B = f'{CUR}_03_SF_SEA', f'{CUR}_04_SF_SEA'
KICK = f'{CUR}_05_CIN_MIA'
POST = f'{CUR}_20_SF_DET'
OLD = f'{OLD_SEASON}_03_SF_SEA'

COLS = ['game_id', 'play_id', 'season', 'week', 'qtr', 'quarter_seconds_remaining', 'penalty', 'penalty_team',
        'penalty_type', 'penalty_yards', 'penalty_player_name', 'home_team', 'away_team', 'posteam',
        'score_differential', 'down', 'ydstogo', 'play_type', 'season_type', 'first_down_penalty', 'defteam',
        'epa', 'ep', 'wp', 'wpa', 'fixed_drive', 'fixed_drive_result', 'yardline_100', 'two_point_attempt',
        'time', 'desc', 'game_seconds_remaining']


def _play(gid, pid, qtr, time, desc, posteam, defteam, penalty=np.nan, team=None, ptype=None, yards=np.nan,
          down=1.0, togo=10.0, yl=60.0, play_type='pass', first_down=0.0, player=None, wp=0.5):
    season, week = int(gid[:4]), int(gid[5:7])
    away, home = gid.split('_')[2], gid.split('_')[3]
    mm, ss = time.split(':')
    left = (max(0, 4 - qtr) * 900) + int(mm) * 60 + int(ss)
    return {'game_id': gid, 'play_id': float(pid), 'season': season, 'week': week, 'qtr': float(qtr),
            'quarter_seconds_remaining': int(mm) * 60 + int(ss), 'penalty': penalty, 'penalty_team': team,
            'penalty_type': ptype, 'penalty_yards': yards, 'penalty_player_name': player, 'home_team': home,
            'away_team': away, 'posteam': posteam, 'score_differential': 0.0, 'down': down, 'ydstogo': togo,
            'play_type': play_type, 'season_type': 'POST' if week > 18 else 'REG', 'first_down_penalty': first_down,
            'defteam': defteam, 'epa': 0.5, 'ep': 2.0, 'wp': wp, 'wpa': 0.02, 'fixed_drive': 1.0,
            'fixed_drive_result': 'Punt', 'yardline_100': yl, 'two_point_attempt': 0.0, 'time': time, 'desc': desc,
            'game_seconds_remaining': float(left)}


def plays():
    a = CUR_A
    rows = [
        _play(a, 10, 1, '15:00', '(15:00) 5-K.Kicker kicks 40 yards to SF 25. PENALTY on SEA-5-K.Kicker, '
              'Kickoff Short of Landing Zone, placed at SF 40.', 'SF', 'SEA', 1.0, 'SEA',
              'Kickoff Short of Landing Zone', 15.0, down=np.nan, togo=np.nan, play_type='kickoff', player='K.Kicker'),
        _play(a, 20, 1, '10:00', '(10:00) PENALTY on SEA-21-A.Back, Defensive Holding, 5 yards, enforced at SEA 40 - '
              'No Play.', 'SF', 'SEA', 1.0, 'SEA', 'Defensive Holding', 5.0, down=3.0, togo=7.0, yl=40.0,
              play_type='no_play', first_down=1.0, player='A.Back'),
        _play(a, 30, 2, '05:00', '(5:00) Penalty on SF-70-B.Line, False Start, declined.', 'SF', 'SEA', 0.0,
              down=2.0, togo=4.0, yl=4.0, play_type='no_play'),
        _play(a, 40, 3, '08:00', '(8:00) 9-Q.Back pass short right to 80-W.Rec for 20 yards, TOUCHDOWN NULLIFIED by '
              'Penalty. Penalty on SF-72-C.Tackle, Offensive Holding, offsetting. Penalty on SEA-90-D.End, '
              'Defensive Holding, offsetting.', 'SF', 'SEA', np.nan, yl=20.0),
        _play(a, 50, 4, '02:00', '(2:00) PENALTY on SEA-24-E.Corner, Defensive Pass Interference, 20 yards, '
              'enforced at SEA 30 - No Play. PENALTY on SEA-24-E.Corner, Face Mask, 15 yards, enforced at SEA 10.',
              'SF', 'SEA', 1.0, 'SEA', 'Defensive Pass Interference', 20.0, yl=30.0, play_type='no_play',
              first_down=1.0, player='E.Corner'),
        _play(a, 60, 4, '01:00', '(1:00) Penalty on SF, Illegal Formation', 'SF', 'SEA', 0.0),
        _play(a, 70, 4, '00:30', '(0:30) 9-Q.Back kneels.', 'SF', 'SEA', 0.0, play_type='qb_kneel', wp=0.3),
        _play(CUR_B, 10, 1, '10:00', '(10:00) PENALTY on SEA-21-A.Back, Defensive Holding, 5 yards, enforced at '
              'SEA 40.', 'SF', 'SEA', 1.0, 'SEA', 'Defensive Holding', 5.0, player='A.Back'),
        _play(CUR_B, 20, 2, '06:40', '(6:40) 3-P.Punter punts 45 yards to SEA 20, Center-48-L.Snapper. 25-R.Returner '
              'to SEA 35 for 15 yards. PENALTY on SEA-44-H.Blocker, Offensive Holding, 10 yards, enforced at SEA 25.',
              'SF', 'SEA', 1.0, 'SEA', 'Offensive Holding', 10.0, down=4.0, togo=6.0, play_type='punt', player='H.Blocker'),
        _play(CUR_B, 30, 3, '04:00', '(4:00) (Punt formation) PENALTY on SF, Delay of Game, 5 yards, enforced at SF 40 '
              '- No Play.', 'SF', 'SEA', 1.0, 'SF', 'Delay of Game', 5.0, down=4.0, togo=3.0, play_type='no_play'),
        _play(KICK, 560, 1, '15:00', '47-R.Patterson kicks 43 yards from MIA 35 to CIN 22, short of landing zone. '
              'PENALTY on MIA-47-R.Patterson, Kickoff Short of Landing Zone, placed at CIN 40. PENALTY on CIN-83-E.All, '
              'Unnecessary Roughness, 15 yards, enforced between downs.', 'CIN', 'MIA', 1.0, 'CIN',
              'Kickoff Short of Landing Zone', 15.0, down=np.nan, togo=np.nan, play_type='kickoff', player='E.All'),
        _play(KICK, 1800, 3, '15:00', '(15:00) 5-C.Boot kicks 70 yards from CIN 35 to MIA -5, out of bounds. PENALTY on '
              'CIN-5-C.Boot, Kickoff Out of Bounds, placed at 50. PENALTY on MIA-30-R.Ret, Offensive Holding, 10 yards, '
              'enforced at MIA 30.', 'MIA', 'CIN', 1.0, 'MIA', 'Offensive Holding', 10.0, down=np.nan, togo=np.nan,
              play_type='kickoff', player='R.Ret'),
        _play(POST, 10, 5, '05:00', '(5:00) PENALTY on DET-60-F.Guard, False Start, 5 yards, enforced at DET 30 - '
              'No Play.', 'DET', 'SF', 1.0, 'DET', 'False Start', 5.0, play_type='no_play', player='F.Guard'),
        _play(POST, 20, 6, '09:00', '(9:00) PENALTY on SF-55-G.Line, Defensive Offside, 5 yards, enforced at SF 40 '
              '- No Play.', 'DET', 'SF', 1.0, 'SF', 'Defensive Offside', 5.0, play_type='no_play', player='G.Line'),
        _play(OLD, 10, 1, '10:00', '(10:00) Penalty on SF-70-B.Line, False Start, declined.', 'SF', 'SEA', 0.0,
              play_type='no_play'),
        _play(OLD, 20, 2, '10:00', '(10:00) PENALTY on SEA-21-A.Back, Defensive Holding, 5 yards, enforced at '
              'SEA 40.', 'SF', 'SEA', 1.0, 'SEA', 'Defensive Holding', 5.0, player='A.Back'),
    ]
    return pd.DataFrame(rows, columns=COLS)


def schedules():
    def g(gid, gtype, day, time, hs, as_):
        season, week = int(gid[:4]), int(gid[5:7])
        away, home = gid.split('_')[2], gid.split('_')[3]
        return {'game_id': gid, 'old_game_id': gid, 'season': season, 'week': week, 'game_type': gtype,
                'home_team': home, 'away_team': away, 'home_score': hs, 'away_score': as_, 'result': hs - as_,
                'gameday': day, 'gametime': time, 'weekday': 'Sunday', 'referee': None}
    return pd.DataFrame([g(CUR_A, 'REG', f'{CUR}-09-20', '16:25', 20, 17),
                         g(CUR_B, 'REG', f'{CUR}-09-27', '13:00', 10, 13),
                         g(KICK, 'REG', f'{CUR}-10-04', '13:00', 21, 14),
                         g(POST, 'DIV', f'{CUR + 1}-01-18', '15:00', 30, 27),
                         g(OLD, 'REG', f'{OLD_SEASON}-09-22', '13:00', 24, 21)])


def data():
    p = plays()
    sched = schedules()
    officials = pd.DataFrame({'game_id': sched['game_id'], 'name': ['Crew One', 'Crew One', 'Crew Three', 'Crew Two', 'Crew One'],
                              'position': 'Referee', 'season': sched['season'], 'week': sched['week'],
                              'crew_source': 'feed'})
    d = p['desc'].fillna('')
    offs = p[d.str.contains('TOUCHDOWN NULLIFIED') & d.str.contains('offsetting')][
        ['game_id', 'season', 'week', 'season_type', 'posteam', 'defteam', 'play_type', 'desc']]
    return {'schedules': sched, 'officials': officials, 'penalties': p[p['penalty'] == 1].copy(),
            'plays_all': p, 'offsetting_tds': offs, 'wp_tables': None,
            'games_played': p[['game_id', 'season', 'week', 'season_type']].drop_duplicates('game_id'),
            'loaded_at': 'test'}
