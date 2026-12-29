"""Challenge Double: ultra-safe 2–3 leg parlays for the $650 → $50K climb.

This sits beside Shine. Shine ranks favored lead/support scorers at the main
line. Challenge Double only uses reduced milestone floors that clear with a
healthy margin, survive bad scripts, and stack to at least 2× (cap 3×).

Season baseline dominates Last-N. Recency is a soft check, never the thesis.
Absence / opponent / total environment only boosts established role cores —
never fringe breakout lottery tickets (Champagnie 27-point nights).

Gates are intentional and editable — the payload ships `algo` so the board can
show the rules for approval and revision.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date as _date
from itertools import combinations

from propcomp.ramp import detect_team_ramps, ramp_for_player, ramp_summary
from propcomp import trades

# --- Tunable gates (approve / revise these) ---------------------------------
ALGO = {
    "name": "Challenge Double",
    "goal": "2–3 leg parlays, 2.0×–3.0× payout, absolute floors only",
    "legs": {"min": 2, "max": 3},
    "payout": {"min": 1.95, "max": 3.0, "target": 2.0},
    "markets": ["pts", "pra", "pr", "pa", "reb", "ast", "ra"],
    "source": "milestone rungs (N+), not main O/U",
    "gates": [
        {
            "id": "avail",
            "title": "Active only",
            "rule": "Skip Out / Day-To-Day / Questionable as legs. Their absence still feeds the opportunity matrix for teammates.",
        },
        {
            "id": "new_team",
            "title": "New-team sample",
            "rule": "Skip debut and early new-team games until the player has 8 games on tonight's club. Old-team floors do not travel with a trade, and the first games can move minutes and usage.",
        },
        {
            "id": "season_first",
            "title": "Season >> Last-N",
            "rule": "Season clear rate, f80, median cushion, and robust (outlier-trimmed) clear dominate the score. Last-5 / Last-10 are soft checks with low weight — never the thesis.",
        },
        {
            "id": "role_core",
            "title": "Role core only",
            "rule": "Must be a season top-3 on his team in the market among 24+ minute players. Fringe breakout lottery tickets stay off even when stars are out.",
        },
        {
            "id": "outlier",
            "title": "Anomaly reject",
            "rule": "Clear rate must still hold after dropping right-tail outlier nights (> mean+2σ). A Champagnie 27-point spike cannot prop up a floor.",
        },
        {
            "id": "clear",
            "title": "Season clear",
            "rule": "Cleared this milestone in ≥ 80% of prior games (min 8). Robust clear (ex-outliers) must also clear 75%.",
        },
        {
            "id": "form",
            "title": "Last-five soft check",
            "rule": "L5 clear ≥ 60% soft floor. Only a hard block if L5 < 40% and season clear < 90%. Hot/cold streaks do not promote a leg.",
        },
        {
            "id": "early",
            "title": "Early-clear floor",
            "rule": "Season f80 (20th pct) at or above the milestone. Prefer legs that can be mostly done by half.",
        },
        {
            "id": "cushion",
            "title": "Healthy cushion",
            "rule": "Season median (not mean) at least 2.0 above the equivalent half-line when the distribution is right-skewed; else mean cushion ≥ 2.5.",
        },
        {
            "id": "slim",
            "title": "Anti slim-miss",
            "rule": "Block legs where ≥ 22% of games miss by 1–2 of the milestone unless cushion ≥ 4.5.",
        },
        {
            "id": "script",
            "title": "Script death filter",
            "rule": "Hard block if ≥ 15% of season games are catastrophic (< 35% of milestone) on volume markets, or if the single worst L5 is that bad and season clear < 88%.",
        },
        {
            "id": "truncated",
            "title": "Injury / exit truncations",
            "rule": "Drop prior games where a locked-minute player is yanked early (<24 min or <55% of his mean) from season floors, minutes SD, H2H, and streaks. Mid-game ankle sprains (Franz vs PHI) are noise, not script — do not treat them like blowout sits.",
        },
        {
            "id": "absence",
            "title": "Absence × role absorb",
            "rule": "When usage stars are Out or Day-To-Day, only established cores get a boost — and only if their with/without split shows a real absorb (sample ≥ 2). Fringe players do not inherit the vacancy.",
        },
        {
            "id": "opponent",
            "title": "Opponent defense + total env",
            "rule": "Points allowed vs league, projected total, and whether similar absence nights have gone over the total. Weak defense + missing rim protection favors core volume floors; low totals still prefer combo/peripheral.",
        },
        {
            "id": "h2h",
            "title": "Head-to-head clear",
            "rule": "Prior games vs tonight's opponent must clear the milestone. A sole H2H miss is a hard block. Clearing by ≤1 is treated as an H2H slim-miss — blocked unless season cushion ≥ 6.",
        },
        {
            "id": "peripheral",
            "title": "Stronger peripheral combo",
            "rule": "On P+R vs P+A, prefer the combo built on the player's stronger secondary (season mean reb vs ast). Do not lean on the thin peripheral when assists clearly outrun rebounds (or the reverse).",
        },
        {
            "id": "heavy_dog",
            "title": "Underdog / script filter",
            "rule": "All markets: block sides unfavored by ≥7. Volume/combo floors (PTS/PRA/P+R/P+A/R+A) also block at ≥4 points unfavored — dog scripts crush minutes (Markkanen 20+ PRA on DEN −5.5). On a dog or toss-up, volume floors further require role #1 (lead option), not a #2/#3 support.",
        },
        {
            "id": "rust",
            "title": "Layoff / rust return",
            "rule": "After a gap of ≥12 days between prior games, block volume/combo floors until the player has three usable games back. One heater after a long absence is not a Challenge floor.",
        },
        {
            "id": "allowance",
            "title": "Opponent allowance rank (by position)",
            "rule": "Boost when the opponent ranks top-10 softest in the relevant stat allowed to this player's position bucket (G/F/C) — e.g. pts to guards, reb to forwards, ast to centers. Soft penalty if they rank bottom-10 toughest.",
        },
        {
            "id": "pace",
            "title": "Pace environment",
            "rule": "Boost volume floors when the opponent plays top-10 pace. Hard-block volume/combo floors on bottom-5 pace opponents when the player is not favored and the early-clear cushion is thin (<2) — grind scripts starve FGA even when the posted total looks middling (AD PRA vs CHA, 186).",
        },
        {
            "id": "minutes_streak",
            "title": "Locked-minute streak",
            "rule": "Boost when the player has cleared 28+ minutes in ≥3 straight prior games (foul-trouble / role-lock proxy without foul tracking).",
        },
        {
            "id": "road_split",
            "title": "Road / home split",
            "rule": "On the road, require the road subsample clear rate to stay ≥70% when sample ≥5; boost when road clear ≥ season clear.",
        },
        {
            "id": "synergy",
            "title": "Teammate synergy / vacancy",
            "rule": "Assist hubs get a boost when their highest-correlated scoring teammate is active (Green↔Curry). Usage cores get the existing absence absorb when that teammate sits (Embiid without Brown).",
        },
        {
            "id": "ramp",
            "title": "Graduated absence ramp",
            "rule": "If a teammate has been out an extended stretch and a remaining player steps up over 1–3 games in minutes plus any counting stat (including 3PA/3PM), flag the early window before the book fully catches up. Cores can take a score bump; the card still lists secondary ramps.",
        },
        {
            "id": "kalshi",
            "title": "Kalshi availability filter",
            "rule": "When Kalshi NBA player prop markets are open for the slate, Safe Parlay selects only from legs and thresholds actually listed on Kalshi (PTS, REB, AST, PRA) using Kalshi's YES ask price.",
        },
        {
            "id": "shine_merge",
            "title": "Shine safer into the ticket",
            "rule": "Nightly Shine top-5 safer rungs that also clear Challenge gates (and are listed on Kalshi when Kalshi is active) can enter the 2–3× ticket pool.",
        },
        {
            "id": "price",
            "title": "Leg price window",
            "rule": "Decimal 1.12–1.55 per leg. Juice for safety; stretch only when season gates still pass.",
        },
        {
            "id": "stack",
            "title": "Ticket stack",
            "rule": "One leg per player. Prefer mixing sides. Target 2.0×–3.0×; allow ≥1.95× only when a juice-capped slate cannot reach 2.0× without breaking other gates.",
        },
    ],
}

CODE_FROM_MS = {
    "pts_ms": "pts",
    "pra_ms": "pra",
    "pr_ms": "pr",
    "pa_ms": "pa",
    "reb_ms": "reb",
    "ast_ms": "ast",
    "ra_ms": "ra",
}
FIELDS = {
    "pts": ("pts",),
    "reb": ("reb",),
    "ast": ("ast",),
    "pra": ("pts", "reb", "ast"),
    "pr": ("pts", "reb"),
    "pa": ("pts", "ast"),
    "ra": ("reb", "ast"),
}
SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
LABEL = {
    "pts": "Points",
    "reb": "Rebounds",
    "ast": "Assists",
    "pra": "Pts+Reb+Ast",
    "pr": "Pts+Reb",
    "pa": "Pts+Ast",
    "ra": "Reb+Ast",
}
VOLUME = {"pts", "pra", "pr", "pa"}

MIN_GAMES = 8
MIN_MINUTES = 26.0
ROLE_MINUTES = 24.0
ROLE_RANK = 3
CLEAR_MIN = 0.80
ROBUST_CLEAR_MIN = 0.75
CLEAR5_SOFT = 0.60
CLEAR5_HARD = 0.40
CUSHION_MIN = 2.5
MEDIAN_CUSHION_MIN = 2.0
NEAR_MISS_SHARE = 0.22
NEAR_MISS_CUSHION = 4.5
SCRIPT_DEATH = 0.35
SCRIPT_DEATH_SHARE = 0.15
DEC_MIN = 1.11
DEC_MAX = 1.55
PER_GAME = 3
PAYOUT_MIN = 1.95
PAYOUT_TARGET = 2.0
PAYOUT_MAX = 3.0
TOP_POOL = 14
STAR_MINUTES = 28.0
ABSORB_MIN_GAMES = 2
OUTLIER_Z = 2.0
H2H_SLIM_MARGIN = 1.0
H2H_SLIM_CUSHION = 6.0
PERIPH_EDGE = 0.5  # mean gap reb vs ast before combo preference kicks in
HEAVY_DOG = 7.0
# Volume/combo floors die on dog scripts (Markkanen 20+ PRA @ DEN -5.5 → 20 min, 8 PRA).
# Block counting props once the side is unfavored by this much — tighter than HEAVY_DOG.
DOG_VOLUME = 4.0
ALLOW_SOFT_RANK = 10   # top-N softest defenses (1 = most generous)
ALLOW_TOUGH_RANK_FROM = 21  # 21–30 treated as tough
MINUTE_STREAK_FLOOR = 28.0
MINUTE_STREAK_NEED = 3
ROAD_CLEAR_MIN = 0.70
ROAD_SAMPLE = 5
SYN_CORR_MIN = 0.35
SYN_GAMES = 8
PACE_SOFT_RANK = 10
PACE_GRIND_RANK_FROM = 26  # bottom-5 of 30: hard grind risk for volume floors
GRIND_EARLY_MIN = 2  # need f80 at least +2 over the rung when pace is dead + non-fav
TRUNC_MINUTES = 24.0  # absolute early-exit floor for locked-minute players
TRUNC_MEAN_SHARE = 0.55  # or below this share of the player's own mean minutes
# Return-from-absence: a single hot night after a long layoff is not a floor yet
# (Markkanen 34d out → one 29 PRA → ticketed 20+ next game → 20 min dud).
LAYOFF_DAYS = 12
LAYOFF_RETURN_GAMES = 3


def value(row: dict, code: str) -> float:
    return sum((row.get(field) or 0) for field in FIELDS[code])


def _usable_rows(rows: list[dict]) -> list[dict]:
    """Drop injury/ejection truncations so one ankle sprain does not tax floors.

    Locked-minute players who suddenly play <24 min (or <55% of their mean) are
    almost never a planned blowout sit in our sample — they are mid-game exits.
    Those nights stay out of clear/f80/minutes SD/H2H/streaks.
    """
    played = [r for r in rows if (r.get("seconds") or 0) > 0]
    if len(played) < 4:
        return played
    means = [(r.get("seconds") or 0) / 60.0 for r in played]
    mean_min = statistics.mean(means)
    if mean_min < MINUTE_STREAK_FLOOR:
        return played
    keep = []
    for row, minutes in zip(played, means):
        if minutes < TRUNC_MINUTES or minutes < mean_min * TRUNC_MEAN_SHARE:
            continue
        keep.append(row)
    # Never empty the sample — fall back if the filter is too aggressive.
    return keep if len(keep) >= MIN_GAMES else played


def _layoff_info(rows: list[dict], slate: str) -> dict:
    """Largest recent absence and how many usable games have been played since."""
    dates = sorted({r.get("slate_date") for r in rows if r.get("slate_date") and r["slate_date"] < slate})
    if len(dates) < 2:
        last = dates[-1] if dates else None
        gap = None
        if last:
            gap = (_date.fromisoformat(slate) - _date.fromisoformat(last)).days
        return {
            "gap_days": gap or 0,
            "games_since": len(dates),
            "last": last,
        }
    biggest = 0
    gap_end = None
    for prev, nxt in zip(dates, dates[1:]):
        gap = (_date.fromisoformat(nxt) - _date.fromisoformat(prev)).days
        if gap > biggest:
            biggest = gap
            gap_end = nxt
    # Also count idle time into tonight if he has not played recently.
    tail_gap = (_date.fromisoformat(slate) - _date.fromisoformat(dates[-1])).days
    if tail_gap > biggest:
        return {"gap_days": tail_gap, "games_since": 0, "last": dates[-1]}
    games_since = sum(1 for d in dates if gap_end and d >= gap_end)
    return {"gap_days": biggest, "games_since": games_since, "last": dates[-1]}


def _h2h_rows(rows: list[dict], opp_id: str) -> list[dict]:
    out = []
    for row in rows:
        home_id = row.get("home_id")
        away_id = row.get("away_id")
        team_id = row.get("team_id")
        if not home_id or not away_id or not team_id:
            continue
        faced = away_id if team_id == home_id else home_id
        if faced == opp_id:
            out.append(row)
    return out


def _h2h_check(rows: list[dict], opp_id: str, code: str, line: float, cushion: float) -> dict:
    """Prior matchups vs tonight's opponent — hard clear / slim-miss screen."""
    games = _h2h_rows(rows, opp_id)
    vals = [value(row, code) for row in games]
    if not vals:
        return {"n": 0, "vals": [], "clear": None, "slim": False, "miss": False, "ok": True}
    clears = sum(v >= line for v in vals)
    clear = clears / len(vals)
    # Sole / majority miss → not challenge-safe.
    miss = clear < 0.5 or (len(vals) == 1 and vals[0] < line)
    # Cleared but by ≤1 — Pritchard 11 on 10+, Castle 21 on 20+.
    slim = (not miss) and any(line <= v <= line + H2H_SLIM_MARGIN for v in vals)
    ok = (not miss) and (not slim or cushion >= H2H_SLIM_CUSHION)
    return {
        "n": len(vals),
        "vals": vals,
        "clear": round(clear, 3),
        "slim": slim,
        "miss": miss,
        "ok": ok,
        "last": vals[-1],
    }


def _peripheral_fit(rows: list[dict], code: str) -> dict:
    """Is this combo market leaning on the player's stronger secondary?"""
    reb = statistics.mean((r.get("reb") or 0) for r in rows)
    ast = statistics.mean((r.get("ast") or 0) for r in rows)
    edge = reb - ast
    if code == "pr":
        ok = edge >= -PERIPH_EDGE
        boost = 0.35 if edge >= PERIPH_EDGE else (-0.7 if edge < -PERIPH_EDGE else 0.0)
        fit = "reb-led" if edge >= PERIPH_EDGE else ("ast-led mismatch" if edge < -PERIPH_EDGE else "balanced")
    elif code == "pa":
        ok = edge <= PERIPH_EDGE
        boost = 0.35 if edge <= -PERIPH_EDGE else (-0.7 if edge > PERIPH_EDGE else 0.0)
        fit = "ast-led" if edge <= -PERIPH_EDGE else ("reb-led mismatch" if edge > PERIPH_EDGE else "balanced")
    elif code == "pra":
        # Full stack — preferred when either secondary is real; still surfaces the split.
        ok = True
        boost = 0.3
        fit = "ast-led" if edge <= -PERIPH_EDGE else ("reb-led" if edge >= PERIPH_EDGE else "balanced")
    elif code == "ra":
        ok = True
        boost = 0.15
        fit = "ra"
    else:
        return {"fit": "n/a", "reb": round(reb, 1), "ast": round(ast, 1), "edge": round(edge, 1), "ok": True, "boost": 0.0}
    return {
        "fit": fit,
        "reb": round(reb, 1),
        "ast": round(ast, 1),
        "edge": round(edge, 1),
        "ok": ok,
        "boost": boost,
    }


def american_dec(price) -> float | None:
    try:
        number = int(str(price).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if number == 0:
        return None
    return 1 + 100 / (-number) if number < 0 else 1 + number / 100


def _fav_by(spread, team: str, home: str, away: str) -> float | None:
    if not spread:
        return None
    parts = str(spread).strip().split()
    if len(parts) != 2:
        return None
    listed, raw = parts[0], parts[1]
    try:
        edge = abs(float(raw))
    except ValueError:
        return None
    if listed == team:
        return edge
    if team in (home, away) and listed in (home, away):
        return -edge
    return None


def _pos_bucket(position: str | None) -> str:
    text = (position or "").upper()
    if "C" in text:
        return "C"
    if text in {"G", "PG", "SG"} or (text.startswith("G") and "F" not in text):
        return "G"
    if text in {"F", "SF", "PF"} or "F" in text:
        return "F"
    if "G" in text:
        return "G"
    return "F"


def _allowance_code(code: str) -> str:
    if code == "pts":
        return "pts"
    if code == "pa":
        return "ast"
    if code == "pr":
        return "reb"
    if code in {"pra", "ra"}:
        return "pra" if code == "pra" else "reb"
    return code


def _build_matchup_board(games, stats_by_game, players, slate: str) -> dict:
    """League ranks: pts/reb/ast/pra allowed overall + by G/F/C; pace rank."""
    totals: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    pace: dict[str, list[float]] = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        box = stats_by_game.get(game["id"]) or {}
        home_pts = game.get("home_score")
        away_pts = game.get("away_score")
        if home_pts is None or away_pts is None:
            home_pts = sum((r.get("pts") or 0) for r in box.values() if r.get("team_id") == game["home_id"])
            away_pts = sum((r.get("pts") or 0) for r in box.values() if r.get("team_id") == game["away_id"])
        pace[game["home_id"]].append(float(home_pts) + float(away_pts))
        pace[game["away_id"]].append(float(home_pts) + float(away_pts))
        for team_id, opp_id in ((game["home_id"], game["away_id"]), (game["away_id"], game["home_id"])):
            for row in box.values():
                if row.get("team_id") != opp_id or (row.get("seconds") or 0) <= 0:
                    continue
                bucket = _pos_bucket((players.get(row["player_id"]) or {}).get("position"))
                pts = float(row.get("pts") or 0)
                reb = float(row.get("reb") or 0)
                ast = float(row.get("ast") or 0)
                totals[team_id]["pts"].append(pts)
                totals[team_id]["reb"].append(reb)
                totals[team_id]["ast"].append(ast)
                totals[team_id]["pra"].append(pts + reb + ast)
                totals[team_id][f"pts_{bucket}"].append(pts)
                totals[team_id][f"reb_{bucket}"].append(reb)
                totals[team_id][f"ast_{bucket}"].append(ast)
                totals[team_id][f"pra_{bucket}"].append(pts + reb + ast)

    def rank_map(metric: str) -> dict[str, dict]:
        rows = []
        for team_id, stats in totals.items():
            vals = stats.get(metric) or []
            if len(vals) < 40:
                continue
            rows.append((team_id, statistics.mean(vals), len(vals)))
        rows.sort(key=lambda item: -item[1])  # 1 = most generous
        out = {}
        n = len(rows)
        for index, (team_id, mean, sample) in enumerate(rows, start=1):
            out[team_id] = {"rank": index, "n_teams": n, "mean": round(mean, 2), "sample": sample}
        return out

    board = {
        "pts": rank_map("pts"),
        "reb": rank_map("reb"),
        "ast": rank_map("ast"),
        "pra": rank_map("pra"),
        "pace": {},
    }
    for bucket in ("G", "F", "C"):
        for stat in ("pts", "reb", "ast", "pra"):
            board[f"{stat}_{bucket}"] = rank_map(f"{stat}_{bucket}")

    pace_rows = []
    for team_id, vals in pace.items():
        if len(vals) < 5:
            continue
        pace_rows.append((team_id, statistics.mean(vals), len(vals)))
    pace_rows.sort(key=lambda item: -item[1])
    for index, (team_id, mean, sample) in enumerate(pace_rows, start=1):
        board["pace"][team_id] = {
            "rank": index, "n_teams": len(pace_rows), "mean": round(mean, 1), "sample": sample,
        }
    return board


def _matchup_edges(board: dict, opp_id: str, code: str, position: str | None) -> dict:
    bucket = _pos_bucket(position)
    base = _allowance_code(code)
    keyed = board.get(f"{base}_{bucket}") or {}
    overall = board.get(base) or {}
    cell = keyed.get(opp_id) or overall.get(opp_id)
    pace = (board.get("pace") or {}).get(opp_id)
    soft = bool(cell and cell["rank"] <= ALLOW_SOFT_RANK)
    tough = bool(cell and cell["rank"] >= max(ALLOW_TOUGH_RANK_FROM, (cell.get("n_teams") or 30) - 9))
    pace_up = bool(pace and pace["rank"] <= PACE_SOFT_RANK)
    boost = 0.0
    if soft:
        boost += 0.55 + max(0, (ALLOW_SOFT_RANK - cell["rank"] + 1)) * 0.04
    if tough:
        boost -= 0.45
    if pace_up and code in VOLUME | {"ra", "reb", "ast"}:
        boost += 0.35
    return {
        "bucket": bucket,
        "metric": base,
        "rank": (cell or {}).get("rank"),
        "n_teams": (cell or {}).get("n_teams"),
        "mean": (cell or {}).get("mean"),
        "soft": soft,
        "tough": tough,
        "pace_rank": (pace or {}).get("rank"),
        "pace_up": pace_up,
        "boost": round(boost, 3),
        "label": (f"#{cell['rank']} {base} to {bucket}" if cell else None),
    }


def _minute_streak(rows: list[dict], floor: float = MINUTE_STREAK_FLOOR) -> int:
    streak = 0
    for row in reversed(rows):
        if ((row.get("seconds") or 0) / 60.0) >= floor:
            streak += 1
        else:
            break
    return streak


def _road_split(rows: list[dict], code: str, line: float, is_away: bool) -> dict:
    if not is_away:
        return {"n": 0, "clear": None, "ok": True, "boost": 0.0}
    road = [
        value(row, code)
        for row in rows
        if row.get("team_id") and row.get("away_id") and row["team_id"] == row["away_id"]
    ]
    if len(road) < ROAD_SAMPLE:
        return {"n": len(road), "clear": None, "ok": True, "boost": 0.0}
    clear = sum(v >= line for v in road) / len(road)
    ok = clear >= ROAD_CLEAR_MIN
    boost = 0.35 if clear >= 0.8 else (0.15 if clear >= ROAD_CLEAR_MIN else -0.5)
    return {"n": len(road), "clear": round(clear, 3), "ok": ok, "boost": boost}


def _teammate_synergy(
    hist,
    pid: str,
    team_id: str,
    code: str,
    slate: str,
    active_ids: set[str],
    missing_ids: set[str],
) -> dict:
    """Assist hub rises with a correlated scorer who is active (Green↔Curry)."""
    if code not in {"ast", "pa", "pra", "ra"}:
        return {"partner": None, "r": None, "n": 0, "active": False, "boost": 0.0}
    mine = [r for r in hist.get(pid, []) if r["slate_date"] < slate and r.get("team_id") == team_id]
    if len(mine) < SYN_GAMES:
        return {"partner": None, "r": None, "n": 0, "active": False, "boost": 0.0}
    my_games = {r["game_id"]: r for r in mine}
    best = None
    for other_id, rows in hist.items():
        if other_id == pid:
            continue
        other = [
            r for r in rows
            if r["slate_date"] < slate and r.get("team_id") == team_id and r["game_id"] in my_games
        ]
        if len(other) < SYN_GAMES:
            continue
        paired = []
        for row in other:
            mine_row = my_games[row["game_id"]]
            paired.append(((mine_row.get("ast") or 0), (row.get("pts") or 0)))
        if len(paired) < SYN_GAMES:
            continue
        xs = [p[0] for p in paired]
        ys = [p[1] for p in paired]
        if statistics.pstdev(xs) < 1e-6 or statistics.pstdev(ys) < 1e-6:
            continue
        mx, my = statistics.mean(xs), statistics.mean(ys)
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
        if den <= 0:
            continue
        r = num / den
        pts_mean = statistics.mean(ys)
        if pts_mean < 12:  # finisher must be a real scoring hub (Curry-class), not noise
            continue
        score = r + min(0.15, pts_mean / 200)
        if best is None or score > best["score"]:
            best = {"id": other_id, "r": r, "n": len(paired), "score": score, "pts": pts_mean}
    if not best or best["r"] < SYN_CORR_MIN:
        return {"partner": None, "r": None, "n": 0, "active": False, "boost": 0.0}
    partner_id = best["id"]
    active = partner_id in active_ids and partner_id not in missing_ids
    boost = 0.0
    if active:
        boost = 0.4 + min(0.4, (best["r"] - SYN_CORR_MIN) * 1.2)
    elif partner_id in missing_ids:
        boost = -0.25
    return {
        "partner": partner_id,
        "r": round(best["r"], 3),
        "n": best["n"],
        "active": active,
        "boost": round(boost, 3),
    }


def _pct(sorted_vals: list[float], share: float):
    if not sorted_vals:
        return None
    idx = max(0, int(math.ceil(share * len(sorted_vals)) - 1))
    return sorted_vals[idx]


def _shape(vals: list[float], line: float) -> dict | None:
    if len(vals) < MIN_GAMES:
        return None
    l5 = vals[-5:]
    l10 = vals[-10:]
    mean = statistics.mean(vals)
    median = statistics.median(vals)
    sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
    sorted_v = sorted(vals)
    f80 = _pct(sorted_v, 0.2)
    f90 = _pct(sorted_v, 0.1)
    clear = sum(v >= line for v in vals) / len(vals)
    clear5 = sum(v >= line for v in l5) / len(l5)
    clear10 = sum(v >= line for v in l10) / len(l10)
    # Right-tail outliers cannot manufacture a floor.
    cap = mean + OUTLIER_Z * sd if sd > 0 else None
    robust = [v for v in vals if cap is None or v <= cap]
    trimmed = len(vals) - len(robust)
    if len(robust) < max(6, len(vals) - 3):
        robust = list(vals)
        trimmed = 0
    robust_clear = sum(v >= line for v in robust) / len(robust) if robust else clear
    robust_sorted = sorted(robust)
    robust_f80 = _pct(robust_sorted, 0.2) if robust_sorted else f80
    near_miss = sum(1 for v in vals if line - 2 <= v <= line - 1) / len(vals)
    death_share = sum(1 for v in vals if v < line * SCRIPT_DEATH) / len(vals)
    skew = (mean - median) / sd if sd > 1e-6 else 0.0
    mean_cushion = mean - (line - 0.5)
    med_cushion = median - (line - 0.5)
    # Right-skew → trust median cushion; else mean.
    cushion = med_cushion if skew > 0.25 else mean_cushion
    return {
        "n": len(vals),
        "mean": round(mean, 1),
        "median": round(median, 1),
        "sd": round(sd, 1),
        "skew": round(skew, 2),
        "clear": round(clear, 3),
        "clear5": round(clear5, 3),
        "clear10": round(clear10, 3),
        "robust_clear": round(robust_clear, 3),
        "robust_f80": robust_f80,
        "cushion": round(cushion, 1),
        "mean_cushion": round(mean_cushion, 1),
        "med_cushion": round(med_cushion, 1),
        "f80": f80,
        "f90": f90,
        "near_miss": round(near_miss, 3),
        "death_share": round(death_share, 3),
        "outlier_n": trimmed,
        "l5": [round(v, 1) if isinstance(v, float) else v for v in l5],
        "low5": min(l5),
    }


def _role_board(hist, team_id: str, code: str, slate: str) -> list[tuple[float, str, float]]:
    """Season board on a team in this market among rotation players."""
    board = []
    for player_id, rows in hist.items():
        prior = [r for r in rows if r["slate_date"] < slate and r.get("team_id") == team_id]
        if len(prior) < 5:
            continue
        minutes = statistics.mean((r.get("seconds") or 0) / 60.0 for r in prior)
        if minutes < ROLE_MINUTES:
            continue
        board.append((statistics.mean(value(r, code) for r in prior), player_id, minutes))
    board.sort(key=lambda item: (-item[0], -item[2], item[1]))
    return board


def _role_rank(
    hist,
    team_id: str,
    code: str,
    pid: str,
    slate: str,
    cache: dict | None = None,
) -> tuple[int | None, float | None]:
    key = (slate, team_id, code)
    if cache is not None and key in cache:
        board = cache[key]
    else:
        board = _role_board(hist, team_id, code, slate)
        if cache is not None:
            cache[key] = board
    for index, (avg, player_id, _) in enumerate(board, start=1):
        if player_id == pid:
            return index, round(avg, 1)
    return None, None


def _absence_matrix(
    hist,
    team_id: str,
    pid: str,
    code: str,
    missing: list[dict],
    slate: str,
) -> dict:
    """How this core player's production moves when tonight's missing stars sit."""
    hits = []
    total_delta = 0.0
    for star in missing:
        star_id = star["id"]
        if star_id == pid:
            continue
        star_rows = {r["game_id"]: r for r in hist.get(star_id, []) if r["slate_date"] < slate}
        mine = [r for r in hist.get(pid, []) if r["slate_date"] < slate and r.get("team_id") == team_id]
        with_him, without = [], []
        for row in mine:
            star_row = star_rows.get(row["game_id"])
            star_min = ((star_row.get("seconds") or 0) / 60.0) if star_row else 0.0
            val = value(row, code)
            if star_min >= STAR_MINUTES:
                with_him.append(val)
            else:
                # Star DNP or briefly limited on a night he was on the roster window.
                without.append(val)
        if len(without) < ABSORB_MIN_GAMES or len(with_him) < ABSORB_MIN_GAMES:
            continue
        delta = statistics.mean(without) - statistics.mean(with_him)
        hits.append({
            "out": star["name"],
            "delta": round(delta, 1),
            "without": round(statistics.mean(without), 1),
            "with": round(statistics.mean(with_him), 1),
            "n_out": len(without),
            "n_in": len(with_him),
        })
        total_delta += delta
    return {
        "delta": round(total_delta, 1),
        "hits": hits,
        "boost": total_delta >= 1.5 and bool(hits),
    }


def _team_points(box: dict, team_id: str) -> float:
    return sum((row.get("pts") or 0) for row in box.values() if row.get("team_id") == team_id)


def _opp_profile(games, stats_by_game, opp_id: str, slate: str) -> dict:
    """Opponent points allowed and recent total-over behavior."""
    allowed = []
    overs = []
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        if game["home_id"] != opp_id and game["away_id"] != opp_id:
            continue
        box = stats_by_game.get(game["id"]) or {}
        if game["home_id"] == opp_id:
            pts_against = game.get("away_score")
            if pts_against is None:
                pts_against = _team_points(box, game["away_id"])
        else:
            pts_against = game.get("home_score")
            if pts_against is None:
                pts_against = _team_points(box, game["home_id"])
        if pts_against is None:
            continue
        allowed.append(float(pts_against))
        proj = game.get("total")
        actual = (game.get("away_score") or 0) + (game.get("home_score") or 0)
        if proj:
            overs.append(1.0 if actual > proj else 0.0)
    if len(allowed) < 5:
        return {"n": len(allowed), "allowed": None, "over_rate": None, "weak": False}
    return {
        "n": len(allowed),
        "allowed": round(statistics.mean(allowed), 1),
        "over_rate": round(statistics.mean(overs), 3) if overs else None,
        "weak": statistics.mean(allowed) >= 116.0,  # soft league-high band
    }


def _league_allowed(games, stats_by_game, slate: str) -> float | None:
    vals = []
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        away = game.get("away_score")
        home = game.get("home_score")
        if away is None or home is None:
            box = stats_by_game.get(game["id"]) or {}
            away = _team_points(box, game["away_id"])
            home = _team_points(box, game["home_id"])
        vals.extend([float(away), float(home)])
    return round(statistics.mean(vals), 1) if len(vals) >= 40 else None


def _absence_total_env(games, stats_by_game, hist, team_id: str, missing_ids: set[str], slate: str) -> dict:
    """When this team's stars were out, did the game total go over?"""
    if not missing_ids:
        return {"n": 0, "over_rate": None}
    overs = []
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        if game["home_id"] != team_id and game["away_id"] != team_id:
            continue
        proj = game.get("total")
        if not proj:
            continue
        # Require at least one of tonight's missing stars to have been out that night.
        sat = False
        for star_id in missing_ids:
            played_here = any(
                r.get("team_id") == team_id and r.get("slate_date", "") < slate
                for r in hist.get(star_id, [])
            )
            if not played_here:
                continue
            rows = [r for r in hist.get(star_id, []) if r["game_id"] == game["id"]]
            minutes = ((rows[0].get("seconds") or 0) / 60.0) if rows else 0.0
            if minutes < 12:
                sat = True
                break
        if not sat:
            continue
        actual = (game.get("away_score") or 0) + (game.get("home_score") or 0)
        overs.append(1.0 if actual > proj else 0.0)
    if len(overs) < 2:
        return {"n": len(overs), "over_rate": None}
    return {"n": len(overs), "over_rate": round(statistics.mean(overs), 3)}


def _blocked(
    shape: dict,
    line: float,
    code: str,
    dec: float,
    minutes: float,
    min_sd: float,
    role: int | None,
    h2h: dict | None = None,
    periph: dict | None = None,
    fav_by: float | None = None,
    road: dict | None = None,
    matchup: dict | None = None,
    layoff: dict | None = None,
) -> list[str]:
    why = []
    if fav_by is not None and fav_by <= -HEAVY_DOG:
        why.append(f"heavy underdog ({fav_by:+.1f}); need spread softer than -{HEAVY_DOG:g}")
    # Counting props of every kind lose to dog scripts and rust — not just PTS/PRA.
    counting = code in VOLUME | {"ra", "reb", "ast"}
    if counting and fav_by is not None and fav_by <= -DOG_VOLUME:
        why.append(
            f"dog volume ({fav_by:+.1f}); counting floors need closer than -{DOG_VOLUME:g} "
            f"(minutes die on dog scripts)"
        )
    if counting and fav_by is not None and fav_by <= 0 and role is not None and role > 1:
        why.append(
            f"role #{role} on dog/toss — counting floors need the lead option (#1) when not favored"
        )
    if (
        counting
        and layoff
        and (layoff.get("gap_days") or 0) >= LAYOFF_DAYS
        and (layoff.get("games_since") or 0) < LAYOFF_RETURN_GAMES
    ):
        why.append(
            f"rust: {layoff['gap_days']}d layoff, only {layoff['games_since']} game(s) back "
            f"(need {LAYOFF_RETURN_GAMES})"
        )
    if minutes < MIN_MINUTES:
        why.append(f"minutes {minutes:.1f} < {MIN_MINUTES:g}")
    if role is None or role > ROLE_RANK:
        why.append(f"not a season top-{ROLE_RANK} role core in this market")
    if shape["clear"] < CLEAR_MIN:
        why.append(f"season clear {shape['clear']:.0%} < {CLEAR_MIN:.0%}")
    if shape["robust_clear"] < ROBUST_CLEAR_MIN:
        why.append(
            f"robust clear {shape['robust_clear']:.0%} < {ROBUST_CLEAR_MIN:.0%} "
            f"(outlier nights trimmed)"
        )
    # Recency is soft: only hard-fail extreme cold + soft season.
    if shape["clear5"] < CLEAR5_HARD and shape["clear"] < 0.90:
        why.append(f"L5 collapsed ({shape['clear5']:.0%}) with season clear < 90%")
    elif shape["clear5"] < CLEAR5_SOFT and shape["clear"] < 0.85:
        why.append(f"L5 soft miss {shape['clear5']:.0%} with season clear < 85%")
    floor = shape["robust_f80"] if shape["outlier_n"] else shape["f80"]
    if floor is None or floor < line:
        why.append(f"f80 {floor} < milestone {line:g}+")
    cush_floor = MEDIAN_CUSHION_MIN if shape["skew"] > 0.25 else CUSHION_MIN
    if shape["cushion"] < cush_floor:
        why.append(f"cushion {shape['cushion']} < {cush_floor}")
    if shape["near_miss"] >= NEAR_MISS_SHARE and shape["cushion"] < NEAR_MISS_CUSHION:
        why.append(f"slim-miss rate {shape['near_miss']:.0%} with thin cushion")
    if code in VOLUME:
        if shape["death_share"] >= SCRIPT_DEATH_SHARE:
            why.append(f"script-death share {shape['death_share']:.0%} of season")
        elif shape["low5"] < line * SCRIPT_DEATH and shape["clear"] < 0.88:
            why.append(f"script-death L5 low {shape['low5']} vs {line:g}+")
    if dec < DEC_MIN or dec > DEC_MAX:
        why.append(f"price {dec:.2f} outside {DEC_MIN}–{DEC_MAX}")
    if min_sd > 6.5 and minutes < 30:
        why.append(f"volatile minutes SD {min_sd:.1f}")
    # Grind pace: bottom-5 opp + non-fav + thin early → FGA starvation risk.
    # Posted totals can sit ~215–220 while possessions still die (CHA@WSH 186).
    if matchup and code in VOLUME | {"pra", "pr", "pa", "ra", "reb", "ast"}:
        pace_rank = matchup.get("pace_rank")
        early = (floor or 0) - line
        is_fav = (fav_by or 0) > 0
        if (
            pace_rank
            and pace_rank >= PACE_GRIND_RANK_FROM
            and not is_fav
            and early < GRIND_EARLY_MIN
        ):
            why.append(
                f"grind pace (opp #{pace_rank}) + non-fav + early {early:g} < {GRIND_EARLY_MIN:g}"
            )
    if h2h and h2h.get("n"):
        if h2h.get("miss"):
            why.append(
                f"H2H miss vs opponent ({h2h['n']} game(s), last {h2h.get('last')} vs {line:g}+)"
            )
        elif h2h.get("slim") and shape["cushion"] < H2H_SLIM_CUSHION:
            why.append(
                f"H2H slim-clear ({h2h.get('last')} on {line:g}+); need cushion ≥ {H2H_SLIM_CUSHION:g}"
            )
    if periph and code in {"pr", "pa"} and not periph.get("ok"):
        why.append(
            f"wrong peripheral for {code.upper()}: "
            f"reb {periph.get('reb')} / ast {periph.get('ast')} ({periph.get('fit')})"
        )
    if road and road.get("n", 0) >= ROAD_SAMPLE and not road.get("ok"):
        why.append(f"road clear {road.get('clear'):.0%} < {ROAD_CLEAR_MIN:.0%} (n={road['n']})")
    return why


def _score(
    shape: dict,
    line: float,
    code: str,
    is_fav: bool,
    minutes: float,
    min_sd: float,
    low_total: bool,
    role: int | None,
    absence: dict,
    opp: dict,
    total_env: dict,
    league_allowed: float | None,
    h2h: dict | None = None,
    periph: dict | None = None,
    matchup: dict | None = None,
    min_streak: int = 0,
    road: dict | None = None,
    synergy: dict | None = None,
    ramp: dict | None = None,
) -> float:
    early = (shape["robust_f80"] or shape["f80"] or 0) - line
    # Season dominates. Last-N is a light nudge only.
    score = (
        shape["clear"] * 5.5
        + shape["robust_clear"] * 2.0
        + shape["clear5"] * 0.7
        + shape["clear10"] * 0.35
        + min(shape["cushion"], 15) / 2
        + max(early, 0) * 1.15
        + (0.9 if is_fav else -0.7)  # favorite-side floors are the Challenge default
        + (0.4 if minutes >= 32 else 0.0)
        + (0.35 if min_sd <= 3.5 else 0.0)
        + (0.35 if code in ("pra", "pr", "pa", "ra") else 0.0)
        + (0.45 if role == 1 else 0.25 if role == 2 else 0.1 if role == 3 else 0.0)
    )
    if low_total and code == "pts" and shape["cushion"] < 5:
        score -= 0.35
    if not is_fav and min_sd > 4:
        score -= 0.55
    if shape["skew"] > 0.4 and shape["outlier_n"]:
        score -= 0.55  # right-skew lottery profile
    # Absence absorb — cores only (caller already role-gated).
    if absence.get("boost"):
        score += min(1.6, 0.35 * len(absence.get("hits") or []) + max(absence.get("delta") or 0, 0) / 4)
    elif absence.get("delta", 0) < -2:
        score -= 0.4
    # Opponent weakness + total environment.
    if opp.get("weak") and code in VOLUME:
        score += 0.45
    if league_allowed and opp.get("allowed"):
        gap = opp["allowed"] - league_allowed
        if gap >= 3:
            score += min(0.7, gap / 8)
        elif gap <= -3:
            score -= min(0.5, abs(gap) / 10)
    over_rate = total_env.get("over_rate")
    if over_rate is not None and over_rate >= 0.67 and code in VOLUME:
        score += 0.35
    elif over_rate is not None and over_rate <= 0.34 and code in VOLUME:
        score -= 0.25
    if low_total and code in ("pra", "pr", "pa", "ra", "reb", "ast"):
        score += 0.2
    if h2h and h2h.get("n") and h2h.get("ok") and not h2h.get("slim"):
        score += 0.4 + min(0.3, ((h2h.get("last") or 0) - line) / 10)
    if periph:
        score += periph.get("boost") or 0.0
        if code == "pra" and periph.get("reb") is not None:
            score += 0.25
    if matchup:
        score += matchup.get("boost") or 0.0
    if min_streak >= MINUTE_STREAK_NEED:
        score += 0.25 + min(0.35, (min_streak - MINUTE_STREAK_NEED) * 0.08)
    if road:
        score += road.get("boost") or 0.0
    if synergy:
        score += synergy.get("boost") or 0.0
    if ramp:
        # Early 1–2 game windows are the unpriced edge; a 3rd game may already be in the line.
        score += 0.85 if ramp.get("early") else 0.35
    return round(score, 3)


def _hist_index(games, stats_by_game) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    ordered = sorted(
        (g for g in games if g.get("status") == "final"),
        key=lambda g: (g.get("slate_date") or "", g.get("tip_utc") or "", g["id"]),
    )
    for game in ordered:
        box = stats_by_game.get(game["id"]) or {}
        for player_id, row in box.items():
            if (row.get("seconds") or 0) <= 0:
                continue
            item = dict(row)
            item["slate_date"] = game["slate_date"]
            item["game_id"] = game["id"]
            item["home_id"] = game["home_id"]
            item["away_id"] = game["away_id"]
            out[player_id].append(item)
    return out


def _risk_sets(avail: list[dict]) -> tuple[set[str], set[str]]:
    risk, out = set(), set()
    for row in avail or []:
        status = (row.get("status") or "").lower()
        if status in {"out"}:
            out.add(row["player_id"])
        elif status in {"risk", "questionable", "doubtful"}:
            risk.add(row["player_id"])
    return risk, out


def _missing_stars(avail, hist, players, team_ids: set[str], slate: str) -> list[dict]:
    """Out + Day-To-Day rotation stars whose absence reshapes usage."""
    missing = []
    for row in avail or []:
        status = (row.get("status") or "").lower()
        if status not in {"out", "risk", "questionable", "doubtful"}:
            continue
        pid = row["player_id"]
        team_id = row.get("team_id")
        if team_id not in team_ids:
            continue
        prior = [r for r in hist.get(pid, []) if r["slate_date"] < slate and r.get("team_id") == team_id]
        if len(prior) < 4:
            continue
        minutes = statistics.mean((r.get("seconds") or 0) / 60.0 for r in prior)
        pts = statistics.mean((r.get("pts") or 0) for r in prior)
        if minutes < STAR_MINUTES and pts < 12:
            continue
        missing.append({
            "id": pid,
            "name": (players.get(pid) or {}).get("name") or pid,
            "team_id": team_id,
            "status": status,
            "min": round(minutes, 1),
            "pts": round(pts, 1),
        })
    return missing


def _grade_leg(leg: dict, box: dict | None, is_final: bool) -> None:
    """Attach retrospect actual stat & hit/miss boolean when the game is final."""
    if not is_final:
        return
    stat = (box or {}).get(leg["id"])
    if not stat or (stat.get("seconds") or 0) <= 0:
        leg["act"] = None
        leg["hit"] = None
        return
    act = value(stat, leg["code"])
    leg["act"] = int(act) if float(act).is_integer() else round(act, 1)
    leg["hit"] = act >= leg["line"]


def _grade_ticket(ticket: dict | None, games_by_id: dict, stats_by_game: dict) -> dict | None:
    if not ticket:
        return ticket
    legs = ticket.get("legs") or []
    for leg in legs:
        if leg.get("hit") is None:
            game = games_by_id.get(leg.get("game")) or {}
            _grade_leg(leg, stats_by_game.get(leg.get("game")), game.get("status") == "final")
    graded = [leg for leg in legs if leg.get("hit") is not None]
    hits = sum(1 for leg in graded if leg["hit"])
    ticket["graded"] = len(graded)
    ticket["hits"] = hits
    if graded and any(not leg["hit"] for leg in graded):
        ticket["hit"] = False
    elif graded and len(graded) == len(legs):
        ticket["hit"] = True
    else:
        ticket["hit"] = None
    return ticket


def _kalshi_to_milestones(kalshi_props: list[dict]) -> list[dict]:
    out = []
    for row in kalshi_props or []:
        code = row.get("code")
        ask = row.get("yes_ask")
        line_num = row.get("line_num")
        if not code or ask is None or ask <= 0.01 or ask >= 0.99 or line_num is None:
            continue
        cents = round(ask * 100)
        bid = row.get("yes_bid")
        out.append({
            "kind": "milestone",
            "code": f"{code}_ms",
            "player_id": row["player_id"],
            "line_num": float(line_num),
            "price_a": f"{cents}¢",
            "kalshi_dec": round(1.0 / ask, 4),
            "kalshi_ticker": row.get("ticker") or "",
            "kalshi_cents": cents,
            "kalshi_bid": round(bid * 100) if bid is not None else None,
        })
    return out


def build(
    games,
    props_by_game,
    stats_by_game,
    teams,
    players,
    avail_by_game,
    kalshi_by_game: dict[str, list[dict]] | None = None,
) -> dict[str, dict]:
    """Return {slate_date: challenge payload} for every slate that has games."""
    abbr = {tid: (row.get("abbr") or "") for tid, row in teams.items()}
    games_by_id = {game["id"]: game for game in games}
    hist = _hist_index(games, stats_by_game)
    by_date: dict[str, list] = defaultdict(list)
    for game in games:
        by_date[game["slate_date"]].append(game)

    # Heavy matrix only for open slates + a short final lookback (export every night).
    open_slates = {
        slate
        for slate, slate_games in by_date.items()
        if any(game.get("status") != "final" for game in slate_games)
    }
    final_slates = sorted(
        slate
        for slate, slate_games in by_date.items()
        if slate_games and all(game.get("status") == "final" for game in slate_games)
    )
    focus = set(open_slates) | set(final_slates[-10:])

    days = {}
    for slate in sorted(by_date):
        slate_games = sorted(by_date[slate], key=lambda g: (g.get("tip_utc") or "", g["id"]))
        if slate not in focus:
            days[slate] = {
                "algo": ALGO,
                "games": [
                    {
                        "id": game["id"],
                        "away": abbr.get(game["away_id"], ""),
                        "home": abbr.get(game["home_id"], ""),
                        "spread": game.get("spread"),
                        "total": game.get("total"),
                        "notes": [],
                        "missing": [],
                        "top": [],
                        "n_pass": 0,
                    }
                    for game in slate_games
                ],
                "ticket": None,
            }
            continue
        league_allowed = _league_allowed(games, stats_by_game, slate)
        matchup_board = _build_matchup_board(games, stats_by_game, players, slate)
        role_cache: dict[tuple, tuple] = {}
        game_payloads = []
        all_candidates = []
        used_kalshi = False
        for game in slate_games:
            k_props = (kalshi_by_game or {}).get(game["id"]) or []
            if k_props:
                used_kalshi = True
            view = _game_challenge(
                game,
                props_by_game.get(game["id"], []),
                avail_by_game.get(game["id"], []),
                hist,
                abbr,
                players,
                slate,
                games,
                stats_by_game,
                league_allowed,
                role_cache,
                matchup_board,
                k_props,
            )
            all_candidates.extend(view.pop("pool", []) or [])
            game_payloads.append(view)
        ticket = _grade_ticket(_ticket(all_candidates), games_by_id, stats_by_game)
        days[slate] = {
            "algo": ALGO,
            "venue": "kalshi" if used_kalshi else "dk",
            "games": game_payloads,
            "ticket": ticket,
        }
    return days


def _game_challenge(
    game,
    props,
    avail,
    hist,
    abbr,
    players,
    slate: str,
    games,
    stats_by_game,
    league_allowed: float | None,
    role_cache: dict | None = None,
    matchup_board: dict | None = None,
    kalshi_props: list[dict] | None = None,
) -> dict:
    home = abbr.get(game["home_id"], "")
    away = abbr.get(game["away_id"], "")
    use_kalshi = bool(kalshi_props)
    active_props = _kalshi_to_milestones(kalshi_props) if use_kalshi else props
    risk, out = _risk_sets(avail)
    low_total = (game.get("total") or 220) < 215
    total = game.get("total")
    spread = game.get("spread")
    missing = _missing_stars(avail, hist, players, {game["home_id"], game["away_id"]}, slate)
    missing_by_team = defaultdict(list)
    for star in missing:
        missing_by_team[star["team_id"]].append(star)
    missing_ids = {s["id"] for s in missing}
    active_ids = {
        row["player_id"]
        for row in (avail or [])
        if (row.get("status") or "").lower() in {"active", "available", ""}
    }
    # Anyone with props tonight is treated as rostered if avail is thin.
    if not active_ids:
        active_ids = {p["player_id"] for p in active_props}

    notes = []
    if use_kalshi:
        notes.append(f"Kalshi filter active ({len(active_props)} open legs: PTS, REB, AST, PRA).")
    if risk:
        names = [((players.get(pid) or {}).get("name") or pid) for pid in risk]
        notes.append(f"Excluded as legs (Day-To-Day): {', '.join(names)} — absence still feeds core uplift")
    if out:
        names = [((players.get(pid) or {}).get("name") or pid) for pid in out]
        notes.append(f"Out: {', '.join(names)}")
    debut_names = []
    avail_team = {row["player_id"]: row.get("team_id") for row in (avail or [])}
    is_final_game = game.get("status") == "final"
    for pid, person in players.items():
        prior_all = [r for r in hist.get(pid, []) if r["slate_date"] < slate]
        last_team = prior_all[-1].get("team_id") if prior_all else None
        if is_final_game:
            night = last_team or avail_team.get(pid) or person.get("team_id")
        else:
            night = avail_team.get(pid) or person.get("team_id") or last_team
        if night not in {game["home_id"], game["away_id"]}:
            continue
        info = trades.context(hist.get(pid, []), slate, night, MIN_GAMES)
        if info.get("thin") and (person.get("name") or pid):
            debut_names.append(person.get("name") or pid)
    if debut_names:
        notes.append(
            "New-team sample still thin: "
            + ", ".join(debut_names[:6])
            + " — old-team floors stay off the ticket until 8 games on this club."
        )
    if low_total:
        notes.append(f"Low total ({total}): prefer combo / peripheral floors over raw points.")
    notes.append(
        f"Dogs ≤ -{HEAVY_DOG:g} out entirely; volume/combo floors also block ≤ -{DOG_VOLUME:g} "
        f"and require role #1 on any dog/toss. Rust gate: {LAYOFF_DAYS:g}+ day layoff needs "
        f"{LAYOFF_RETURN_GAMES} games back."
    )
    ramps_by_team = {}
    for team_id in (game["home_id"], game["away_id"]):
        flags = detect_team_ramps(
            hist, players, team_id, missing_by_team.get(team_id, []), slate, None,
        )
        ramps_by_team[team_id] = flags
        for flag in flags[:4]:
            notes.append(ramp_summary(flag))

    # Opponent profiles for each side.
    opp_home = _opp_profile(games, stats_by_game, game["home_id"], slate)
    opp_away = _opp_profile(games, stats_by_game, game["away_id"], slate)
    if opp_away.get("weak"):
        notes.append(
            f"{away} defense soft ({opp_away['allowed']} pts allowed"
            + (f", totals over {opp_away['over_rate']:.0%}" if opp_away.get("over_rate") is not None else "")
            + ")"
        )
    if opp_home.get("weak"):
        notes.append(
            f"{home} defense soft ({opp_home['allowed']} pts allowed"
            + (f", totals over {opp_home['over_rate']:.0%}" if opp_home.get("over_rate") is not None else "")
            + ")"
        )

    env_by_team = {}
    for team_id in (game["home_id"], game["away_id"]):
        miss_ids = {s["id"] for s in missing_by_team.get(team_id, [])}
        env_by_team[team_id] = _absence_total_env(games, stats_by_game, hist, team_id, miss_ids, slate)
        if env_by_team[team_id].get("over_rate") is not None and miss_ids:
            notes.append(
                f"{abbr.get(team_id)} with similar stars out: totals over "
                f"{env_by_team[team_id]['over_rate']:.0%} in {env_by_team[team_id]['n']} samples"
            )

    candidates = []
    is_final = game.get("status") == "final"
    box = stats_by_game.get(game["id"])
    for prop in active_props:
        if prop.get("kind") != "milestone":
            continue
        code = CODE_FROM_MS.get(prop.get("code") or "")
        if not code:
            continue
        line = prop.get("line_num")
        if line is None:
            continue
        pid = prop["player_id"]
        if pid in risk or pid in out:
            continue
        person = players.get(pid) or {}
        avail_row = next((row for row in (avail or []) if row.get("player_id") == pid), {})
        prior_all = [r for r in hist.get(pid, []) if r["slate_date"] < slate]
        last_team = prior_all[-1].get("team_id") if prior_all else None
        if is_final:
            team_id = last_team or avail_row.get("team_id") or person.get("team_id")
        else:
            team_id = avail_row.get("team_id") or person.get("team_id") or last_team
        team = abbr.get(team_id, "")
        if team not in (home, away):
            continue
        info = trades.context(prior_all, slate, team_id, MIN_GAMES)
        if info.get("block"):
            continue
        raw_rows = [r for r in prior_all if r.get("team_id") == team_id] or prior_all
        rows = _usable_rows(raw_rows)
        if len(rows) < MIN_GAMES:
            continue
        vals = [value(r, code) for r in rows]
        minutes_list = [(r.get("seconds") or 0) / 60.0 for r in rows]
        minutes = statistics.mean(minutes_list)
        min_sd = statistics.pstdev(minutes_list) if len(minutes_list) > 1 else 0.0
        shape = _shape(vals, line)
        if not shape:
            continue
        dec = prop.get("kalshi_dec") if prop.get("kalshi_dec") is not None else american_dec(prop.get("price_a"))
        if dec is None:
            continue
        role, role_avg = _role_rank(hist, team_id, code, pid, slate, role_cache)
        opp_id = game["away_id"] if team_id == game["home_id"] else game["home_id"]
        fav_by = _fav_by(spread, team, home, away)
        is_away = team_id == game["away_id"]
        h2h = _h2h_check(rows, opp_id, code, line, shape["cushion"])
        periph = _peripheral_fit(rows, code)
        matchup = _matchup_edges(matchup_board or {}, opp_id, code, person.get("position"))
        min_streak = _minute_streak(rows)
        road = _road_split(rows, code, line, is_away)
        synergy = _teammate_synergy(
            hist, pid, team_id, code, slate, active_ids, missing_ids,
        )
        if synergy.get("partner"):
            synergy = dict(synergy)
            synergy["partner_name"] = (players.get(synergy["partner"]) or {}).get("name")
        layoff = _layoff_info(rows, slate)
        why = _blocked(
            shape, line, code, dec, minutes, min_sd, role, h2h, periph, fav_by, road,
            matchup, layoff,
        )
        is_fav = (fav_by or 0) > 0
        early = (shape["robust_f80"] or shape["f80"] or 0) - line
        facing = opp_home if team_id == game["away_id"] else opp_away
        absence = _absence_matrix(hist, team_id, pid, code, missing_by_team.get(team_id, []), slate)
        ramp = ramp_for_player(ramps_by_team.get(team_id) or [], pid)
        total_env = env_by_team.get(team_id) or {"n": 0, "over_rate": None}
        score = None
        if not why:
            score = _score(
                shape, line, code, is_fav, minutes, min_sd, low_total,
                role, absence, facing, total_env, league_allowed, h2h, periph,
                matchup, min_streak, road, synergy, ramp,
            )
        bits = _bits(
            shape, line, code, is_fav, early, low_total, role, absence, facing, total_env,
            h2h, periph, matchup, min_streak, road, synergy, ramp,
        )
        why_safe = _why_safe(
            shape, line, code, is_fav, early, role, absence, facing, h2h, matchup,
            min_streak, ramp, minutes, fav_by,
        )
        if use_kalshi and prop.get("kalshi_cents") is not None:
            bits.insert(0, f"Kalshi · {prop['kalshi_cents']}¢")
        leg = {
            "game": game["id"],
            "id": pid,
            "name": person.get("name") or pid,
            "team": team,
            "opp": away if team == home else home,
            "code": code,
            "short": SHORT[code],
            "label": LABEL[code],
            "line": line,
            "mark": f"{int(line) if float(line).is_integer() else line}+",
            "price": prop.get("price_a"),
            "dec": round(dec, 3),
            "venue": "kalshi" if use_kalshi else "dk",
            "kalshi": (
                {
                    "ticker": prop.get("kalshi_ticker"),
                    "cents": prop.get("kalshi_cents"),
                    "bid": prop.get("kalshi_bid"),
                }
                if use_kalshi
                else None
            ),
            "score": score,
            "clear": shape["clear"],
            "clear5": shape["clear5"],
            "clear10": shape["clear10"],
            "robust_clear": shape["robust_clear"],
            "cushion": shape["cushion"],
            "f80": shape["f80"],
            "f90": shape["f90"],
            "early": round(early, 1),
            "near_miss": shape["near_miss"],
            "mean": shape["mean"],
            "median": shape["median"],
            "skew": shape["skew"],
            "role": role,
            "role_avg": role_avg,
            "absence": absence if absence.get("hits") else None,
            "h2h": h2h if h2h.get("n") else None,
            "periph": periph if code in {"pr", "pa", "ra", "pra"} else None,
            "matchup": matchup if matchup.get("rank") else None,
            "min_streak": min_streak,
            "road": road if road.get("n") else None,
            "synergy": synergy if synergy.get("partner") else None,
            "ramp": ramp,
            "why_safe": why_safe,
            "opp_allowed": facing.get("allowed"),
            "n": shape["n"],
            "min": round(minutes, 1),
            "min_sd": round(min_sd, 1),
            "l5": shape["l5"],
            "vals": vals[-12:],
            "fav_by": fav_by,
            "pass": not why,
            "why": why,
            "bits": bits,
        }
        _grade_leg(leg, box, is_final)
        if leg["pass"]:
            candidates.append(leg)

    candidates.sort(key=lambda leg: (-(leg["score"] or 0), leg["dec"], leg["name"]))
    top = []
    seen = set()
    for leg in candidates:
        if leg["id"] in seen:
            continue
        seen.add(leg["id"])
        pick = dict(leg)
        pick["rank"] = len(top) + 1
        top.append(pick)
        if len(top) >= PER_GAME:
            break

    pool = [
        {
            key: leg[key]
            for key in (
                "game", "id", "name", "team", "opp", "code", "short", "label",
                "line", "mark", "price", "dec", "venue", "kalshi", "score",
                "clear", "clear5", "robust_clear", "cushion", "f80", "early",
                "bits", "l5", "role", "matchup", "min_streak", "source",
                "act", "hit", "why_safe", "ramp",
            )
            if key in leg
        }
        for leg in candidates
    ]

    return {
        "id": game["id"],
        "away": away,
        "home": home,
        "spread": spread,
        "total": total,
        "notes": notes,
        "missing": [
            {"name": s["name"], "status": s["status"], "min": s["min"], "pts": s["pts"]}
            for s in missing
        ],
        "top": top,
        "pool": pool,
        "n_pass": len(candidates),
    }


def _bits(
    shape, line, code, is_fav, early, low_total, role, absence, facing, total_env,
    h2h=None, periph=None, matchup=None, min_streak=0, road=None, synergy=None,
    ramp=None,
) -> list[str]:
    bits = [
        f"season {shape['clear']:.0%} · robust {shape['robust_clear']:.0%} · L5 {shape['clear5']:.0%} (soft)",
        f"f80 {shape['f80']} vs {line:g}+ (early {early:+.0f})",
        f"cushion {shape['cushion']} (med {shape['med_cushion']})",
    ]
    if role:
        bits.append(f"role #{role} core")
    if is_fav:
        bits.append("favorite side")
    if early >= 2:
        bits.append("half-clear cushion")
    if h2h and h2h.get("n"):
        bits.append(f"H2H {h2h['last']} on {line:g}+ ({h2h['n']}g)")
    if periph and periph.get("reb") is not None and code in {"pr", "pa", "pra"}:
        bits.append(f"reb {periph['reb']} / ast {periph['ast']} · {periph['fit']}")
    if matchup and matchup.get("label"):
        tag = "soft" if matchup.get("soft") else ("tough" if matchup.get("tough") else "mid")
        bits.append(f"opp {matchup['label']} ({tag})")
    if matchup and matchup.get("pace_up"):
        bits.append(f"pace #{matchup.get('pace_rank')}")
    if min_streak >= MINUTE_STREAK_NEED:
        bits.append(f"{MINUTE_STREAK_FLOOR:g}+ min × {min_streak}")
    if road and road.get("clear") is not None:
        bits.append(f"road clear {road['clear']:.0%} (n={road['n']})")
    if synergy and synergy.get("partner_name") and synergy.get("active"):
        bits.append(f"synergy w/ {synergy['partner_name']} (r={synergy['r']})")
    if absence.get("boost"):
        names = ", ".join(f"{h['out']} +{h['delta']}" for h in absence.get("hits", [])[:2])
        bits.append(f"absence absorb {names}")
    if ramp:
        bits.append(ramp.get("label") or "absence ramp")
    if facing.get("weak"):
        bits.append(f"soft opp D ({facing['allowed']} allowed)")
    if total_env.get("over_rate") is not None and total_env["over_rate"] >= 0.67:
        bits.append(f"absence nights over total {total_env['over_rate']:.0%}")
    if low_total and code in ("pra", "pr", "pa", "ra", "reb", "ast"):
        bits.append("low-total floor market")
    if shape.get("outlier_n"):
        bits.append(f"trimmed {shape['outlier_n']} outlier night(s)")
    return bits


def _why_safe(
    shape, line, code, is_fav, early, role, absence, facing, h2h, matchup,
    min_streak, ramp, minutes, fav_by,
) -> str:
    """Plain-language reason this floor is on the safe ticket."""
    bits = [
        f"Cleared {line:g}+ in {shape['clear']:.0%} of season games "
        f"(robust {shape['robust_clear']:.0%}), with the 20th-percentile floor at {shape['f80']} "
        f"and median cushion {shape['cushion']}.",
        f"Last five is a soft check only ({shape['clear5']:.0%} clear); the thesis is the season floor.",
    ]
    if role:
        bits.append(f"He is a season top-{role} producer in this market, not a one-night heater.")
    if minutes:
        bits.append(f"Season minutes sit at {minutes:.1f}, so the volume is role-locked rather than a cameo.")
    if min_streak >= MINUTE_STREAK_NEED:
        bits.append(f"He has already stacked {min_streak} straight {MINUTE_STREAK_FLOOR:g}+ minute games.")
    if is_fav:
        bits.append("He is on the favorite, which protects fourth-quarter minutes better than a dog script.")
    elif fav_by is not None:
        bits.append(f"Spread is {fav_by:+.1f}; the dog filter already required this floor to survive that script.")
    if early is not None and early >= 1:
        bits.append(f"The early-clear gap is {early:+.0f} versus the milestone, so a normal first half already does work.")
    if h2h and h2h.get("n"):
        bits.append(f"Head-to-head he has {h2h.get('last')} against this opponent across {h2h['n']} meeting(s).")
    if matchup and matchup.get("soft"):
        bits.append(f"The opponent is a soft positional allowance ({matchup.get('label')}).")
    if absence.get("boost"):
        names = ", ".join(hit["out"] for hit in absence.get("hits") or [])
        bits.append(f"Established absorb with {names} out, not a fringe usage lottery.")
    if ramp:
        bits.append(ramp_summary(ramp) + " That step-up is still early enough that the posted floor can lag the new role.")
    if facing.get("weak"):
        bits.append(f"Opponent defense is allowing {facing.get('allowed')} points, a volume-friendly environment.")
    bits.append(
        "The remaining risk is a cold shooting night, a freak injury exit, or an unpredicted blowout — "
        "the stacked season, minutes, matchup, and vacancy checks are what make the floor redundant."
    )
    return " ".join(bits)


def _ticket(candidates: list[dict]) -> dict | None:
    """Best 2–3 leg stack in the 2×–3× window, one player each."""
    by_player: dict[str, list] = defaultdict(list)
    by_id: dict[str, list] = defaultdict(list)
    for leg in candidates:
        by_id[leg["id"]].append(leg)
    for pid, legs in by_id.items():
        picked = []
        seen = set()
        for leg in sorted(legs, key=lambda item: (-(item.get("score") or 0), item["dec"])):
            key = (leg["code"], leg["line"])
            if key in seen:
                continue
            seen.add(key)
            picked.append(leg)
            if len(picked) >= 2:
                break
        stretch = max(legs, key=lambda item: (item["dec"], item.get("score") or 0))
        key = (stretch["code"], stretch["line"])
        if key not in seen:
            picked.append(stretch)
        by_player[pid] = picked
    ranked_players = sorted(
        by_player.keys(),
        key=lambda pid: (-max((leg.get("score") or 0) for leg in by_player[pid]), pid),
    )
    pool = []
    for pid in ranked_players:
        pool.extend(by_player[pid])
        if len(pool) >= TOP_POOL:
            break
    if len(by_player) < 2:
        return None

    best = None
    for n in (3, 2):
        if len(by_player) < n:
            continue
        for combo in combinations(pool, n):
            if len({leg["id"] for leg in combo}) != n:
                continue
            payout = 1.0
            for leg in combo:
                payout *= leg["dec"]
            if payout < PAYOUT_MIN or payout > PAYOUT_MAX:
                continue
            # Joint clear uses robust season clear when present.
            gclear = 1.0
            for leg in combo:
                gclear *= leg.get("robust_clear") or leg["clear"]
            gclear **= 1 / n
            teams = len({leg["team"] for leg in combo})
            avg_score = sum(leg["score"] or 0 for leg in combo) / n + 0.12 * teams
            target_fit = 1 - min(abs(payout - 2.3) / 1.0, 1.0)
            over_two = 0.25 if payout >= PAYOUT_TARGET else 0.0
            rank = avg_score + gclear * 2 + target_fit * 0.4 + over_two
            item = {
                "n": n,
                "payout": round(payout, 3),
                "gclear": round(gclear, 3),
                "score": round(rank, 3),
                "legs": [
                    {
                        "game": leg["game"],
                        "id": leg["id"],
                        "name": leg["name"],
                        "team": leg["team"],
                        "opp": leg["opp"],
                        "code": leg["code"],
                        "short": leg["short"],
                        "line": leg["line"],
                        "mark": leg["mark"],
                        "price": leg["price"],
                        "dec": leg["dec"],
                        "venue": leg.get("venue"),
                        "kalshi": leg.get("kalshi"),
                        "clear": leg["clear"],
                        "clear5": leg["clear5"],
                        "robust_clear": leg.get("robust_clear"),
                        "cushion": leg["cushion"],
                        "f80": leg["f80"],
                        "early": leg["early"],
                        "bits": leg["bits"],
                        "why_safe": leg.get("why_safe"),
                        "ramp": leg.get("ramp"),
                        "l5": leg["l5"],
                        "role": leg.get("role"),
                        "act": leg.get("act"),
                        "hit": leg.get("hit"),
                    }
                    for leg in combo
                ],
            }
            if best is None or item["score"] > best["score"]:
                best = item
    return best


def enrich_with_shine(
    challenge_day: dict | None,
    anchor_day: dict | None,
    kalshi_by_game: dict[str, list[dict]] | None = None,
    stats_by_game: dict | None = None,
    games_by_id: dict | None = None,
) -> dict | None:
    """Fold Shine top-5 safer rungs into the Challenge ticket pool when they clear."""
    if not challenge_day:
        return challenge_day
    if not anchor_day:
        return challenge_day
    kalshi_only = challenge_day.get("venue") == "kalshi"
    kalshi_lookup: dict[tuple[str, str, str, float], dict] = {}
    if kalshi_by_game:
        for gid, rows in kalshi_by_game.items():
            for row in rows:
                if row.get("line_num") is not None and row.get("yes_ask") is not None:
                    kalshi_lookup[(gid, row["player_id"], row["code"], float(row["line_num"]))] = row
    games = (anchor_day.get("games") or {})
    refs = anchor_day.get("picks") or []
    legs = []
    for view in games.values():
        legs.extend(view.get("legs") or [])
    shine_pool = []
    for ref in refs:
        leg = next(
            (
                item for item in legs
                if item.get("game") == ref.get("game")
                and item.get("id") == ref.get("id")
                and item.get("code") == ref.get("code")
            ),
            None,
        )
        if not leg:
            continue
        safer = None
        play = leg.get("play") or {}
        pegs = leg.get("pegs") or []
        if play.get("safer") is not None and play["safer"] < len(pegs):
            safer = pegs[play["safer"]]
        if not safer:
            continue
        mark_line = safer.get("line")
        if mark_line is None:
            continue
        k_row = kalshi_lookup.get((leg["game"], leg["id"], leg["code"], float(mark_line)))
        if kalshi_only:
            if not k_row or not k_row.get("yes_ask") or k_row["yes_ask"] <= 0.01 or k_row["yes_ask"] >= 0.99:
                continue
            dec = round(1.0 / k_row["yes_ask"], 3)
            cents = round(k_row["yes_ask"] * 100)
            price = f"{cents}¢"
            venue = "kalshi"
            kalshi_meta = {
                "ticker": k_row.get("ticker"),
                "cents": cents,
                "bid": round(k_row["yes_bid"] * 100) if k_row.get("yes_bid") is not None else None,
            }
        else:
            if not safer.get("dec"):
                continue
            dec = round(float(safer["dec"]), 3)
            price = safer.get("price")
            venue = "dk"
            kalshi_meta = None
        if dec < DEC_MIN or dec > DEC_MAX:
            continue
        fav_by = leg.get("fav_by") or 0
        # Shine safer into Challenge still respects the tighter dog-volume gate.
        if fav_by <= -HEAVY_DOG or fav_by <= -DOG_VOLUME:
            continue
        if fav_by <= 0:
            continue  # Challenge ticket is favorite-side first
        # Safer rung clear from season peg counts.
        n = leg.get("n") or 0
        k = safer.get("k")
        clear = (k / n) if n and k is not None else leg.get("p_over")
        if clear is None or clear < CLEAR_MIN:
            continue
        item = {
            "game": leg["game"],
            "id": leg["id"],
            "name": leg["name"],
            "team": leg["team"],
            "opp": leg.get("opp"),
            "code": leg["code"],
            "short": SHORT.get(leg["code"], leg.get("short")),
            "label": LABEL.get(leg["code"], leg.get("label")),
            "line": mark_line,
            "mark": f"{int(mark_line) if float(mark_line).is_integer() else mark_line}+",
            "price": price,
            "dec": dec,
            "venue": venue,
            "kalshi": kalshi_meta,
            "score": (leg.get("score") or 0) + 0.5,  # slight Shine priority into ticket search
            "clear": round(clear, 3),
            "clear5": safer.get("k10"),
            "robust_clear": round(clear, 3),
            "cushion": round(leg.get("mean", 0) - ((mark_line or 0) - 0.5), 1) if mark_line is not None else 0,
            "f80": leg.get("floors", {}).get("f80") if isinstance(leg.get("floors"), dict) else None,
            "early": None,
            "bits": (
                ([f"Kalshi · {kalshi_meta['cents']}¢"] if kalshi_meta else [])
                + [f"Shine safer · setup {(leg.get('setup') or {}).get('score')}", f"season clear {clear:.0%}"]
            ),
            "why_safe": (
                f"Shine safer rung {mark_line:g}+ cleared {clear:.0%} of his season. "
                f"Same market as the main line, one step down, with setup {(leg.get('setup') or {}).get('score')}. "
                "Safe here means the lower rung still has season support, not that a miss is impossible."
            ),
            "ramp": leg.get("ramp"),
            "l5": (leg.get("vals") or [])[-5:],
            "role": None,
            "source": "shine",
            "act": leg.get("act"),
            "hit": safer.get("hit"),
        }
        if item["hit"] is None and games_by_id and stats_by_game:
            g = games_by_id.get(leg["game"]) or {}
            _grade_leg(item, stats_by_game.get(leg["game"]), g.get("status") == "final")
        shine_pool.append(item)

    challenge_day = dict(challenge_day)
    challenge_day["shine"] = [
        {
            "name": s["name"],
            "mark": s["mark"],
            "short": s["short"],
            "dec": s["dec"],
            "clear": s["clear"],
            "venue": s.get("venue"),
            "act": s.get("act"),
            "hit": s.get("hit"),
        }
        for s in shine_pool
    ]
    # Rebuild ticket from existing game pools + shine safer.
    pool = []
    for game in challenge_day.get("games") or []:
        # top legs already scored; recover via ticket legs + tops as seed
        for leg in game.get("top") or []:
            item = dict(leg)
            item.setdefault("source", "challenge")
            pool.append(item)
    pool.extend(shine_pool)
    # Also keep prior ticket legs so we don't lose stretch options.
    prior = challenge_day.get("ticket") or {}
    for leg in prior.get("legs") or []:
        item = dict(leg)
        item.setdefault("score", 10)
        item.setdefault("source", "challenge")
        pool.append(item)
    ticket = _ticket(pool)
    if ticket:
        if games_by_id and stats_by_game:
            ticket = _grade_ticket(ticket, games_by_id, stats_by_game)
        challenge_day["ticket"] = ticket
    return challenge_day
