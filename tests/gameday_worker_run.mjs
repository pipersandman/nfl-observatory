// Used by tests/test_gameday_worker.py (#204): runs the Worker's request helpers from parse.js.
// node tests/gameday_worker_run.mjs <path to a copy of parse.js named parse.mjs> <cases json>
// Cases: [{ "previewKey": { "away": "WSH", "home": "LAR" } } | { "liveRequest": "week=11", "now": "2026-11-28T12:00:00Z" }]
// Prints JSON: one result per case, in order.
import { readFileSync } from 'fs';
import { pathToFileURL } from 'url';

const [parsePath, casesPath] = process.argv.slice(2);
const parse = await import(pathToFileURL(parsePath).href);
const cases = JSON.parse(readFileSync(casesPath, 'utf8'));

const event = ({ away, home }) => ({ competitions: [{ competitors: [
  { homeAway: 'home', team: { abbreviation: home } },
  { homeAway: 'away', team: { abbreviation: away } },
] }] });

const out = cases.map(c => ('previewKey' in c
  ? parse.previewKey(event(c.previewKey))
  : parse.liveRequest(new URLSearchParams(c.liveRequest), Date.parse(c.now))));
console.log(JSON.stringify(out));
