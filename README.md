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
| Nightly picks, one rung down | 51 of 63 (81.0%) | +17.2% |
| Nightly picks, safer rung | 42 of 47 (89.4%) | +12.0% |
| Nightly picks, reach rung | 28 of 66 (42.4%) | -3.6% |
| Every leg that qualified, at the line | 437 of 809 (54.0%) | +0.6% |
| Every leg that qualified, safer rung | 283 of 334 (84.7%) | +4.1% |
| Overs at setup +4 or +5 | 368 of 648 (56.8%) | about +4% |
| Overs at setup 0 or lower | 725 of 1,642 (44.2%) | about -15% |
| Any alternate rung priced 1.08x to 1.30x, no filter | 3,866 of 4,782 (80.8%) | -5.2% |
| Most likely scorer led his team | 321 of 560 (57.3%) | |

Read it with these limits in mind:

- Main lines are priced well. Across every qualifying leg the over is break-even, not a profit. The gain in the table comes from the nightly top five, which is 127 legs.
- The two halves of the window disagree. Picks at the line went 31 of 58 (53%) in the first half and 45 of 69 (65%) in the second. Expect something between, and closer to the first.
- The checks and the blend were chosen on this same season. The true edge is smaller than the table and may be zero.
- The setup score separates the ends, not the middle: +2 went over 54% of the time and +3 went over 51%. It is most useful for what to avoid. Overs at zero or lower lose badly at every rung.
- Legs on the same night and the same game move together. A night can lose several at once.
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

GitHub Actions pulls DraftKings lines and rebuilds the site on two workflows:

- `sync.yml` — hourly warmup and evening grading, plus every 30 minutes through the research window
- `sync-research.yml` — a second every-30-minute queue for 10:00am–3:30pm Pacific

Two schedules exist because GitHub often delays or skips a single cron. Offset minutes and the sibling workflow raise the odds that lines stay fresh while you research (about 10am–3pm Pacific). A run that finds nothing new does not commit. Finished games already stored are left alone.

You can also start a sync by hand from the Actions tab, or run `python3 -m propcomp` locally before you start. For a belt-and-suspenders external ping, point a cron service at `repository_dispatch` with `event_type: sync` on this repo (needs a PAT with `actions:write`).

The board header turns amber when today's slate is still open and the last publish is older than 90 minutes. Clear Stars also counts how many candidates are still `waiting on line`.
