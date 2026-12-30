# Prop Comp

NBA player prop lines for the 2026-27 season, graded against what the player actually did.

The board stores every DraftKings player prop ESPN still publishes: points, rebounds, assists, threes, PRA and the other combos, steals, blocks, double-doubles, triple-doubles, first basket, first field goal, and milestone alternates. Games already played come back with the open number and the last current number. Upcoming games include the full alternate ladder, and that ladder is kept after tip even if the feed later drops it. Today and the next two days are fetched again on each sync. Finished games already stored are not requested again.

## Look at it

- Interactive board: `docs/index.html`
- Static snapshot: `docs/snapshot.html`

The interactive board loads one slate at a time, plus a precomputed season map. That is what keeps it quick as the season gets long.

## Shine picks

The top of the Board answers one question: who on the side expected to win is most likely to produce tonight. The engine is `propcomp/anchor.py`. Picks are ranked from predictive edge alone; posted sportsbook lines are juice (cushion, safer/reach) after the fact — Shine does not wait on lines and does not rank by book price.

A leg is picked when all of these hold:

- **Role.** Top three on his team in that stat among players active tonight, 28+ minutes, 10+ games, and top three in at least half of them.
- **Scoring market.** Points, PRA, points + rebounds, or points + assists.
- **Favored side and ball equity.** On a spread of 3 or more, the player must be on the favorite with at least a 22% chance to lead that team in scoring (the lead or the clear support). On a coin flip either side needs 30%. Underdogs are skipped. A clear favorite lead (50%+) can clear the pool at edge +3.
- **Predictive edge of +4 or better** (or +3 for that clear favorite lead). Weighted signals: teammate vacancy, soft/tough matchup by position, pace, locked minutes, usage, return/comeback nights, usage soak when a star returns, high vs grind totals, fragile thin favorites after blowouts/rematches, opponent absences (only when the matchup is not already tough), and H2H production. Full lineup and tough matchups subtract. Road/home and “line looks soft” checks are not part of the edge score. Fragile favorites never get the +3 clear-lead shortcut.
- **Available.** Not tagged questionable or day-to-day.

Qualifying legs are ranked by season clear rate at the mark (posted line when present, otherwise a median-based mark), plus edge and lead share on the favorite. Book price never enters the ranking. Then one per player, two per game, five a night. A hot or cold last five is shown and does not move the pick.

When a line is posted, each pick also lists juice and three ways to play it:

- **The line.** The over at the posted number (with cushion badges when the median sits well above it, or when it moved down from the open).
- **Safer.** The highest rung under the line that he has cleared in 80% of his games and that still pays 1.08x or more. When there is none, the rung one step down is shown.
- **Reach.** The next rung over the line, when it pays 3.5x or less.

Each game then shows:

- **Game script.** Favorite win chance, chance it stays in single digits, chance it reaches 18 or more.
- **Who leads each team.** Every scorer is treated as a bell curve around his points line (his season average when no line is posted), and the card gives each one's chance of finishing with the team high. A team gets a takeover watch when the usual top scorer is under 50% and a teammate is at 25% or better. The card also shows each player's share of the team's shots, free throws and turnovers, season against last five.
- **Coverage map.** A heat map of the alternate ladder: one row per rotation player, one box per rung, coloured by how often he has cleared that rung this season, with tonight's line outlined in the same column on every row. A line sitting in green is low for him; a line in amber is a coin flip. Tabs switch between points, PRA, P+R, P+A, rebounds, assists and R+A. Tap a name for the setup checks, the full ladder and his profile.
- **Research card.** Each game also carries the manual stack plus current-season opportunity checks: shot volume versus conversion, three-point attempt/make frequencies, PRA compensation, last-five means without the biggest game, concurrent-absence splits, H2H collapses read with minutes and attempts, veteran minutes, trades or debuts, and conditional usage displacement when a teammate spike has historically pulled a star's floor down. Players 35 and older with a capped load are read as an alternative role, and earlier fourth-quarter sits for health and fatigue are tracked against younger stars. Those checks are notes until the Report split-half test adopts a score.

### What the backtest shows

Walk-forward, Nov 7 to Dec 8, 30 graded nights, each night graded on games before it and the last price before tip. Rungs under and over the line start Nov 16, when full ladders were first captured. The record is rebuilt on every export into `docs/data/anchor.json`.

| Group | Landed | Return per leg |
| --- | --- | --- |
| Nightly picks at the line | 56 of 93 (60.2%) | +10.4% |
| Nightly picks, one rung down | 52 of 75 (69.3%) | +2.0% |
| Nightly picks, safer rung | 47 of 57 (82.5%) | +2.1% |
| Nightly picks, reach rung | 32 of 78 (41.0%) | -12.0% |
| Every equity leg that qualified, at the line | 162 of 303 (53.5%) | -0.2% |
| Every equity leg that qualified, safer rung | 178 of 215 (82.8%) | 0.0% |
| Overs at setup +4 or +5 | 399 of 703 (56.8%) | about +4% |
| Overs at setup 0 or lower | 770 of 1,733 (44.4%) | about -15% |
| Any alternate rung priced 1.08x to 1.30x, no filter | 7,038 of 8,591 (81.9%) | -3.8% |
| Most likely scorer led his team | 324 of 564 (57.4%) | |

Read it with these limits in mind:

- Main lines are priced well. Across every equity leg the over is break-even. The gain in the table comes from the nightly top five, which is 93 legs after the favored-side filter (was 127 before it).
- Winning nights went from 17 of 29 to 19 of 30 under the equity gate. Soft underdog role players are gone; the sample is thinner and the down/safer cushions are smaller than before.
- The checks and the blend were chosen on this same season. The true edge is smaller than the table and may be zero.
- The old equal-weight line checklist inflated setup scores (a soft +5 was easy and not predictive). Edge is now rarer and weighted toward vacancy and matchup; treat +5 as a strong glance signal, not a checklist total.
- Legs on the same night and the same game move together. A night can lose several at once.
- Until Dec 8 a sync that ran after tip-off overwrote that game's alternate ladder. The ladders for 90 games were rebuilt from the stored price history, at the last price captured before tip. For those games the rungs are the ones still moving in the last two captures, which matched 98% of the rungs on ladders that were never lost.
- The lead chances are calibrated: players given 60 to 75% led 65% of the time, and players given 15 to 30% led 19%. Lead chance alone does not make an over; it is used with the favored-side filter to keep picks on the players who actually get the ball.
- Story tags in `data/narratives.json` are labels. They do not change a score.
- Some first-quarter rungs arrive filed under the full-game ladder. The engine drops rungs that break the ladder's price order. The extra-lines chips on the full board still show them.

### Story tags

Add an entry to `data/narratives.json` to tag a player, team, or matchup on a date or date range:

```json
{"player": "Jaylen Brown", "opp": "BOS", "tag": "Revenge game", "note": "Facing his old team."}
```

### Nightly wire

The board opens with a **Wire** strip: returns after multi-game gaps (with who they may soak), trades and debuts, trade talks, big outs and day-to-day names, and ESPN headlines for tonight’s teams. Built in `propcomp/wire.py` on each export. Star-back soaks move the Shine edge score; a bare "Returning" tag does not (the backtest showed no lift, 37% over, n=62).

A traded player is priced on tonight’s roster, not last night’s box score. Until he has 10 games on the new club, the card shows the previous-team sample as context, tags the debut, and keeps him off Shine picks, locked safe, and Challenge Double. Remaining teammates get a roster-shock note. Automatic role uplift from a star arriving or leaving stays rejected.

### Locked safe tier and the Report

`docs/report.html` is rebuilt on every export (`propcomp/postmortem.py` → `docs/data/postmortem.json`). It shows last night's misses with an auto-diagnosis (minutes cut, blowout, shot-volume dip, lost favorite, normal variance), the curated lessons in `data/lessons.json`, every edge rule with split-half validation, and the forward ledger that starts 2026-12-16.

The honest accuracy picture: at the posted line the over rate is about 50–52% and no filter reaches 80% there, because the book is efficient. The **locked safe** tier reaches it: the safer rung only when it cleared 90%+ of the season and the last ten, sits at least 1.1 SD under the line, and the player is not fragile or questionable. Backtest about 93%, stable across both halves of the season. Those rungs are priced short, so this is accuracy rather than edge. To add a lesson, append an entry to `data/lessons.json`; to adopt a rule, it has to hold in both halves of the season.

### ChatGPT daily loop

The NBA Model Progressive Daily Learning chat and this board trade daily reads through public files. That chat is the single ChatGPT source of truth: https://chatgpt.com/share/6b3436aa-7fd0-83e8-bf3e-dfb855bf5085

- Every export writes `docs/data/chatgpt_brief.json`. The daily ChatGPT audit reads that brief, the Report, and the slate JSON from GitHub Pages, with the matching raw GitHub files as the fallback.
- ChatGPT ends the audit with a `propcomp-findings` JSON block. After the share link is updated, the next sync pulls the public living-model snapshot, keeps older Parlay Loss snapshots for historical findings, and stores the notes in `data/chatgpt_findings.json`. ChatGPT paper boards stay labeled as a separate sample.
- When a ChatGPT audit cannot open GitHub, attach `docs/data/chatgpt_brief.json` to that day's audit. The brief already includes locked-safe split-half rates.
- The board and Report show those notes. A finding changes a score or gate after the same split-half test used for every other rule.
- The durable prompt lives in `data/chatgpt_daily_prompt.md`. ChatGPT prospective forecasts and Prop Comp walk-forward grades stay separate samples.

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

Each sync drops price snapshots for finished games and vacuums the database before commit. GitHub rejects any file over 100 MB, and the snapshot table was what pushed `data/propcomp.sqlite` over that line.

The open page checks for a newer publish when it loads, when you come back to it, and every three minutes, and swaps the new data in without a reload. The Refresh button does the same on demand. The header shows how long ago the board was published and turns amber when today's slate is still open and the publish is older than 90 minutes. Clear Stars also counts how many candidates are still `waiting on line`.
