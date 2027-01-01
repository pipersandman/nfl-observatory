// NFL Officiating Observatory: Gameday Flag Tracker feed (Cloudflare Worker)
// GET /live -> { updatedAt, week, games: [...] } for the week's games, penalties as they happen.
// GET /live?week=N[&season=YYYY] -> the same response for regular-season week N (1-18) of the current
//   season only (#204); cached for an hour, or 15 s while a game in it is live. Bad values -> 400.
// ESPN's public site API is undocumented: fetch politely (one shared fetch per 15 s for everyone).
import { compactGame, previewKey, liveRequest } from './parse.js';

const ESPN = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl';
const PREVIEWS = 'https://nflobservatory.com/data/previews/latest.json';
const WP_TABLES = 'https://nflobservatory.com/data/wp_tables.json';
const TTL_LIVE = 15;          // seconds: cache while any game is live
const TTL_IDLE = 300;         // seconds: no game live
const TTL_WEEK = 3600;        // seconds: a ?week= request with no game live (finished weeks don't change)
const ALLOWED = ['https://nflobservatory.com', 'https://www.nflobservatory.com', 'http://localhost:8000', 'http://127.0.0.1:8000'];

async function getJSON(url, ttl) {
  const r = await fetch(url, { headers: { 'User-Agent': 'nflobservatory.com gameday tracker' }, cf: { cacheTtl: ttl, cacheEverything: true } });
  if (!r.ok) throw new Error(`${url} -> ${r.status}`);
  return r.json();
}

// Plain /live: this week's previews file. A ?week= request: that week's entry in weeks[], only
// when the season matches; otherwise none, so a past week never borrows this week's crew or projection.
async function previewsByMatchup(rq) {
  try {
    const idx = await getJSON(PREVIEWS, 600);
    let file = idx.file;
    if (rq.week != null) {
      const w = idx.season === rq.season ? (idx.weeks || []).find(x => x.week === rq.week) : null;
      if (!w) return {};
      file = w.file;
    }
    const wk = await getJSON(`https://nflobservatory.com/data/${file}`, 600);
    const map = {};
    for (const g of wk.games || []) map[`${g.awayTeam.abbr}@${g.homeTeam.abbr}`] = {
      crew: g.crew?.name || null, crewSlug: g.crew?.slug || null,
      projected: g.projection?.total ?? null, low: g.projection?.low ?? null, high: g.projection?.high ?? null,
    };
    return map;
  } catch { return {}; }
}

async function build(rq) {
  const byWeek = rq.week != null;
  const sb = await getJSON(`${ESPN}/scoreboard${byWeek ? rq.scoreboardQuery : ''}`, TTL_LIVE);
  const prev = await previewsByMatchup(rq);
  let wpTables = null;
  try { wpTables = await getJSON(WP_TABLES, 86400); } catch { wpTables = null; }
  const events = sb.events || [];
  const games = await Promise.all(events.map(async ev => {
    const state = ev.status?.type?.state;
    let summary = null;
    if (state === 'in' || state === 'post') {
      const ttl = state === 'in' ? TTL_LIVE : byWeek ? TTL_WEEK : 600;
      try { summary = await getJSON(`${ESPN}/summary?event=${ev.id}`, ttl); } catch { summary = null; }
    }
    return compactGame(ev, summary, prev[previewKey(ev)], wpTables);
  }));
  // league-wide: the costliest flags so far by win chances
  const costliest = games.flatMap(g => g.costliest ? [{ ...g.costliest, game: g.name, gameId: g.id }] : [])
    .concat(games.flatMap(g => (g.log || []).filter(f => f.wpCost != null && f !== g.costliest).map(f => ({ ...f, game: g.name, gameId: g.id }))))
    .sort((a, b) => b.wpCost - a.wpCost).slice(0, 3);
  const live = games.some(g => g.state === 'in');
  return { updatedAt: new Date().toISOString(), week: sb.week?.number ?? null, season: sb.season?.year ?? null, seasonType: sb.season?.type ?? null, live, games, costliest,
           wpModel: wpTables ? 'ESPN live win probability + Observatory tables' : 'ESPN live win probability', source: 'ESPN' };
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    const origin = req.headers.get('Origin');
    const cors = { 'Access-Control-Allow-Origin': ALLOWED.includes(origin) ? origin : 'https://nflobservatory.com', 'Vary': 'Origin' };
    if (req.method === 'OPTIONS') return new Response(null, { headers: { ...cors, 'Access-Control-Allow-Methods': 'GET' } });
    if (url.pathname !== '/live') return new Response('Not found', { status: 404 });

    const rq = liveRequest(url.searchParams, Date.now());
    if (rq.error) {
      return new Response(JSON.stringify({ error: rq.error, updatedAt: new Date().toISOString() }),
        { status: 400, headers: { 'Content-Type': 'application/json', ...cors } });
    }
    const byWeek = rq.week != null;
    const cache = caches.default;
    const key = new Request(`${url.origin}${byWeek ? rq.cachePath : '/live'}`);
    let res = await cache.match(key);
    if (!res) {
      try {
        const data = await build(rq);
        const ttl = data.live ? TTL_LIVE : byWeek ? TTL_WEEK : TTL_IDLE;
        res = new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json', 'Cache-Control': `public, max-age=${ttl}` } });
        ctx.waitUntil(cache.put(key, res.clone()));
      } catch (e) {
        return new Response(JSON.stringify({ error: 'feed unavailable', updatedAt: new Date().toISOString() }),
          { status: 502, headers: { 'Content-Type': 'application/json', ...cors } });
      }
    }
    const out = new Response(res.body, res);
    Object.entries(cors).forEach(([k, v]) => out.headers.set(k, v));
    return out;
  },
};
