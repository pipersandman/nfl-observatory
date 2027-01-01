// Run on your machine (Node 18+): node worker/gameday/test-local.mjs [espnEventId]
// No id: every game on ESPN's current scoreboard. With an id: that one game's summary, fetched
// directly, so any past game can be checked. Prints what the Worker would serve for each game.
import { compactGame } from './parse.js';
const ESPN = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl';
const id = process.argv[2];

async function games() {
  if (!id) {
    const sb = await (await fetch(`${ESPN}/scoreboard`)).json();
    return (sb.events || []).map(ev => ({ ev, summary: null }));
  }
  // One game: build the scoreboard event from the summary's header.
  const summary = await (await fetch(`${ESPN}/summary?event=${id}`)).json();
  const h = summary.header || {};
  const c = h.competitions?.[0] || {};
  const ab = side => c.competitors?.find(x => x.homeAway === side)?.team?.abbreviation || '';
  const ev = { id: h.id || id, competitions: h.competitions, status: c.status, date: c.date,
               shortName: h.shortName || `${ab('away')} @ ${ab('home')}` };
  return [{ ev, summary }];
}

for (const { ev, summary: given } of await games()) {
  const st = ev.status?.type?.state;
  const summary = given || (st === 'pre' ? null : await (await fetch(`${ESPN}/summary?event=${ev.id}`)).json());
  const g = compactGame(ev, summary, null);
  console.log(`\n${g.name}  ${g.detail}  flags ${g.flags} (${g.away.abbr} ${g.away.flags}/${g.away.yards}y [${g.away.source}], ${g.home.abbr} ${g.home.flags}/${g.home.yards}y [${g.home.source}])`);
  const acc = g.log.filter(f => f.status === 'accepted').length;
  console.log(`  parsed from plays: ${g.log.length} flags (${acc} accepted) | box score total ${g.flags}${acc === g.flags ? '  ✓ match' : '  (differs: box score is used for totals)'}`);
  g.log.slice(0, 6).forEach(f => console.log(`   Q${f.qtr} ${f.clock}  ${f.team} ${f.type}${f.player ? ' (' + f.player + ')' : ''} ${f.yards}y ${f.status}${f.noPlay ? ' no play' : ''}`));
}
