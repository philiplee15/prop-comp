"""Challenge Double: ultra-safe 2–3 leg parlays for the $650 → $50K climb.

This sits beside Shine. Shine ranks favored lead/support scorers at the main
line. Challenge Double only uses reduced milestone floors that clear with a
healthy margin, survive bad scripts, and stack to at least 2× (cap 3×).

Gates are intentional and editable — the payload ships `algo` so the board can
show the rules for approval and revision.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from itertools import combinations

# --- Tunable gates (approve / revise these) ---------------------------------
ALGO = {
    "name": "Challenge Double",
    "goal": "2–3 leg parlays, 2.0×–3.0× payout, absolute floors only",
    "legs": {"min": 2, "max": 3},
    "payout": {"min": 2.0, "max": 3.0},
    "markets": ["pts", "pra", "pr", "pa", "reb", "ast", "ra"],
    "source": "milestone rungs (N+), not main O/U",
    "gates": [
        {
            "id": "avail",
            "title": "Active only",
            "rule": "Skip Out / Day-To-Day / Questionable. Challenge does not ride availability coin flips.",
        },
        {
            "id": "minutes",
            "title": "Minute floor",
            "rule": "Season average ≥ 26 minutes. Starters only in practice; blowout-minute dogs need low minute SD.",
        },
        {
            "id": "clear",
            "title": "Season clear",
            "rule": "Cleared this milestone in ≥ 80% of prior games this season (min 8 games).",
        },
        {
            "id": "form",
            "title": "Last-five hard gate",
            "rule": "Cleared in ≥ 4 of last 5. Recency alone is not enough — it is required, not sufficient.",
        },
        {
            "id": "early",
            "title": "Early-clear floor",
            "rule": "20th-percentile season mark (f80) must sit at or above the milestone. Prefer legs that can be mostly done by half.",
        },
        {
            "id": "cushion",
            "title": "Healthy cushion",
            "rule": "Season mean at least 2.5 above the equivalent half-line. No one-rebound / one-assist tightropes.",
        },
        {
            "id": "slim",
            "title": "Anti slim-miss",
            "rule": "Block legs where ≥ 22% of games miss by 1–2 of the milestone unless cushion ≥ 4.5. Kills Markkanen-style one-board shorts.",
        },
        {
            "id": "script",
            "title": "Script death filter",
            "rule": "If any of the last five is a catastrophic script night (< 35% of the milestone on a volume market), skip. Covers Fox 2-pt / early-checkout blowouts.",
        },
        {
            "id": "price",
            "title": "Leg price window",
            "rule": "Decimal 1.12–1.55 per leg. Juice for safety; stretch only when clear/form/early still pass.",
        },
        {
            "id": "stack",
            "title": "Ticket stack",
            "rule": "One leg per player. Prefer mixing sides. Product of decimals must land in 2.0×–3.0×.",
        },
        {
            "id": "context",
            "title": "Slate context",
            "rule": "Low totals tilt toward combo / peripheral floors. Tiny spreads + dog minutes stay off volume overs. Favorite equity is a bonus, not a free pass.",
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
CLEAR_MIN = 0.80
CLEAR5_MIN = 0.80
CUSHION_MIN = 2.5
NEAR_MISS_SHARE = 0.22
NEAR_MISS_CUSHION = 4.5
SCRIPT_DEATH = 0.35
DEC_MIN = 1.12
DEC_MAX = 1.55
PER_GAME = 3
PAYOUT_MIN = 2.0
PAYOUT_MAX = 3.0
TOP_POOL = 14


def value(row: dict, code: str) -> float:
    return sum((row.get(field) or 0) for field in FIELDS[code])


def american_dec(price) -> float | None:
    try:
        number = int(str(price).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if number == 0:
        return None
    return 1 + 100 / (-number) if number < 0 else 1 + number / 100


def _fav_by(spread, team: str, home: str, away: str) -> float | None:
    """Points the team is favored by (positive = favorite)."""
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


def _shape(vals: list[float], line: float) -> dict | None:
    if len(vals) < MIN_GAMES:
        return None
    l5 = vals[-5:]
    l10 = vals[-10:]
    mean = statistics.mean(vals)
    sorted_v = sorted(vals)
    f80 = sorted_v[max(0, int(math.ceil(0.2 * len(vals)) - 1))]
    f90 = sorted_v[max(0, int(math.ceil(0.1 * len(vals)) - 1))]
    clear = sum(v >= line for v in vals) / len(vals)
    clear5 = sum(v >= line for v in l5) / len(l5)
    clear10 = sum(v >= line for v in l10) / len(l10)
    cushion = mean - (line - 0.5)
    near_miss = sum(1 for v in vals if line - 2 <= v <= line - 1) / len(vals)
    return {
        "n": len(vals),
        "mean": round(mean, 1),
        "clear": round(clear, 3),
        "clear5": round(clear5, 3),
        "clear10": round(clear10, 3),
        "cushion": round(cushion, 1),
        "f80": f80,
        "f90": f90,
        "near_miss": round(near_miss, 3),
        "l5": [round(v, 1) if isinstance(v, float) else v for v in l5],
        "low5": min(l5),
    }


def _blocked(shape: dict, line: float, code: str, dec: float, minutes: float, min_sd: float) -> list[str]:
    why = []
    if minutes < MIN_MINUTES:
        why.append(f"minutes {minutes:.1f} < {MIN_MINUTES:g}")
    if shape["clear"] < CLEAR_MIN:
        why.append(f"season clear {shape['clear']:.0%} < {CLEAR_MIN:.0%}")
    if shape["clear5"] < CLEAR5_MIN:
        why.append(f"L5 clear {shape['clear5']:.0%} < {CLEAR5_MIN:.0%}")
    if shape["f80"] < line:
        why.append(f"f80 {shape['f80']} < milestone {line:g}+")
    if shape["cushion"] < CUSHION_MIN:
        why.append(f"cushion {shape['cushion']} < {CUSHION_MIN}")
    if shape["near_miss"] >= NEAR_MISS_SHARE and shape["cushion"] < NEAR_MISS_CUSHION:
        why.append(f"slim-miss rate {shape['near_miss']:.0%} with thin cushion")
    if code in VOLUME and shape["low5"] < line * SCRIPT_DEATH:
        why.append(f"script-death L5 low {shape['low5']} vs {line:g}+")
    if dec < DEC_MIN or dec > DEC_MAX:
        why.append(f"price {dec:.2f} outside {DEC_MIN}–{DEC_MAX}")
    if min_sd > 6.5 and minutes < 30:
        why.append(f"volatile minutes SD {min_sd:.1f}")
    return why


def _score(shape: dict, line: float, code: str, is_fav: bool, minutes: float, min_sd: float, low_total: bool) -> float:
    early = shape["f80"] - line
    score = (
        shape["clear"] * 4
        + shape["clear5"] * 2.5
        + shape["clear10"] * 1.2
        + min(shape["cushion"], 15) / 2
        + max(early, 0) * 1.2
        + (0.55 if is_fav else 0.0)
        + (0.4 if minutes >= 32 else 0.0)
        + (0.35 if min_sd <= 3.5 else 0.0)
        + (0.35 if code in ("pra", "pr", "pa", "ra") else 0.0)
    )
    if low_total and code == "pts" and shape["cushion"] < 5:
        score -= 0.35
    if not is_fav and min_sd > 5:
        score -= 0.45
    return round(score, 3)


def _hist_index(games, stats_by_game) -> dict[str, list[dict]]:
    """Prior player-games keyed by player, oldest → newest, with slate_date."""
    by_date = {game["id"]: game for game in games}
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


def build(
    games,
    props_by_game,
    stats_by_game,
    teams,
    players,
    avail_by_game,
) -> dict[str, dict]:
    """Return {slate_date: challenge payload} for every slate that has games."""
    abbr = {tid: (row.get("abbr") or "") for tid, row in teams.items()}
    hist = _hist_index(games, stats_by_game)
    by_date: dict[str, list] = defaultdict(list)
    for game in games:
        by_date[game["slate_date"]].append(game)

    days = {}
    for slate in sorted(by_date):
        slate_games = sorted(by_date[slate], key=lambda g: (g.get("tip_utc") or "", g["id"]))
        game_payloads = []
        all_candidates = []
        for game in slate_games:
            view = _game_challenge(
                game,
                props_by_game.get(game["id"], []),
                avail_by_game.get(game["id"], []),
                hist,
                abbr,
                players,
                slate,
            )
            # Ticket search needs every passing rung, not just the top-3 display picks.
            all_candidates.extend(view.pop("pool", []) or [])
            game_payloads.append(view)
        ticket = _ticket(all_candidates)
        days[slate] = {
            "algo": ALGO,
            "games": game_payloads,
            "ticket": ticket,
        }
    return days


def _game_challenge(game, props, avail, hist, abbr, players, slate: str) -> dict:
    home = abbr.get(game["home_id"], "")
    away = abbr.get(game["away_id"], "")
    risk, out = _risk_sets(avail)
    low_total = (game.get("total") or 220) < 215
    total = game.get("total")
    spread = game.get("spread")

    notes = []
    if risk:
        names = [((players.get(pid) or {}).get("name") or pid) for pid in risk]
        notes.append(f"Excluded day-to-day: {', '.join(names)}")
    if out:
        names = [((players.get(pid) or {}).get("name") or pid) for pid in out]
        notes.append(f"Out: {', '.join(names)}")
    if low_total:
        notes.append(f"Low total ({total}): prefer combo / peripheral floors over raw points.")

    candidates = []
    for prop in props:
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
        rows = [r for r in hist.get(pid, []) if r["slate_date"] < slate]
        if len(rows) < MIN_GAMES:
            continue
        person = players.get(pid) or {}
        team_id = rows[-1].get("team_id") or person.get("team_id")
        team = abbr.get(team_id, "")
        if team not in (home, away):
            continue
        vals = [value(r, code) for r in rows]
        minutes_list = [(r.get("seconds") or 0) / 60.0 for r in rows]
        minutes = statistics.mean(minutes_list)
        min_sd = statistics.pstdev(minutes_list) if len(minutes_list) > 1 else 0.0
        shape = _shape(vals, line)
        if not shape:
            continue
        dec = american_dec(prop.get("price_a"))
        if dec is None:
            continue
        why = _blocked(shape, line, code, dec, minutes, min_sd)
        fav_by = _fav_by(spread, team, home, away)
        is_fav = (fav_by or 0) > 0
        early = shape["f80"] - line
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
            "score": _score(shape, line, code, is_fav, minutes, min_sd, low_total) if not why else None,
            "clear": shape["clear"],
            "clear5": shape["clear5"],
            "clear10": shape["clear10"],
            "cushion": shape["cushion"],
            "f80": shape["f80"],
            "f90": shape["f90"],
            "early": round(early, 1),
            "near_miss": shape["near_miss"],
            "mean": shape["mean"],
            "n": shape["n"],
            "min": round(minutes, 1),
            "min_sd": round(min_sd, 1),
            "l5": shape["l5"],
            "vals": vals[-12:],
            "fav_by": fav_by,
            "pass": not why,
            "why": why,
            "bits": _bits(shape, line, code, is_fav, early, low_total),
        }
        if leg["pass"]:
            candidates.append(leg)

    candidates.sort(key=lambda leg: (-(leg["score"] or 0), leg["dec"], leg["name"]))
    # Top 3 unique players for the game (best passing line each).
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

    # Slim payload for ticket search (drop long val arrays).
    pool = [
        {
            key: leg[key]
            for key in (
                "game", "id", "name", "team", "opp", "code", "short", "label",
                "line", "mark", "price", "dec", "score", "clear", "clear5",
                "cushion", "f80", "early", "bits", "l5",
            )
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
        "top": top,
        "pool": pool,
        "n_pass": len(candidates),
    }


def _bits(shape, line, code, is_fav, early, low_total) -> list[str]:
    bits = [
        f"cleared {shape['clear']:.0%} season / {shape['clear5']:.0%} L5",
        f"f80 {shape['f80']} vs {line:g}+ (early {early:+.0f})",
        f"cushion {shape['cushion']}",
    ]
    if is_fav:
        bits.append("favorite side")
    if early >= 2:
        bits.append("half-clear cushion")
    if low_total and code in ("pra", "pr", "pa", "ra", "reb", "ast"):
        bits.append("low-total floor market")
    return bits


def _ticket(candidates: list[dict]) -> dict | None:
    """Best 2–3 leg stack in the 2×–3× window, one player each."""
    # Per player: safest high-score floors plus the longest still-safe price so
    # a 3-leg card can still clear the 2× floor on a juice-heavy slate.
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
    # Prefer higher-score players first, but keep enough stretch legs in the pool.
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
            gclear = 1.0
            for leg in combo:
                gclear *= leg["clear"]
            gclear **= 1 / n
            teams = len({leg["team"] for leg in combo})
            avg_score = sum(leg["score"] or 0 for leg in combo) / n + 0.12 * teams
            # Prefer payout nearer 2.3× (room under the 3× cap without extra risk).
            target_fit = 1 - min(abs(payout - 2.3) / 1.0, 1.0)
            rank = avg_score + gclear * 2 + target_fit * 0.4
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
                        "clear": leg["clear"],
                        "clear5": leg["clear5"],
                        "cushion": leg["cushion"],
                        "f80": leg["f80"],
                        "early": leg["early"],
                        "bits": leg["bits"],
                        "l5": leg["l5"],
                    }
                    for leg in combo
                ],
            }
            if best is None or item["score"] > best["score"]:
                best = item
    return best
