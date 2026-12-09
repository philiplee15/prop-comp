# Prop Comp

NBA player prop lines for the 2026-27 season, graded against what the player actually did.

The board stores every DraftKings player prop ESPN still publishes: points, rebounds, assists, threes, PRA and the other combos, steals, blocks, double-doubles, triple-doubles, first basket, first field goal, and milestone alternates. Games already played come back with the open number and the last current number. Upcoming games include the full alternate ladder, and that ladder is kept after tip even if the feed later drops it. Today and the next two days are fetched again on each sync. Finished games already stored are not requested again.

## Look at it

- Interactive board: `docs/index.html`
- Static snapshot: `docs/snapshot.html`

The interactive board loads one slate at a time, plus a precomputed season map. That is what keeps it quick as the season gets long.

## Shine picks

The top of the Board answers one question: who is most likely to beat his number tonight. The engine is `propcomp/anchor.py`. It picks the over on the main line, and shows a safer rung under the line and a reach rung over it beside each pick.

A leg is picked when all of these hold:

- **Role.** Top three on his team in that stat among players active tonight, 28+ minutes, 10+ games, and top three in at least half of them.
- **Scoring line.** Points, PRA, points + rebounds, or points + assists.
- **Setup score of +3 or better.** One point for each of: the line is under his last five posted numbers, it moved down half a point or more from the open, he is on the road, the line is under his season average, teammates worth 10 to 40 points a game are out. One point off for each of: the line was raised above his last five numbers, it moved up from the open, it sits well over his average, the lineup is at full strength.
- **Available.** Not tagged questionable or day-to-day.

Qualifying legs are ranked by the estimated chance of going over, a blend in log-odds of the book's price, his season record at that number, and the setup score. Then one per player, two per game, five a night. A hot or cold last five is shown and does not move the pick; it did not move the over rate.

Each pick lists three ways to play it:

- **The line.** The over at the posted number.
- **Safer.** The highest rung under the line that he has cleared in 80% of his games and that still pays 1.08x or more. When there is none, the rung one step down is shown.
- **Reach.** The next rung over the line, when it pays 3.5x or less.

Each game then shows:

- **Game script.** Favorite win chance, chance it stays in single digits, chance it reaches 18 or more.
- **Who leads each team.** Every scorer is treated as a bell curve around his points line (his season average when no line is posted), and the card gives each one's chance of finishing with the team high. A team gets a takeover watch when the usual top scorer is under 50% and a teammate is at 25% or better. The card also shows each player's share of the team's shots, free throws and turnovers, season against last five.
- **Coverage map.** A heat map of the alternate ladder: one row per rotation player, one box per rung, coloured by how often he has cleared that rung this season, with tonight's line outlined in the same column on every row. A line sitting in green is low for him; a line in amber is a coin flip. Tabs switch between points, PRA, P+R, P+A, rebounds, assists and R+A. Tap a name for the setup checks, the full ladder and his profile.

### What the backtest shows

Walk-forward, Nov 7 to Dec 7, 29 graded nights, each night graded on games before it and the last price before tip. Rungs under and over the line start Nov 16, when full ladders were first captured. The record is rebuilt on every export into `docs/data/anchor.json`.

| Group | Landed | Return per leg |
| --- | --- | --- |
| Nightly picks at the line | 76 of 127 (59.8%) | +9.0% |
| Nightly picks, one rung down | 75 of 94 (79.8%) | +14.3% |
| Nightly picks, safer rung | 61 of 71 (85.9%) | +6.2% |
| Nightly picks, reach rung | 46 of 98 (46.9%) | +1.6% |
| Every leg that qualified, at the line | 457 of 846 (54.0%) | +0.5% |
| Every leg that qualified, safer rung | 503 of 586 (85.8%) | +4.8% |
| Overs at setup +4 or +5 | 399 of 703 (56.8%) | about +4% |
| Overs at setup 0 or lower | 770 of 1,733 (44.4%) | about -15% |
| Any alternate rung priced 1.08x to 1.30x, no filter | 7,038 of 8,591 (81.9%) | -3.8% |
| Most likely scorer led his team | 321 of 560 (57.3%) | |

Read it with these limits in mind:

- Main lines are priced well. Across every qualifying leg the over is break-even, not a profit. The gain in the table comes from the nightly top five, which is 127 legs.
- The two halves of the window disagree. Picks at the line went 31 of 58 (53%) in the first half and 45 of 69 (65%) in the second. Expect something between, and closer to the first.
- The checks and the blend were chosen on this same season. The true edge is smaller than the table and may be zero.
- The setup score separates the ends, not the middle: +2 went over 54% of the time and +3 went over 52%. It is most useful for what to avoid. Overs at zero or lower lose badly at every rung.
- Legs on the same night and the same game move together. A night can lose several at once.
- Until Dec 8 a sync that ran after tip-off overwrote that game's alternate ladder. The ladders for 90 games were rebuilt from the stored price history, at the last price captured before tip. For those games the rungs are the ones still moving in the last two captures, which matched 98% of the rungs on ladders that were never lost.
- The lead chances are calibrated: players given 60 to 75% led 64% of the time, and players given 15 to 30% led 19%. Only about one team in ten has a scorer above 75% on a given night. Being the likely leader did not by itself make his over more likely.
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

One workflow, `.github/workflows/sync.yml`, pulls DraftKings lines, grades finished games, rebuilds the site, and pushes it to `main`. It publishes every half hour from 10am to 8pm Pacific and every hour the rest of the day.

GitHub drops most scheduled runs on this repo (one to six of 35 a day fired in early December), so the schedule is only a watchdog. Each run starts the next one itself:

- The `sync` job checks how old the last publish is. If a pull is due it syncs and pushes; otherwise it stops there.
- The `next` job waits 30 minutes on the `sync-timer` environment (a wait timer under Settings > Environments, which uses no runner time), then dispatches the workflow again. It stands down if a newer run already exists, so there is only ever one chain.
- The schedule fires four times an hour when GitHub honors it and restarts the chain if it ever stops.

To sync right now, press Run workflow on the Actions tab, or run `python3 -m propcomp` locally and push. A `repository_dispatch` with `event_type: sync` also starts one (needs a token with `actions:write`). Runs started by hand always pull.

The open page checks for a newer publish when it loads, when you come back to it, and every three minutes, and swaps the new data in without a reload. The Refresh button does the same on demand. The header shows how long ago the board was published and turns amber when today's slate is still open and the publish is older than 90 minutes. Clear Stars also counts how many candidates are still `waiting on line`.
