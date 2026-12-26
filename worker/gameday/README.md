# Gameday feed (Cloudflare Worker)

Serves `GET /live`: this week's NFL games with every penalty as it happens, for
`/gameday/` on the site. Source: ESPN's public (undocumented) site API, fetched
once per 15 seconds for everyone (cached at Cloudflare), so ESPN sees a handful of
requests no matter how many people watch.

| File | Purpose |
|---|---|
| `parse.js` | Penalty extraction (play text and ESPN's penalty object → team, type, player, yards, accepted/declined/offsetting; box-score totals), plus the Worker's request helpers (`previewKey`, `liveRequest`) |
| `worker.js` | The Worker: scoreboard + live game summaries + our projections → compact JSON |
| `worker.bundle.js` | Both in one file, for pasting into the Cloudflare dashboard (`node bundle.mjs` regenerates it) |
| `test-local.mjs` | Check the parser against real ESPN data from your machine |
| `wrangler.toml` | For deploying with Wrangler instead of the dashboard |

## An earlier week: `/live?week=N` (#204)

`GET /live?week=N` returns the same response for regular-season week `N` of the
current season, read from ESPN's scoreboard for that week. It lets the data
workflow save a week's gameday archive after plain `/live` has moved on to the
next week.

- `week`: a whole number from 1 to 18. Anything else (`0`, `19`, `1.5`, `11abc`,
  empty) returns **400** with `{ "error": "week must be a whole number from 1 to 18" }`.
- `season` (optional, `&season=YYYY`): defaults to the current season (the year
  from March on; the year before in January and February). **Only the current
  season is served, for now:** the endpoint is public and each week request reads
  up to 17 games' feeds from ESPN. Any other season returns 400 with
  `only the current season (YYYY) is available`. `season` without `week` also
  returns 400.
- Cache: one hour (finished weeks don't change), or 15 seconds while a game in
  that week is live. Week requests have their own cache entries, so they never
  change what plain `/live` serves.
- Previews (crew, projection) come from that week's previews file when the site
  has one for the current season; otherwise `preview` is `null`, so a past week
  never shows this week's crew.

Plain `/live` (no `week`) is unchanged.

## Check it against a real game (any time)

```powershell
cd C:\Users\tfost\nfl-observatory
node worker\gameday\test-local.mjs 401873010
```

(401873010 = Week 7 Patriots at Bears.) With a game id, it fetches that game's
summary from ESPN directly, so any past game can be checked, not only this week's.
With no id, it lists every game on ESPN's current scoreboard. For each game it
prints each team's flags and yards from the box score, how many flags were parsed
from the play-by-play, whether they match, and the latest flags.

## Notes
- Counts are accepted penalties from the live box score; declined and offsetting
  flags are listed but not counted (matches the rest of the site).
- Free plan: 100,000 requests a day. Each open Gameday tab makes about 3 requests a
  minute while games are live (and pauses when the tab is in the background), so
  roughly 25 people watching for 6 hours. If it grows past that, switch the Worker
  to the $5/month plan or move to a cron-written file (see V2 plan).
- ESPN's API is unofficial and can change; the page shows "feed unavailable" and
  retries if it breaks.
