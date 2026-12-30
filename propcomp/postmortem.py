"""Nightly postmortem: what the card said, what happened, why it missed, what we changed.

Rebuilt on every export from the walk-forward anchor payload, so every number is
what the engine knew before tip. Writes docs/data/postmortem.json for docs/report.html.

Three things are kept apart on purpose:
  * accuracy at the posted line (the book is efficient; ~50% is the honest base rate),
  * accuracy on the locked safe tier (a gated rung under the line; the 80% target lives here),
  * rule studies, split into halves of the season so a rule has to hold twice to count.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date as _date

from propcomp.db import ROOT

LESSONS = ROOT / "data" / "lessons.json"
TARGET = 0.80
FORWARD_START = "2026-12-16"   # picks from this date on were made after the rules were chosen
NIGHTS = 10
PICK_CODES = ("pts", "pra", "pr", "pa")


def _rate(hits: int, n: int):
    return round(hits / n, 4) if n else None


def _mean(values):
    values = [item for item in values if item is not None]
    return sum(values) / len(values) if values else None


def _load_lessons() -> list[dict]:
    try:
        data = json.loads(LESSONS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in (data.get("lessons") if isinstance(data, dict) else data) or [] if isinstance(item, dict)]


def _graded_legs(anchor_days: dict) -> list[tuple[str, dict]]:
    out = []
    for day, payload in anchor_days.items():
        for view in (payload.get("games") or {}).values():
            total = (view.get("script") or {}).get("total")
            for leg in view.get("legs") or []:
                if leg.get("act") is not None and leg.get("line") is not None:
                    out.append((day, dict(leg, total=total)))
    return out


def _ref_index(payload: dict) -> dict:
    index = {}
    for gid, view in (payload.get("games") or {}).items():
        for leg in view.get("legs") or []:
            index[(gid, leg["id"], leg["code"])] = leg
    return index


# ---------------------------------------------------------------- rule studies

def _z(leg):
    return (leg["line"] - leg["mean"]) / leg["sd"] if leg.get("sd") else 0.0


RULES = [
    # name, predicate, what we did about it
    ("Total 232 or higher", lambda l: (l["total"] or 0) >= 232,
     "Adopted: -1 edge ('Total priced in'). Replaces the old +1 for high totals."),
    ("Total 228 to 232", lambda l: 228 <= (l["total"] or 0) < 232,
     "Kept: +1 edge for a moderately high total."),
    ("Spread 6 or more either way", lambda l: abs(l.get("fav_by") or 0) >= 6,
     "Adopted: +1 edge ('Lopsided script'). Lines over-discount blowout minutes."),
    ("Spread under 6", lambda l: abs(l.get("fav_by") or 0) < 6,
     "Context for the rule above."),
    ("Minutes SD under 3", lambda l: (l.get("min_sd") or 9) < 3,
     "Adopted: -1 edge ('Rigid minutes') and no longer counted as locked minutes."),
    ("Line 3+ under his median", lambda l: l["median"] - l["line"] >= 3,
     "Adopted: +1 edge once a line is posted."),
    ("Line 3+ over his median", lambda l: l["line"] - l["median"] >= 3,
     "Adopted: -1 edge once a line is posted."),
    ("Line 0.3 SD under his mean", lambda l: _z(l) <= -0.3,
     "Adopted: +1 edge once a line is posted."),
    ("Line raised vs his last five lines", lambda l: l.get("shift", 0) >= 0.15,
     "Adopted: -1 edge ('Line raised')."),
    ("Fragile favorite", lambda l: bool(l.get("fragile")),
     "Already adopted Dec 14: blocked from the pool. This confirms it."),
    ("A star returned on his team", lambda l: bool(l.get("return_soak")),
     "Edge penalty cut from -2 to -1: signal is weak and only showed in one half."),
    ("He is returning (7+ days off)", lambda l: (l.get("return_gap") or 0) >= 7,
     "Reversed: the +2 added Dec 14 had no support. Now an unscored tag."),
    ("Hot last five (0.6 SD over mean)", lambda l: l.get("l5") is not None and l["sd"] and (l["l5"] - l["mean"]) / l["sd"] >= 0.6,
     "Rejected: flipped between halves (55% then 49%)."),
    ("Cold last five (0.6 SD under mean)", lambda l: l.get("l5") is not None and l["sd"] and (l["l5"] - l["mean"]) / l["sd"] <= -0.6,
     "Rejected: 74% then 47%. The first half was luck."),
    ("Usage rising (+3 pts of share)", lambda l: l.get("share5") is not None and l.get("share") is not None and l["share5"] - l["share"] >= 0.03,
     "Rejected: 20% then 54%. Too thin to use."),
    ("Shot volume slipping (L5 FGA 15% under season)", lambda l: bool((l.get("diag") or {}).get("volume_slip")),
     "Proposed from the v1.14 opportunity checks. Shown on the research card. Split-half did not hold, so the edge score is unchanged."),
    ("Unstable shot volume", lambda l: bool((l.get("diag") or {}).get("unstable")),
     "Proposed A27. Frequent low-shot nights or a wide FGA spread. Research note only until both halves agree."),
    ("Last-five mean driven by one outlier", lambda l: bool((l.get("diag") or {}).get("outlier_l5")),
     "Proposed workload sensitivity: recalculate the recent mean without the biggest game. Not scored yet."),
    ("H2H collapse with a minutes or FGA cut", lambda l: bool((l.get("diag") or {}).get("h2h_collapse")),
     "Proposed H2H diagnosis. A cold rematch counts only with minutes or attempts attached. Not scored yet."),
    ("Veteran 35+ with restricted minutes", lambda l: bool((l.get("diag") or {}).get("restricted")),
     "Held as over: 53.3% then 58.6%. Current-season minutes already cap the mean. Do not fade or change locked-safe gates. Research note only."),
    ("Veteran 35+ early fourth-quarter sits", lambda l: bool((l.get("diag") or {}).get("q4_early")),
     "Flipped between halves (45.3% then 59.7%). Earlier Q4 sits stay a research note. Scores and locked-safe gates unchanged."),
    ("Debut game on a new team", lambda l: bool((l.get("diag") or {}).get("debut") or l.get("debut")),
     "Sample is still thin. Old-team floors stay context. Debut legs stay off Shine picks, locked safe, and Challenge Double until a new-team sample exists."),
    ("Thin new-team sample after a trade", lambda l: bool((l.get("diag") or {}).get("new_team") or l.get("new_team")),
     "Fewer than 10 games on the new club. Research note and parlay block until the sample exists. Score unchanged unless both halves agree."),
    ("Roster shock: star arrived or left", lambda l: bool((l.get("diag") or {}).get("roster_shock") or l.get("roster_shock")),
     "Teammate usage can move on the first night. Automatic role uplift stays rejected. Research note only."),
    ("Usage displacement after a teammate spike", lambda l: bool((l.get("diag") or {}).get("displacement")),
     "Flipped around the base rate (51.1% then 46.8%). Research note only. Scores and locked-safe gates unchanged."),
]


def _rule_rows(legs: list[tuple[str, dict]]) -> list[dict]:
    core = [(day, leg) for day, leg in legs if leg.get("role") and leg["code"] in PICK_CODES]
    days = sorted({day for day, _ in core})
    if not days:
        return []
    mid = days[len(days) // 2]

    def over(rows):
        return sum(1 for _, leg in rows if leg["hit"]) / len(rows) if rows else None

    first = [row for row in core if row[0] < mid]
    second = [row for row in core if row[0] >= mid]
    out = []
    for name, predicate, action in RULES:
        a = [row for row in first if predicate(row[1])]
        b = [row for row in second if predicate(row[1])]
        both = a + b
        if len(both) < 40:
            continue
        base_a, base_b = over(first), over(second)
        ra, rb = over(a), over(b)
        verdict = "inconclusive"
        if ra is not None and rb is not None and len(a) >= 30 and len(b) >= 30:
            up = ra - base_a >= 0.02 and rb - base_b >= 0.02
            down = base_a - ra >= 0.02 and base_b - rb >= 0.02
            verdict = "holds (over)" if up else "holds (under)" if down else "inconclusive"
        out.append({
            "rule": name, "n": len(both), "first": _rate(sum(1 for _, l in a if l["hit"]), len(a)), "n1": len(a),
            "second": _rate(sum(1 for _, l in b if l["hit"]), len(b)), "n2": len(b),
            "all": round(over(both), 4), "verdict": verdict, "action": action,
        })
    return out, over(core), over(first), over(second), len(core), mid


def _setup_buckets(legs: list[tuple[str, dict]]) -> dict:
    core = [(day, leg) for day, leg in legs if leg.get("role") and leg["code"] in PICK_CODES]
    days = sorted({day for day, _ in core})
    if not days:
        return {}
    mid = days[len(days) // 2]
    rows = []
    for lo, hi, label in ((-99, -1, "Below -1"), (-1, 1, "-1 to 0"), (1, 3, "1 to 2"), (3, 5, "3 to 4"), (5, 7, "5 to 6"), (7, 99, "7 and up")):
        a = [l for d, l in core if d < mid and lo <= l["setup"]["score"] < hi]
        b = [l for d, l in core if d >= mid and lo <= l["setup"]["score"] < hi]
        rows.append({
            "bucket": label,
            "first": _rate(sum(1 for l in a if l["hit"]), len(a)), "n1": len(a),
            "second": _rate(sum(1 for l in b if l["hit"]), len(b)), "n2": len(b),
        })
    # Best five by edge each night, one per player, at the line.
    top_first, top_second = [], []
    for day in days:
        best = {}
        for d, leg in core:
            if d != day:
                continue
            if leg["id"] not in best or leg["setup"]["score"] > best[leg["id"]]["setup"]["score"]:
                best[leg["id"]] = leg
        top = sorted(best.values(), key=lambda leg: -leg["setup"]["score"])[:5]
        (top_first if day < mid else top_second).extend(top)
    return {
        "rows": rows,
        "top5_first": _rate(sum(1 for l in top_first if l["hit"]), len(top_first)), "top5_first_n": len(top_first),
        "top5_second": _rate(sum(1 for l in top_second if l["hit"]), len(top_second)), "top5_second_n": len(top_second),
    }


def _safe_grid(legs: list[tuple[str, dict]]) -> dict:
    core = [(day, leg) for day, leg in legs
            if leg.get("role") and leg["code"] in PICK_CODES and leg.get("safe") and leg.get("sd")]
    days = sorted({day for day, _ in core})
    if not days:
        return {}
    mid = days[len(days) // 2]
    cells = []
    for clear in (0.85, 0.90, 0.95):
        for room in (0.8, 1.1, 1.5):
            for k10 in (9, 10):
                first = second = hit1 = hit2 = 0
                players = defaultdict(list)
                for day, leg in core:
                    safe = leg["safe"]
                    if safe["clear"] >= clear and (safe["room"] or -9) >= room and safe["k10"] >= k10:
                        if day < mid:
                            first += 1
                            hit1 += bool(safe.get("hit"))
                        else:
                            second += 1
                            hit2 += bool(safe.get("hit"))
                        players[(day, leg["id"])].append(bool(safe.get("hit")))
                nights = len({key[0] for key in players})
                cells.append({
                    "clear": clear, "room": room, "k10": k10,
                    "first": _rate(hit1, first), "n1": first,
                    "second": _rate(hit2, second), "n2": second,
                    "per_night": round(len(players) / nights, 1) if nights else 0,
                    "chosen": clear == 0.90 and room == 1.1 and k10 == 10,
                })
    # Room alone, no other gate: shows why the cushion matters.
    ladder = []
    for lo, hi, label in ((0, 0.5, "Under 0.5 SD"), (0.5, 0.8, "0.5 to 0.8"), (0.8, 1.1, "0.8 to 1.1"), (1.1, 1.5, "1.1 to 1.5"), (1.5, 99, "1.5 and up")):
        rows = [leg["safe"] for _, leg in core if lo <= (leg["safe"]["room"] if leg["safe"]["room"] is not None else -9) < hi]
        ladder.append({"room": label, "n": len(rows), "rate": _rate(sum(1 for s in rows if s.get("hit")), len(rows))})
    return {"cells": cells, "room_ladder": ladder, "split": mid}


# ---------------------------------------------------------------- nightly cards

def _team_margin(game: dict, team: str) -> float | None:
    if game.get("away_score") is None or game.get("home_score") is None:
        return None
    if team == game.get("home"):
        return float(game["home_score"] - game["away_score"])
    if team == game.get("away"):
        return float(game["away_score"] - game["home_score"])
    return None


def _diagnose(leg: dict, day: str, game: dict, box: dict | None, fga_hist: list[float]) -> dict:
    mean, sd = leg.get("mean"), leg.get("sd")
    z = (leg["act"] - mean) / sd if sd else 0.0
    causes = []
    minutes = ((box or {}).get("seconds") or 0) / 60.0
    margin = _team_margin(game, leg["team"])
    fga = (box or {}).get("fga")
    fga_avg = _mean(fga_hist)
    kind = None
    if leg.get("min") and minutes and minutes <= leg["min"] - 4:
        causes.append(f"Minutes cut: played {minutes:.0f} against a {leg['min']:.0f} average.")
        kind = "script"
    if margin is not None and abs(margin) >= 18:
        causes.append(f"Blowout: final margin {abs(margin):.0f}.")
        kind = kind or "script"
    if fga is not None and fga_avg and fga <= fga_avg * 0.75:
        causes.append(f"Shot volume dip: {fga} field-goal attempts against a {fga_avg:.1f} average.")
        kind = kind or "volume"
    if margin is not None and leg.get("fav_by") and leg["fav_by"] > 0 and margin < 0:
        causes.append(f"His team was the favorite (-{leg['fav_by']:g}) and lost by {abs(margin):.0f}.")
        kind = kind or "script"
    if z > -1 and not causes:
        causes.append(f"Within normal range: finished {abs(z):.1f} SD under his mean ({mean:.1f}). The line sat near the mean, so this was a coin flip by design.")
        kind = "variance"
    if not causes:
        causes.append(f"Efficiency or game flow: {abs(z):.1f} SD under his mean with normal minutes.")
        kind = "efficiency"
    verdict = {
        "script": "Script risk. The spread and total already priced it; a lopsided or lost favorite game cuts minutes.",
        "volume": "Not knowable before tip. Shot volume swings night to night; the safe tier covers it with room under the line.",
        "variance": "Not predictable. High-variance players sit near a 50/50 at the line; only the room under a safer rung protects you.",
        "efficiency": "Not predictable from pregame data.",
    }[kind]
    return {"causes": causes, "kind": kind, "verdict": verdict, "z": round(z, 2), "minutes": round(minutes), "fga": fga}


def _leg_row(leg: dict, pick: bool = False) -> dict:
    safe = leg.get("safe") or {}
    return {
        "name": leg["name"], "team": leg["team"], "opp": leg["opp"], "code": leg["short"], "line": leg["line"],
        "act": leg["act"], "hit": bool(leg.get("hit")), "mean": leg.get("mean"), "sd": leg.get("sd"),
        "setup": (leg.get("setup") or {}).get("score"),
        "plus": [item["t"] for item in (leg.get("setup") or {}).get("plus", [])][:4],
        "minus": [item["t"] for item in (leg.get("setup") or {}).get("minus", [])][:3],
        "safe": safe.get("line"), "safe_hit": safe.get("hit"), "safe_room": safe.get("room"),
        "safe_clear": safe.get("clear"), "locked": bool(safe.get("locked")),
    }


def _nights(anchor_days, games, stats_by_game, teams, fga_before) -> list[dict]:
    abbr = {tid: (row.get("abbr") or "") for tid, row in teams.items()}
    by_date = defaultdict(list)
    for game in games:
        by_date[game["slate_date"]].append(game)
    graded_days = sorted(
        day for day, slate in by_date.items()
        if day in anchor_days and slate and all(g.get("status") == "final" for g in slate)
    )[-NIGHTS:]
    out = []
    for day in reversed(graded_days):
        payload = anchor_days[day]
        index = _ref_index(payload)
        game_rows = {}
        for game in by_date[day]:
            home, away = abbr.get(game["home_id"], ""), abbr.get(game["away_id"], "")
            game_rows[game["id"]] = {
                "id": game["id"], "away": away, "home": home,
                "away_score": game.get("away_score"), "home_score": game.get("home_score"),
                "spread": game.get("spread"), "total": game.get("total"),
            }
        picks, locked, misses = [], [], []
        for ref in payload.get("picks") or []:
            leg = index.get((ref["game"], ref["id"], ref["code"]))
            if not leg or leg.get("act") is None or leg.get("line") is None:
                continue
            row = _leg_row(leg, True)
            picks.append(row)
            if not leg.get("hit"):
                box = (stats_by_game.get(ref["game"]) or {}).get(leg["id"])
                diag = _diagnose(leg, day, game_rows.get(ref["game"], {}), box, fga_before(leg["id"], day))
                misses.append({**row, "tier": "Shine at the line", "diagnosis": diag})
        for ref in payload.get("locked") or []:
            leg = index.get((ref["game"], ref["id"], ref["code"]))
            if not leg or leg.get("act") is None:
                continue
            row = _leg_row(leg)
            locked.append(row)
            if (leg.get("safe") or {}).get("hit") is False:
                box = (stats_by_game.get(ref["game"]) or {}).get(leg["id"])
                diag = _diagnose(leg, day, game_rows.get(ref["game"], {}), box, fga_before(leg["id"], day))
                misses.append({**row, "tier": "Locked safe", "diagnosis": diag})
        out.append({
            "date": day,
            "games": list(game_rows.values()),
            "picks": picks, "locked": locked, "misses": misses,
            "pick_hits": sum(1 for row in picks if row["hit"]),
            "pick_safe_hits": sum(1 for row in picks if row["safe_hit"]),
            "locked_hits": sum(1 for row in locked if row["safe_hit"]),
        })
    return out


def _spotlights(lessons, anchor_days, games, stats_by_game, teams, fga_before) -> dict:
    """Players named in a lesson get a full diagnosis even when they were not a pick."""
    abbr = {tid: (row.get("abbr") or "") for tid, row in teams.items()}
    game_by_id = {game["id"]: game for game in games}
    out = {}
    for lesson in lessons:
        name, code, day = lesson.get("player"), lesson.get("code"), lesson.get("date")
        payload = anchor_days.get(day) if day else None
        if not (name and code and payload):
            continue
        for gid, view in (payload.get("games") or {}).items():
            for leg in view.get("legs") or []:
                if leg["name"] != name or leg["code"] != code or leg.get("act") is None or leg.get("line") is None:
                    continue
                game = game_by_id.get(gid) or {}
                row = {
                    "away": abbr.get(game.get("away_id"), ""), "home": abbr.get(game.get("home_id"), ""),
                    "away_score": game.get("away_score"), "home_score": game.get("home_score"),
                }
                box = (stats_by_game.get(gid) or {}).get(leg["id"])
                diag = _diagnose(leg, day, row, box, fga_before(leg["id"], day))
                safe = leg.get("safe") or {}
                out[f"{day}:{name}:{code}"] = {
                    **_leg_row(leg), "status": leg.get("status"), "diagnosis": diag,
                    "fga_avg": round(_mean(fga_before(leg["id"], day)) or 0, 1),
                    "cv": leg.get("cv"), "min_avg": leg.get("min"), "safe_clear": safe.get("clear"),
                }
    return out


# ---------------------------------------------------------------- entry point

def build(anchor_days, anchor_record, games, stats_by_game, teams, players) -> dict:
    date_of = {game["id"]: game["slate_date"] for game in games}
    fga_rows = defaultdict(list)
    for gid, box in stats_by_game.items():
        for pid, row in box.items():
            if (row.get("seconds") or 0) > 0 and row.get("fga") is not None:
                fga_rows[pid].append((date_of.get(gid, ""), row["fga"]))
    for rows in fga_rows.values():
        rows.sort()

    def fga_before(pid: str, day: str) -> list[float]:
        return [value for when, value in fga_rows.get(pid, []) if when < day]

    legs = _graded_legs(anchor_days)
    studied = _rule_rows(legs)
    rules, base, base1, base2, core_n, split = studied if studied else ([], None, None, None, 0, None)
    setup = _setup_buckets(legs)
    grid = _safe_grid(legs)
    lessons = _load_lessons()

    # Locked tier by half and forward.
    locked_rows = [(day, leg) for day, leg in legs if (leg.get("safe") or {}).get("locked")]
    days = sorted({day for day, _ in legs})
    mid = days[len(days) // 2] if days else ""

    def tally(rows):
        hits = sum(1 for _, leg in rows if leg["safe"].get("hit"))
        priced = [leg["safe"]["dec"] for _, leg in rows if leg["safe"].get("dec")]
        pay = sum(leg["safe"]["dec"] for _, leg in rows if leg["safe"].get("dec") and leg["safe"].get("hit"))
        return {
            "n": len(rows), "hit": hits, "rate": _rate(hits, len(rows)),
            "roi": round(pay / len(priced) - 1, 4) if priced else None,
        }

    nights = _nights(anchor_days, games, stats_by_game, teams, fga_before)
    # One locked leg per player-night is what the card lists; tally that, not every market.
    listed = []
    for day in days:
        payload = anchor_days.get(day) or {}
        index = _ref_index(payload)
        for ref in payload.get("locked") or []:
            leg = index.get((ref["game"], ref["id"], ref["code"]))
            if leg and leg.get("act") is not None:
                listed.append((day, leg))

    forward_rows = [(day, leg) for day, leg in listed if day >= FORWARD_START]
    forward_picks = []
    for day in days:
        if day < FORWARD_START:
            continue
        payload = anchor_days.get(day) or {}
        index = _ref_index(payload)
        for ref in payload.get("picks") or []:
            leg = index.get((ref["game"], ref["id"], ref["code"]))
            if leg and leg.get("act") is not None and leg.get("line") is not None:
                forward_picks.append((day, leg))

    safe_rate = tally(locked_rows)["rate"] or 0
    return {
        "generated_at": anchor_record.get("generated_at"),
        "target": TARGET,
        "forward_start": FORWARD_START,
        "tiers": {
            "locked_all": tally(locked_rows),
            "locked_first": tally([row for row in locked_rows if row[0] < mid]),
            "locked_second": tally([row for row in locked_rows if row[0] >= mid]),
            "locked_listed": tally(listed),
            "locked_forward": tally(forward_rows),
            "shine_main": (anchor_record.get("picks") or {}).get("main"),
            "shine_safer": (anchor_record.get("picks") or {}).get("safer"),
            "line_base": {"n": core_n, "rate": _rate(round(base * core_n), core_n) if base is not None else None,
                          "first": round(base1, 4) if base1 is not None else None,
                          "second": round(base2, 4) if base2 is not None else None},
            "forward_picks": {
                "n": len(forward_picks), "hit": sum(1 for _, leg in forward_picks if leg.get("hit")),
                "safer_hit": sum(1 for _, leg in forward_picks if (leg.get("safe") or {}).get("hit")),
            },
        },
        "target_met": safe_rate >= TARGET,
        "split": split,
        "rules": rules,
        "setup": setup,
        "safe_grid": grid,
        "nights": nights,
        "spotlights": _spotlights(lessons, anchor_days, games, stats_by_game, teams, fga_before),
        "lessons": lessons,
    }
