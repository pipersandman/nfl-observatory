# Current state (V1), as of 2026-10-26

What exists before V2 starts. Written in W1 (#74) from the code at commit
`1f4a1a1`. Numbers later stages must match are in
[`baseline-2026-10-27.json`](baseline-2026-10-27.json).

**Ty: read this and correct anything wrong.**

## In one paragraph

A Python pipeline (`scripts/update_data.py`) downloads nflverse data with
`nflreadpy`, computes everything and writes static JSON to `frontend/data/`.
GitHub Actions runs it on a schedule, commits the JSON to `main`, pre-renders
static HTML pages, and uploads `frontend/` to HostGator by FTPS. The site is
plain HTML, CSS and JavaScript that reads those JSON files in the browser. A
separate Cloudflare Worker serves live penalties for `/gameday/` from ESPN.

## Data sources

| Source | What | How |
|---|---|---|
| nflverse play-by-play | Every play 2015 to now; flags are rows with `penalty == 1` | `nfl.load_pbp(season)` per season |
| nflverse schedules | Games, scores, spreads, weather, `referee` column | `nfl.load_schedules` |
| nflverse officials | Seven officials per game (lags in season: in 2026 it only had Week 1) | `nfl.load_officials` |
| Football Zebras | Crew chief assignments before kickoff (usually posted Tuesday ~9am PT) | `scripts/fetch_assignments.py` (RSS + one article per run). Exit 2 (#82) when the fetch or parse fails, the post has 0 games, or the week's first game kicks off with no post; "not posted yet" within 2 days of kickoff and partial parses are warnings (exit 0). Problems also show as `::warning::` on the Actions run page. **Crew changes (#142):** while a complete week still has games to kick off, each run asks the WordPress API for the post's modified time (`/wp-json/wp/v2/posts?slug=…&_fields=modified_gmt`, ~170 bytes; not raw-captured) and refetches the article only when it's newer than `source.modified`. Changed crews are logged and kept in the file's `changes` list; a game that has kicked off never changes crew. The latest fetch's problems (fewer games than scheduled, with "kept from earlier fetch"; overrides no longer needed) are kept in `warnings`; `update_data.py` copies `warnings` and `changes` into `run_status.json` while the week has games to play. Marks beside names ("Alex Moore ⇅", `*`, "(sub)") are removed before matching |
| Manual overrides | Corrections to assignments | `data/assignments_overrides.csv` |
| ESPN site API (unofficial) | Live box scores and play text during games | Gameday Worker only |

Crew chief for a played game comes from, in order: the officials feed, then
the schedule's `referee` column, then the saved Football Zebras assignment.
Names are normalized with `NAME_FIXES` in `update_data.py` (for example
"Ronald Torbert" becomes "Ron Torbert"). For 2026 regular-season games through
Week 7: 16 from the officials feed, 49 from the schedule, 42 from assignments.

## Raw capture (#88)

Every run saves what it pulled to the private R2 bucket `nflobs-raw`
(`scripts/raw_capture.py`), so any past run can be rebuilt from those files
alone (`scripts/rebuild_from_raw.py`, or the manual "R2 rebuild check" workflow).

- **What:** nflverse play-by-play (each season), schedules, officials and teams
  as zstd Parquet (the polars frame the pipeline used, before `.to_pandas()`);
  the Football Zebras feed and assignments post as the exact bytes received,
  gzip-compressed. Layout and sources: `docs/DATA_SOURCES.md` section 11.
- **Append-only:** conditional writes (`If-None-Match: *`); nothing under `raw/`
  is overwritten or deleted. A file identical to its latest capture (sha256)
  isn't stored again; the run's manifest still lists it, pointing to the existing
  object. Each run writes one manifest (`raw/_runs/`): every input with its key
  and sha256, the commit the run started from, the event, start times, each
  step's arguments, and library versions. `fetch_assignments.py` passes its
  captures to `update_data.py` through a file in `$RUNNER_TEMP`.
- **Never stops the update:** no `R2_*` variables on a local run = off. Missing
  variables in GitHub Actions, or any R2 problem = `failed`: a warning, an entry
  in `run_status.json` `warnings` and `rawCapture`, and no more R2 calls in that
  process (timeouts 5 s connect / 30 s read, 3 attempts, 120 s budget). The run's
  result doesn't change, unless capture has been failing for **more than 24
  hours** (from `rawCapture.lastSuccess`, or `failingSince` if it never worked):
  then `ok: false`, exit 3, and the run goes red after deploying.
- **Size:** a full first copy is about 148 MB (12 seasons; nflverse's own files
  are 232 MB). With unchanged files skipped, about 1.6 GB in the first year
  against R2's 10 GB free tier.
- **Rebuild:** downloads a run's inputs (sha256 checked), checks out its start
  commit in a worktree, runs both scripts with the clock fixed to the run's start,
  the network blocked and nflreadpy reading the stored files, then compares
  `frontend/data/` and `reports/miner/` with the run's data commit. Timestamp
  fields must agree within 20 minutes; `rawCapture` and `source_stamp.json` are
  ignored.
- **Test hooks** (ignored in GitHub Actions): `NFLOBS_FAIL=raw_capture`,
  `NFLOBS_RAW_STORE_DIR=<folder>` (a local folder in place of the bucket).

### PR compare (#235)

The before/after compare for an open pull request runs in GitHub Actions
(`pr-compare.yml`), from the inputs of a past "Update NFL Data" run, so the
laptop compare isn't needed. Only its download step has the R2 secrets, and it
runs main's code; the PR's code runs only in the "after" rebuild. Click path:

1. Find the run id: GitHub repo → **Actions** → **Update NFL Data** (left list)
   → open **the newest** green run that wasn't skipped (its "Run data update
   (full rebuild)" step took more than a few seconds) → the run id is the number
   at the end of the URL (`…/actions/runs/<run id>`). An older run stops red if
   a later run changed the data.
2. **Actions** → **PR compare** (left list) → **Run workflow** → branch `main` →
   `pr`: the pull request number → `run_id`: the number from 1 → **Run workflow**.
3. Open the run → **Summary**: the before result, the after list, run time and
   peak memory. The "after" data is under **Artifacts** at the bottom (kept 7 days).

## Pipeline scripts

`update_data.py` loads the data once, then calls each module with it. Current
season only by default; `--full` rebuilds 2015 to now (CI always uses
`--full`).

**Seasons** (#80): play-by-play and officials load 2015 up to nflverse's current
season (`nfl.get_current_season()`, which turns over the Thursday after Labor
Day; nflverse refuses later seasons). Schedules load up to the calendar year, so
next season's games appear as soon as nflverse publishes them (Week 1 previews
before opening night). The `seasonsRange` label follows the current season.

**One season rule** (#84): `scripts/seasons.py` (standard library only) holds the
same rule for code that runs without nflreadpy. `nflverse_current_season()`
matches `nfl.get_current_season()`; `schedule_seasons()` is the current season
plus the calendar year when later. Users:
- **Workflow gate** watches `play_by_play_<current season>.parquet`. A game-day
  run that would skip also checks the Football Zebras posts of the two latest
  assignment files and goes ahead if one was modified after its saved time
  (#142). Two gated crew-check runs (Saturday 15:00 UTC, Sunday 12:00 UTC) use
  the same rule, so Friday and Saturday crew swaps reach the site before Sunday.
  The Saturday game-day windows (#160) and the Wednesday, Thanksgiving-afternoon
  and Friday windows (#217) use the same gate. A game-day run that would still
  skip also checks the schedule (#224, `kickoffs.py`): it reads the `schedules`
  release's `games.csv` and compares it with the committed `kickoffs.json`, and
  goes ahead if a game kicking off from 12 hours ago to 36 hours ahead
  (`GATE_AHEAD`) isn't listed (a new game or a newly set playoff time), a listed
  game left the schedule (only counted when the schedule has rows for its
  season), or a listed game's kickoff moved or is now missing. A game further
  ahead that isn't listed, or a listed game that only left the window, is not a
  change. The check is skipped while `games.csv` and `games.parquet` were
  uploaded more than 10 minutes apart; a failed check (release, CSV or
  `kickoffs.json` unreadable) never counts as a change.
- **`fetch_assignments.py`** picks the next upcoming regular-season games across
  `schedule_seasons()` (January: Week 18 of the season in progress; August: next
  season's Week 1 once its schedule is out). Playoff games are never fetched.
  `--season` overrides; `--week` alone uses the season the default would pick.
- **`social/generate.py`** defaults `--season` to the current season.
`update_data.py` keeps calling `nfl.get_current_season()` directly.

**Failures** (#80):
- **Data loading** (schedules, officials, any season of play-by-play, including a
  required season with no rows) stops the run with exit 1 before anything is
  written.
- **Modules** each run even if an earlier one failed; `scorecard` and `history`
  are skipped if `previews` fails. Failures and skips are printed in an
  end-of-run summary (also on the Actions run page) and give exit 3.
- **Warnings** (exit 0): an unreadable published assignment file, and next
  season's schedule not published yet.
- **`frontend/data/run_status.json`**, written last and committed with the data:
  `runAt`, `ok`, per module `status` (`ok`, `failed`, `skipped`), short `error`
  or `reason`, `outputs`, and `lastSuccess` (carried forward from the previous
  file), plus `warnings`. For V2.0a step 9 (freshness).
- **`save_json()`** writes a temp file and renames it into place, so a failed
  write leaves the old file. Multi-file modules can still leave a mix of old and
  new files if they fail partway (#81).
- **Testing:** `NFLOBS_FAIL=<name>[,<name>]` forces a named step to fail
  (modules, `wp_tables`, `load_pbp`, `load_schedules`, `load_officials`,
  `save_json:<file>`). It is ignored, with a warning, when `GITHUB_ACTIONS` is
  set.

| Script | Writes (under `frontend/data/`) | What |
|---|---|---|
| `update_data.py` | `stats.json`, `trends.json`, `season_comparison.json`, `referees.json`, `referee/<slug>.json`, `wp_tables.json` | Core: league totals, trends by season/quarter/type, home vs away, crew chief summaries and profiles, win-probability tables for the Worker. (`insights.json` and the home Key Findings cards were removed in #158.) |
| `scoreboard.py` | `scoreboard.json` | League running totals by timeframe, week-by-week log |
| `type_trends.py` | `type_trends.json` | Per-game rate of each penalty type by season, this season vs three comparisons |
| `flag_impact.py` | `flag_impact.json` | "What Flags Cost": expected points and drive effect of each accepted flag |
| `stat_miner.py` | `reports/miner/` (tracked) | Weekly ranked list of unusual stats with a false-discovery filter |
| `crew_styles.py` | `crew_styles.json` | Each active crew's calling fingerprint, season-adjusted and shrunk toward league |
| `team_pages.py` | `teams/index.json`, `teams/<ABBR>.json` | Team profiles: this season vs last vs all prior, ranks, types, players, crews |
| `previews.py` | `previews/<season>-week-NN.json`, `previews/latest.json` | Projected flags per game (model estimate; negative binomial ranges), **only for games with a crew chief assigned (#157)**. One week, picked by `weeks.py` `assignments_week()`: the current week while it has crewed games to finish, else the next week once a crew is posted. `latest.json` has the `state` (`assignments`, `before-crews-post`, `season-over`), `crewsChangedAt`, and last week's results when no week is shown (then `weeks` is empty and `file` is null) |
| `scorecard.py` | `scorecard/live/`, `scorecard/backtest/`, `scorecard/public.json` | Freezes projections at kickoff, backtests, grades them. Saves only projections shown with a crew chief (`shownWithCrew`); a game that loses its crew chief before kickoff loses its record (#157) |
| `history.py` | `history/index.json`, `history/games/`, `history/snapshots/` | Permanent week-by-week ledger with a corrections log |
| `kickoffs.py` | `kickoffs.json` | Kickoff times (UTC) for the menu's live dot (#161): every game type (REG, WC, DIV, CON, SB) kicking off from 12 hours before the run to 8 days after; a game with no time yet is left out until nflverse lists it. No per-run timestamp, so the file changes only when a game enters or leaves the window or its time changes. A row whose date or time is present but unreadable (not a string, or a string that won't parse) is left out with a printed warning naming the game (`kickoffs: <game_id> skipped, gameday/gametime unreadable (...)`; only rows that could be in the window, at most 5 named, then a count; never in `run_status.json`); a missing time stays silent (#224). Also holds the gate's schedule check (#224): `GATE_AHEAD` (36 hours), `schedule_changes()`, `fetch_schedule_rows()`, `schedule_files_in_step()`; standard library only. Runs last, after `history` |
| `fetch_assignments.py` | `assignments/<season>-week-NN.json` | Football Zebras crew assignments (run before `update_data.py`). `crewsChangedAt` moves only when a game's crew chief is added, changed or removed (#157) |
| `build_static.py` | `frontend/crew/`, `team/`, `assignments/`, `trends/`, `guide/`, `dataset/`, `sitemap.xml`, `llms.txt`, `data/exports/*.csv` | Pre-rendered HTML for search engines and AI crawlers; deploy-time only, gitignored. **Full pages (#166):** a page given `blocks` also shows those home-page blocks, copied by element id from the committed `index.html` (`git show HEAD:`, never the summary fill), fully interactive: it loads the chart library (same pinned tag as the home page), the pop-up shells and `app.js`. `/crew/` shows the Crew Chiefs cards and the All Crew Chiefs table above its written tables; `/team/` (#168) shows its ranking table, then the division picker and team cards (with the comparison toggle and team pop-out) under "NFL Team Penalties by Division {season}"; `/trends/` (#169) shows all 8 Penalty Trends blocks (season, rising, week, quarter, type and crew chief charts, What Flags Cost, crew chief styles), full width, above its written text, whose first table is "NFL Penalties Per Game by Season, {start}–{season}: Table". `/assignments/` (#157) is built in every state, with its words in `scripts/assignments_text.py` and a WebPage `dateModified` from `crewsChangedAt` |
| `weeks.py`, `jsonsafe.py`, `ranks.py` | — | Helpers: completed-week logic; NaN-safe JSON writing; the one rank rule (`shared_rank()`: unrounded value, ties share the higher rank and are flagged `tied`; used by `team_pages.py`, `previews.py` and `flag_impact.py`, #123) |
| `scorecard_report.py` | `reports/scorecard-YYYY-MM-DD.md` (local, untracked) | Internal projection-error report |
| `social/generate.py`, `captions.py`, `colors.py` | `social/output/` (untracked), `social/snapshots/` (tracked) | Weekly social post images and captions; run by hand |
| `make_baseline.py` (W1) | `docs/architecture/baseline-*.json` | Snapshot of published numbers |
| `check.py` (W1) | — | All checks CI runs |

## Site

| Path | What |
|---|---|
| `frontend/index.html`, `js/app.js` (~3,900 lines), `css/styles.css` | The main single-page app; reads `data/*.json` with `fetch`. A crew chief's `referee/<slug>.json` loads only when its pop-out opens; the cards' "Most common" comes from `referees.json` → `top_penalty_type` (#148) |
| `frontend/js/livestrip.js` | Live strip on the home page |
| `frontend/gameday/index.html`, `js/gameday.js`, `css/gameday.css` | Live Gameday page; reads the Worker |
| `frontend/css/static.css` | Styles for the pre-rendered static pages |
| `scripts/site_nav.py`, `scripts/sync_nav.py` | **One site menu (#153), hub model:** `NAV` is Home, Live Games (`/gameday/`), Assignments & Projections (`/#previews`), Crew Chiefs (`/#referees`), Penalty Trends (`/#trends`), Team Penalty Stats (`/#teams`) (order and names since #191), Guide, Data (`/dataset/`). **Home sections follow the menu (#158):** NFL Penalties Per Game in <season> (`#season`), NFL Referee Assignments (`#previews`), NFL Referee Stats with the All Crew Chiefs table inside (`#referees`, table `#data`), NFL Penalty Trends (`#trends`), NFL Team Penalty Stats (`#teams`). Headings are what people search for, computed from the data; no "NN /" kickers. Buttons use the menu names ("See all Crew Chiefs →"). Full pages' H1s: "NFL Referee Stats <season>", "NFL Team Penalty Stats <season>", "NFL Penalty Trends <season>", "NFL Referee Assignments: Week N, <season>", "Live NFL Penalty Tracker", "NFL Penalty Data: CSV Downloads"; page titles follow them. A topic with a home section goes to that section from every page (it scrolls on Home); its full page is reached from the section's "See all →" (Teams → `/team/`, Assignments & Projections → `/assignments/`, Trends → `/trends/`, Crew Chiefs, with its All Crew Chiefs table, → `/crew/`). The current page is marked `aria-current="page"`, a topic's own pages mark its item `aria-current="true"`, and on Home the section you're scrolled to is highlighted. `build_static.py` puts the menu on every pre-rendered page; `sync_nav.py` writes it into `index.html` and `gameday/index.html` between `<!-- nav:start -->` and `<!-- nav:end -->`; `check.py` "Menus match" fails if they drift. **Live dot:** at deploy, `build_static.py` writes this week's kickoffs (UTC, from `kickoffs.json` (#161): every game type, playoffs included, from 12 hours back to 8 days ahead; the preview files only if `kickoffs.json` is missing or unreadable) into every page's menu (`data-kickoffs`; empty in the committed pages and ignored by "Menus match"); the inline menu script shows a pulsing dot on Live Games from kickoff to 4 hours after (steady with reduced motion; screen readers hear "games in progress"), and the same dot on the ☰ button up to 1240px (its label: "Menu, games in progress"), with no request. The list is refreshed by every run that deploys, so a newly set playoff time or a flexed kickoff reaches the menu on the next deploying run. Crew chief and team pop-ups have "Full profile →" to `/crew/<slug>/` and `/team/<abbr>/` |
| `scripts/site_analytics.py`, `frontend/js/track.js` | **One analytics snippet (#165, #179)** in every page's `<head>`: Cloudflare Web Analytics beacon (page views, D18; on every page since #179, home page only before) and PostHog US (D21), pinned `posthog-js` `array.no-external.js` with an integrity hash. `track.js` sets PostHog up cookieless (`persistence: 'memory'`), page views plus named events only, no session replay or autocapture, Do Not Track respected; nothing is sent from localhost. Every event goes through `track(name, props)`; names and properties in `docs/ANALYTICS.md` (a test checks them). Written into the pre-built pages by `build_static.py` and into the two hand-written pages by `sync_nav.py`; "Menus match" checks it. Privacy text: drafted in `docs/ANALYTICS.md`, not on the site yet |
| `scripts/full_pages.py` | **Full pages are supersets of their home sections (#166):** `FULL_PAGES` lists each "See all →" page, its home section, the blocks it shows (in visitor-intent order) and the header explainers it adds. `check.py` "Full pages" fails if a done page leaves out any id, chart or explainer of its section, or a "See all →" link goes to a page not listed. Done: `/crew/` (#166), `/team/` (#168), `/trends/` (#169). Pending: `/assignments/` (#167) |
| `frontend/.htaccess` | HostGator (Apache): HTTPS, one canonical address, security headers (the security policy allows PostHog's `us.i.posthog.com` and `us-assets.i.posthog.com` for connections), caching |
| `frontend/robots.txt`, `site.webmanifest`, icons, `og-image.png` | Site metadata |

## Gameday Worker (`worker/gameday/`)

Cloudflare Worker `nflobs-gameday` serving `GET /live`: ESPN scoreboard and
game summaries, parsed into flags per team (`parse.js`), cached about 15
seconds, combined with the site's `data/previews/latest.json` and
`data/wp_tables.json`. Deployed by pasting `worker.bundle.js` (made by
`node bundle.mjs`) into the Cloudflare dashboard, or with Wrangler. Not deployed
by GitHub Actions. Free plan: 100,000 requests a day. `bundle.mjs` reads the
sources with Windows line endings turned into Unix ones and writes the bundle
with LF only, so it gives the same bytes on Windows and Linux
(`tests/test_gameday_bundle.py`).

Earlier weeks (#204): `GET /live?week=N[&season=YYYY]` returns the same response
for regular-season week N of the **current season only** (ESPN's
`scoreboard?seasontype=2&week=N&dates=YYYY`; the season defaults to the current
one: the UTC year from March on, the year before in January and February). Week
1 to 18 only; any other week, any other season, or `season` without `week`
returns 400 with a JSON `error`. Week requests have their own cache key
(`/live?week=N&season=YYYY`) and are cached an hour (15 seconds while a game in
the week is live), so they never change plain `/live`. Previews come from that
week's entry in `previews/latest.json` → `weeks[]` (same season only), else none.
Preview keys use `parse.js` `norm()` through `previewKey()`, the worker's one
team-code map. The request rules live in `parse.js` `liveRequest()`
(`tests/test_gameday_worker.py`). `test-local.mjs <espnEventId>` fetches that
game's summary directly, so any past game can be checked.

How flags are read (`parse.js` `playPenalties()`, #207): team and player always
come from the play text ("PENALTY on <TEAM>-<Player>"). When the play has ESPN's
`penalty` object (one per play, no team), type and status come from it; yards
come from the text's yard figure (it matches the box score; the object's yards
can be a yard off) and from the object only for a foul the text gives no yard
figure for (such as "Kickoff Out of Bounds, placed at …"). An object of type
"Offsetting" names no foul, so the text's offsetting flags stand. A flag whose
team neither the text nor the object names isn't made (the box score still
counts it). After a replay review the text holds both rulings; only the part
after the last "REVERSED" counts. ESPN's play-text codes `ARZ`, `BLT`, `CLV` and
`HST` map to `ARI`, `BAL`, `CLE` and `HOU`. Tests: `tests/test_gameday_parse.py`
on `tests/fixtures/gameday_plays.json` (cut-down text, R57).

### Gameday archive (#193, #203, #204)

The worker keeps nothing, so the data workflow saves each week once it's over
(`scripts/gameday_archive.py`, step "Save gameday archive", after the data update
and before the commit; `continue-on-error`). A scheduled run fetches plain `/live`
once; when every
game of that week is final (state `post`, none postponed or canceled), the games
match the nflverse schedule's regular-season games for that season and week
(teams and Eastern date), and `frontend/data/gameday/<season>-week-NN.json`
doesn't exist yet, it writes:

- the full `/live` response to R2, `nflobs-raw/espn/gameday/<season>/week-NN.json`,
  conditional write (never overwritten; if it already exists, the published file
  is built from the stored copy);
- then our own summary to `frontend/data/gameday/<season>-week-NN.json`, committed
  with the data (M101). About 33 KB a week.

Nothing is written if R2 fails, so the next run retries. A manual run
(`workflow_dispatch` input `week`, 1 to 18; anything else exits 1 before any
fetch) reads `/live?week=N`, so it saves a week by hand also after `/live` has
moved on (once the worker with `?week=` is pasted into Cloudflare), with a
postponed game marked `postponed`. If `/live` already shows the next week, not
started, before the last one was saved, a scheduled run logs a warning
(`Week NN missed`) and then recovers it: it reads `/live?week=NN&season=YYYY` and
saves it by the scheduled rules (every game final; a postponed game is not saved
and the log asks for a manual run). A missed week found after the current week
has started needs a manual run. Guard: a `?week=` response is saved only if its
`week` (and `season`, when one was asked for) is the one asked for; otherwise
nothing is written and the run warns
`/live?week=N… returned Week M, not Week N; nothing saved (the worker with ?week= may not be deployed yet)`.
The schedule match stays as a second guard. Log line when saved:
`Gameday archive: Week NN saved`. Tests: `tests/test_gameday_archive.py`.

Playoffs (#203): when `/live` has `seasonType` 3, each round is saved once as
`<season>-wildcard.json`, `-divisional`, `-conference` or `-superbowl` (same names
in R2). The round comes from the nflverse schedule, not ESPN's week number, which
changes between seasons. Pro Bowl games are never saved, and a manual run doesn't
save playoff rounds. If Week 18 was missed, a scheduled run recovers it before
the Wild Card games start; a missed playoff round only logs a warning.
`seasonType` is ESPN's `season.type` (2 = regular season, 3 = postseason), sent
by the worker since #203. A feed without it (a worker deployed before #203) logs
"postseason not supported yet" in the playoffs, and nothing is saved.

## Workflows

| Workflow | Runs | Does |
|---|---|---|
| `update-data.yml` | Tuesday 06:00 UTC weekly; Tuesday and Wednesday for assignments; hourly during game windows (Thursday night, Saturday 18:00 to Sunday 09:00 UTC for Saturday games (#160), Sunday, Sunday night, Monday night, and Wednesday night (Thursday 00:00 to 09:00 UTC), Thanksgiving afternoon (Thursday 18:00 to Friday 02:00 UTC) and Friday (Friday 18:00 to Saturday 09:00 UTC) for midweek and holiday games (#217)); Saturday 15:00 and Sunday 12:00 UTC crew checks (#142); every push to `main` (except data-only changes); manual | Game-day and crew-check runs skip unless nflverse play-by-play for the current season (#84) changed (checks `source_stamp.json`) or a Football Zebras post in the two latest assignment files was modified after its saved time (#142); they also skip while that season's file isn't published yet (opening week), while weekly, manual and push runs go ahead and stop red at data loading if it's still missing. If the nflverse check itself fails, every run continues; a failed Football Zebras check never counts as a change. Then: install, fetch assignments (allowed to fail: `continue-on-error`, so its exit 2 shows on the step without skipping anything), `update_data.py --full` (exit 3, module failures, still publishes; exit 1 stops the run), save the gameday archive once the week is final (#193, allowed to fail; manual input `week`), commit `frontend/data/` and `reports/miner/` to `main` as `github-actions[bot]`, build static pages, cache-bust CSS/JS URLs, FTPS deploy to HostGator, then "Fail if any module failed" turns the run red if `run_status.json` says `ok: false` |
| `checks.yml` (W1) | Every pull request; manual | Installs the check tools and the runtime lock file (the tests import the pipeline, #89), then `python scripts/check.py`: Ruff, compile, JSON, Worker JS, no hard-coded years, menus, full pages, the agent-guard tests (`.claude/hooks/tests/cases.tsv` against `agent-guard.mjs`, run in a throwaway git repo on the branch each case names with `#@ branch=`, #219), and pytest. Job name `checks` |
| `r2-access-check.yml` (#88) | Manual only | Proves the R2 token can write `nflobs-raw`, can't overwrite an object, and can't list or write `drsplus-tiles`; always deletes its `_checks/` test object |
| `r2-rebuild-check.yml` (#88) | Manual only (input: a run id) | Rebuilds that "Update NFL Data" run's data from its raw files alone and compares it with what the run committed |
| `pr-compare.yml` (#235) | Manual only, from `main` (inputs: `pr`, an open PR from this repo; `run_id`, an "Update NFL Data" run) | Before/after compare of an open PR from that run's raw inputs. `contents: read`, `pull-requests: read`; one job, 15-minute limit. **Guard** (the only step with `GH_TOKEN`, no checkout): stops red unless dispatched from `main`, the PR is open, mergeable, has a merge ref and isn't from a fork. **Checkout** of main only (`fetch-depth: 1`, no token kept). **Download** (the only step with the `R2_*` secrets; main's code, checked against the live `origin/main`; the PR isn't fetched yet): `rebuild_from_raw.py --download-only` to `$RUNNER_TEMP/store`, then a credential check that stops red if any credential or config file (`~/.aws`, `~/.boto`, a workspace `.env`, a token in `.git/config`) or any R2 value in a file under `$HOME`, `$RUNNER_TEMP` or `$GITHUB_WORKSPACE` is found (file names only). **Fetch** main's history and the PR's head and merge refs; stops red if the merge commit isn't built on main or the run's committed data isn't main's current data. **Before** (main's code, no secrets): must compare clean against the run's committed data. **After** (the PR's merge commit, no secrets, network blocked): every changed path. Both repeat the credential-file check. **Upload** the after `frontend/data` and `reports/miner` (derived data only, 7 days). **Job summary:** commits, results, the after list, run time per step and peak memory |
| `analytics-export.yml` (#164) | Monday 10:00 UTC weekly; manual (inputs: `from`, `to`, `probe`) | `scripts/analytics_export.py`: Cloudflare Web Analytics (GraphQL `rumPageloadEventsAdaptiveGroups`, the site tag, bots excluded with `bot = 0`) to private R2, one gzip JSON per finished UTC day in `nflobs-raw/internal/analytics/cloudflare-web/<YYYY-MM-DD>.json.gz`, grouped by page path, referrer host and country. Weekly = the last 8 days; already-stored days are skipped; writes are conditional (never overwritten); today and days with no data aren't stored; a day over the API's row limit isn't stored and turns the run red. `probe` writes nothing. `contents: read`, no commit |
| Dependabot | Weekly | Pip updates in `scripts/`, GitHub Actions updates |

Actions are pinned to commit SHAs. The data bot pushes directly to `main`
with the workflow's `GITHUB_TOKEN`, which can't be a ruleset bypass actor. So
the W1 ruleset only restricts deletions and blocks force pushes (plan section
28 step 5). Requiring pull requests and the `checks` job needs a GitHub App
for the bot to push as; tracked in #78.

## Secrets (names only)

| Name | Where | Used by |
|---|---|---|
| `FTP_SERVER`, `FTP_USERNAME`, `FTP_PASSWORD`, `FTP_SERVER_DIR` | GitHub Actions secrets | Deploy step |
| `GITHUB_TOKEN` | Provided by Actions | nflverse release check, data commit |
| `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT` | GitHub Actions secrets only (not in a local `.env`, so capture is off on the laptop). Token scoped to `nflobs-raw` | Raw capture (fetch and update steps), the two R2 check workflows (#88), the PR compare's download step only (#235) |
| `CF_ANALYTICS_TOKEN`, `CF_ACCOUNT_ID` | GitHub Actions secrets. Token: Account Analytics Read only | Analytics export (#164); it also uses the `R2_*` secrets. The site tag isn't secret and is set in the workflow |
| `ODDS_API_KEY`, `SENTRY_DSN`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `ANTHROPIC_API_KEY` | Not yet created | Later stages (see `.env.example`) |

## Dependencies

- Runtime: `nflreadpy`, `pandas`, `numpy`, `pyarrow`, `requests`,
  `beautifulsoup4`, `boto3` (raw capture to R2, #88; about 16.6 MB more to
  download, mostly `botocore`).
  - `scripts/requirements.in` lists them with allowed ranges (edit this one).
  - `scripts/requirements.txt` is the lock file: exact versions of all 30
    packages, generated from `requirements.in` with
    `uv pip compile --universal` (#92). CI and the laptop both install from it.
    `tzdata` and `colorama` carry Windows-only markers, so Linux skips them.
  - Dependabot (`uv` ecosystem) proposes updates to the lock weekly; `boto3`,
    `botocore` and `s3transfer` come as one grouped PR.
  - The lock's Python floor is 3.11.9 (`--python-version 3.11.9`) because
    that's the oldest Python we run (the laptop; Actions has 3.11.17). If the
    laptop's Python is ever upgraded, raise the floor to match in a separate
    step.
- Checks (`scripts/requirements-dev.txt`, exact): `ruff`, `pre-commit`, `uv`
  (generates the lock file), `pytest` (#89).
- Tests (`tests/`, #89): the season rule, week selection, the workflow's
  game-day gate and final step (run from the text of `update-data.yml`), raw
  capture against a local folder standing in for R2, the 24-hour rule, and the
  rebuild comparison, and the analytics export (#164) against a stubbed API.
  The PR compare (#235): `--download-only` against a local store (bucket
  layout, sha256, no R2 value in any written file, the endpoint hidden in
  errors), and `pr-compare.yml` itself (where secrets and `GH_TOKEN` appear,
  checkout, fetch order, the guard, the credential check and the job summary,
  run from the workflow's text with stub commands).
  `tests/conftest.py` blocks every connection off the machine and clears
  GitHub Actions, R2, `CF_*` and `NFLOBS_*` variables for each test.
  Not covered: the full-pipeline capture and rebuild runs from #88 (they
  download from nflverse and take minutes; run by hand).
- Python 3.11 (laptop and Actions). Node LTS for the Worker scripts and checks.
- Social images need Playwright with Chromium, installed by hand (see
  `social/README.md`); not in either requirements file.

## Deploy flow

1. Code merges to `main`, or a scheduled run starts.
2. `update-data.yml` rebuilds the data and commits it to `main`.
3. The same run pre-renders static pages and cache-busts asset URLs (in the
   runner only, never committed).
4. FTPS upload of `frontend/` to HostGator. No staging site.
5. The Worker is deployed separately, by hand.

**Compression (#146):** HostGator gzips HTML, CSS, JavaScript and XML by
default. `frontend/.htaccess` adds JSON, SVG, the web manifest (also given its
`application/manifest+json` type), CSV and plain text. `.htaccess` changes reach
the server only through the deploy; the local server ignores them.

**Caching (#147):** pages and the web manifest are `no-cache` (always checked).
CSS and JS requested with the deploy stamp (`?v=<commit>`, added by the
cache-bust step and `build_static.py`) are cached for a year (`immutable`);
without the stamp they're `no-cache`. Data JSON and CSV exports are reused for
up to 5 minutes (`max-age=300`), then checked (304 when unchanged). `app.js`
uses the browser cache for data on a normal visit and checks the server on a
reload, so the "New results are in" banner's Refresh shows the latest data.
The gameday worker (live strip, `/gameday/`) is another site and isn't affected.
Icons and fonts: 7 days.

## Definitions worth knowing (checked in W1)

- **Flag** = a play nflverse marks `penalty == 1`, counted once per play. In
  2026 regular season, 27 such plays also carry a second, declined flag; it is
  not counted again. Plays where every foul offsets have `penalty == 0` and
  are not flags; a play with offsetting fouls plus one separately enforced foul
  is one flag (checked in #122; see `docs/METRICS.md` Terms).
- **League flags per game by season** (`trends.json`) includes playoff games;
  its game count is games with at least one flag. In every season since 2015
  that equals all played games, so the rate is unaffected.
- **Current-season numbers** (`season_comparison.json`, team pages, crew
  pages) are regular season only.

## Recompute check (W1)

The baseline was recomputed directly from nflverse play-by-play and schedules
with separate code (not the pipeline's):

| Numbers | Result |
|---|---|
| League flags, games and flags per game, each season 2015–2026 | All 12 seasons match exactly |
| 2026 regular-season league total (1,570 flags, 107 games, 14.67 per game) | Match |
| 2026 team flags, games, per-game rate and rank (32 teams) | All 32 match |
| 2026 crew chief flags and games (17 active) | All 17 match once the officials-feed name fix is applied (Ron Torbert's Week 1 game is listed as "Ronald Torbert") |

## Known gaps

1. **~~Module failures don't fail the run.~~** Fixed in #80: a failed module
   turns the run red and is recorded in `run_status.json`; data-loading failures
   stop the run before anything is written. **~~Multi-file modules can leave a
   mix of old and new files.~~** Fixed in #81: `team_pages`, `previews`,
   `stat_miner`, `scorecard` and `history` build every file in memory
   (`PendingWrites` in `scripts/jsonsafe.py`) and write them only at the end,
   each through `atomic_write()` (temp file, then rename, UTF-8). `save_json()`
   and `wp_tables.json` use `atomic_write()` too. The scorecard writes in two
   batches: `live/` freezes as soon as freezing is done (they can't be made again
   once a game kicks off), then `backtest/` and `public.json` together (derived,
   rebuilt every run). Test hooks: `NFLOBS_FAIL=<module>:mid`,
   `scorecard:after-freeze` and `atomic:<file>` (ignored in GitHub Actions).
   Known limit: a failure during the final write loop itself (for example, disk
   full) could still leave a mix; the run is red and `run_status.json` names
   the module.
2. **No tests of the numbers.** Before W1 there were no automated checks at all;
   `check.py` now covers lint, syntax and JSON validity, not correctness.
3. **Two definitions of "season"** sit side by side: league trends include
   playoffs, current-season pages don't.
4. **~~Plays with an offsetting-penalty description are counted as flags.~~**
   Checked in #122 (2026-11-30, through 2026 Week 12): the premise was wrong,
   counting was already correct. Plays where every foul offsets have
   `penalty == 0` and are not counted. The 11 plays with `penalty == 1` that
   mention offsetting (2017: 6, 2020: 1, 2021: 1, 2023: 2, 2025: 1, 2026: 0)
   each have one separately enforced foul, counted once. No number changed.
5. **Wording:** the Referee Variance insight in `update_data.py` says "most
   lenient and strictest crews", against rule 5 in `CLAUDE.md` (#76).
6. **Worker deploys by hand** and has no checks beyond syntax; the ESPN API is
   unofficial.
7. **No staging site**: every merge to `main` deploys to production.
8. **Windows: redirected output crashes on emoji.** Running
   `update_data.py > log.txt` on Windows fails with `UnicodeEncodeError` at the
   first 🏈. Workaround: set `PYTHONUTF8=1` first. Linux (Actions) is fine.
9. **Two unused calculations kept for their own issues** (marked
   `# noqa: F841  (flagged in #74)`): `d_ly` in `social/captions.py` (#75)
   and `spread` in `update_data.py` (#76).
10. **Formatter not adopted yet**: Ruff format would change about 9,500 lines
    in 18 files; deferred to its own issue.
11. **Dependabot bumps** `ruff` in `requirements-dev.txt` but not the matching
    `rev` in `.pre-commit-config.yaml`; update both together.
12. **`main` doesn't require pull requests or passing checks.** The ruleset
    only restricts deletions and blocks force pushes, because the data bot's
    `GITHUB_TOKEN` can't bypass stricter rules. A merge with a red `checks` job
    is possible until #78 is done.
13. **~~Relocated teams joined under two abbreviations.~~** Fixed in #105:
    play-by-play uses today's abbreviations for every season, schedules the
    ones of the time (STL, SD, OAK). `scripts/teams.py` `normalize_teams()` maps
    the schedule to today's (STL→LA, SD→LAC, OAK→LV) where it's loaded
    (`update_data.py` `load_all_data()`, `scorecard_report.py`,
    `social/generate.py`); raw capture keeps the schedule as received. Game ids
    keep their original form.
