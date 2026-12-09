# Prop Comp

NBA player prop lines for the 2026-27 season, graded against what the player actually did.

The board stores every DraftKings player prop ESPN still publishes: points, rebounds, assists, threes, PRA and the other combos, steals, blocks, double-doubles, triple-doubles, first basket, first field goal, and milestone alternates. Games already played come back with the open number and the last current number. Upcoming games include the full alternate ladder, and that ladder is kept after tip even if the feed later drops it. Today and the next two days are fetched again on each sync. Finished games already stored are not requested again.

## Look at it

- Interactive board: `docs/index.html`
- Static snapshot: `docs/snapshot.html`

The interactive board loads one slate at a time, plus a precomputed season map. That is what keeps it quick as the season gets long.

## Anchor picks

The top of the Board is the Anchor system (`propcomp/anchor.py`). It looks for the steadiest legs on a slate, not the hottest ones. A leg is picked when all of these hold:

- **Role.** The player is top three on his team in that stat among players active tonight, plays 28+ minutes, has 10+ games, and finished top three in at least half of them.
- **Scoring line.** Points, PRA, points + rebounds, or points + assists. Rebound and assist floors are shown on each game and are not picked.
- **Floor.** The highest alternate rung he has reached in 90% or more of his games this season. The last five games do not move it.
- **Price.** That rung pays between 1.08x and 1.30x.
- **No raised line.** Tonight's main number is not above the average of his last five posted numbers by 0.15 standard deviations or more.
- **Available.** Not tagged questionable or day-to-day.

Qualifying legs are ranked by a blend of the book's price and the season clear rate, then cut to one per player, two per game, five a night.

Each game also shows a script card (favorite win chance, chance it stays in single digits, chance it reaches 18 or more, from the closing spread and this season's games at similar spreads), a scoring-lead card for each team, and every leg with its full ladder.

### What the backtest shows

Walk-forward, Nov 16 to Dec 7, each night graded on games before it and the last price before tip. The record is rebuilt on every export into `docs/data/anchor.json`.

| Group | Landed | Return per leg |
| --- | --- | --- |
| Every alternate rung priced 1.08x to 1.30x | 3,866 of 4,782 (80.8%) | -5.2% |
| Same rung rule, any player | 836 of 979 (85.4%) | -2.5% |
| Every qualifying leg | 311 of 337 (92.3%) | +6.0% |
| Nightly picks, up to five | 76 of 80 (95.0%) | +4.2% |
| Top three all landed | 13 of 16 nights | +6.2% as a three-leg slip |
| Blocked: main line raised | 69 of 84 (82.1%) | -6.4% |

Read it with these limits in mind:

- It is three weeks and 16 graded nights. Full ladders were not captured before Nov 16. Several rules were chosen after looking at this same window, so the true edge is smaller than the table and may be zero.
- Legs on the same night and the same game move together. A night can lose several at once.
- The scoring-lead call names the right top scorer 207 times in 376 (55%). It reaches 80% only when the top line is more than 0.9 standard deviations clear of the second. It is context, not a pick.
- The best legs came from games expected to stay close, not from heavy favorites. Blowouts cost starters minutes.
- Story tags in `data/narratives.json` are labels. They do not change a score.
- Some first-quarter rungs arrive filed under the full-game ladder. The engine drops rungs that break the ladder's price order. The extra-lines chips on the full board still show them.

### Story tags

Add an entry to `data/narratives.json` to tag a player, team, or matchup on a date or date range:

```json
{"player": "Jaylen Brown", "opp": "BOS", "tag": "Revenge game", "note": "Facing his old team."}
```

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
