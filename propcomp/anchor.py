"""Anchor: who is set up to beat his number tonight, and how far down the ladder is safe.

The season is walked in date order. Every number attached to a game uses only
games played before it, so the published record is a walk-forward test.

Each leg gets a setup score (is the posted number low for him tonight), a
chance for every rung of the ladder including the main line, and a share of
the chance to lead his team in scoring. Picks stay on the favored team (or a
coin-flip lead), on players with real lead or support ball equity, ranked by
the chance of clearing the main line plus that lead share. See README for the
backtest behind each rule.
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
PICKS = 5               # top five of the night on the Shine board
PER_GAME = 3            # allow denser slates to fill the nightly five
BLOWOUT = 18            # final margin where starters lose minutes
SIGMA_DEFAULT = 13.5    # spread miss, in points, until the season has its own
BLEND = (-0.069, 0.651, 0.254)   # intercept, book price, season clear rate (log-odds)
SETUP_MIN = 3           # setup score a pick needs
SETUP_CLEAR_LEAD = 2    # clear fav leads can clear the pool at this setup
SAFER_CLEAR = 0.80      # season clear rate for the safer rung under the line
REACH_MAX = 3.5         # longest decimal price shown as the reach rung
OVER_PRICE = 0.5238     # implied chance used when the over price is not posted (-110)
# Chance a rung lands, in log-odds: intercept, book price, season clear rate, setup score.
# Fit on 19,181 graded rungs, Nov 16 to Dec 7; each half predicted the other within two points.
SHINE = (-0.315, 0.846, 0.102, 0.072)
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
CARRY_BUCKETS = (0.15, 0.35, 0.6, 0.9, 1.2)
CARRY_PRIOR = (0.38, 0.45, 0.50, 0.66, 0.73, 0.77)
NARRATIVES = ROOT / "data" / "narratives.json"
EQUITY_WHY = "Needs the favored side and lead or support ball equity"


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
    """Chance a rung lands from the book's price, his season record, and tonight's setup."""
    a, b, c, d = SHINE
    return 1 / (1 + math.exp(-(a + b * _logit(implied) + c * _logit(history) + d * setup)))


def _setup(line, line_avg, spread, open_line, mid, is_home, miss_pts) -> dict:
    """Is the posted number low for him tonight. Nine yes-or-no checks, each worth a point.

    Every check moved the main-line over rate the same way in both halves of the
    season. None of them looks at how he played in his last few games.
    """
    plus, minus = [], []
    shift = (line - line_avg) / spread if line_avg is not None else None
    if shift is not None and shift <= -0.05:
        plus.append({"t": "Line under his recent numbers", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}."})
    if shift is not None and shift >= RAISED_SD:
        minus.append({"t": "Line raised", "tip": f"Posted {line:g}. His last five numbers averaged {line_avg:.1f}. The book has priced in the recent run."})
    move = (line - open_line) if open_line is not None else 0.0
    if move <= -0.5:
        plus.append({"t": "Moved down today", "tip": f"Opened {open_line:g}, now {line:g}."})
    if move >= 0.5:
        minus.append({"t": "Moved up today", "tip": f"Opened {open_line:g}, now {line:g}."})
    if not is_home:
        plus.append({"t": "On the road", "tip": "Road players went over 51% of the time this season, home players 47%."})
    gap = (line - mid) / spread
    if gap < 0:
        plus.append({"t": "Line under his average", "tip": f"Posted {line:g} against a season average of {mid:.1f}."})
    if gap >= 0.15:
        minus.append({"t": "Line over his average", "tip": f"Posted {line:g} against a season average of {mid:.1f}."})
    if 10 <= miss_pts < 40:
        plus.append({"t": "Teammates out", "tip": f"About {miss_pts:.0f} points a game are missing from the lineup."})
    if miss_pts < 5:
        minus.append({"t": "Full lineup", "tip": "Nobody of note is out, so there are no spare shots. Overs hit 44% on fully healthy teams."})
    return {"score": len(plus) - len(minus), "plus": plus, "minus": minus}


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
        "setup": defaultdict(_Tally),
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
        graded = [leg for leg in picks if leg.get("act") is not None]
        for leg in graded:
            for tier in ("main", "down", "safer", "reach"):
                peg = _peg(leg, tier)
                if peg and peg.get("dec") and peg.get("hit") is not None:
                    record[f"pick_{tier}"].add(peg["hit"], peg["dec"])
        if graded and len(graded) == len(picks):
            nights.append({
                "date": slate,
                "legs": [
                    {
                        "name": leg["name"], "team": leg["team"], "code": leg["code"],
                        "line": leg["line"], "act": leg["act"], "hit": _peg(leg, "main")["hit"],
                        "safer": (_peg(leg, "safer") or {}).get("line"),
                        "safer_hit": (_peg(leg, "safer") or {}).get("hit"),
                    }
                    for leg in graded
                ],
                "main_hit": sum(bool(_peg(leg, "main")["hit"]) for leg in graded),
                "n": len(graded),
            })
        days[slate] = {
            "picks": [_pick_ref(leg) for leg in picks],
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
            candidates.append({
                "id": player_id, "name": name, "line": pts_line, "mean": _mean(pts_vals), "sd": _sd(pts_vals),
                "led": _top_share(season, rows[-20:], "pts")[1], "games": len(rows),
                "share": _mean(shares), "share5": _mean(shares[-5:]) if len(shares) >= 5 else None,
            })
            if len(rows) < MIN_GAMES:
                continue
            for code in CODES:
                leg = _leg(
                    game, player_id, name, team, opp, code, rows, minutes, main.get(code),
                    by_player.get(player_id, []), rank.get((player_id, code)), season, final, box,
                    outs, miss_pts, rest, fav_by, script, risk_ids, league_allowed, opp_id, narratives, record,
                    team_id == game["away_id"],
                )
                if leg:
                    team_legs.append(leg)
        carry = _carry(candidates, season, team_id, team, final, box, regs)
        field = {item["id"]: item for item in (carry or {}).get("field") or []}
        for leg in team_legs:
            row = field.get(leg["id"])
            leg["lead_p"] = row["p"] if row else None
            leg["share"] = row.get("share") if row else None
            leg["share5"] = row.get("share5") if row else None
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
        }
        shown = list(team_legs)
        shown.sort(key=lambda leg: (0 if leg["status"] == "pool" else 1, -_pick_score(leg), -(leg["line"] or 0)))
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
         outs, miss_pts, rest, fav_by, script, risk_ids, league_allowed, opp_id, narratives, record, is_away):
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
    if not role and not (
        rank and rank <= MAP_RANK and min_mean >= MAP_MINUTES and line is not None and len(ladder) >= 2
    ):
        return None

    open_line = _to_float(main.get("line_open")) if main else None
    setup = _setup(line, line_avg, spread, open_line, mid, not is_away, miss_pts) if line is not None else None
    points = setup["score"] if setup else 0
    pegs, play = _pegs(code, line, ladder, vals, points, act)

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
    elif points < SETUP_MIN:
        why_not.append(f"Setup score {points:+d}. A pick needs {SETUP_MIN:+d} or better")
    if player_id in risk_ids:
        why_not.append("Listed as questionable")
    if not role:
        why_not.append(f"Outside his team's top {ROLE_RANK} in this stat, or under {ROLE_MINUTES:.0f} minutes a night")
    elif grade == "Swing":
        why_not.append("Top three on his team in this stat in fewer than half his games")
    if code not in PICK_CODES:
        why_not.append("Picks are scoring lines. Rebound and assist lines are here for the map")
    status = "pool" if (
        role and line is not None and points >= SETUP_MIN and player_id not in risk_ids
        and grade != "Swing" and code in PICK_CODES
    ) else "watch"
    floor_ok = bool(
        role and best and not raised and line is not None and player_id not in risk_ids
        and grade != "Swing" and code in PICK_CODES
    )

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
        rung_out["est"] = round(_blend(implied, fair), 3)
    main_peg = pegs[play["main"]] if play["main"] is not None else None
    if main_peg:
        score = main_peg["est"]

    tags = []
    if heat >= 0.5:
        tags.append({"t": "Hot last 5", "k": "info", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season. A hot run did not move the over rate either way; a raised line did."})
    elif heat <= -0.5:
        tags.append({"t": "Cool last 5", "k": "info", "tip": f"Last five average {_mean(vals[-5:]):.1f} against {mid:.1f} on the season."})
    big_outs = [item for item in outs if item["pts"] >= 12]
    if big_outs:
        tags.append({"t": f"{big_outs[0]['name'].split()[-1]} out", "k": "info", "tip": f"{', '.join(item['name'] for item in big_outs)} out. About {miss_pts:.0f} points a game to replace."})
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
        "status": status, "role": role, "grade": grade, "why_not": why_not,
        "line": line, "open": open_line,
        "setup": setup, "pegs": pegs, "play": play,
        "p_over": main_peg["est"] if main_peg else None, "floor_ok": floor_ok,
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
        "vals": vals[-25:], "tags": tags, "splits": splits,
        "opp_ratio": opp_ratio, "star_ratio": star_ratio, "fav_by": fav_by,
    }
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
        if role and main_peg and main_peg.get("dec"):
            record["setup"][max(-2, min(5, points))].add(main_peg["hit"], main_peg["dec"])
    return leg


def _pegs(code, line, ladder, vals, points, act):
    """Every rung with the main line in its place, plus which rungs to play.

    The rung one whole number above a half-point line is the over itself, so its
    price is the over price. Without a posted ladder the rungs are laid out at the
    usual spacing and carry his history but no price.
    """
    count = len(vals)
    ten = vals[-10:]
    over_at = math.floor(line) + 1 if line is not None else None
    rungs = list(ladder)
    if len(rungs) < 3 and line is not None:
        step = 5 if code in PICK_CODES else 2
        base = math.floor(line / step) * step
        have = {rung for rung, _ in rungs} | {over_at}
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
        implied = (1 / dec) if dec else (OVER_PRICE if is_main else None)
        peg = {
            "line": rung, "main": is_main, "price": price, "dec": round(dec, 3) if dec else None,
            "k": clears, "k10": sum(item >= rung for item in ten),
            "est": round(_chance(implied, (clears + 1) / (count + 2), points), 3) if implied else None,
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
        if at > 0 and pegs[at - 1]["dec"]:
            play["down"] = at - 1
        for index in range(at - 1, -1, -1):
            peg = pegs[index]
            if peg["dec"] and peg["dec"] >= PRICE_LOW and peg["k"] / count >= SAFER_CLEAR:
                play["safer"] = index
                break
        if at + 1 < len(pegs) and pegs[at + 1]["dec"] and pegs[at + 1]["dec"] <= REACH_MAX:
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


def _setup_ready(leg: dict) -> bool:
    """Role, scoring line, and availability already cleared; only setup was soft."""
    if not leg.get("role") or leg.get("line") is None:
        return False
    if leg.get("grade") == "Swing" or leg.get("code") not in PICK_CODES:
        return False
    whys = leg.get("why_not") or []
    return all("Setup score" in why for why in whys)


def _lock_equity(legs: list[dict]) -> None:
    """Keep the pool on the winning side's lead and support scorers.

    A clear favorite lead with setup +2 can still qualify; everyone else needs
    the usual setup floor plus the equity gate.
    """
    for leg in legs:
        setup = (leg.get("setup") or {}).get("score") or 0
        if (
            leg["status"] == "watch"
            and _clear_fav_lead(leg)
            and setup >= SETUP_CLEAR_LEAD
            and _setup_ready(leg)
        ):
            leg["status"] = "pool"
            leg["why_not"] = []
        if leg["status"] == "pool" and not _equity_ok(leg):
            leg["status"] = "watch"
            why = list(leg.get("why_not") or [])
            if EQUITY_WHY not in why:
                why.append(EQUITY_WHY)
            leg["why_not"] = why


def _pick_score(leg: dict) -> float:
    """Main-line chance, tilted toward lead scorers on the favorite."""
    return (
        leg["score"]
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


def _pick(eligible: list[dict]) -> list[dict]:
    """Best chance at the main line, tilted to lead equity; one leg a player, two a game."""
    ordered = sorted(
        eligible,
        key=lambda leg: (-_pick_score(leg), -leg["setup"]["score"], leg["name"]),
    )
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
            "safer_clear": SAFER_CLEAR,
            "equity_fav": EQUITY_FAV, "equity_toss": EQUITY_TOSS, "equity_clear": EQUITY_CLEAR,
        },
        "picks": {tier: record[f"pick_{tier}"].out() for tier in ("main", "down", "safer", "reach")},
        "shine": {tier: record[f"shine_{tier}"].out() for tier in ("main", "down", "safer", "reach")},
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
