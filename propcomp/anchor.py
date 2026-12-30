"""Anchor: who is set up to produce tonight, and where the posted line adds cushion.

The season is walked in date order. Every number attached to a game uses only
games played before it, so the published record is a walk-forward test.

Shine picks are ranked from predictive edge only: role, minutes, ball equity,
teammate/opponent availability, opponent allowance by position, pace,
return/comeback nights, usage soak when stars return, fragile thin favorites,
game totals, and H2H production. Posted sportsbook lines are not required to
make a pick and do not drive the ranking — they surface after as juice
(cushion, moved-down numbers, safer/reach rungs). Setup score is a rare,
weighted edge tally, not an equal-weight checklist of line comparisons. See
README for the backtest.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import defaultdict
from datetime import date as _date

from propcomp.db import ROOT
from propcomp.ramp import detect_team_ramps, ramp_for_player, ramp_summary
from propcomp.research import displacement_index, displacement_profile, game_research, opportunity_flags, veteran_profile
from propcomp import trades

CODES = ("pts", "reb", "ast", "pra", "pr", "pa", "ra")
FIELDS = {
    "pts": ("pts",),
    "reb": ("reb",),
    "ast": ("ast",),
    "pra": ("pts", "reb", "ast"),
    "pr": ("pts", "reb"),
    "pa": ("pts", "ast"),
    "ra": ("reb", "ast"),
}
LABEL = {
    "pts": "Points",
    "reb": "Rebounds",
    "ast": "Assists",
    "pra": "Pts+Reb+Ast",
    "pr": "Pts+Reb",
    "pa": "Pts+Ast",
    "ra": "Reb+Ast",
}
SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
LADDER = {code: f"{code}_ms" for code in CODES}
PICK_CODES = ("pts", "pra", "pr", "pa")   # scoring lines; rebound and assist floors lost money in the backtest

MIN_GAMES = 10          # prior games before a floor is trusted
ROLE_RANK = 3           # top three on his team in the stat
ROLE_MINUTES = 28.0     # season minutes average
CLEAR_FLOOR = 0.90      # share of season games at or over the rung
PRICE_LOW = 1.08        # decimal price window for a leg
PRICE_HIGH = 1.30
RAISED_SD = 0.15        # main line above his last five posted lines, in SDs (juice only)
PICKS = 5               # top five of the night on the Shine board
PER_GAME = 3            # allow denser slates to fill the nightly five
BLOWOUT = 18            # final margin where starters lose minutes
SIGMA_DEFAULT = 13.5    # spread miss, in points, until the season has its own
BLEND = (-0.069, 0.651, 0.254)   # intercept, book price, season clear rate (log-odds)
SETUP_MIN = 4           # predictive edge a pick needs (rarer / more meaningful than old +3)
SETUP_CLEAR_LEAD = 3    # clear fav leads can clear the pool at this edge
SETUP_HOT = 5           # UI punches setup highlighting at this edge or higher
SAFER_CLEAR = 0.80      # season clear rate for the safer rung under the line
REACH_MAX = 3.5         # longest decimal price shown as the reach rung
OVER_PRICE = 0.5238     # implied chance used when the over price is not posted (-110)
# Display chance for a rung: history-first. Book price is a light prior only —
# ranking uses p_pred (season clear at the mark) and never needs a posted line.
# intercept, book logit, history logit, edge score
SHINE = (-0.28, 0.30, 0.58, 0.06)
MAP_RANK = 5            # deepest team rank shown on the coverage map
MAP_MINUTES = 20.0
LEAD_SD = 1.15          # widens each scorer's spread so the lead chances are calibrated
LEAD_BUCKETS = (0.05, 0.15, 0.30, 0.45, 0.60, 0.75)
# Ball-equity gates: stay on the side expected to win, on lead or support scorers.
EQUITY_FAV = 0.22       # min lead chance on the favorite (lead or #2 support)
EQUITY_TOSS = 0.30      # min lead chance when the spread is under 3
EQUITY_CLEAR = 0.50     # clear lead: may pass at SETUP_CLEAR_LEAD on the favorite
LEAD_RANK_BONUS = 0.12  # added to pick rank per point of lead chance
FAV_RANK_BONUS = 0.03   # added to pick rank when the leg is on the favorite
EDGE_RANK_BONUS = 0.025 # added to pick rank per point of predictive edge
ALLOW_SOFT_RANK = 10
ALLOW_TOUGH_FROM = 21
PACE_SOFT_RANK = 10
VACANCY_STRONG = 14.0
VACANCY_SOFT = 8.0
RETURN_GAP = 7          # days since last game → return / comeback night
RETURN_STAR = 14.0      # season PPG that marks a returning star (boost + soak)
FRAGILE_SPREAD = 4.5    # thin favorites that just got crushed are not "safe"
REMATCH_LOSS = 12       # prior H2H loss margin that flags a fragile rematch
FORM_LOSS = 15          # last-game loss margin that flags form collapse
TOTAL_SOFT = 228.0      # moderately high totals help scoring volume
TOTAL_PRICED = 232.0    # at or above this the book has already inflated player lines (backtest: 43.6% overs)
LOPSIDED = 6.0          # |spread| at or above this cleared overs 54% vs 47% on closer games (both halves)
RIGID_MIN_SD = 3.0      # minutes spread under this leaves no upside (backtest: 43.5% overs)
# Locked safe: the safer rung only counts when the room under the line is real.
# Chosen from the season backtest; every neighbouring cell hit 88%+ in both halves.
SAFE_CLEAR = 0.90       # share of season games at or over the safer rung
SAFE_CUSHION = 1.1      # SDs between the posted line and the safer rung
SAFE_K10 = 10           # cleared in each of his last ten
LOCK_MAX = 12           # locked safe list length each night
CUSHION_JUICE = 2.5     # median − line for a cushion badge
CARRY_BUCKETS = (0.15, 0.35, 0.6, 0.9, 1.2)
CARRY_PRIOR = (0.38, 0.45, 0.50, 0.66, 0.73, 0.77)
NARRATIVES = ROOT / "data" / "narratives.json"
EQUITY_WHY = "Needs the favored side and lead or support ball equity"
FRAGILE_WHY = "Fragile favorite: thin spread after a bad loss or rematch blowout"


def value(row: dict, code: str):
    return sum((row.get(field) or 0) for field in FIELDS[code])


def american_prob(price) -> float | None:
    try:
        number = int(str(price).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if number == 0:
        return None
    return (-number) / ((-number) + 100) if number < 0 else 100 / (number + 100)


def decimal_odds(price) -> float | None:
    try:
        number = int(str(price).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if number == 0:
        return None
    return 1 + 100 / (-number) if number < 0 else 1 + number / 100


def american_from_prob(prob: float) -> str:
    prob = min(max(prob, 0.01), 0.99)
    if prob >= 0.5:
        return f"-{round(100 * prob / (1 - prob))}"
    return f"+{round(100 * (1 - prob) / prob)}"


def clean_ladder(ladder: list[tuple[float, str]], anchor: float, tol: float = 0.012) -> list[tuple[float, str]]:
    """Keep the rungs that form one full-game ladder around the main number.

    The feed files some first-quarter rungs under the full-game market. They show
    up as a cheap block below the real ladder, so the walk down stops at the first
    rung priced longer than the one above it.
    """
    points = []
    for rung, price in sorted(ladder):
        prob = american_prob(price)
        if prob is not None:
            points.append((rung, price, prob))
    if not points:
        return []
    start = min(range(len(points)), key=lambda index: abs(points[index][0] - (anchor + 0.5)))
    if not 0.25 <= points[start][2] <= 0.80:
        return []
    keep = [points[start]]
    last = points[start][2]
    for index in range(start - 1, -1, -1):
        if points[index][2] < last - tol:
            break
        if points[index][2] < last:
            continue
        keep.append(points[index])
        last = points[index][2]
    last = points[start][2]
    for index in range(start + 1, len(points)):
        if points[index][2] > last + tol:
            continue
        keep.append(points[index])
        last = min(last, points[index][2])
    keep.sort()
    return [(rung, price) for rung, price, _ in keep]


def _mean(values):
    return sum(values) / len(values) if values else None


def _sd(values) -> float:
    if len(values) < 2:
        return 0.0
    mid = _mean(values)
    return math.sqrt(sum((item - mid) ** 2 for item in values) / (len(values) - 1))


def _quantile(values, q):
    ordered = sorted(values)
    if not ordered:
        return None
    spot = (len(ordered) - 1) * q
    low = int(math.floor(spot))
    high = min(low + 1, len(ordered) - 1)
    part = spot - low
    return ordered[low] * (1 - part) + ordered[high] * part


def _skew(values) -> float:
    count = len(values)
    if count < 3:
        return 0.0
    mid = _mean(values)
    spread = _sd(values)
    if not spread:
        return 0.0
    return (count / ((count - 1) * (count - 2))) * sum(((item - mid) / spread) ** 3 for item in values)


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _logit(prob: float) -> float:
    prob = min(max(prob, 1e-4), 1 - 1e-4)
    return math.log(prob / (1 - prob))


def _blend(implied: float, history: float) -> float:
    return 1 / (1 + math.exp(-(BLEND[0] + BLEND[1] * _logit(implied) + BLEND[2] * _logit(history))))


def _chance(implied: float, history: float, setup: int) -> float:
    """Display chance for a rung: season record first, book price as a light prior."""
    a, b, c, d = SHINE
    return 1 / (1 + math.exp(-(a + b * _logit(implied) + c * _logit(history) + d * setup)))


def _pos_bucket(position: str | None) -> str:
    text = (position or "").upper()
    if "C" in text and "F" not in text and "G" not in text:
        return "C"
    if "G" in text and "F" not in text:
        return "G"
    if "F" in text:
        return "F"
    if "C" in text:
        return "C"
    if "G" in text:
        return "G"
    return "F"


def _allowance_code(code: str) -> str:
    if code == "pa":
        return "ast"
    if code == "pr":
        return "reb"
    if code == "ra":
        return "reb"
    if code in {"pts", "reb", "ast", "pra"}:
        return code
    return "pts"


def _build_matchup_board(games, stats_by_game, players, slate: str) -> dict:
    """Opponent allowance ranks (overall + by G/F/C) and pace, using only prior finals."""
    totals: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    pace: dict[str, list[float]] = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        box = stats_by_game.get(game["id"]) or {}
        home_pts = game.get("home_score")
        away_pts = game.get("away_score")
        if home_pts is None or away_pts is None:
            home_pts = sum((row.get("pts") or 0) for row in box.values() if row.get("team_id") == game["home_id"])
            away_pts = sum((row.get("pts") or 0) for row in box.values() if row.get("team_id") == game["away_id"])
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
            rows.append((team_id, _mean(vals), len(vals)))
        rows.sort(key=lambda item: -item[1])
        out = {}
        count = len(rows)
        for index, (team_id, mean, sample) in enumerate(rows, start=1):
            out[team_id] = {"rank": index, "n_teams": count, "mean": round(mean, 2), "sample": sample}
        return out

    board = {
        "pts": rank_map("pts"), "reb": rank_map("reb"), "ast": rank_map("ast"), "pra": rank_map("pra"),
        "pace": {},
    }
    for bucket in ("G", "F", "C"):
        for stat in ("pts", "reb", "ast", "pra"):
            board[f"{stat}_{bucket}"] = rank_map(f"{stat}_{bucket}")
    pace_rows = [
        (team_id, _mean(vals), len(vals))
        for team_id, vals in pace.items() if len(vals) >= 5
    ]
    pace_rows.sort(key=lambda item: -item[1])
    for index, (team_id, mean, sample) in enumerate(pace_rows, start=1):
        board["pace"][team_id] = {
            "rank": index, "n_teams": len(pace_rows), "mean": round(mean, 1), "sample": sample,
        }
    return board


def _matchup_edges(board: dict, opp_id: str, code: str, position: str | None) -> dict:
    bucket = _pos_bucket(position)
    base = _allowance_code(code)
    cell = (board.get(f"{base}_{bucket}") or {}).get(opp_id) or (board.get(base) or {}).get(opp_id)
    pace = (board.get("pace") or {}).get(opp_id)
    soft = bool(cell and cell["rank"] <= ALLOW_SOFT_RANK)
    tough = bool(cell and cell["rank"] >= max(ALLOW_TOUGH_FROM, (cell.get("n_teams") or 30) - 9))
    pace_up = bool(pace and pace["rank"] <= PACE_SOFT_RANK)
    return {
        "bucket": bucket, "metric": base,
        "rank": (cell or {}).get("rank"), "n_teams": (cell or {}).get("n_teams"),
        "mean": (cell or {}).get("mean"), "soft": soft, "tough": tough,
        "pace_rank": (pace or {}).get("rank"), "pace_up": pace_up,
        "label": (f"#{cell['rank']} {base} to {bucket}" if cell else None),
    }


def _h2h_mean(rows: list[dict], opp_id: str, code: str):
    faced = [value(row, code) for row in rows if row.get("opp_id") == opp_id]
    if len(faced) < 2:
        return None, len(faced)
    return _mean(faced), len(faced)


def _edge(
    miss_pts, opp_miss, matchup, min_mean, min_sd, share, share5, h2h_mean, h2h_n, mid, spread,
    *,
    return_gap=None,
    return_soak=None,
    fav_by=None,
    code=None,
    total=None,
    rematch_margin=None,
    last_margin=None,
) -> dict:
    """Predictive edge for tonight — weighted, line-free. High scores should be rare.

    Extra signals (learned from misses): return/comeback nights, usage soak when a
    star returns, thin favorites after a blowout, grind totals, and opponent outs
    that do not soften a tough positional matchup.
    """
    plus, minus = [], []
    score = 0
    if VACANCY_STRONG <= miss_pts < 45:
        plus.append({"t": "Teammate vacancy", "tip": f"About {miss_pts:.0f} points a game are out of the lineup — real spare usage."})
        score += 2
    elif VACANCY_SOFT <= miss_pts < VACANCY_STRONG:
        plus.append({"t": "Some vacancy", "tip": f"About {miss_pts:.0f} points a game are missing from the lineup."})
        score += 1
    if miss_pts < 5:
        minus.append({"t": "Full lineup", "tip": "Nobody of note is out, so there are no spare shots."})
        score -= 2

    rank = (matchup or {}).get("rank")
    tough = bool(matchup and matchup.get("tough"))
    if matchup and matchup.get("soft") and rank is not None:
        weight = 2 if rank <= 8 else 1
        plus.append({"t": f"Soft matchup {matchup.get('label') or ''}".strip(), "tip": f"Opponent ranks {rank} of {matchup.get('n_teams')} allowing {matchup.get('metric')} to {matchup.get('bucket')}s (1 = softest)."})
        score += weight
    if tough:
        minus.append({"t": f"Tough matchup {matchup.get('label') or ''}".strip(), "tip": f"Opponent ranks {rank} of {matchup.get('n_teams')} allowing {matchup.get('metric')} to {matchup.get('bucket')}s."})
        score -= 2
    if matchup and matchup.get("pace_up"):
        plus.append({"t": f"Up-tempo opp #{matchup.get('pace_rank')}", "tip": "Opponent plays at a top-10 pace — more possessions for volume props."})
        score += 1

    if min_mean is not None and min_mean >= 32 and min_sd is not None and RIGID_MIN_SD <= min_sd <= 5.5:
        plus.append({"t": "Locked minutes", "tip": f"Averages {min_mean:.1f} minutes with a tight spread ({(min_sd or 0):.1f})."})
        score += 1
    elif min_sd is not None and min_sd < RIGID_MIN_SD:
        minus.append({
            "t": "Rigid minutes",
            "tip": f"Minutes barely move ({min_sd:.1f} SD). The line already prices them, so there is no upside minutes night. Overs cleared 43% in the backtest.",
        })
        score -= 1
    if share is not None and share >= 0.20:
        plus.append({"t": "High usage", "tip": f"Takes {share:.0%} of his team's shots, free throws, and turnovers."})
        score += 1
    elif share is not None and share5 is not None and share5 >= share + 0.03 and share5 >= 0.16:
        plus.append({"t": "Usage rising", "tip": f"Season share {share:.0%}; last five {share5:.0%}."})
        score += 1

    # Opponent outs only help when the matchup is not already tough — missing stars
    # does not mean the remaining core is soft (ORL without Paolo/Franz still crushed PHI).
    if opp_miss is not None and opp_miss >= VACANCY_STRONG:
        if tough:
            minus.append({
                "t": "Opp outs, still tough D",
                "tip": f"Opponent is missing about {opp_miss:.0f} PPG of rotation, but still ranks tough by position — outs alone are not a soft matchup.",
            })
            score -= 1
        else:
            plus.append({"t": "Opp thinned out", "tip": f"Opponent is missing about {opp_miss:.0f} points a game of rotation production."})
            score += 1

    # A star's return is shown as a tag but carries no weight: 62 returner legs went
    # over 37% at the line (minutes limits), and the sample is too thin to score it.

    soak = [item for item in (return_soak or []) if (item.get("pts") or 0) >= RETURN_STAR]
    if soak:
        names = ", ".join(item["name"] for item in soak[:2])
        minus.append({
            "t": "Star back — soak",
            "tip": f"{names} returning. Usage that filled the gap while they were out gets squeezed. Teammates cleared overs 43% in the second half of the season.",
        })
        score -= 1

    scoring = code in PICK_CODES if code else True
    if scoring and total is not None:
        if total >= TOTAL_PRICED:
            minus.append({
                "t": f"Total priced in {total:g}",
                "tip": "At 232+ the book has already inflated player lines. Overs cleared 44% there (47% and 42% in the two halves of the season).",
            })
            score -= 1
        elif total >= TOTAL_SOFT:
            plus.append({"t": f"High total {total:g}", "tip": "Posted total sits in a volume environment for scoring props."})
            score += 1
    if scoring and fav_by is not None and abs(fav_by) >= LOPSIDED:
        plus.append({
            "t": "Lopsided script",
            "tip": "Spreads of 6+ cleared overs 54% in both halves of the season, against 47% on closer games. Lines over-discount blowout minutes.",
        })
        score += 1

    fragile = False
    thin_fav = fav_by is not None and 0 < fav_by < FRAGILE_SPREAD
    if thin_fav and rematch_margin is not None and rematch_margin <= -REMATCH_LOSS:
        fragile = True
        minus.append({
            "t": "Rematch after blowout",
            "tip": f"Lost the last meeting by {abs(rematch_margin):.0f} as a short favorite setup. Script risk is real — not a safe floor.",
        })
        score -= 2
    elif thin_fav and last_margin is not None and last_margin <= -FORM_LOSS:
        fragile = True
        minus.append({
            "t": "Fragile favorite",
            "tip": f"Thin favorite after a {abs(last_margin):.0f}-point loss last time out. Do not treat as a locked script.",
        })
        score -= 2

    if h2h_mean is not None and h2h_n >= 2 and mid and spread:
        if h2h_mean >= mid + 0.2 * spread:
            plus.append({"t": "H2H production", "tip": f"Averaged {h2h_mean:.1f} in {h2h_n} games vs this opponent (season {mid:.1f})."})
            score += 1
        elif h2h_mean <= mid - 0.25 * spread:
            minus.append({"t": "H2H soft", "tip": f"Averaged {h2h_mean:.1f} in {h2h_n} games vs this opponent (season {mid:.1f})."})
            score -= 1

    return {"score": score, "plus": plus, "minus": minus, "fragile": fragile}


def _juice(line, line_avg, spread, open_line, mid, median) -> dict | None:
    """Posted-line context only: cushion and last-minute juice. Never gates a pick."""
    if line is None:
        return None
    badges = []
    cushion = (median - line) if median is not None else None
    if cushion is not None and cushion >= CUSHION_JUICE:
        badges.append({"t": f"Cushion +{cushion:.1f}", "tip": f"Season median {median:.1f} vs posted {line:g}. Juice for the over, not a reason he was picked.", "k": "good"})
    elif cushion is not None and cushion <= -1.5:
        badges.append({"t": f"Tight {cushion:.1f}", "tip": f"Posted {line:g} sits above his season median ({median:.1f}). Prefer a safer rung if you play him.", "k": "warn"})
    shift = (line - line_avg) / spread if (line_avg is not None and spread) else None
    if shift is not None and shift <= -0.05:
        badges.append({"t": "Line under recent", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}.", "k": "good"})
    if shift is not None and shift >= RAISED_SD:
        badges.append({"t": "Line raised", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}.", "k": "warn"})
    move = (line - open_line) if open_line is not None else 0.0
    if move <= -0.5:
        badges.append({"t": "Moved down", "tip": f"Opened {open_line:g}, now {line:g}. Last-minute cushion.", "k": "good"})
    if move >= 0.5:
        badges.append({"t": "Moved up", "tip": f"Opened {open_line:g}, now {line:g}.", "k": "warn"})
    if mid is not None and spread:
        gap = (line - mid) / spread
        if gap < -0.05:
            badges.append({"t": "Under season avg", "tip": f"Posted {line:g} against a season average of {mid:.1f}.", "k": "good"})
        if gap >= 0.15:
            badges.append({"t": "Over season avg", "tip": f"Posted {line:g} against a season average of {mid:.1f}.", "k": "warn"})
    return {"cushion": _round(cushion), "move": round(move, 1), "badges": badges}


def _lead_chances(scorers: list[tuple[float, float]]) -> list[float]:
    """Chance each scorer finishes with the team high, from a projection and a spread apiece."""
    spreads = [max(3.0, spread * LEAD_SD) for _, spread in scorers]
    out = []
    for index, (mid, _) in enumerate(scorers):
        own = spreads[index]
        total = 0.0
        for step in range(0, 141):
            points = step * 0.5
            weight = math.exp(-0.5 * ((points - mid) / own) ** 2) / own
            for other, (other_mid, _) in enumerate(scorers):
                if other != index:
                    weight *= _phi((points - other_mid) / spreads[other])
            total += weight
        out.append(total)
    whole = sum(out) or 1.0
    return [item / whole for item in out]


def _lead_bucket(chance: float) -> int:
    for index, edge in enumerate(LEAD_BUCKETS):
        if chance < edge:
            return index
    return len(LEAD_BUCKETS)


def _floor_level(values, share: float):
    """Highest whole number he reached in at least `share` of his games."""
    count = len(values)
    best = None
    for level in sorted({int(item) for item in values}):
        if level <= 0:
            continue
        if sum(item >= level for item in values) / count >= share:
            best = level
    return best


def _round(number, places=1):
    return None if number is None else round(number, places)


def _parse_spread(text: str | None, home: str, away: str):
    """Return (favorite abbr, points) from 'BOS -5.5'."""
    if not text:
        return None, None
    match = re.match(r"^(\S+)\s+(-?\d+(?:\.\d+)?)$", text.strip())
    if match:
        return match.group(1), abs(float(match.group(2)))
    if text.strip().upper() in {"EVEN", "PK", "PICK"}:
        return None, 0.0
    return None, None


def _to_float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


class _Tally:
    def __init__(self):
        self.n = 0
        self.hit = 0
        self.pay = 0.0

    def add(self, hit: bool, dec: float) -> None:
        self.n += 1
        if hit:
            self.hit += 1
            self.pay += dec

    def out(self) -> dict:
        return {
            "n": self.n,
            "hit": self.hit,
            "rate": round(self.hit / self.n, 4) if self.n else None,
            "roi": round(self.pay / self.n - 1, 4) if self.n else None,
        }


class _Season:
    """Everything known before the game being read."""

    def __init__(self):
        self.hist = defaultdict(list)            # player -> box rows, oldest first
        self.played = defaultdict(set)           # player -> game ids
        self.team_games = defaultdict(list)      # team -> game ids
        self.team_sorted = {}                    # (game, team) -> {code: values high to low}
        self.line_hist = defaultdict(list)       # (player, code) -> closing main lines
        self.allowed = defaultdict(list)         # team -> [{code: total allowed}]
        self.star_ratio = defaultdict(list)      # team -> lead scorers' points over their average
        self.last_date = {}
        self.margins = defaultdict(list)         # team -> margins
        self.spread_miss = []                    # favorite margin minus spread
        self.fav_games = []                      # (spread, favorite margin)
        self.h2h = defaultdict(list)
        self.carry_gap = defaultdict(lambda: [0, 0])
        self.carry_team = defaultdict(lambda: [0, 0])
        self.carry_all = [0, 0]
        self.outscored = defaultdict(list)       # player -> [(pts held, pra held)]
        self.team_load = {}                      # (game, team) -> shots and turnovers used
        self.lead_cal = defaultdict(lambda: [0, 0.0, 0])   # chance bucket -> [seen, chance summed, led]
        self.lead_fav = [0, 0]                   # [team games, most likely scorer led]
        self.disp_index = None
        self.disp_slate = None


def build(games, props_by_game, stats_by_game, teams, players, avail_by_game) -> tuple[dict, dict]:
    """Return ({date: anchor payload}, season record)."""
    abbr = {team_id: (row.get("abbr") or "") for team_id, row in teams.items()}
    season = _Season()
    narratives = _load_narratives()
    by_date = defaultdict(list)
    for game in games:
        by_date[game["slate_date"]].append(game)

    record = {
        "pool": _Tally(), "bedrock": _Tally(), "ninety": _Tally(),
        "control": _Tally(), "blind": _Tally(),
        "raised": _Tally(), "boards": _Tally(),
        "grade_star": _Tally(), "grade_core": _Tally(),
        "script_low": _Tally(), "script_mid": _Tally(), "script_high": _Tally(),
        "pick_main": _Tally(), "pick_down": _Tally(), "pick_safer": _Tally(), "pick_reach": _Tally(),
        "shine_main": _Tally(), "shine_down": _Tally(), "shine_safer": _Tally(), "shine_reach": _Tally(),
        "locked": _Tally(),
        "setup": defaultdict(_Tally),
    }
    nights = []
    days = {}
    for slate in sorted(by_date):
        slate_games = sorted(by_date[slate], key=lambda item: (item.get("tip_utc") or "", item["id"]))
        matchup_board = _build_matchup_board(games, stats_by_game, players, slate)
        payload_games = {}
        eligible = []
        extra = []
        for game in slate_games:
            view, legs = _read_game(
                game, props_by_game.get(game["id"], []), stats_by_game.get(game["id"], {}),
                avail_by_game.get(game["id"], []), season, abbr, players, narratives, record,
                matchup_board,
            )
            payload_games[game["id"]] = view
            eligible.extend(leg for leg in legs if leg["status"] == "pool")
            extra.extend(leg for leg in legs if leg["status"] != "pool" and _fill_ok(leg))
        picks = _pick(eligible, extra)
        for index, leg in enumerate(picks):
            leg["status"] = "pick"
            leg["pick"] = index + 1
        graded = [leg for leg in picks if leg.get("act") is not None]
        for leg in graded:
            for tier in ("main", "down", "safer", "reach"):
                peg = _peg(leg, tier)
                if peg and peg.get("dec") and peg.get("hit") is not None:
                    record[f"pick_{tier}"].add(peg["hit"], peg["dec"])
        graded_main = [leg for leg in graded if _peg(leg, "main") and _peg(leg, "main").get("hit") is not None]
        if graded_main and len(graded_main) == len(picks):
            nights.append({
                "date": slate,
                "legs": [
                    {
                        "name": leg["name"], "team": leg["team"], "code": leg["code"],
                        "line": leg["line"], "act": leg["act"], "hit": _peg(leg, "main")["hit"],
                        "safer": (_peg(leg, "safer") or {}).get("line"),
                        "safer_hit": (_peg(leg, "safer") or {}).get("hit"),
                    }
                    for leg in graded_main
                ],
                "main_hit": sum(bool(_peg(leg, "main")["hit"]) for leg in graded_main),
                "n": len(graded_main),
            })
        days[slate] = {
            "picks": [_pick_ref(leg) for leg in picks],
            "locked": [_pick_ref(leg) for leg in _locked(eligible, extra, payload_games)],
            "games": payload_games,
        }
        for game in slate_games:
            if game["status"] == "final":
                _absorb(game, props_by_game.get(game["id"], []), stats_by_game.get(game["id"], {}), season, abbr)

    return days, _record_out(record, nights, season)


def _load_narratives() -> list[dict]:
    try:
        data = json.loads(NARRATIVES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in (data.get("tags") if isinstance(data, dict) else data) or [] if isinstance(item, dict)]


def _narrative_tags(narratives, name: str, team: str, opp: str, slate: str) -> list[dict]:
    out = []
    for item in narratives:
        if item.get("player") and item["player"].lower() != name.lower():
            continue
        if item.get("team") and item["team"] != team:
            continue
        if item.get("opp") and item["opp"] != opp:
            continue
        if item.get("date") and item["date"] != slate:
            continue
        if item.get("from") and slate < item["from"]:
            continue
        if item.get("to") and slate > item["to"]:
            continue
        if not (item.get("player") or item.get("team") or item.get("date") or item.get("opp")):
            continue
        out.append({"t": item.get("tag") or "Story", "k": "story", "tip": item.get("note") or ""})
    return out


def _regulars(season: _Season, team_id: str) -> dict:
    recent = set(season.team_games[team_id][-6:])
    out = {}
    for player_id, rows in season.hist.items():
        if not rows or rows[-1]["team_id"] != team_id:
            continue
        own = [row for row in rows if row["team_id"] == team_id]
        if len(own) < 4 or not any(row["game_id"] in recent for row in own):
            continue
        out[player_id] = own
    return out


def _season_pts(season: _Season, player_id: str, n: int = 15) -> float:
    rows = (season.hist.get(player_id) or [])[-n:]
    if not rows:
        return 0.0
    return round(_mean([row.get("pts") or 0 for row in rows]), 1)


def _return_gap(rows: list[dict], slate: str) -> int | None:
    if not rows:
        return None
    last = rows[-1].get("date")
    if not last:
        return None
    try:
        return (_date.fromisoformat(slate) - _date.fromisoformat(last)).days
    except ValueError:
        return None


def _rematch_margin(script: dict, team: str) -> float | None:
    """Team's point margin in the most recent H2H on the script (negative = loss)."""
    meetings = script.get("h2h") or []
    if not meetings:
        return None
    last = meetings[-1]
    if team == last.get("home"):
        return float(last["home_score"] - last["away_score"])
    if team == last.get("away"):
        return float(last["away_score"] - last["home_score"])
    return None


def _script(game, season: _Season, abbr) -> dict:
    home = abbr.get(game["home_id"], "")
    away = abbr.get(game["away_id"], "")
    fav, points = _parse_spread(game.get("spread"), home, away)
    sigma = _sd(season.spread_miss) if len(season.spread_miss) >= 60 else SIGMA_DEFAULT
    out = {"fav": fav, "spread": points, "total": game.get("total")}
    if points is None:
        out["label"] = "No spread yet"
        return out
    out["p_fav"] = round(_phi(points / sigma), 3)
    out["p_blow"] = round(1 - (_phi((BLOWOUT - points) / sigma) - _phi((-BLOWOUT - points) / sigma)), 3)
    out["p_close"] = round(_phi((9.5 - points) / sigma) - _phi((-9.5 - points) / sigma), 3)
    near = [(spread, margin) for spread, margin in season.fav_games if abs(spread - points) <= 1.5]
    if len(near) >= 8:
        out["like"] = {
            "n": len(near),
            "won": sum(margin > 0 for _, margin in near),
            "blow": sum(abs(margin) >= BLOWOUT for _, margin in near),
        }
    if points < 3:
        out["label"] = "Coin flip"
    elif points < 6:
        out["label"] = "Lean favorite"
    elif points < 9.5:
        out["label"] = "Solid favorite"
    else:
        out["label"] = "Heavy favorite"
    out["risk"] = "high" if out["p_blow"] >= 0.30 else "mid" if out["p_blow"] >= 0.24 else "low"
    key = tuple(sorted((game["home_id"], game["away_id"])))
    if season.h2h[key]:
        out["h2h"] = season.h2h[key][-3:]
    form = {}
    for team_id in (game["away_id"], game["home_id"]):
        margins = season.margins[team_id][-10:]
        if len(margins) >= 5:
            form[abbr.get(team_id, "")] = round(_mean(margins), 1)
    if form:
        out["form"] = form
    return out


def _read_game(game, props, box, avail_rows, season: _Season, abbr, players, narratives, record, matchup_board=None):
    final = game["status"] == "final"
    home = abbr.get(game["home_id"], "")
    away = abbr.get(game["away_id"], "")
    script = _script(game, season, abbr)
    by_player = defaultdict(list)
    for prop in props:
        by_player[prop["player_id"]].append(prop)
    avail = {row["player_id"]: row for row in avail_rows}
    played_now = {player_id for player_id, row in box.items() if (row.get("seconds") or 0) > 0}
    league_allowed = {}
    for code in CODES:
        sides = [_mean([item[code] for item in rows]) for rows in season.allowed.values() if len(rows) >= 5]
        league_allowed[code] = _mean(sides) if len(sides) >= 10 else None

    view = {"script": script, "teams": {}, "legs": []}
    legs = []
    team_meta = {}
    for team_id in (game["away_id"], game["home_id"]):
        regs = _regulars(season, team_id)
        departed = []
        if not final:
            # Live roster is the source of truth. Last night's box score still
            # lists a traded player on the old club until he debuts.
            kept = {}
            for player_id, rows in regs.items():
                night = trades.tonight_team(player_id, avail, players, team_id)
                if night and night != team_id:
                    pts = _season_pts(season, player_id)
                    if pts >= 8:
                        departed.append({
                            "id": player_id,
                            "name": (players.get(player_id) or {}).get("name") or player_id,
                            "pts": pts,
                            "to": night,
                        })
                    continue
                kept[player_id] = rows
            regs = kept
            for player_id, rows in list(season.hist.items()):
                if not rows or rows[-1]["team_id"] != team_id:
                    continue
                night = trades.tonight_team(player_id, avail, players)
                if not night or night == team_id:
                    continue
                if any(item["id"] == player_id for item in departed):
                    continue
                pts = _season_pts(season, player_id)
                if pts >= 8:
                    departed.append({
                        "id": player_id,
                        "name": (players.get(player_id) or {}).get("name") or player_id,
                        "pts": pts,
                        "to": night,
                    })
        if final:
            out_ids = [player_id for player_id in regs if player_id not in played_now]
            risk_ids = set()
        else:
            out_ids = [player_id for player_id in regs if (avail.get(player_id) or {}).get("status") == "out"]
            risk_ids = {player_id for player_id in regs if (avail.get(player_id) or {}).get("status") == "risk"}
        # Recent additions (trade / short sample) are not yet "regulars" but still
        # create real vacancy when listed out — e.g. Jaylen Brown on PHI.
        for player_id, row in avail.items():
            if (row.get("status") or "") != "out" or player_id in out_ids:
                continue
            row_team = row.get("team_id") or (players.get(player_id) or {}).get("team_id")
            if row_team != team_id:
                continue
            if _season_pts(season, player_id) >= VACANCY_SOFT:
                out_ids.append(player_id)
        active = [player_id for player_id in regs if player_id not in out_ids]
        outs = []
        for player_id in out_ids:
            rows = (regs.get(player_id) or season.hist.get(player_id) or [])[-15:]
            if not rows:
                pts = _season_pts(season, player_id)
                outs.append({
                    "id": player_id,
                    "name": (players.get(player_id) or {}).get("name") or player_id,
                    "pts": pts,
                    "min": 0.0,
                })
                continue
            outs.append({
                "id": player_id,
                "name": (players.get(player_id) or {}).get("name") or player_id,
                "pts": round(_mean([row["pts"] or 0 for row in rows]), 1),
                "min": round(_mean([row["min"] for row in rows]), 1),
            })
        outs.sort(key=lambda item: -item["pts"])
        miss_pts = round(sum(item["pts"] for item in outs), 1)
        rest = None
        if team_id in season.last_date:
            rest = (_date.fromisoformat(game["slate_date"]) - _date.fromisoformat(season.last_date[team_id])).days
        last_margin = (season.margins.get(team_id) or [None])[-1]
        rematch = _rematch_margin(script, abbr.get(team_id, ""))
        # Long absences drop stars out of the "regulars" window. Put them back when
        # they are listed active (or already played tonight) so return boost + soak fire.
        out_set = set(out_ids)
        active_set = set(active)
        candidates = []
        if final:
            candidates = [
                player_id for player_id, row in box.items()
                if row.get("team_id") == team_id and (row.get("seconds") or 0) > 0
            ]
        else:
            candidates = [
                player_id for player_id, person in players.items()
                if person.get("team_id") == team_id
            ]
        for player_id in candidates:
            if player_id in active_set or player_id in out_set:
                continue
            if not final:
                status = (avail.get(player_id) or {}).get("status") or "active"
                if status == "out":
                    continue
            else:
                status = "active"
            hist = season.hist.get(player_id) or []
            if len(hist) < MIN_GAMES:
                continue
            gap = _return_gap(hist, game["slate_date"])
            pts = _season_pts(season, player_id)
            if gap is None or gap < RETURN_GAP or pts < 8:
                continue
            own = [row for row in hist if row.get("team_id") == team_id] or hist
            regs[player_id] = own
            active.append(player_id)
            active_set.add(player_id)
            if status == "risk":
                risk_ids.add(player_id)
        # Traded players are not regulars on the new club until they have a sample.
        # Put them on tonight's board with old-team context and a debut block.
        arrivals = []
        for player_id in candidates:
            if player_id in out_set:
                continue
            if not final:
                night = trades.tonight_team(player_id, avail, players, team_id)
                if night and night != team_id:
                    continue
                status = (avail.get(player_id) or {}).get("status") or "active"
                if status == "out":
                    continue
            else:
                status = "active"
            hist = season.hist.get(player_id) or []
            info = trades.context(hist, game["slate_date"], team_id, MIN_GAMES)
            if not info["moved"] or len(hist) < MIN_GAMES:
                continue
            own = trades.display_rows(hist, game["slate_date"], team_id, MIN_GAMES)
            regs[player_id] = own
            if player_id not in active_set:
                active.append(player_id)
                active_set.add(player_id)
            if status == "risk":
                risk_ids.add(player_id)
            arrivals.append({
                "id": player_id,
                "name": (players.get(player_id) or {}).get("name") or player_id,
                "pts": _season_pts(season, player_id),
                "from": info["from_team"],
                "n_new": info["n_new"],
                "debut": info["debut"],
            })
        arrivals.sort(key=lambda item: -item["pts"])
        departed.sort(key=lambda item: -item["pts"])
        # Active returners: gap since last box score, used for comeback boost + teammate soak.
        returns = []
        for player_id in active:
            gap = _return_gap(season.hist.get(player_id) or [], game["slate_date"])
            pts = _season_pts(season, player_id)
            if gap is not None and gap >= RETURN_GAP and pts >= 8:
                returns.append({
                    "id": player_id,
                    "name": (players.get(player_id) or {}).get("name") or player_id,
                    "pts": pts,
                    "gap": gap,
                })
        returns.sort(key=lambda item: (-item["pts"], -item["gap"]))
        team_meta[team_id] = {
            "regs": regs, "active": active, "outs": outs, "miss_pts": miss_pts,
            "rest": rest, "risk_ids": risk_ids, "returns": returns,
            "last_margin": last_margin, "rematch_margin": rematch,
            "arrivals": arrivals, "departed": departed,
        }

    for team_id in (game["away_id"], game["home_id"]):
        opp_id = game["home_id"] if team_id == game["away_id"] else game["away_id"]
        team = abbr.get(team_id, "")
        opp = abbr.get(opp_id, "")
        meta = team_meta[team_id]
        regs, active, outs = meta["regs"], meta["active"], meta["outs"]
        miss_pts, rest, risk_ids = meta["miss_pts"], meta["rest"], meta["risk_ids"]
        opp_miss = team_meta[opp_id]["miss_pts"]
        team_returns = meta.get("returns") or []
        rematch_margin = meta.get("rematch_margin")
        last_margin = meta.get("last_margin")
        fav_by = None
        if script.get("spread") is not None:
            fav_by = script["spread"] if script.get("fav") == team else -script["spread"] if script.get("fav") else 0.0
        rank = {}
        for code in CODES:
            order = sorted(active, key=lambda player_id: -_mean([value(row, code) for row in regs[player_id]]))
            for index, player_id in enumerate(order):
                rank[(player_id, code)] = index + 1

        team_legs = []
        candidates = []
        couplings = {}
        packs = {}
        star_arrivals = [item for item in (meta.get("arrivals") or []) if (item.get("pts") or 0) >= trades.STAR_PTS]
        star_departed = [item for item in (meta.get("departed") or []) if (item.get("pts") or 0) >= trades.STAR_PTS]
        for player_id in active:
            hist_rows = season.hist[player_id]
            trade = trades.context(hist_rows, game["slate_date"], team_id, MIN_GAMES)
            rows = trades.display_rows(hist_rows, game["slate_date"], team_id, MIN_GAMES)
            minutes = [row["min"] for row in rows]
            person = players.get(player_id) or {}
            name = person.get("name") or player_id
            main = {prop["code"]: prop for prop in by_player.get(player_id, []) if prop["kind"] == "ou"}
            pts_line = main.get("pts", {}).get("line_num") if main.get("pts") else None
            pts_vals = [row["pts"] or 0 for row in rows]
            shares = [
                row["load"] / season.team_load[(row["game_id"], row["team_id"])]
                for row in rows
                if row["team_id"] == team_id and season.team_load.get((row["game_id"], row["team_id"]))
            ]
            share = _mean(shares)
            share5 = _mean(shares[-5:]) if len(shares) >= 5 else None
            gap = _return_gap(hist_rows, game["slate_date"])
            soak = [item for item in team_returns if item["id"] != player_id]
            shock = []
            if player_id not in {item["id"] for item in (meta.get("arrivals") or [])}:
                shock.extend({"name": item["name"], "pts": item["pts"], "kind": "in"} for item in star_arrivals)
                shock.extend({"name": item["name"], "pts": item["pts"], "kind": "out"} for item in star_departed)
            candidates.append({
                "id": player_id, "name": name, "line": pts_line, "mean": _mean(pts_vals), "sd": _sd(pts_vals),
                "led": _top_share(season, rows[-20:], "pts")[1], "games": len(rows),
                "share": share, "share5": share5,
            })
            if len(rows) < MIN_GAMES:
                continue
            couplings[player_id] = _choose_market(rows)
            packs[player_id] = {
                code: _matchup_edges(matchup_board or {}, opp_id, code, person.get("position"))
                for code in CODES
            }
            for code in CODES:
                matchup = _matchup_edges(matchup_board or {}, opp_id, code, person.get("position"))
                leg = _leg(
                    game, player_id, name, team, opp, code, rows, minutes, main.get(code),
                    by_player.get(player_id, []), rank.get((player_id, code)), season, final, box,
                    outs, miss_pts, opp_miss, rest, fav_by, script, risk_ids, league_allowed, opp_id,
                    narratives, record, team_id == game["away_id"], matchup, share, share5,
                    gap, soak, rematch_margin, last_margin, person, trade, shock, players,
                )
                if leg:
                    team_legs.append(leg)
        carry = _carry(candidates, season, team_id, team, final, box, regs)
        field = {item["id"]: item for item in (carry or {}).get("field") or []}
        for leg in team_legs:
            row = field.get(leg["id"])
            leg["lead_p"] = row["p"] if row else None
            leg["share"] = row.get("share") if row else leg.get("share")
            leg["share5"] = row.get("share5") if row else leg.get("share5")
        _apply_coupling(team_legs, couplings, packs, outs, team_meta[opp_id]["outs"], script)
        _lock_equity(team_legs)
        if final:
            for leg in team_legs:
                if leg["status"] == "pool":
                    _tally_shine(leg, record)
        view["teams"][team] = {
            "opp": opp,
            "out": [{"name": item["name"], "pts": item["pts"]} for item in outs[:5]],
            "miss_pts": miss_pts,
            "rest": rest,
            "carry": carry,
            "returns": [
                {"name": item["name"], "pts": item["pts"], "gap": item["gap"]}
                for item in team_returns[:4]
            ],
            "rematch_margin": rematch_margin,
            "last_margin": last_margin,
        }
        shown = list(team_legs)
        shown.sort(key=lambda leg: (
            0 if leg["status"] == "pool" else 1,
            -_pick_score(leg),
            -(leg.get("mean") or 0),
        ))
        legs.extend(shown)
        missing = [
            {"id": item["id"], "name": item["name"], "team_id": team_id, "pts": item.get("pts"), "min": item.get("min")}
            for item in outs
        ]
        ramps = detect_team_ramps(season.hist, players, team_id, missing, game["slate_date"], set(active))
        for leg in team_legs:
            flag = ramp_for_player(ramps, leg["id"])
            if not flag:
                continue
            leg["ramp"] = flag
            tags = list(leg.get("tags") or [])
            tags.insert(0, {
                "t": flag["label"],
                "k": "good" if flag.get("early") else "info",
                "tip": ramp_summary(flag) + " Flagged while the absence is still only a few games old, before the line fully catches up.",
            })
            leg["tags"] = tags
            setup = dict(leg.get("setup") or {})
            plus = list(setup.get("plus") or [])
            if flag.get("early"):
                plus.append({
                    "t": f"Early ramp {flag['n']}g",
                    "tip": ramp_summary(flag),
                })
                setup["score"] = (setup.get("score") or 0) + 1
            setup["plus"] = plus
            leg["setup"] = setup
        for leg in team_legs:
            if (leg.get("debut") or leg.get("new_team")) and leg["status"] == "pool":
                leg["status"] = "watch"
                why = list(leg.get("why_not") or [])
                note = "Debut or thin new-team sample stays off the pick pool"
                if note not in why:
                    why.append(note)
                leg["why_not"] = why
        view["teams"][team]["ramps"] = [
            {"name": item["name"], "label": item["label"], "n": item["n"], "out": item["out"]}
            for item in ramps[:5]
        ]
    view["legs"] = legs
    view["research"] = game_research(
        hist=season.hist,
        players=players,
        game=game,
        abbr=abbr,
        team_meta=team_meta,
        script=script,
        legs=legs,
    )
    # Overlay posted 3PM / main lines onto the coverage grid when we have them.
    lines = {}
    for prop in props:
        if prop.get("kind") == "ou" and prop.get("line_num") is not None and prop.get("code") in {"pts", "reb", "ast", "fg3m"}:
            lines[(prop["player_id"], prop["code"])] = prop["line_num"]
    for row in view["research"].get("coverage") or []:
        for code, cell in (row.get("stats") or {}).items():
            posted = lines.get((row["id"], code))
            if posted is None:
                continue
            cell["line"] = posted
    return view, legs


def _top_share(season: _Season, rows, code: str):
    """Share of recent games he was top three, and top one, on his own team."""
    top3 = top1 = count = 0
    for row in rows:
        ordered = (season.team_sorted.get((row["game_id"], row["team_id"])) or {}).get(code)
        if not ordered or len(ordered) < 3:
            continue
        count += 1
        mine = value(row, code)
        top3 += mine >= ordered[2]
        top1 += mine >= ordered[0]
    if not count:
        return None, None
    return top3 / count, top1 / count


MARKET_PARTS = {
    "pts": ("pts",),
    "reb": ("reb",),
    "ast": ("ast",),
    "pra": ("pts", "reb", "ast"),
    "pr": ("pts", "reb"),
    "pa": ("pts", "ast"),
    "ra": ("reb", "ast"),
}
STAT_WORD = {
    "pts": "points", "reb": "rebounds", "ast": "assists",
    "pra": "PRA", "pr": "points and rebounds", "pa": "points and assists", "ra": "rebounds and assists",
}


def _pearson(xs, ys):
    count = len(xs)
    if count < 8:
        return None
    mean_x = _mean(xs)
    mean_y = _mean(ys)
    if mean_x is None or mean_y is None:
        return None
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    dev_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    dev_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if dev_x < 1e-6 or dev_y < 1e-6:
        return None
    return num / (dev_x * dev_y)


def _ordinal(rank) -> str:
    number = int(rank)
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _volatile(part: dict) -> bool:
    """A stat that falls through the floor often enough to sink a tight line."""
    floor = part.get("floor") if part.get("floor") is not None else 1
    dip = part.get("dip") or 0
    cv = part.get("cv") or 0
    median = part.get("median") or 0
    if floor < 0.45 and median <= 8:
        return True
    return (dip >= 0.22 and floor < 0.55) or (cv >= 0.55 and floor < 0.5)


def _rescues(pair: dict) -> list[tuple[str, str]]:
    """(rescuer, leak) when one stat is still at its median on the nights the other dips."""
    found = []
    if (pair.get("cover_ab") or 0) >= 0.55:
        found.append((pair["b"], pair["a"]))
    if (pair.get("cover_ba") or 0) >= 0.55:
        found.append((pair["a"], pair["b"]))
    return found


def _coupling(rows: list[dict]) -> dict:
    """How points, rebounds, and assists move together on this player's nights."""
    series = {code: [float(value(row, code)) for row in rows] for code in ("pts", "reb", "ast")}
    count = len(rows)
    med = {code: statistics.median(vals) for code, vals in series.items()}
    pairs = []
    for left, right in (("pts", "reb"), ("pts", "ast"), ("reb", "ast")):
        corr = _pearson(series[left], series[right])
        dips_left = [index for index, val in enumerate(series[left]) if val < med[left]]
        dips_right = [index for index, val in enumerate(series[right]) if val < med[right]]
        cover_right = (
            sum(series[right][index] >= med[right] for index in dips_left) / len(dips_left)
            if len(dips_left) >= 4 and med[right] else None
        )
        cover_left = (
            sum(series[left][index] >= med[left] for index in dips_right) / len(dips_right)
            if len(dips_right) >= 4 and med[left] else None
        )
        both = (cover_right or 0) >= 0.55 and (cover_left or 0) >= 0.55
        one = (cover_right or 0) >= 0.55 or (cover_left or 0) >= 0.55
        kind = "flat"
        if both:
            kind = "inverse"
        elif one:
            kind = "rescue"
        elif corr is not None and corr >= 0.28:
            kind = "stacks"
        pairs.append({
            "a": left, "b": right,
            "corr": round(corr, 3) if corr is not None else None,
            "cover_ab": round(cover_right, 3) if cover_right is not None else None,
            "cover_ba": round(cover_left, 3) if cover_left is not None else None,
            "kind": kind,
        })
    parts = {}
    for code, vals in series.items():
        mid = _mean(vals) or 0
        spread = _sd(vals) or 0
        f90 = _floor_level(vals, 0.9)
        median = med[code]
        parts[code] = {
            "median": round(median, 1),
            "mean": round(mid, 1),
            "cv": round(spread / mid, 3) if mid else None,
            "f90": f90,
            "floor": round((f90 or 0) / median, 3) if median else 0,
            "dip": round(sum(val <= 0.5 * median for val in vals) / count, 3) if median else 0,
            "l5": round(_mean(vals[-5:]), 1) if vals else None,
        }
    return {"parts": parts, "pairs": pairs, "n": count}


def _market_fit(rows: list[dict], coupling: dict) -> dict:
    """Score each market on floor stability, compensation, and what it leaves out."""
    series = {code: [float(value(row, code)) for row in rows] for code in ("pts", "reb", "ast")}
    med = {code: coupling["parts"][code]["median"] for code in ("pts", "reb", "ast")}
    fits = {}
    for code, comps in MARKET_PARTS.items():
        vals = [sum(series[part][index] for part in comps) for index in range(len(rows))]
        mid = _mean(vals) or 0
        spread = _sd(vals) or 0
        median = statistics.median(vals) or 0
        f80 = _floor_level(vals, 0.8) or 0
        persist = (f80 / median) if median else 0
        cv = (spread / mid) if mid else 1
        inside = set(comps)
        bonus = 0.0
        penalty = 0.0
        for pair in coupling["pairs"]:
            left_in = pair["a"] in inside
            right_in = pair["b"] in inside
            if pair["kind"] == "stacks" and left_in and right_in and len(comps) >= 2:
                bonus += 0.55
            for rescuer, leak in _rescues(pair):
                leak_volatile = _volatile(coupling["parts"][leak])
                if rescuer in inside and leak in inside:
                    # A true tradeoff belongs in one combo. A leak with a collapsed floor
                    # does not get the same credit — it is what makes PA miss on a board night.
                    bonus += 0.7 if leak_volatile else 2.3
                elif leak in inside and rescuer not in inside:
                    penalty += 3.1
                elif rescuer in inside and leak not in inside and leak_volatile:
                    bonus += 0.8
        if median:
            cutoff = _quantile(vals, 0.35)
            soft = [index for index, val in enumerate(vals) if cutoff is not None and val <= cutoff]
            if len(soft) >= 4:
                for outside in ("pts", "reb", "ast"):
                    if outside in inside or not med[outside]:
                        continue
                    covers = sum(series[outside][index] >= med[outside] for index in soft) / len(soft)
                    if covers >= 0.55:
                        penalty += (covers - 0.45) * 8
        for part in comps:
            info = coupling["parts"][part]
            if not _volatile(info):
                continue
            rescues_someone = any(rescuer == part for pair in coupling["pairs"] for rescuer, _leak in _rescues(pair))
            if rescues_someone:
                continue
            penalty += 3.4 if len(comps) <= 2 else 1.6
        if code == "pra" and bonus >= 2:
            bonus += 0.7
        fits[code] = {
            "score": round(persist * 6 - cv * 2.2 + bonus - penalty, 3),
            "persist": round(persist, 3),
            "penalty": round(penalty, 2),
            "bonus": round(bonus, 2),
        }
    return fits


def _choose_market(rows: list[dict]) -> dict:
    """The one market whose mix matches how this player actually scores the night."""
    coupling = _coupling(rows)
    fits = _market_fit(rows, coupling)
    ordered = sorted(fits, key=lambda code: (-fits[code]["score"], code != "pra"))
    chosen = ordered[0]
    parts = coupling["parts"]
    def _rescuer_of(stat: str) -> bool:
        return any(rescuer == stat for pair in coupling["pairs"] for rescuer, _leak in _rescues(pair))

    # A collapsed assist floor should not ride into the headline market when P+R is close.
    if (
        chosen == "pra"
        and _volatile(parts["ast"])
        and not _rescuer_of("ast")
        and fits["pr"]["score"] >= fits["pra"]["score"] - 2.8
    ):
        chosen = "pr"
    if (
        chosen == "pra"
        and _volatile(parts["reb"])
        and not _rescuer_of("reb")
        and fits["pa"]["score"] >= fits["pra"]["score"] - 2.8
    ):
        chosen = "pa"
    # Pure boards or assists only win when they are clearly safer than a combo.
    if chosen in {"reb", "ast", "ra"}:
        for alt in ("pra", "pr", "pa", "pts"):
            if fits[chosen]["score"] - fits[alt]["score"] <= 1.35:
                chosen = alt
                break
    # When the three stats cover for each other, do not leave the rescuer off the ticket.
    # A collapsed assist or rebound floor is the exception: that piece is the leak, not the save.
    ast_leak = _volatile(parts["ast"]) and not _rescuer_of("ast")
    reb_leak = _volatile(parts["reb"]) and not _rescuer_of("reb")
    if (
        chosen in {"pa", "pts", "pr", "ast", "reb"}
        and fits["pra"]["bonus"] >= 2
        and fits[chosen]["score"] - fits["pra"]["score"] <= 1.7
        and not (chosen == "pr" and ast_leak)
        and not (chosen == "pa" and reb_leak)
    ):
        chosen = "pra"
    losers = [code for code in ("pa", "pr", "pts", "ra", "ast", "reb") if code != chosen]
    trap = max(losers, key=lambda code: (fits[code]["penalty"], -fits[code]["score"])) if losers else None
    if trap is None or fits[trap]["penalty"] < 1.5:
        trap = None
    kind = "balanced"
    if any(pair["kind"] == "inverse" for pair in coupling["pairs"]) and chosen in {"pra", "pr", "pa", "ra"}:
        kind = "compensates"
    elif _volatile(parts["ast"]) and not _rescuer_of("ast") and chosen in {"pr", "pts", "reb"}:
        kind = "assists_dip"
    elif _volatile(parts["reb"]) and not _rescuer_of("reb") and chosen in {"pa", "pts", "ast"}:
        kind = "rebounds_dip"
    elif any(pair["kind"] == "stacks" for pair in coupling["pairs"]) and len(MARKET_PARTS[chosen]) >= 2:
        kind = "stacks"
    headline = {
        "compensates": f"{SHORT[chosen]} cashes the nights one stat goes quiet.",
        "assists_dip": f"Leave the assists off. {SHORT[chosen]} is the hold.",
        "rebounds_dip": f"Boards are the leak. {SHORT[chosen]} is the hold.",
        "stacks": f"{SHORT[chosen]} — the stats move together, so the sum is the line.",
        "balanced": f"{SHORT[chosen]} is the stable mix tonight.",
    }[kind]
    coupling.update({
        "code": chosen, "kind": kind, "headline": headline, "trap": trap, "fits": {
            code: fits[code] for code in ordered[:4]
        },
    })
    return coupling


def _blend_public(coupling: dict) -> dict:
    return {
        "code": coupling["code"],
        "kind": coupling["kind"],
        "headline": coupling["headline"],
        "trap": coupling.get("trap"),
        "pairs": [
            {
                "a": pair["a"], "b": pair["b"], "kind": pair["kind"],
                "corr": pair["corr"], "cover_ab": pair["cover_ab"], "cover_ba": pair["cover_ba"],
            }
            for pair in coupling["pairs"]
        ],
        "parts": {
            code: {
                "median": part["median"], "f90": part["f90"], "floor": part["floor"],
                "dip": part["dip"], "l5": part["l5"],
            }
            for code, part in coupling["parts"].items()
        },
    }


def _cover_sentence(pair: dict) -> str | None:
    options = []
    if pair.get("cover_ab") is not None:
        options.append((pair["cover_ab"], pair["a"], pair["b"]))
    if pair.get("cover_ba") is not None:
        options.append((pair["cover_ba"], pair["b"], pair["a"]))
    if not options:
        return None
    rate, dipped, held = max(options, key=lambda item: item[0])
    if pair["kind"] == "inverse" or rate >= 0.58:
        return (
            f"When {STAT_WORD[dipped]} fall under his median, {STAT_WORD[held]} still hold "
            f"on {rate:.0%} of those nights."
        )
    if pair["kind"] == "stacks" and pair.get("corr") is not None:
        return (
            f"{STAT_WORD[pair['a']].capitalize()} and {STAT_WORD[pair['b']]} show up on the same nights "
            f"(correlation {pair['corr']:+.2f})."
        )
    return None


def _matchup_sentence(matchups: dict, code: str, opp: str) -> str:
    bits = []
    seen = set()
    order = list(MARKET_PARTS.get(code) or ()) + [code, "pts", "reb", "ast"]
    pace_rank = None
    for key in order:
        cell = matchups.get(key) or {}
        if pace_rank is None and cell.get("pace_rank"):
            pace_rank = cell["pace_rank"]
        rank = cell.get("rank")
        metric = cell.get("metric")
        bucket = cell.get("bucket")
        if not rank or not metric:
            continue
        stamp = (metric, bucket)
        if stamp in seen or rank > 16:
            continue
        seen.add(stamp)
        bits.append(f"the {_ordinal(rank)} most {metric} to {bucket}s")
        if len(bits) >= 2:
            break
    sentence = ""
    if bits:
        sentence = f"{opp} allows " + " and ".join(bits) + "."
    if pace_rank and pace_rank <= 12:
        pace = f"Pace is {_ordinal(pace_rank)} fastest."
        sentence = f"{sentence} {pace}".strip()
    elif pace_rank and pace_rank >= 24:
        sentence = f"{sentence} Pace is slow ({_ordinal(pace_rank)}).".strip()
    return sentence


def _writeup(leg: dict, coupling: dict, matchups: dict, outs: list, opp_outs: list, script: dict) -> list[str]:
    """Caruso-style card copy: the market first, then the matchup, then the rung."""
    code = coupling["code"]
    name = leg["name"].split()[-1]
    opp = leg.get("opp") or "the opponent"
    parts = coupling["parts"]
    paragraphs = []

    covers = [text for pair in coupling["pairs"] if (text := _cover_sentence(pair))]
    mix = (
        f"Last five: {parts['pts']['l5']} points, {parts['reb']['l5']} rebounds, {parts['ast']['l5']} assists."
        if parts["pts"].get("l5") is not None else ""
    )
    if coupling["kind"] == "compensates":
        lead = (
            f"{SHORT[code]} is the ticket, not a one-stat line. {name} covers a quiet category with another one. "
            + " ".join(covers[:2])
        )
    elif coupling["kind"] == "assists_dip":
        ast = parts["ast"]
        lead = (
            f"Assists are the leak. The 90% floor is only {ast.get('f90')}+ against a median of {ast['median']:g}, "
            f"and he has been at half that median or worse in {ast['dip']:.0%} of games. "
            f"Rebounds hold at {parts['reb'].get('f90')}+ on 90% of nights. "
            f"{SHORT[code]} keeps that piece and leaves the assist line off."
        )
    elif coupling["kind"] == "rebounds_dip":
        reb = parts["reb"]
        lead = (
            f"Rebounds are the leak — he gets to half his board median or worse in {reb['dip']:.0%} of games. "
            f"{SHORT[code]} is the side that actually holds."
        )
    elif coupling["kind"] == "stacks":
        lead = (
            f"{name} does not trade one stat for another. "
            + " ".join(covers[:2])
            + f" {SHORT[code]} is the line because the pieces show up on the same nights."
        )
    else:
        lead = (
            f"{SHORT[code]} is the most stable mix in the log. "
            f"Season floors: points {parts['pts'].get('f90')}+, rebounds {parts['reb'].get('f90')}+, "
            f"assists {parts['ast'].get('f90')}+ at a 90% clear."
        )
    trap = coupling.get("trap")
    if trap:
        lead += f" Do not cut this down to {SHORT[trap]}."
    if mix:
        lead += f" {mix} The mix moves. The chosen market is what cashes."
    paragraphs.append(lead.strip())

    matchup = _matchup_sentence(matchups, code, opp)
    env = []
    try:
        total = float(script["total"]) if script.get("total") is not None else None
    except (TypeError, ValueError):
        total = None
    if total and total >= 224:
        env.append(f"The total is {total:g}, a high-volume night rather than a half-court grind.")
    elif total and total <= 214:
        env.append(f"The total is {total:g}, so this is not a shootout. The floor matters more than a hot night.")
    elif script.get("fav") and script.get("spread") is not None:
        env.append(f"{script['fav']} -{script['spread']:g} ({script.get('label') or 'favorite'}).")
    h2h_mean, h2h_n = leg.get("h2h_mean"), leg.get("h2h_n") or 0
    if h2h_mean is not None and h2h_n >= 2 and leg.get("mean") is not None:
        env.append(
            f"Against {opp} he has averaged {h2h_mean:g} {SHORT[code]} in {h2h_n} games this season "
            f"(season average {leg['mean']:g})."
        )
    if matchup or env:
        paragraphs.append(" ".join(bit for bit in (matchup, *env) if bit))

    vacancy = []
    named = [item for item in (outs or []) if item.get("pts", 0) >= 12][:2]
    if named:
        who = " and ".join(f"{item['name']} ({item['pts']:g} a night)" for item in named)
        verb = "is" if len(named) == 1 else "are"
        vacancy.append(f"{who} {verb} out. That usage has to land on the players still on the floor.")
    opp_named = [item for item in (opp_outs or []) if item.get("pts", 0) >= 12][:2]
    if opp_named:
        who = ", ".join(f"{item['name']} ({item['pts']:g})" for item in opp_named)
        vacancy.append(f"{opp} is without {who}, so the defense in front of him is thinner.")
    if vacancy:
        paragraphs.append(" ".join(vacancy))

    safer = _peg(leg, "safer")
    main = _peg(leg, "main")
    if leg.get("line") is not None and main:
        shine = f"Shine is over {leg['line']:g} {SHORT[code]} ({main['k']}/{leg['n']} this season)."
    elif main:
        shine = f"Shine is {main['line']:g}+ {SHORT[code]} ({main['k']}/{leg['n']} this season)."
    else:
        shine = f"Shine is the {SHORT[code]} ladder."
    if safer:
        safe = (
            f"Safe is {safer['line']:g}+ on that same {SHORT[code]} ladder "
            f"({safer['k']}/{leg['n']}, {safer['k10']} of the last 10). "
            "Same market, lower rung — not a different stat."
        )
    else:
        safe = f"Safe is one rung under the number on the same {SHORT[code]} ladder, not a switch to another market."
    paragraphs.append(f"{shine} {safe}")
    return paragraphs


def _apply_coupling(legs, couplings, packs, outs, opp_outs, script) -> None:
    """Keep one market per player: the mix that absorbs the nightly tradeoff."""
    for leg in legs:
        coupling = couplings.get(leg["id"])
        if not coupling:
            continue
        code = coupling["code"]
        if leg["code"] != code:
            if leg["status"] == "pool":
                leg["status"] = "watch"
            why = list(leg.get("why_not") or [])
            note = f"Coupled market is {SHORT[code]}. This stat does not absorb the nightly mix."
            if note not in why:
                why.append(note)
            leg["why_not"] = why
            continue
        leg["coupled"] = True
        leg["blend"] = _blend_public(coupling)
        leg["headline"] = coupling["headline"]
        why = [item for item in (leg.get("why_not") or []) if "scoring lines" not in item]
        hard = [item for item in why if "Edge score" not in item]
        edge_short = [item for item in why if "Edge score" in item]
        points = (leg.get("setup") or {}).get("score") or 0
        if not hard and points >= SETUP_MIN and leg.get("role") and leg.get("grade") != "Swing":
            leg["status"] = "pool"
            leg["why_not"] = []
        elif not hard:
            leg["status"] = "watch"
            leg["why_not"] = edge_short
        else:
            leg["status"] = "watch"
            leg["why_not"] = hard + edge_short
        leg["writeup"] = _writeup(leg, coupling, packs.get(leg["id"]) or {}, outs, opp_outs, script)


def _leg(game, player_id, name, team, opp, code, rows, minutes, main, props, rank, season, final, box,
         outs, miss_pts, opp_miss, rest, fav_by, script, risk_ids, league_allowed, opp_id, narratives,
         record, is_away, matchup, share, share5, return_gap=None, return_soak=None,
         rematch_margin=None, last_margin=None, person=None, trade=None, shock=None, players=None):
    vals = [value(row, code) for row in rows]
    count = len(vals)
    mid = _mean(vals)
    spread = _sd(vals)
    if not spread or not mid:
        return None
    min_mean = _mean(minutes)
    min_sd = _sd(minutes)
    role = bool(rank and rank <= ROLE_RANK and min_mean >= ROLE_MINUTES)
    line = main.get("line_num") if main else None
    raw_ladder = [
        (prop["line_num"], prop["price_a"])
        for prop in props
        if prop["code"] == LADDER[code] and prop["line_num"] is not None and prop.get("price_a")
    ]
    # Graded nights still need a posted line to score the over; open nights do not.
    if final and line is None:
        if not role:
            return None
    median = statistics.median(vals)
    ladder = clean_ladder(raw_ladder, line if line is not None else median) if raw_ladder else []
    act = None
    if final:
        stat = box.get(player_id)
        if not stat or (stat.get("seconds") or 0) <= 0:
            return None
        act = value(stat, code)

    best = None
    for rung, price in ladder:
        dec = decimal_odds(price)
        if dec is None or not PRICE_LOW <= dec <= PRICE_HIGH:
            continue
        clears = sum(item >= rung for item in vals)
        if clears / count >= CLEAR_FLOOR:
            best = (rung, price, dec, clears)

    prior_lines = season.line_hist[(player_id, code)]
    line_avg = _mean(prior_lines[-5:]) if len(prior_lines) >= 3 else None
    shift = (line - line_avg) / spread if (line is not None and line_avg is not None) else 0.0
    raised = shift >= RAISED_SD

    # Season record, kept for every player so the role gate has a control group.
    if final and len(ladder) >= 2 and line is not None:
        for rung, price in ladder:
            dec = decimal_odds(price)
            if dec is not None and PRICE_LOW <= dec <= PRICE_HIGH:
                record["blind"].add(act >= rung, dec)
        if best:
            hit = act >= best[0]
            record["control"].add(hit, best[2])
            if role and raised and code in PICK_CODES:
                record["raised"].add(hit, best[2])
            if role and not raised and code not in PICK_CODES:
                record["boards"].add(hit, best[2])
    trade = trade or {}
    shock = shock or []
    map_ok = bool(
        rank and rank <= MAP_RANK and min_mean >= MAP_MINUTES
        and (line is not None or role)
    )
    if not role and not map_ok and not trade.get("thin"):
        return None

    open_line = _to_float(main.get("line_open")) if main else None
    h2h_mean, h2h_n = _h2h_mean(rows, opp_id, code)
    setup = _edge(
        miss_pts, opp_miss, matchup, min_mean, min_sd, share, share5, h2h_mean, h2h_n, mid, spread,
        return_gap=return_gap,
        return_soak=return_soak,
        fav_by=fav_by,
        code=code,
        total=script.get("total"),
        rematch_margin=rematch_margin,
        last_margin=last_margin,
    )
    juice = _juice(line, line_avg, spread, open_line, mid, median)
    # Line-relative checks. These only exist once a line is posted, and they are the only
    # inputs that held up in both halves of the season backtest (the book prices the rest).
    if line is not None:
        gap = median - line
        if gap >= 3:
            setup["plus"].append({"t": "Line under median", "tip": f"Posted {line:g} against a median of {median:.1f}. Overs cleared 55% when the line sat 3+ under the median (58% and 53% by half)."})
            setup["score"] += 1
        elif gap <= -3:
            setup["minus"].append({"t": "Line over median", "tip": f"Posted {line:g} against a median of {median:.1f}. Overs cleared 47% when the line sat 3+ over."})
            setup["score"] -= 1
        if (line - mid) / spread <= -0.3:
            setup["plus"].append({"t": "Line under mean", "tip": f"Posted {line:g} against a season mean of {mid:.1f} ({spread:.1f} SD). Overs cleared 54% when the line sat 0.3 SD under the mean."})
            setup["score"] += 1
        if shift >= RAISED_SD:
            setup["minus"].append({"t": "Line raised", "tip": f"Posted {line:g} after his last five lines averaged {line_avg:.1f}. Books chase form; overs cleared 47%."})
            setup["score"] -= 1
    points = setup["score"]
    pegs, play = _pegs(code, line, ladder, vals, points, act, median)

    heat = (_mean(vals[-5:]) - mid) / spread
    top3, top1 = _top_share(season, rows[-20:], code)
    q10 = _quantile(vals, 0.1)
    cv = spread / mid
    if (top3 or 0) >= 0.7 and cv <= 0.33 and median and q10 / median >= 0.6:
        grade = "Star"
    elif (top3 or 0) >= 0.5:
        grade = "Core"
    else:
        grade = "Swing"

    # Predictive mark: posted line when present, else a half-line under his median.
    mark = line if line is not None else max(0.5, math.floor(median) - 0.5)
    clear_mark = sum(item > mark for item in vals) / count
    p_pred = round(clear_mark, 4)

    fragile = bool(setup.get("fragile"))
    why_not = []
    if points < SETUP_MIN:
        why_not.append(f"Edge score {points:+d}. A pick needs {SETUP_MIN:+d} or better")
    if trade.get("block"):
        if trade.get("debut"):
            why_not.append("Debut game on a new team. Old-team floors stay context until a new-team sample exists")
        else:
            why_not.append(
                f"Only {trade.get('n_new')} games on this team. Need {MIN_GAMES} before the floor is trusted"
            )
    if player_id in risk_ids:
        why_not.append("Listed as questionable")
    if not role:
        why_not.append(f"Outside his team's top {ROLE_RANK} in this stat, or under {ROLE_MINUTES:.0f} minutes a night")
    elif grade == "Swing":
        why_not.append("Top three on his team in this stat in fewer than half his games")
    if code not in PICK_CODES:
        why_not.append("Picks are scoring lines. Rebound and assist lines are here for the map")
    if fragile:
        why_not.append(FRAGILE_WHY)
    status = "pool" if (
        role and points >= SETUP_MIN and player_id not in risk_ids
        and grade != "Swing" and code in PICK_CODES and not fragile
        and not trade.get("block")
    ) else "watch"

    # Locked safe: the rung below the line, only when there is real room under it.
    safe = None
    safer_index = play.get("safer")
    if safer_index is not None:
        sp = pegs[safer_index]
        clear_share = sp["k"] / count
        room = (line - sp["line"]) / spread if line is not None else None
        locked = bool(
            role and code in PICK_CODES and room is not None and player_id not in risk_ids
            and not fragile and not trade.get("block") and clear_share >= SAFE_CLEAR
            and room >= SAFE_CUSHION and sp["k10"] >= SAFE_K10
        )
        safe = {
            "line": sp["line"], "price": sp.get("price"), "dec": sp.get("dec"),
            "room": _round(room, 2), "clear": round(clear_share, 3), "k10": sp["k10"],
            "locked": locked,
        }
        if act is not None:
            safe["hit"] = act >= sp["line"]
            if locked and sp.get("dec"):
                record["locked"].add(safe["hit"], sp["dec"])
    floor_ok = bool(
        role and best and not raised and line is not None and player_id not in risk_ids
        and grade != "Swing" and code in PICK_CODES and not trade.get("block")
    )

    rung_out = None
    if best:
        rung, price, dec, clears = best
        fair = (clears + 1) / (count + 2)
        implied = american_prob(price)
        ten = vals[-10:]
        rung_out = {
            "line": rung, "price": price, "dec": round(dec, 3), "k": clears, "n": count,
            "k10": sum(item >= rung for item in ten), "n10": len(ten),
            "fair": round(fair, 3), "implied": round(implied, 3), "edge": round(fair - implied, 3),
            "tier": "bedrock" if clears == count else "ninety",
        }
        rung_out["est"] = round(_blend(implied, fair), 3)
    main_peg = pegs[play["main"]] if play["main"] is not None else None
    # Rank by predictive clear rate at the mark — never by book price.
    score = p_pred

    tags = []
    if heat >= 0.5:
        tags.append({"t": "Hot last 5", "k": "info", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season. Shown for context; it does not move the pick."})
    elif heat <= -0.5:
        tags.append({"t": "Cool last 5", "k": "info", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season."})
    big_outs = [item for item in outs if item["pts"] >= 12]
    if big_outs:
        tags.append({"t": f"{big_outs[0]['name'].split()[-1]} out", "k": "info", "tip": f"{', '.join(item['name'] for item in big_outs)} out. About {miss_pts:.0f} points a game to replace."})
    if return_gap is not None and return_gap >= RETURN_GAP and mid >= 8:
        tags.append({
            "t": f"Returning ({return_gap}d)",
            "k": "info",
            "tip": f"First game back after {return_gap} days off. Not scored: minutes limits are common, and returner overs cleared only 37% at the line (thin sample).",
        })
    soak_stars = [item for item in (return_soak or []) if (item.get("pts") or 0) >= RETURN_STAR]
    if soak_stars:
        tags.append({
            "t": "Usage soak",
            "k": "warn",
            "tip": f"{', '.join(item['name'] for item in soak_stars[:2])} back — expect thinner touches while the star reclaims usage.",
        })
    if fragile:
        tags.append({"t": "Fragile favorite", "k": "warn", "tip": FRAGILE_WHY})
    if rest == 1:
        tags.append({
            "t": "B2B",
            "k": "info",
            "tip": "Second night of a back-to-back. Schedule context only — no automatic fatigue penalty.",
        })
    team_rows = [row for row in rows if not rows or row.get("team_id") == rows[-1].get("team_id")]
    diag = opportunity_flags(team_rows or rows, code, line=line, opp_id=opp_id)
    veteran = veteran_profile(team_rows or rows, person, game["slate_date"])
    if veteran:
        diag = {**diag, **veteran}
    team_id = (team_rows or rows)[-1].get("team_id") if (team_rows or rows) else None
    if team_id:
        if season.disp_slate != game["slate_date"]:
            season.disp_index = displacement_index(season.hist, game["slate_date"])
            season.disp_slate = game["slate_date"]
        disp = displacement_profile(
            season.hist, player_id, code, game["slate_date"], team_id, season.disp_index, players
        )
        if disp:
            diag = {**diag, **disp}
    if diag.get("volume_slip"):
        tags.append({
            "t": "Shot volume slipping",
            "k": "warn",
            "tip": (
                f"Last five {diag['fga5']} FGA against {diag['fga']} on the season "
                f"({diag.get('fga36_5')} vs {diag.get('fga36')} per 36). Proposed until split-half."
            ),
        })
    if diag.get("outlier_l5"):
        tags.append({
            "t": "Outlier last five",
            "k": "info",
            "tip": (
                f"Last-five {SHORT[code]} {diag['l5']} falls to {diag['l5_ex_max']} without the biggest game. "
                "Proposed workload-sensitivity check."
            ),
        })
    if veteran.get("restricted") or veteran.get("q4_early"):
        bits = [f"Age {veteran['age']}, {veteran['min']} min, max {veteran['min_max']}."]
        if veteran.get("role_line"):
            bits.append("Current counting stats sit in an alternative-role band.")
        elif veteran.get("restricted"):
            bits.append("Minutes are capped even if scoring is still high.")
        if veteran.get("q4") is not None:
            bits.append(f"Fourth quarter {veteran['q4']} min.")
        if veteran.get("q4_early"):
            bits.append("He is often sat or pulled early in the fourth for health and fatigue.")
        bits.append("Current-season load, not a prime-star close. Overs on capped veteran minutes held over in both halves, so this does not cut the score.")
        tags.append({
            "t": "Veteran minutes",
            "k": "info",
            "tip": " ".join(bits),
        })
    if diag.get("displacement"):
        mates = ", ".join(diag.get("disp_mates") or []) or "a teammate"
        tags.append({
            "t": "Usage displacement",
            "k": "warn",
            "tip": (
                f"{SHORT[code]} averaged {diag.get('disp_spike')} on {diag.get('disp_n')} nights "
                f"a teammate spiked, against {diag.get('disp_other')} otherwise. Watch {mates}. "
                "Proposed until split-half."
            ),
        })
    if diag.get("h2h_collapse"):
        last = diag.get("h2h_last") or {}
        tags.append({
            "t": "H2H collapse",
            "k": "warn",
            "tip": (
                f"Last meeting {last.get('val')} {SHORT[code]} in {last.get('min')} min / {last.get('fga')} FGA. "
                "Needs minutes and attempts before it counts as a matchup fade."
            ),
        })
    if script.get("risk") == "high":
        tags.append({"t": "Blowout risk", "k": "warn", "tip": f"{round((script.get('p_blow') or 0) * 100)}% chance the margin reaches {BLOWOUT}. Starters averaged 2.7 fewer minutes in those games."})
    if player_id in risk_ids:
        tags.append({"t": "Questionable", "k": "warn", "tip": "Listed at risk on the availability report."})
    if trade.get("debut"):
        tags.append({
            "t": "Debut",
            "k": "warn",
            "tip": (
                "First game on this team. The card still shows his previous-team sample as context. "
                "Minutes, usage, and counting stats can all move. Held off Shine picks, locked safe, and parlays until a new-team sample exists."
            ),
        })
    elif trade.get("thin"):
        tags.append({
            "t": f"New team · {trade.get('n_new')}g",
            "k": "warn",
            "tip": (
                f"Only {trade.get('n_new')} games on this club. Floors still lean on the previous team. "
                f"Need {MIN_GAMES} games here before picks or parlays."
            ),
        })
    if shock:
        names = ", ".join(item["name"] for item in shock[:2])
        kinds = {item.get("kind") for item in shock}
        if "in" in kinds and "out" in kinds:
            tip = f"{names} just changed the roster. Usage and minutes can move on the debut and the first few games."
        elif "in" in kinds:
            tip = f"{names} debuts tonight. Watch whether his usage comes out of this role."
        else:
            tip = f"{names} is off this roster. Remaining minutes and shots can move before the book fully catches up."
        tags.append({"t": "Roster shock", "k": "info", "tip": tip})
    former = {row["team_id"] for row in rows if row["team_id"] != rows[-1]["team_id"]}
    if opp_id in former:
        tags.append({"t": "Former team", "k": "story", "tip": f"Played for {opp} earlier this season."})
    tags.extend(_narrative_tags(narratives, name, team, opp, game["slate_date"]))

    splits = []
    for item in outs[:3]:
        if item["min"] < 18:
            continue
        mate_games = season.played[item["id"]]
        own = [row for row in rows if row["team_id"] == rows[-1]["team_id"]]
        without = [value(row, code) for row in own if row["game_id"] not in mate_games]
        with_him = [value(row, code) for row in own if row["game_id"] in mate_games]
        if len(without) >= 2 and len(with_him) >= 3:
            splits.append({
                "name": item["name"], "n": len(without),
                "without": round(_mean(without), 1), "with": round(_mean(with_him), 1),
            })

    allowed = season.allowed[opp_id]
    opp_ratio = None
    if len(allowed) >= 5 and league_allowed.get(code):
        opp_ratio = round(_mean([item[code] for item in allowed]) / league_allowed[code], 3)
    star_ratio = round(_mean(season.star_ratio[opp_id]), 3) if len(season.star_ratio[opp_id]) >= 6 else None

    floors = {
        "f100": _floor_level(vals, 1.0), "f90": _floor_level(vals, 0.9),
        "f80": _floor_level(vals, 0.8), "f70": _floor_level(vals, 0.7),
    }
    leg = {
        "id": player_id, "name": name, "team": team, "opp": opp, "game": game["id"],
        "code": code, "label": LABEL[code], "short": SHORT[code],
        "status": status, "role": role, "grade": grade, "why_not": why_not,
        "line": line, "open": open_line, "mark": mark,
        "setup": setup, "juice": juice, "pegs": pegs, "play": play,
        "p_over": main_peg["est"] if main_peg else None, "p_pred": p_pred, "floor_ok": floor_ok,
        "line_avg": _round(line_avg), "shift": round(shift, 2),
        "n": count, "mean": _round(mid), "median": _round(median), "sd": _round(spread),
        "cv": round(cv, 2), "skew": round(_skew(vals), 2), "low": min(vals), "q10": _round(q10),
        "floors": floors,
        "rank": rank, "top3": _round(top3, 2), "top1": _round(top1, 2), "min": _round(min_mean),
        "min_sd": _round(min_sd), "heat": round(heat, 2), "l5": _round(_mean(vals[-5:])),
        "rung": rung_out, "score": round(score, 4),
        "vals": vals[-25:], "tags": tags, "splits": splits,
        "opp_ratio": opp_ratio, "star_ratio": star_ratio, "fav_by": fav_by,
        "matchup": matchup if matchup and matchup.get("rank") else None,
        "share": _round(share, 3), "share5": _round(share5, 3),
        "h2h_mean": _round(h2h_mean), "h2h_n": h2h_n,
        "diag": diag,
        "safe": safe,
        "return_gap": return_gap,
        "return_soak": [
            {"name": item["name"], "pts": item["pts"], "gap": item["gap"]}
            for item in (return_soak or [])[:3]
        ],
        "fragile": fragile,
        "rematch_margin": rematch_margin,
        "last_margin": last_margin,
        "debut": bool(trade.get("debut")),
        "new_team": bool(trade.get("thin")),
        "roster_shock": bool(shock),
    }
    diag = dict(leg.get("diag") or {})
    if trade.get("debut"):
        diag["debut"] = True
    if trade.get("thin"):
        diag["new_team"] = True
    if shock:
        diag["roster_shock"] = True
    leg["diag"] = diag
    if final:
        leg["act"] = act
        if line is not None:
            leg["hit"] = act > line
        if rung_out:
            rung_out["hit"] = act >= rung_out["line"]
            if floor_ok:
                record["pool"].add(rung_out["hit"], rung_out["dec"])
                record[rung_out["tier"]].add(rung_out["hit"], rung_out["dec"])
                record["grade_star" if grade == "Star" else "grade_core"].add(rung_out["hit"], rung_out["dec"])
                if script.get("risk"):
                    record[f"script_{script['risk']}"].add(rung_out["hit"], rung_out["dec"])
        if role and main_peg and main_peg.get("hit") is not None and (main_peg.get("dec") or line is not None):
            dec = main_peg.get("dec") or 1.91
            record["setup"][max(-3, min(8, points))].add(main_peg["hit"], dec)
    return leg


def _pegs(code, line, ladder, vals, points, act, median=None):
    """Every rung with the main line in its place, plus which rungs to play.

    The rung one whole number above a half-point line is the over itself, so its
    price is the over price. Without a posted line the board still lays out
    history around his median so Shine can rank before books post.
    """
    count = len(vals)
    ten = vals[-10:]
    proj = line if line is not None else median
    over_at = math.floor(proj) + 1 if proj is not None else None
    rungs = list(ladder)
    if len(rungs) < 3 and proj is not None:
        step = 5 if code in PICK_CODES else 2
        base = math.floor(proj / step) * step
        have = {rung for rung, _ in rungs} | ({over_at} if over_at is not None else set())
        rungs += [
            (float(base + step * offset), None)
            for offset in (-2, -1, 0, 1, 2, 3)
            if base + step * offset > 0 and base + step * offset not in have
        ]
    if over_at is not None and not any(rung == over_at for rung, _ in rungs):
        rungs.append((float(over_at), None))
    pegs = []
    for rung, price in sorted(rungs):
        clears = sum(item >= rung for item in vals)
        dec = decimal_odds(price) if price else None
        if dec and dec > 16 and rung != over_at:
            continue
        is_main = rung == over_at
        history = (clears + 1) / (count + 2)
        if dec:
            implied = 1 / dec
            est = round(_chance(implied, history, points), 3)
        elif is_main or line is None:
            est = round(history, 3)
        else:
            est = None
        peg = {
            "line": rung, "main": is_main, "price": price, "dec": round(dec, 3) if dec else None,
            "k": clears, "k10": sum(item >= rung for item in ten),
            "est": est,
        }
        if act is not None:
            peg["hit"] = act >= rung
        pegs.append(peg)
    play = {"main": None, "down": None, "safer": None, "reach": None}
    for index, peg in enumerate(pegs):
        if peg["main"]:
            play["main"] = index
    if play["main"] is not None:
        at = play["main"]
        if at > 0:
            play["down"] = at - 1
        for index in range(at - 1, -1, -1):
            peg = pegs[index]
            # Safer can be history-only before prices post.
            # Safe is the same market, one rung down, even when the price is very short.
            if peg["k"] / count >= SAFER_CLEAR:
                play["safer"] = index
                break
        if at + 1 < len(pegs):
            nxt = pegs[at + 1]
            if nxt["dec"] is None or nxt["dec"] <= REACH_MAX:
                play["reach"] = at + 1
    return pegs, play


def _peg(leg: dict, tier: str) -> dict | None:
    index = (leg.get("play") or {}).get(tier)
    return leg["pegs"][index] if index is not None else None


def _carry_bucket(gap_z: float) -> int:
    for index, edge in enumerate(CARRY_BUCKETS):
        if gap_z < edge:
            return index
    return len(CARRY_BUCKETS)


def _equity_ok(leg: dict) -> bool:
    """Favored-team lead or support; on a coin flip, a real lead chance."""
    fav_by = leg.get("fav_by")
    lead = leg.get("lead_p") or 0.0
    if fav_by is None:
        return lead >= EQUITY_TOSS
    if abs(fav_by) < 3:
        return lead >= EQUITY_TOSS
    if fav_by > 0:
        return lead >= EQUITY_FAV
    return False


def _clear_fav_lead(leg: dict) -> bool:
    return (leg.get("fav_by") or 0) > 0 and (leg.get("lead_p") or 0) >= EQUITY_CLEAR


def _edge_ready(leg: dict) -> bool:
    """Role and availability already cleared; only predictive edge was soft."""
    if not leg.get("role"):
        return False
    if leg.get("grade") == "Swing":
        return False
    if leg.get("code") not in PICK_CODES and not leg.get("coupled"):
        return False
    whys = leg.get("why_not") or []
    return bool(whys) and all("Edge score" in why for why in whys)


def _lock_equity(legs: list[dict]) -> None:
    """Keep the pool on the winning side's lead and support scorers.

    A clear favorite lead with edge +3 can still qualify; everyone else needs
    the usual edge floor plus the equity gate. Posted lines are not required.
    Fragile thin favorites (rematch/form blowouts) never get the +3 clear-lead shortcut.
    """
    for leg in legs:
        setup = (leg.get("setup") or {}).get("score") or 0
        fragile = bool(leg.get("fragile") or (leg.get("setup") or {}).get("fragile"))
        if (
            leg["status"] == "watch"
            and _clear_fav_lead(leg)
            and setup >= SETUP_CLEAR_LEAD
            and _edge_ready(leg)
            and not fragile
        ):
            leg["status"] = "pool"
            leg["why_not"] = []
        if leg["status"] == "pool" and fragile:
            leg["status"] = "watch"
            why = list(leg.get("why_not") or [])
            if FRAGILE_WHY not in why:
                why.append(FRAGILE_WHY)
            leg["why_not"] = why
        if leg["status"] == "pool" and not _equity_ok(leg):
            leg["status"] = "watch"
            why = list(leg.get("why_not") or [])
            if EQUITY_WHY not in why:
                why.append(EQUITY_WHY)
            leg["why_not"] = why


def _pick_score(leg: dict) -> float:
    """Predictive clear rate + edge + lead equity. Book price never enters."""
    edge = (leg.get("setup") or {}).get("score") or 0
    return (
        (leg.get("p_pred") if leg.get("p_pred") is not None else leg.get("score") or 0.0)
        + EDGE_RANK_BONUS * edge
        + LEAD_RANK_BONUS * (leg.get("lead_p") or 0.0)
        + (FAV_RANK_BONUS if (leg.get("fav_by") or 0) > 0 else 0.0)
    )


def _tally_shine(leg: dict, record: dict) -> None:
    if leg.get("act") is None:
        return
    for tier in ("main", "down", "safer", "reach"):
        peg = _peg(leg, tier)
        if peg and peg.get("dec") is not None and peg.get("hit") is not None:
            record[f"shine_{tier}"].add(peg["hit"], peg["dec"])


def _carry(candidates, season: _Season, team_id, team, final, box, regs):
    """Who should lead the team in points, and how often that call has held."""
    if len(candidates) < 2:
        return None
    posted = [item for item in candidates if item["line"] is not None]
    source = "line" if len(posted) >= 3 else "avg"
    pool = posted if source == "line" else candidates
    key = "line" if source == "line" else "mean"
    ordered = sorted(pool, key=lambda item: -item[key])
    first, second = ordered[0], ordered[1]
    gap = first[key] - second[key]
    gap_z = gap / (math.sqrt(first["sd"] ** 2 + second["sd"] ** 2) or 1.0)
    bucket = _carry_bucket(gap_z)
    seen, right = season.carry_gap[bucket]
    conf = right / seen if seen >= 20 else CARRY_PRIOR[bucket]
    team_seen, team_right = season.carry_team[team_id]
    held = season.outscored[first["id"]]
    out = {
        "lead": first["name"], "lead_id": first["id"], "second": second["name"],
        "source": source, "lead_num": _round(first[key]), "second_num": _round(second[key]),
        "gap": _round(gap), "conf": round(conf, 2), "conf_n": seen,
        "lead_led": _round(first["led"], 2), "second_led": _round(second["led"], 2),
        "team_rate": round(team_right / team_seen, 2) if team_seen >= 6 else None, "team_n": team_seen,
    }
    field = [item for item in candidates if item["games"] >= 4]
    if len(field) >= 2:
        chances = _lead_chances([
            (item["line"] if item["line"] is not None else item["mean"], item["sd"]) for item in field
        ])
        ranked = sorted(zip(chances, field), key=lambda pair: -pair[0])
        out["field"] = [
            {
                "id": item["id"], "name": item["name"], "p": round(chance, 3),
                "proj": _round(item["line"] if item["line"] is not None else item["mean"]),
                "posted": item["line"] is not None,
                "share": _round(item["share"], 3), "share5": _round(item["share5"], 3),
            }
            for chance, item in ranked[:5]
        ]
        out["watch"] = ranked[0][0] < 0.5 and ranked[1][0] >= 0.25
        if final:
            mates = {row["player_id"]: (row.get("pts") or 0) for row in box.values()
                     if row.get("team_id") == team_id and (row.get("seconds") or 0) > 0}
            if mates:
                best = max(mates.values())
                for chance, item in ranked:
                    cell = season.lead_cal[_lead_bucket(chance)]
                    cell[0] += 1
                    cell[1] += chance
                    cell[2] += mates.get(item["id"]) == best
                season.lead_fav[0] += 1
                season.lead_fav[1] += mates.get(ranked[0][1]["id"]) == best
                for entry in out["field"]:
                    entry["led"] = mates.get(entry["id"]) == best
                    entry["pts"] = mates.get(entry["id"])
    if len(held) >= 4:
        out["outscored"] = {
            "n": len(held),
            "pts": sum(item[0] for item in held),
            "pra": sum(item[1] for item in held),
        }
    if final and source == "line":
        mates = [row for row in box.values() if row.get("team_id") == team_id and (row.get("seconds") or 0) > 0]
        if mates:
            top = max((row.get("pts") or 0) for row in mates)
            leaders = {row["player_id"] for row in mates if (row.get("pts") or 0) == top}
            out["right"] = first["id"] in leaders
            names = [item["name"] for item in candidates if item["id"] in leaders]
            out["actual"] = names[0] if names else None
            out["actual_pts"] = top
    return out


def _fill_ok(leg: dict) -> bool:
    """Next coupled market when the strict pool is short of five."""
    if not leg.get("coupled") or not leg.get("role") or leg.get("grade") == "Swing":
        return False
    if any("questionable" in why.lower() for why in (leg.get("why_not") or [])):
        return False
    if leg.get("debut") or leg.get("new_team"):
        return False
    setup = (leg.get("setup") or {}).get("score") or 0
    if setup < 2 or not _equity_ok(leg):
        return False
    if (leg.get("fav_by") or 0) < 0 and setup < 4:
        return False
    return (leg.get("p_pred") or 0) >= 0.42


def _pick(eligible: list[dict], extra: list[dict] | None = None) -> list[dict]:
    """Best coupled markets tonight. One leg a player, three a game, five a night.

    The strict pool goes first. If it is short of five, the next coupled markets
    that still clear role, equity, and a modest edge fill the card.
    """
    def order(legs: list[dict]) -> list[dict]:
        return sorted(
            legs,
            key=lambda leg: (-_pick_score(leg), -((leg.get("setup") or {}).get("score") or 0), leg["name"]),
        )

    seen = set()
    per_game = defaultdict(int)
    picks = []
    for leg in order(eligible) + order(extra or []):
        if leg["id"] in seen or per_game[leg["game"]] >= PER_GAME:
            continue
        seen.add(leg["id"])
        per_game[leg["game"]] += 1
        picks.append(leg)
        if len(picks) >= PICKS:
            break
    return picks


def _locked(eligible, extra, payload_games) -> list[dict]:
    """Tonight's locked safe rungs: one per player, most room under the line first."""
    best = {}
    for view in payload_games.values():
        for leg in view.get("legs") or []:
            safe = leg.get("safe")
            if not safe or not safe.get("locked"):
                continue
            key = leg["id"]
            rank = (safe["room"] or 0, safe["clear"], -leg["cv"])
            if key not in best or rank > best[key][0]:
                best[key] = (rank, leg)
    ordered = sorted(best.values(), key=lambda item: item[0], reverse=True)
    return [leg for _, leg in ordered[:LOCK_MAX]]


def _pick_ref(leg: dict) -> dict:
    return {"game": leg["game"], "id": leg["id"], "code": leg["code"]}


def _absorb(game, props, box, season: _Season, abbr) -> None:
    """Fold a finished game into what later games may use."""
    game_id = game["id"]
    sides = defaultdict(list)
    for player_id, row in box.items():
        if (row.get("seconds") or 0) <= 0:
            continue
        team_id = row.get("team_id")
        opp_id = game["away_id"] if team_id == game["home_id"] else game["home_id"]
        item = {
            "game_id": game_id, "player_id": player_id, "team_id": team_id,
            "opp_id": opp_id, "home_id": game["home_id"], "away_id": game["away_id"],
            "pts": row.get("pts") or 0, "reb": row.get("reb") or 0, "ast": row.get("ast") or 0,
            "fg3m": row.get("fg3m") or 0, "fg3a": row.get("fg3a") or 0,
            "fgm": row.get("fgm") or 0, "fta": row.get("fta") or 0,
            "blk": row.get("blk") or 0, "stl": row.get("stl") or 0, "fga": row.get("fga") or 0,
            "min": (row.get("seconds") or 0) / 60.0, "date": game["slate_date"],
            "slate_date": game["slate_date"],
            "q4_seconds": row.get("q4_seconds"),
            "q4_finish": row.get("q4_finish"),
            "home_id": game["home_id"],
            "home_score": game.get("home_score"),
            "away_score": game.get("away_score"),
            "margin": (
                (game.get("home_score") - game.get("away_score"))
                if team_id == game["home_id"] and game.get("home_score") is not None and game.get("away_score") is not None
                else (game.get("away_score") - game.get("home_score"))
                if game.get("home_score") is not None and game.get("away_score") is not None
                else None
            ),
            "load": (row.get("fga") or 0) + 0.44 * (row.get("fta") or 0) + (row.get("tov") or 0),
        }
        sides[item["team_id"]].append(item)
    main = defaultdict(dict)
    for prop in props:
        if prop["kind"] == "ou" and prop["code"] in CODES and prop["line_num"] is not None:
            main[prop["player_id"]][prop["code"]] = prop["line_num"]

    for team_id in (game["home_id"], game["away_id"]):
        opp_id = game["away_id"] if team_id == game["home_id"] else game["home_id"]
        mine = sides.get(team_id, [])
        theirs = sides.get(opp_id, [])
        season.team_load[(game_id, team_id)] = sum(row["load"] for row in mine)
        season.team_sorted[(game_id, team_id)] = {
            code: sorted((value(row, code) for row in mine), reverse=True) for code in CODES
        }
        season.allowed[team_id].append({code: sum(value(row, code) or 0 for row in theirs) for code in CODES})
        leads = sorted(
            ((_mean([item["pts"] for item in season.hist[row["player_id"]]]), row)
             for row in theirs if len(season.hist[row["player_id"]]) >= 6),
            key=lambda pair: -pair[0],
        )
        for average, row in leads[:2]:
            if average >= 12:
                season.star_ratio[team_id].append(row["pts"] / average)

        # Carry: did the highest points line lead the team?
        posted = [(main[row["player_id"]]["pts"], row) for row in mine if "pts" in main.get(row["player_id"], {})
                  and len(season.hist[row["player_id"]]) >= MIN_GAMES]
        if len(posted) >= 3 and mine:
            posted.sort(key=lambda pair: -pair[0])
            (line1, row1), (line2, row2) = posted[0], posted[1]
            sd1 = _sd([item["pts"] for item in season.hist[row1["player_id"]]])
            sd2 = _sd([item["pts"] for item in season.hist[row2["player_id"]]])
            gap_z = (line1 - line2) / (math.sqrt(sd1 ** 2 + sd2 ** 2) or 1.0)
            top = max(row["pts"] for row in mine)
            led = row1["pts"] == top
            for bucket in (season.carry_gap[_carry_bucket(gap_z)], season.carry_team[team_id], season.carry_all):
                bucket[0] += 1
                bucket[1] += led
            pra_line = main.get(row1["player_id"], {}).get("pra")
            if not led and pra_line:
                season.outscored[row1["player_id"]].append(
                    (row1["pts"] >= 0.8 * line1, value(row1, "pra") >= 0.8 * pra_line)
                )
        season.team_games[team_id].append(game_id)
        season.last_date[team_id] = game["slate_date"]

    for rows in sides.values():
        for row in rows:
            season.hist[row["player_id"]].append(row)
            season.played[row["player_id"]].add(game_id)
    for player_id, lines in main.items():
        if player_id in season.played and game_id in season.played[player_id]:
            for code, line in lines.items():
                season.line_hist[(player_id, code)].append(line)

    home_score, away_score = game.get("home_score"), game.get("away_score")
    if home_score is None or away_score is None:
        return
    home = abbr.get(game["home_id"], "")
    away = abbr.get(game["away_id"], "")
    season.margins[game["home_id"]].append(home_score - away_score)
    season.margins[game["away_id"]].append(away_score - home_score)
    season.h2h[tuple(sorted((game["home_id"], game["away_id"])))].append(
        {"date": game["slate_date"], "away": away, "home": home, "away_score": away_score, "home_score": home_score}
    )
    fav, points = _parse_spread(game.get("spread"), home, away)
    if fav and points is not None:
        margin = (home_score - away_score) * (1 if fav == home else -1)
        season.spread_miss.append(margin - points)
        season.fav_games.append((points, margin))


def _record_out(record: dict, nights: list[dict], season: _Season) -> dict:
    spread_rows = []
    for low, high in ((0, 3), (3, 6), (6, 9.5), (9.5, 40)):
        rows = [(spread, margin) for spread, margin in season.fav_games if low <= spread < high]
        if rows:
            spread_rows.append({
                "low": low, "high": high, "n": len(rows),
                "won": sum(margin > 0 for _, margin in rows),
                "blow": sum(abs(margin) >= BLOWOUT for _, margin in rows),
            })
    carry_rows = []
    labels = ("under 0.15", "0.15 to 0.35", "0.35 to 0.6", "0.6 to 0.9", "0.9 to 1.2", "1.2 and up")
    for index, label in enumerate(labels):
        seen, right = season.carry_gap[index]
        if seen:
            carry_rows.append({"gap": label, "n": seen, "right": right})
    lead_rows = []
    edges = (0.0,) + LEAD_BUCKETS + (1.0,)
    for index in range(len(LEAD_BUCKETS) + 1):
        seen, summed, led = season.lead_cal[index]
        if seen:
            lead_rows.append({
                "low": edges[index], "high": edges[index + 1], "n": seen,
                "said": round(summed / seen, 3), "led": round(led / seen, 3),
            })
    return {
        "rules": {
            "min_games": MIN_GAMES, "role_rank": ROLE_RANK, "role_minutes": ROLE_MINUTES,
            "clear": CLEAR_FLOOR, "price_low": PRICE_LOW, "price_high": PRICE_HIGH,
            "raised_sd": RAISED_SD, "picks": PICKS, "per_game": PER_GAME, "blowout": BLOWOUT,
            "setup_min": SETUP_MIN, "setup_clear_lead": SETUP_CLEAR_LEAD,
            "setup_hot": SETUP_HOT, "safer_clear": SAFER_CLEAR,
            "equity_fav": EQUITY_FAV, "equity_toss": EQUITY_TOSS, "equity_clear": EQUITY_CLEAR,
            "predictive": True,
        },
        "picks": {tier: record[f"pick_{tier}"].out() for tier in ("main", "down", "safer", "reach")},
        "shine": {tier: record[f"shine_{tier}"].out() for tier in ("main", "down", "safer", "reach")},
        "locked": record["locked"].out(),
        "setup": [
            {"score": score, **record["setup"][score].out()}
            for score in sorted(record["setup"]) if record["setup"][score].n
        ],
        "lead": {"n": season.lead_fav[0], "right": season.lead_fav[1], "buckets": lead_rows},
        "pool": record["pool"].out(),
        "bedrock": record["bedrock"].out(),
        "ninety": record["ninety"].out(),
        "raised": record["raised"].out(),
        "boards": record["boards"].out(),
        "grade": {"star": record["grade_star"].out(), "core": record["grade_core"].out()},
        "script": {key: record[f"script_{key}"].out() for key in ("low", "mid", "high")},
        "control": record["control"].out(),
        "blind": record["blind"].out(),
        "nights": {
            "n": len(nights),
            "winning": sum(night["main_hit"] * 2 > night["n"] for night in nights),
            "first": nights[0]["date"] if nights else None,
            "last": nights[-1]["date"] if nights else None,
        },
        "recent": nights[-14:],
        "spread": spread_rows,
        "sigma": round(_sd(season.spread_miss), 1) if len(season.spread_miss) >= 60 else SIGMA_DEFAULT,
        "carry": {"n": season.carry_all[0], "right": season.carry_all[1], "by_gap": carry_rows},
    }
