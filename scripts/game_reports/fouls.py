"""
Every foul on a play, with its own status, read from the nflverse play text
===========================================================================
nflverse's penalty columns hold one accepted foul per play. Declined fouls, offsetting
fouls and a second foul on the same play are only in the play text (#266 finding):

  accepted                    penalty == 1, type and team filled
  declined (only foul)        penalty 0 (or missing on some no-snap plays), no type or team
  declined beside an accepted penalty == 1 with the accepted foul's type
  offsetting                  penalty missing, no type or team

The reader is the gameday worker's (worker/gameday/parse.js) with two fixes:
  1. kickoff fouls written "placed at" with no yard figure are accepted;
  2. each foul takes its own status from its own clause, not the whole play's.

A "placed at" foul also returns ballPlaced (true) and spot: the team code and yard line that
follow ("HOU 40"), or "the 50" for a bare "placed at 50" (no team at midfield); None when the
text gives no readable spot. Both come from the text only, never from the yards (#267): nflverse
records these fouls as 0 yards.

Checked from config/game_reports.json's statusCheckedFrom season onward (#266): every accepted
foul matches nflverse's columns, and declined/offsetting status matched the gameday
archive on 414 of 415 fouls. Earlier seasons are not checked (plan section 36, rule 16).
"""
import re

FOUL_RE = re.compile(r'PENALTY on ([A-Z]{2,3})(?:-([^,]+?))?,\s*([^,]+?),\s*'
                     r'(?:(\d+)\s*yards?|(declined)|(offsetting)|(placed at)(?:\s+(?-i:([A-Z]{2,3} \d{1,2}|50))\b)?)',
                     re.I)
NAMED_RE = re.compile(r'PENALTY on ', re.I)


def ruling_that_stood(text: str) -> str:
    """After a replay reversal, only the text after REVERSED describes what happened."""
    i = text.rfind('REVERSED')
    return text if i < 0 else text[i + len('REVERSED'):]


def read_fouls(text):
    """Fouls in one play's text, in order: team, player, type, yards (None if not given), status,
    ballPlaced ("placed at" in the clause) and spot (the spot after it, or None)."""
    if not isinstance(text, str) or not NAMED_RE.search(text):
        return []
    out = []
    for m in FOUL_RE.finditer(ruling_that_stood(text)):
        status = 'offsetting' if m.group(6) else 'declined' if m.group(5) else 'accepted'
        player = re.sub(r'^\d+-', '', (m.group(2) or '').strip()) or None
        spot = 'the 50' if m.group(8) == '50' else m.group(8)      # displayed as "placed at the 50"
        out.append({'team': m.group(1).upper(), 'player': player, 'type': m.group(3).strip(),
                    'yards': int(m.group(4)) if m.group(4) else None, 'status': status,
                    'ballPlaced': bool(m.group(7)), 'spot': spot})
    return out


def named_count(text) -> int:
    """How many fouls the text names ("PENALTY on ...") in the ruling that stood."""
    if not isinstance(text, str):
        return 0
    return len(NAMED_RE.findall(ruling_that_stood(text)))


# --------------------------------------------------------------------------- gameday archive

def _secs(clock: str) -> int:
    mm, ss = clock.split(':')
    return int(mm) * 60 + int(ss)


def saved_fouls(game: dict) -> list:
    """The gameday archive's saved final state, one dict per flag line
    ("Q1 3:08 · HOU · Defensive Offside · J.Clowney · declined")."""
    rows = []
    for line in game.get('flagLines', []):
        parts = [p.strip() for p in line.split('·')]
        period, clock = parts[0].split(' ', 1)
        last = parts[-1]
        rows.append({'period': period, 'clock': clock, 'team': parts[1], 'type': parts[2],
                     'player': parts[3] if len(parts) == 5 else None,
                     'status': last if last in ('declined', 'offsetting') else 'accepted'})
    return rows


def archive_agreement(flags: list, game: dict, max_gap: int = 15) -> dict:
    """Record only (never stops a report): how many fouls agree on status with the gameday
    archive's saved final state. Fouls are lined up by period (Q1-Q4, OT), team and type, with
    the clock within max_gap seconds, closest first. Lists every foul that differs or is on one
    side only, with both readings."""
    saved = saved_fouls(game)
    used, matched, ours_only = set(), [], []
    for f in flags:
        period = f"Q{f['quarter']}" if f['quarter'] <= 4 else 'OT'
        best = None
        for j, s in enumerate(saved):
            if j in used or s['period'] != period or s['team'] != f['team'] or s['type'].lower() != f['type'].lower():
                continue
            gap = abs(_secs(s['clock']) - _secs(f['clock']))
            if gap <= max_gap and (best is None or gap < best[1]):
                best = (j, gap)
        if best:
            used.add(best[0])
            matched.append((f, saved[best[0]]))
        else:
            ours_only.append(f)

    def ours(f):
        return f"{f['quarterLabel']} {f['clock']} {f['team']} {f['type']}: {f['status']}"

    def theirs(s):
        return f"{s['period']} {s['clock']} {s['team']} {s['type']}: {s['status']}"

    differ = [{'nflverse': ours(f), 'archive': theirs(s)} for f, s in matched if f['status'] != s['status']]
    return {
        'matched': len(matched),
        'agree': len(matched) - len(differ),
        'statusDiffers': differ,
        'nflverseOnly': [ours(f) for f in ours_only],
        'archiveOnly': [theirs(s) for j, s in enumerate(saved) if j not in used],
    }
