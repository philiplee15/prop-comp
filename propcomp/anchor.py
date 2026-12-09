"""Anchor: the floor-first leg picker behind the board.

The season is walked in date order. Every number attached to a game uses only
games played before it, so the published record is a walk-forward test and not
a fit to the past.

What it looks for is a steady starter, a low alternate rung he has cleared in
at least nine games of ten, a price that still pays, and a main line the book
has not just pushed up. See README for the backtest behind each gate.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import defaultdict
from datetime import date as _date

from propcomp.db import ROOT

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
RAISED_SD = 0.15        # main line above his last five posted lines, in SDs
PICKS = 5
PER_GAME = 2
BLOWOUT = 18            # final margin where starters lose minutes
SIGMA_DEFAULT = 13.5    # spread miss, in points, until the season has its own
BLEND = (-0.069, 0.651, 0.254)   # intercept, book price, season clear rate (log-odds)
CARRY_BUCKETS = (0.15, 0.35, 0.6, 0.9, 1.2)
CARRY_PRIOR = (0.38, 0.45, 0.50, 0.66, 0.73, 0.77)
NARRATIVES = ROOT / "data" / "narratives.json"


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
        "top5": _Tally(), "top3": _Tally(),
        "raised": _Tally(), "boards": _Tally(),
        "grade_star": _Tally(), "grade_core": _Tally(),
        "script_low": _Tally(), "script_mid": _Tally(), "script_high": _Tally(),
    }
    nights = []
    days = {}
    for slate in sorted(by_date):
        slate_games = sorted(by_date[slate], key=lambda item: (item.get("tip_utc") or "", item["id"]))
        payload_games = {}
        eligible = []
        for game in slate_games:
            view, legs = _read_game(
                game, props_by_game.get(game["id"], []), stats_by_game.get(game["id"], {}),
                avail_by_game.get(game["id"], []), season, abbr, players, narratives, record,
            )
            payload_games[game["id"]] = view
            eligible.extend(leg for leg in legs if leg["status"] == "pool")
        picks = _pick(eligible)
        for index, leg in enumerate(picks):
            leg["status"] = "pick"
            leg["pick"] = index + 1
        graded = [leg for leg in picks if leg.get("hit") is not None]
        for index, leg in enumerate(graded):
            record["top5"].add(leg["hit"], leg["rung"]["dec"])
            if leg["pick"] <= 3:
                record["top3"].add(leg["hit"], leg["rung"]["dec"])
        if graded and len(graded) == len(picks):
            top = [leg for leg in graded if leg["pick"] <= 3]
            nights.append({
                "date": slate,
                "legs": [
                    {
                        "name": leg["name"], "team": leg["team"], "code": leg["code"],
                        "rung": leg["rung"]["line"], "price": leg["rung"]["price"],
                        "act": leg["act"], "hit": leg["hit"],
                    }
                    for leg in graded
                ],
                "top3_all": bool(top) and len(top) >= 3 and all(leg["hit"] for leg in top),
                "top3_n": len(top),
                "top3_dec": round(math.prod(leg["rung"]["dec"] for leg in top), 3) if top else None,
            })
        days[slate] = {
            "picks": [_pick_ref(leg) for leg in picks],
            "parlay": _parlay(picks),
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


def _read_game(game, props, box, avail_rows, season: _Season, abbr, players, narratives, record):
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
    for team_id in (game["away_id"], game["home_id"]):
        opp_id = game["home_id"] if team_id == game["away_id"] else game["away_id"]
        team = abbr.get(team_id, "")
        opp = abbr.get(opp_id, "")
        regs = _regulars(season, team_id)
        if final:
            out_ids = [player_id for player_id in regs if player_id not in played_now]
            risk_ids = set()
        else:
            out_ids = [player_id for player_id in regs if (avail.get(player_id) or {}).get("status") == "out"]
            risk_ids = {player_id for player_id in regs if (avail.get(player_id) or {}).get("status") == "risk"}
        active = [player_id for player_id in regs if player_id not in out_ids]
        outs = []
        for player_id in out_ids:
            rows = regs[player_id][-15:]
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
        for player_id in active:
            rows = season.hist[player_id]
            if len(rows) < MIN_GAMES:
                continue
            minutes = [row["min"] for row in rows]
            person = players.get(player_id) or {}
            name = person.get("name") or player_id
            main = {prop["code"]: prop for prop in by_player.get(player_id, []) if prop["kind"] == "ou"}
            pts_line = main.get("pts", {}).get("line_num") if main.get("pts") else None
            pts_vals = [row["pts"] or 0 for row in rows]
            candidates.append({
                "id": player_id, "name": name, "line": pts_line, "mean": _mean(pts_vals), "sd": _sd(pts_vals),
                "led": _top_share(season, rows[-20:], "pts")[1],
            })
            for code in CODES:
                leg = _leg(
                    game, player_id, name, team, opp, code, rows, minutes, main.get(code),
                    by_player.get(player_id, []), rank.get((player_id, code)), season, final, box,
                    outs, miss_pts, rest, fav_by, script, risk_ids, league_allowed, opp_id, narratives, record,
                )
                if leg:
                    team_legs.append(leg)
        carry = _carry(candidates, season, team_id, team, final, box, regs)
        view["teams"][team] = {
            "opp": opp,
            "out": [{"name": item["name"], "pts": item["pts"]} for item in outs[:5]],
            "miss_pts": miss_pts,
            "rest": rest,
            "carry": carry,
        }
        shown = [leg for leg in team_legs if leg["role"]]
        shown.sort(key=lambda leg: (0 if leg["status"] == "pool" else 1, -leg["score"]))
        legs.extend(shown)
    view["legs"] = legs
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


def _leg(game, player_id, name, team, opp, code, rows, minutes, main, props, rank, season, final, box,
         outs, miss_pts, rest, fav_by, script, risk_ids, league_allowed, opp_id, narratives, record):
    vals = [value(row, code) for row in rows]
    count = len(vals)
    mid = _mean(vals)
    spread = _sd(vals)
    if not spread or not mid:
        return None
    min_mean = _mean(minutes)
    role = bool(rank and rank <= ROLE_RANK and min_mean >= ROLE_MINUTES)
    line = main.get("line_num") if main else None
    raw_ladder = [
        (prop["line_num"], prop["price_a"])
        for prop in props
        if prop["code"] == LADDER[code] and prop["line_num"] is not None and prop.get("price_a")
    ]
    if final and (line is None or len(raw_ladder) < 2):
        if not role or line is None:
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
    if not role:
        return None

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

    why_not = []
    if line is None:
        why_not.append("Waiting on the main line")
    if not ladder:
        why_not.append("Waiting on the alternate ladder")
    elif not best:
        why_not.append(f"No rung at {PRICE_LOW:.2f}x or better that he has cleared {round(CLEAR_FLOOR * 100)}% of the time")
    if raised:
        why_not.append(
            f"Line is up {line - line_avg:+.1f} on his last five numbers. That group lost 7% a leg in the backtest."
        )
    if player_id in risk_ids:
        why_not.append("Listed as questionable")
    if grade == "Swing":
        why_not.append("Top three on his team in this stat in fewer than half his games")
    if code not in PICK_CODES and best:
        why_not.append("Rebound and assist floors lost about 3% a leg in the backtest, so they stay off the picks")
    status = "pool" if (
        best and not raised and line is not None and player_id not in risk_ids
        and grade != "Swing" and code in PICK_CODES
    ) else "watch"

    rung_out = None
    score = -1.0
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
        # Rank by the chance it lands, blending the book's price with his season
        # record the way Benter blended a model with the public odds. Weights were
        # fit on the Nov 16 to Dec 7 ladders; refit when the sample has doubled.
        score = _blend(implied, fair)
        rung_out["est"] = round(score, 3)

    tags = []
    if rung_out:
        tags.append(
            {"t": "Never missed", "k": "good", "tip": f"At or over {int(rung_out['line'])} in all {count} games this season."}
            if rung_out["tier"] == "bedrock"
            else {"t": f"{rung_out['k']}/{count}", "k": "good", "tip": f"At or over {int(rung_out['line'])} in {rung_out['k']} of {count} games."}
        )
    if line is not None and line_avg is not None:
        if shift <= -RAISED_SD:
            tags.append({"t": f"Line dip {line - line_avg:+.1f}", "k": "good", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}. Main-line overs hit 52% after a dip and 45% after a raise this season."})
        elif raised:
            tags.append({"t": f"Line up {line - line_avg:+.1f}", "k": "warn", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}. The book has priced in the recent run."})
    if heat >= 0.5:
        tags.append({"t": "Hot last 5", "k": "warn", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season. Hot runs did not carry in the backtest; the edge is in the season floor."})
    elif heat <= -0.5:
        tags.append({"t": "Cool last 5", "k": "info", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season."})
    big_outs = [item for item in outs if item["pts"] >= 12]
    if big_outs:
        tags.append({"t": f"{big_outs[0]['name'].split()[-1]} out", "k": "good", "tip": f"{', '.join(item['name'] for item in big_outs)} out. About {miss_pts:.0f} points a game to replace."})
    if rest == 1:
        tags.append({"t": "B2B", "k": "info", "tip": "Second night of a back-to-back."})
    if script.get("risk") == "high":
        tags.append({"t": "Blowout risk", "k": "warn", "tip": f"{round((script.get('p_blow') or 0) * 100)}% chance the margin reaches {BLOWOUT}. Starters averaged 2.7 fewer minutes in those games."})
    if player_id in risk_ids:
        tags.append({"t": "Questionable", "k": "warn", "tip": "Listed at risk on the availability report."})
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

    leg = {
        "id": player_id, "name": name, "team": team, "opp": opp, "game": game["id"],
        "code": code, "label": LABEL[code], "short": SHORT[code],
        "status": status, "role": True, "grade": grade, "why_not": why_not,
        "line": line, "open": _to_float(main.get("line_open")) if main else None,
        "line_avg": _round(line_avg), "shift": round(shift, 2),
        "n": count, "mean": _round(mid), "median": _round(median), "sd": _round(spread),
        "cv": round(cv, 2), "skew": round(_skew(vals), 2), "low": min(vals), "q10": _round(q10),
        "floors": {
            "f100": _floor_level(vals, 1.0), "f90": _floor_level(vals, 0.9),
            "f80": _floor_level(vals, 0.8), "f70": _floor_level(vals, 0.7),
        },
        "rank": rank, "top3": _round(top3, 2), "top1": _round(top1, 2), "min": _round(min_mean),
        "min_sd": _round(_sd(minutes)), "heat": round(heat, 2), "l5": _round(_mean(vals[-5:])),
        "rung": rung_out, "score": round(score, 4),
        "ladder": [
            [rung, price, sum(item >= rung for item in vals), sum(item >= rung for item in vals[-10:])]
            for rung, price in ladder
        ],
        "vals": vals[-25:], "tags": tags, "splits": splits,
        "opp_ratio": opp_ratio, "star_ratio": star_ratio, "fav_by": fav_by,
    }
    if final:
        leg["act"] = act
        if rung_out:
            leg["hit"] = act >= rung_out["line"]
            if status == "pool":
                record["pool"].add(leg["hit"], rung_out["dec"])
                record[rung_out["tier"]].add(leg["hit"], rung_out["dec"])
                record["grade_star" if grade == "Star" else "grade_core"].add(leg["hit"], rung_out["dec"])
                if script.get("risk"):
                    record[f"script_{script['risk']}"].add(leg["hit"], rung_out["dec"])
    return leg


def _carry_bucket(gap_z: float) -> int:
    for index, edge in enumerate(CARRY_BUCKETS):
        if gap_z < edge:
            return index
    return len(CARRY_BUCKETS)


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


def _pick(eligible: list[dict]) -> list[dict]:
    ordered = sorted(eligible, key=lambda leg: (-leg["score"], -leg["rung"]["dec"], leg["name"]))
    seen = set()
    per_game = defaultdict(int)
    picks = []
    for leg in ordered:
        if leg["id"] in seen or per_game[leg["game"]] >= PER_GAME:
            continue
        seen.add(leg["id"])
        per_game[leg["game"]] += 1
        picks.append(leg)
        if len(picks) >= PICKS:
            break
    return picks


def _pick_ref(leg: dict) -> dict:
    return {"game": leg["game"], "id": leg["id"], "code": leg["code"]}


def _parlay(picks: list[dict]) -> dict | None:
    top = picks[:3]
    if len(top) < 2:
        return None
    return {
        "legs": len(top),
        "dec": round(math.prod(leg["rung"]["dec"] for leg in top), 3),
        "fair": round(math.prod(leg["rung"]["fair"] for leg in top), 3),
        "same_game": len({leg["game"] for leg in top}) < len(top),
    }


def _absorb(game, props, box, season: _Season, abbr) -> None:
    """Fold a finished game into what later games may use."""
    game_id = game["id"]
    sides = defaultdict(list)
    for player_id, row in box.items():
        if (row.get("seconds") or 0) <= 0:
            continue
        item = {
            "game_id": game_id, "player_id": player_id, "team_id": row.get("team_id"),
            "pts": row.get("pts") or 0, "reb": row.get("reb") or 0, "ast": row.get("ast") or 0,
            "min": (row.get("seconds") or 0) / 60.0, "date": game["slate_date"],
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
    full = [night for night in nights if night["top3_n"] >= 3]
    parlay_pay = sum(night["top3_dec"] for night in full if night["top3_all"])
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
    return {
        "rules": {
            "min_games": MIN_GAMES, "role_rank": ROLE_RANK, "role_minutes": ROLE_MINUTES,
            "clear": CLEAR_FLOOR, "price_low": PRICE_LOW, "price_high": PRICE_HIGH,
            "raised_sd": RAISED_SD, "picks": PICKS, "per_game": PER_GAME, "blowout": BLOWOUT,
        },
        "pool": record["pool"].out(),
        "bedrock": record["bedrock"].out(),
        "ninety": record["ninety"].out(),
        "raised": record["raised"].out(),
        "boards": record["boards"].out(),
        "grade": {"star": record["grade_star"].out(), "core": record["grade_core"].out()},
        "script": {key: record[f"script_{key}"].out() for key in ("low", "mid", "high")},
        "control": record["control"].out(),
        "blind": record["blind"].out(),
        "top5": record["top5"].out(),
        "top3": record["top3"].out(),
        "nights": {
            "n": len(full),
            "all3": sum(night["top3_all"] for night in full),
            "roi": round(parlay_pay / len(full) - 1, 4) if full else None,
            "first": nights[0]["date"] if nights else None,
            "last": nights[-1]["date"] if nights else None,
        },
        "recent": nights[-14:],
        "spread": spread_rows,
        "sigma": round(_sd(season.spread_miss), 1) if len(season.spread_miss) >= 60 else SIGMA_DEFAULT,
        "carry": {"n": season.carry_all[0], "right": season.carry_all[1], "by_gap": carry_rows},
    }
