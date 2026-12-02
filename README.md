# Prop Comp

NBA player prop lines for the 2026-27 season, graded against what the player actually did.

The board stores every DraftKings player prop ESPN still publishes: points, rebounds, assists, threes, PRA and the other combos, steals, blocks, double-doubles, triple-doubles, first basket, first field goal, and milestone alternates. Games already played come back with the open number and the last current number. Upcoming games include the full alternate ladder, and that ladder is kept after tip even if the feed later drops it. Today and the next two days are fetched again on each sync. Finished games already stored are not requested again.

## Look at it

- Interactive board: `docs/index.html`
- Static snapshot: `docs/snapshot.html`

The interactive board loads one slate at a time, plus a precomputed season map. That is what keeps it quick as the season gets long.

## Refresh

From this folder:

```bash
python3 -m propcomp
```

Python 3.11 or newer. No packages to install. The database is `data/propcomp.sqlite`. The site files are rewritten into `docs/`.

A finished game is frozen after its lines and box score are stored. Run the same command tomorrow and it only walks today, tomorrow, and the day after, then freezes anything that has ended.

## How a line is graded

- Totals: actual above the current number is over, below is under, equal is a push.
- Milestones: the player has to reach the posted threshold.
- Double-double and triple-double use points, rebounds, assists, steals, and blocks.
- First basket is the first made field goal of the game. First team field goal, including the Exact market, is the first made field goal for that player's team.
- Quarter milestones are counted from the play-by-play.
- A player who did not play is void.

The two American prices on a total are the two sides of the number. The feed does not say which one is the over, so the board shows both and does not guess.

## Daily update

GitHub Actions pulls DraftKings lines and rebuilds the site on two workflows:

- `sync.yml` — hourly warmup and evening grading, plus every 30 minutes through the research window
- `sync-research.yml` — a second every-30-minute queue for 10:00am–3:30pm Pacific

Two schedules exist because GitHub often delays or skips a single cron. Offset minutes and the sibling workflow raise the odds that lines stay fresh while you research (about 10am–3pm Pacific). A run that finds nothing new does not commit. Finished games already stored are left alone.

You can also start a sync by hand from the Actions tab, or run `python3 -m propcomp` locally before you start. For a belt-and-suspenders external ping, point a cron service at `repository_dispatch` with `event_type: sync` on this repo (needs a PAT with `actions:write`).

The board header turns amber when today's slate is still open and the last publish is older than 90 minutes. Clear Stars also counts how many candidates are still `waiting on line`.
