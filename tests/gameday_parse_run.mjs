// Used by tests/test_gameday_parse.py (#207): runs the gameday parser on the fixture plays.
// node tests/gameday_parse_run.mjs <path to a copy of parse.js named parse.mjs> <fixtures json>
// Prints JSON: { plays: { name: [flags] }, game: [flags from gamePenalties over all the plays] }.
import { readFileSync } from 'fs';
import { pathToFileURL } from 'url';

const [parsePath, fixturesPath] = process.argv.slice(2);
const parse = await import(pathToFileURL(parsePath).href);
const fixtures = JSON.parse(readFileSync(fixturesPath, 'utf8')).plays;

const plays = {};
const all = [];
Object.entries(fixtures).forEach(([name, f], i) => {
  const play = { id: String(i + 1), sequenceNumber: String(i + 1), text: f.text };
  if (f.penalty) play.penalty = f.penalty;
  plays[name] = parse.playPenalties(play);
  all.push(play);
});
const game = parse.gamePenalties({ plays: all });
console.log(JSON.stringify({ plays, game }));
