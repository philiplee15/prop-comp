from __future__ import annotations

import math
from datetime import date

FIELDS = {
    "pts": ("pts",),
    "reb": ("reb",),
    "ast": ("ast",),
    "fg3m": ("fg3m",),
    "stl": ("stl",),
    "blk": ("blk",),
    "tov": ("tov",),
    "pr": ("pts", "reb"),
    "pa": ("pts", "ast"),
    "ra": ("reb", "ast"),
    "pra": ("pts", "reb", "ast"),
}

# Clear rate of the gated sample this season. Blocks stayed under a coin flip.
# Remeasured through Nov 22, 2026: the same strict-over shape on blocks cashed 10 of 21.
MARKET_WEIGHT = {
    "reb": 1.0,
    "stl": 0.95,
    "fg3m": 0.85,
    "pts": 0.6,
    "pra": 0.4,
    "ast": 0.25,
    "blk": 0.0,
}

MARKET_LABEL = {
    "pts": "Points",
    "reb": "Rebounds",
    "ast": "Assists",
    "fg3m": "Threes",
    "pra": "PRA",
    "stl": "Steals",
    "blk": "Blocks",
}

STAR_CODES = {code for code, weight in MARKET_WEIGHT.items() if weight > 0}

POSITIONS = ("pg", "sg", "sf", "pf", "c")

# Clear stars require an 80% season clear rate plus the cushion / matchup screens.
CLEAR_RATE = 0.80
CUSHION_MAX = 4.5
MOVE_MAX = 1.0
SPIKE_GAP = 12.0
MAKE_TAX_MAX = 2.0
VOID_RATIO = 0.60
VOID_MINUTES = 12.0
RAMP_MINUTES = 24.0
SCRIPT_SPREAD = -8.0
PRIOR_GAMES = 5
# Head-to-head and role absorbers are hard screens. A Sabonis / Wembanyama board
# soaks rebounds; a player who has sat under this number against this opponent is out.
MATCHUP_H2H_BUFFER = 0.5
ROLE_ABSORBER_GAP = {"reb": 3.0, "ast": 4.5}
ROLE_ABSORBER_FLOOR = {"reb": 10.0, "ast": 7.0}
# A cold line is a look, not a star. Through Nov 23, 2026 the rule below cashed 13 of 23.
# Minutes and attempt volume had to hold, the last three games had to sit under the longer
# mean, and the posted number had to follow that short stretch down.
COLD_FLOORS = {"pts": 3.0, "reb": 1.5, "ast": 1.0, "fg3m": 0.6, "pra": 4.0, "stl": 0.5}
COLD_VOLUME = {"pts": "fga", "pra": "fga", "fg3m": "fg3a"}
# Hot night is a separate look from clear stars. Walk-forward after Nov 15, 2026:
# starter + 30-minute base + ceiling room of 2 last-five SDs above the line + 50% season
# clear + cushion not worse than -1 + (season SD coil or a 2.5 SD ceiling) + market floors
# cashed 96 of 167 and cleared by a full last-five SD on 54 of 167. Base breakout ~20%.
HOT_CODES = {"pts", "pra", "reb", "ast", "stl"}
HOT_LINE_FLOOR = {"pts": 12.0, "pra": 20.0, "reb": 5.0, "ast": 2.5, "stl": 1.0}
HOT_MIN_GAMES = 8
HOT_MIN_MINUTES = 30.0
HOT_CLEAR_FLOOR = 0.50
HOT_CEIL_Z = 2.0
HOT_CEIL_Z_SOFT = 2.5
HOT_COIL = 1.10
HOT_CUSHION_FLOOR = -1.0
HOT_MIN_CV = 0.18
HOT_FGA_FLOOR = 12.0
HOT_FGA_HOLD = 0.90
HOT_HEAT_MARK = 0.70
# Favored-side points leads: soft rest bias only. Nov 30, 2026 Joe + Murphy cleared on B2Bs.
POINTS_LEAD_H2H_FLOOR = 0.90
POINTS_LEAD_SHARE_HOLD = 0.85
POINTS_LEAD_VACANCY_RATE = 0.35
POINTS_LEAD_REST_BONUS = 1.5
POINTS_LEAD_B2B_PENALTY = 2.0
# Blowout-script gates from the Dec 10 CLE@MIA autopsy. A toss-up spread hid a
# form cliff, a rested alpha, and H2H demolitions; dog minutes props died in Q3.
TINY_SPREAD = 3.0
FORM_LOOKBACK = 8
FORM_WIN_GAP = 0.35
FORM_MARGIN_GAP = 8.0
REST_ASYM_DAYS = 3
H2H_DEMOLITION_GAP = 6.0
H2H_DEMOLITION_MIN = 2
DOG_MINUTES_CODES = {"pts", "pra", "ast", "fg3m", "reb", "stl"}
# Threes stars need real attempt volume. A 0.5 clear on 1–3 attempts is a dart.
FG3_VOLUME_FLOOR = 4.0
FG3_VOLUME_GAMES = 5
# Posted number more than this above the soft clearable cap is juiced ghost bait.
CAP_JUICE_GAP = 2.0


def stat_value(game: dict, code: str) -> float | None:
    fields = FIELDS.get(code)
    if not fields:
        return None
    total = 0.0
    for field in fields:
        value = game.get(field)
        if value is None:
            return None
        total += value
    return total


def mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def recent_values(history: list[dict], code: str, count: int = 5) -> list[float]:
    values = []
    for game in reversed(played_rows(history)):
        value = stat_value(game, code)
        if value is None:
            continue
        values.append(value)
        if len(values) >= count:
            break
    return values


def cold_line(history: list[dict], code: str, line: float | None) -> dict | None:
    """Posted number sitting on a three-game cold stretch while the role held."""
    if line is None or code not in COLD_FLOORS:
        return None
    rows = played_rows(history)
    if len(rows) < 11:
        return None
    longer, recent = rows[:-3], rows[-3:]
    if len(longer) < 8:
        return None
    long_values = [_box_value(game, code) for game in longer]
    short_values = [_box_value(game, code) for game in recent]
    if any(value is None for value in long_values + short_values):
        return None
    long_mean = mean(long_values)
    short_mean = mean(short_values)
    if long_mean is None or short_mean is None:
        return None
    long_sd = pstdev(long_values) if len(long_values) > 1 else 0.0
    gap = max(0.75 * (long_sd or 0.0), COLD_FLOORS[code])
    # The cold stretch has to clear a spread-aware gap. The line only has to sit on that
    # stretch, with the longer mean still above the number by the practical floor.
    if short_mean > long_mean - gap or long_mean - line < COLD_FLOORS[code] or line > short_mean + 0.5:
        return None
    long_minutes = mean([_box_value(game, "min") for game in longer]) or 0
    short_minutes = mean([_box_value(game, "min") for game in recent]) or 0
    if long_minutes <= 0 or short_minutes < long_minutes * 0.85:
        return None
    volume = COLD_VOLUME.get(code)
    if volume:
        long_volume = mean([_box_value(game, volume) or 0 for game in longer]) or 0
        short_volume = mean([_box_value(game, volume) or 0 for game in recent]) or 0
        if long_volume <= 0 or short_volume < long_volume * 0.85:
            return None
        if code == "fg3m" and short_volume < 1:
            return None
    return {
        "long": long_mean,
        "short": short_mean,
        "line": line,
        "why": (
            f"Last 3 average {_number(short_mean)} sits under the longer average of {_number(long_mean)}. "
            f"The line {_number(line)} followed that cold stretch. Minutes and attempts held. "
            "This group cashed 13 of 23. It is a look, not a star."
        ),
    }


def hot_night(
    history: list[dict],
    code: str,
    line: float | None,
    *,
    starter: bool = False,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    spread: str | None = None,
    team: str | None = None,
    team_id: str | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> dict | None:
    """Posted number with outsized upside relative to recent spread — not a clear star."""
    shape = _heat_shape(history, code, line)
    if shape is None or not starter:
        return None
    if line < HOT_LINE_FLOOR.get(code, 0):
        return None
    if shape["min10"] < HOT_MIN_MINUTES or shape["min_cv"] > HOT_MIN_CV:
        return None
    if shape["ceil_z"] < HOT_CEIL_Z:
        return None
    if shape["clear_rate"] < HOT_CLEAR_FLOOR or shape["cushion"] < HOT_CUSHION_FLOOR:
        return None
    if shape["coil"] < HOT_COIL and shape["ceil_z"] < HOT_CEIL_Z_SOFT:
        return None
    if code in {"pts", "pra"}:
        if shape["fga5"] is None or shape["fga5"] < HOT_FGA_FLOOR:
            return None
        if shape["fga_hold"] < HOT_FGA_HOLD:
            return None
    rows = played_rows(history)
    team_id = team_id or _team_id_from_rows(rows, team)
    if blowout_script(
        code=code,
        spread=spread,
        team=team,
        team_id=team_id,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        team_record=team_record,
        opp_record=opp_record,
    ).get("block"):
        return None
    matchup = matchup_equity(
        code,
        line,
        rows,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        spread=spread,
        team=team,
        team_record=team_record,
        opp_record=opp_record,
    )
    if matchup.get("block"):
        return None
    heat = _heat_from_shape(shape, code) + float(matchup.get("boost") or 0)
    matchup_bit = f" {matchup['summary']}" if matchup.get("summary") else ""
    return {
        "code": code,
        "label": MARKET_LABEL.get(code, code),
        "line": line,
        "heat": round(heat, 3),
        "ceil_z": round(shape["ceil_z"], 2),
        "coil": round(shape["coil"], 2),
        "clear_rate": round(shape["clear_rate"], 3),
        "cushion": round(shape["cushion"], 2),
        "min10": round(shape["min10"], 1),
        "hi10": shape["hi10"],
        "l5_sd": round(shape["l5_sd"], 2),
        "matchup": matchup.get("summary") or "",
        "h2h_avg": matchup.get("h2h_avg"),
        "h2h_n": matchup.get("h2h_n") or 0,
        "absorber": matchup.get("absorber"),
        "role_gap": matchup.get("role_gap"),
        "why": (
            f"Hot night look. Heat {_number(heat)}. "
            f"Last-10 high {_number(shape['hi10'])} sits {_number(shape['ceil_z'])} last-five SDs "
            f"above {_number(line)}. Season spread is {_number(shape['coil'])}x the recent spread. "
            f"Minutes base {_number(shape['min10'])}, clear rate {round(shape['clear_rate'] * 100)}%."
            f"{matchup_bit} "
            "Holdout after Nov 15 cashed 96 of 167 and cleared by a full last-five SD on 54 of 167. "
            "It is a look for outsized upside, not a clear star."
        ),
    }


def heat_score(
    history: list[dict],
    code: str,
    line: float | None,
    *,
    starter: bool = False,
) -> float | None:
    """Continuous upside score used to rank hot-night looks."""
    shape = _heat_shape(history, code, line)
    if shape is None:
        return None
    return _heat_from_shape(shape, code, starter=starter)


def _heat_shape(history: list[dict], code: str, line: float | None) -> dict | None:
    if line is None or code not in HOT_CODES:
        return None
    rows = played_rows(history)
    if len(rows) < HOT_MIN_GAMES:
        return None
    values = []
    for game in rows:
        value = stat_value(game, code)
        if value is None:
            continue
        values.append(float(value))
    if len(values) < HOT_MIN_GAMES:
        return None
    recent = values[-5:]
    l5_avg = mean(recent)
    l5_sd = pstdev(recent)
    season_sd = pstdev(values)
    if l5_avg is None or l5_sd <= 0 or season_sd <= 0:
        return None
    sample = values[-10:] if len(values) >= 10 else values
    hi10 = max(sample)
    minutes = _all_minutes(rows)
    if len(minutes) < HOT_MIN_GAMES:
        return None
    min_window = minutes[-10:] if len(minutes) >= 10 else minutes
    min10 = mean(min_window) or 0.0
    min5 = minutes[-5:]
    min_cv = (pstdev(min5) / (mean(min5) or 1.0)) if len(min5) >= 3 else 1.0
    fgas = _all_numbers(rows, "fga")
    fga5 = mean(fgas[-5:]) if len(fgas) >= 5 else None
    fga_season = mean(fgas) if fgas else None
    fga_hold = (fga5 / fga_season) if fga5 is not None and fga_season else 1.0
    clear_rate = sum(1 for value in values if value > line) / len(values)
    return {
        "l5_avg": l5_avg,
        "l5_sd": l5_sd,
        "season_sd": season_sd,
        "hi10": hi10,
        "ceil_z": (hi10 - line) / l5_sd,
        "coil": season_sd / l5_sd,
        "cushion": l5_avg - line,
        "clear_rate": clear_rate,
        "min10": min10,
        "min_cv": min_cv,
        "fga5": fga5,
        "fga_hold": fga_hold or 0.0,
        "p90_z": _percentile_z(values, line, season_sd, 0.9),
    }


def _percentile_z(values: list[float], line: float, season_sd: float, fraction: float) -> float:
    if not values or season_sd <= 0:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    weight = index - low
    point = ordered[low] * (1 - weight) + ordered[high] * weight
    return (point - line) / season_sd


def _heat_from_shape(shape: dict, code: str, *, starter: bool = True) -> float:
    score = 0.0
    score += min(max(shape["ceil_z"] - 1.0, 0.0) / 2.0, 1.5) * 0.34
    score += min(max(shape["coil"] - 1.0, 0.0) / 0.5, 1.0) * 0.18
    role = 0.0
    if starter:
        role += 0.4
    if shape["min10"] >= 30:
        role += 0.3
    if shape["min10"] >= 32:
        role += 0.15
    if shape["min_cv"] <= 0.12:
        role += 0.15
    score += min(role, 1.0) * 0.16
    if shape["clear_rate"] >= 0.50:
        score += min((shape["clear_rate"] - 0.45) / 0.25, 1.0) * 0.14
    if HOT_CUSHION_FLOOR <= shape["cushion"] <= 2.5:
        score += 0.10
    elif shape["cushion"] > 2.5:
        score += 0.04
    if shape["p90_z"] >= 1.0:
        score += min(shape["p90_z"] / 2.0, 1.0) * 0.08
    if code in {"pts", "pra"}:
        if (shape["fga5"] or 0) >= HOT_FGA_FLOOR and shape["fga_hold"] >= HOT_FGA_HOLD:
            score += 0.06
        elif (shape["fga5"] or 0) >= 10:
            score += 0.03
    return round(score, 3)


def _box_value(game: dict, key: str) -> float | None:
    if key == "min":
        seconds = game.get("seconds")
        if seconds is None:
            return None
        return float(seconds) / 60
    if key in FIELDS:
        return stat_value(game, key)
    value = game.get(key)
    if value is None:
        return None
    return float(value)


def pstdev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    center = mean(values) or 0.0
    return math.sqrt(sum((value - center) ** 2 for value in values) / (len(values) - 1))


def played_rows(history: list[dict]) -> list[dict]:
    rows = [game for game in history if (game.get("seconds") or 0) > 0]
    rows.sort(key=lambda game: (game.get("slate_date") or "", game.get("tip_utc") or "", game.get("game_id") or ""))
    return rows


def earlier_history(history: list[dict], game: dict) -> list[dict]:
    """Games already played before this slate. Later games must not leak into the call."""
    game_id = game.get("id") or game.get("game_id")
    slate = game.get("slate_date") or ""
    tip = game.get("tip_utc") or game.get("tip") or ""
    kept = []
    for item in history or []:
        if game_id and item.get("game_id") == game_id:
            continue
        item_slate = item.get("slate_date") or ""
        item_tip = item.get("tip_utc") or ""
        if slate and item_slate:
            if item_slate < slate:
                kept.append(item)
            continue
        if tip and item_tip and item_tip < tip:
            kept.append(item)
    return kept


def qualifying_stars(
    lines: list[tuple],
    history: list[dict],
    *,
    starter: bool = False,
    spread: str | None = None,
    team: str | None = None,
    team_id: str | None = None,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> list[dict]:
    """Posted numbers that pass every clear-star gate."""
    found = []
    for spec in lines:
        code = spec[0]
        line = spec[1]
        open_line = spec[2] if len(spec) > 2 else None
        decision = evaluate_line(
            code,
            line,
            open_line,
            history,
            starter=starter,
            spread=spread,
            team=team,
            team_id=team_id,
            opp_id=opp_id,
            opp_abbr=opp_abbr,
            slate=slate,
            all_history=all_history,
            team_record=team_record,
            opp_record=opp_record,
        )
        if decision and decision["star"]:
            found.append(decision)
    return found


def choose_star(lines: list[tuple], history: list[dict]) -> dict | None:
    found = qualifying_stars(lines, history)
    if not found:
        return None
    return max(found, key=lambda item: (item["weight"], item["rate"], item["margin"]))


def evaluate_line(
    code: str,
    line: float | None,
    open_line: float | None,
    history: list[dict],
    *,
    starter: bool = False,
    spread: str | None = None,
    team: str | None = None,
    team_id: str | None = None,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> dict | None:
    if line is None or code not in MARKET_WEIGHT or MARKET_WEIGHT[code] <= 0:
        return None
    rows = played_rows(history)
    profile = _profile(rows, code)
    if profile is None or profile["block"]:
        return None
    if script_blocks(code, starter, spread, team):
        return None
    if _moved(line, open_line) >= MOVE_MAX:
        return None
    # Through Nov 22, 2026 a strict over on threes cashed 19 of 29 at 0.5 and 36 of 72
    # at 1.5 and higher. The higher number is a coin flip, so it does not star.
    # A 0.5 is one make. The 3.5 cushion does not bind on it.
    if code == "fg3m" and line >= 1.5:
        return None
    # Ready-star assists through Nov 28, 2026 cashed 15 of 25 at 2.5 and 15 of 33
    # at 3.5 and higher. The higher number loses to the juice, so it does not star.
    if code == "ast" and line >= 3.5:
        return None
    if code == "fg3m":
        volume = _three_volume(rows)
        if volume is None or volume < FG3_VOLUME_FLOOR:
            return None
    if not _line_passes(profile, line):
        return None
    team_id = team_id or _team_id_from_rows(rows, team)
    matchup = matchup_equity(
        code,
        line,
        rows,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        spread=spread,
        team=team,
        team_record=team_record,
        opp_record=opp_record,
    )
    if matchup.get("block"):
        return None
    script = blowout_script(
        code=code,
        spread=spread,
        team=team,
        team_id=team_id,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        team_record=team_record,
        opp_record=opp_record,
    )
    if script.get("block"):
        return None
    margin = profile["avg"] - line
    why = _why(code, line, open_line, profile, margin, matchup=matchup, script=script)
    weight = MARKET_WEIGHT[code] + float(matchup.get("boost") or 0) + float(script.get("boost") or 0)
    matchup_text = " ".join(
        bit for bit in (matchup.get("summary") or "", script.get("summary") or "") if bit
    ).strip()
    return {
        "code": code,
        "line": line,
        "avg": profile["avg"],
        "median": profile["median"],
        "margin": margin,
        "clears": profile["clears"],
        "played": profile["played"],
        "rate": profile["rate"],
        "weight": weight,
        "star": True,
        "why": [why],
        "matchup": matchup_text,
        "h2h_avg": matchup.get("h2h_avg"),
        "h2h_n": matchup.get("h2h_n") or 0,
        "absorber": matchup.get("absorber"),
        "role_gap": matchup.get("role_gap"),
    }


def market_cap(
    history: list[dict],
    code: str,
    *,
    starter: bool = False,
    spread: str | None = None,
    team: str | None = None,
    team_id: str | None = None,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> dict | None:
    if code not in MARKET_WEIGHT or MARKET_WEIGHT[code] <= 0:
        return None
    rows = played_rows(history)
    profile = _profile(rows, code)
    if profile is None or profile["block"]:
        return None
    if script_blocks(code, starter, spread, team):
        return None
    if code == "fg3m":
        volume = _three_volume(rows)
        if volume is None or volume < FG3_VOLUME_FLOOR:
            return None
    cap = _highest_half(profile)
    if code == "fg3m" and cap is not None and cap >= 1.5:
        cap = 0.5 if _line_passes(profile, 0.5) else None
    if code == "ast" and cap is not None and cap >= 3.5:
        cap = 2.5 if _line_passes(profile, 2.5) else None
    if cap is None:
        return None
    team_id = team_id or _team_id_from_rows(rows, team)
    matchup = matchup_equity(
        code,
        cap,
        rows,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        spread=spread,
        team=team,
        team_record=team_record,
        opp_record=opp_record,
    )
    if matchup.get("block"):
        return None
    # Soft cap stays visible even when blowout-script blocks starring; evaluate_line
    # and _missed_gates apply that fade so the board can show why.
    script = blowout_script(
        code=code,
        spread=spread,
        team=team,
        team_id=team_id,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        slate=slate,
        all_history=all_history,
        team_record=team_record,
        opp_record=opp_record,
    )
    matchup_text = " ".join(
        bit
        for bit in (
            matchup.get("summary") or "",
            script.get("summary") if script.get("against") else "",
        )
        if bit
    ).strip()
    return {
        "code": code,
        "label": MARKET_LABEL.get(code, code),
        "cap": cap,
        "avg": round(profile["avg"], 2),
        "median": profile["median"],
        "clears": profile["clears"],
        "played": profile["played"],
        "rate": round(profile["rate"], 3),
        "weight": MARKET_WEIGHT[code] + float(matchup.get("boost") or 0) + float(script.get("boost") or 0),
        "matchup": matchup_text,
        "h2h_avg": matchup.get("h2h_avg"),
        "h2h_n": matchup.get("h2h_n") or 0,
        "absorber": matchup.get("absorber"),
        "role_gap": matchup.get("role_gap"),
    }


def _team_id_from_rows(rows: list[dict], team: str | None = None) -> str | None:
    for game in reversed(rows):
        if team and game.get("team") and game.get("team") != team:
            continue
        if game.get("team_id"):
            return game.get("team_id")
    return None


def matchup_equity(
    code: str,
    line: float,
    player_rows: list[dict],
    *,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    spread: str | None = None,
    team: str | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> dict:
    """Opponent and role screens: H2H, team dominance, rebound/assist absorbers."""
    empty = {
        "block": False,
        "boost": 0.0,
        "h2h_n": 0,
        "h2h_avg": None,
        "h2h_clear": None,
        "absorber": None,
        "role_gap": None,
        "summary": "",
    }
    if line is None:
        return empty
    h2h_vals = []
    for game in player_rows:
        if not _same_opponent(game, opp_id, opp_abbr):
            continue
        if slate and (game.get("slate_date") or "") >= slate:
            continue
        value = stat_value(game, code)
        if value is None:
            continue
        h2h_vals.append(float(value))
    h2h_avg = mean(h2h_vals) if h2h_vals else None
    h2h_clear = (
        sum(1 for value in h2h_vals if value > line) / len(h2h_vals) if h2h_vals else None
    )
    my_vals = []
    for game in player_rows[-8:]:
        value = stat_value(game, code)
        if value is not None:
            my_vals.append(float(value))
    my_avg = mean(my_vals)
    absorber = _opp_role_leader(all_history or {}, opp_id, opp_abbr, code, slate)
    role_gap = (absorber - my_avg) if absorber is not None and my_avg is not None else None
    bits = []
    block = False
    boost = 0.0
    if h2h_avg is not None:
        bits.append(
            f"H2H {len(h2h_vals)} game{'s' if len(h2h_vals) != 1 else ''}: "
            f"avg {_number(h2h_avg)} vs {_number(line)}"
            + (f" ({round(h2h_clear * 100)}% clear)" if h2h_clear is not None else "")
        )
        if h2h_avg + MATCHUP_H2H_BUFFER < line:
            block = True
            bits.append("blocked: under this number against this opponent.")
        elif h2h_avg >= line + 1:
            boost += 0.15
            bits.append("H2H supports the over.")
        elif h2h_clear is not None and h2h_clear >= 0.67 and len(h2h_vals) >= 2:
            boost += 0.1
            bits.append("clears this foe often.")
    edge = _matchup_dominance(code, spread, team, team_record, opp_record)
    if edge.get("bit"):
        bits.append(edge["bit"])
    boost += float(edge.get("boost") or 0)
    if edge.get("block"):
        block = True
    if code in ROLE_ABSORBER_GAP and absorber is not None and role_gap is not None:
        bits.append(
            f"Opp role leader avg {_number(absorber)} "
            f"({_number(role_gap)} vs his recent {_number(my_avg)})"
        )
        floor = ROLE_ABSORBER_FLOOR.get(code, 0)
        if absorber >= floor and role_gap >= ROLE_ABSORBER_GAP[code]:
            block = True
            bits.append("blocked: opponent role soaks this stat.")
        elif role_gap <= -2:
            boost += 0.15
            bits.append("he is the role absorber in this matchup.")
    return {
        "block": block,
        "boost": boost,
        "h2h_n": len(h2h_vals),
        "h2h_avg": round(h2h_avg, 2) if h2h_avg is not None else None,
        "h2h_clear": round(h2h_clear, 3) if h2h_clear is not None else None,
        "absorber": round(absorber, 2) if absorber is not None else None,
        "role_gap": round(role_gap, 2) if role_gap is not None else None,
        "summary": " ".join(bits),
    }


def _matchup_dominance(
    code: str,
    spread: str | None,
    team: str | None,
    team_record: str | None,
    opp_record: str | None,
) -> dict:
    """Favorite / better record get scoring equity; huge dogs stay off volume overs."""
    result = {"boost": 0.0, "block": False, "bit": ""}
    number = team_spread(spread, team)
    win_gap = _record_win_gap(team_record, opp_record)
    if code in {"pts", "pra"}:
        if number is not None and number <= -6:
            result["boost"] += 0.15
            result["bit"] = f"dominant side (spread {_number(number)})."
        elif number is not None and number >= 10:
            result["block"] = True
            result["bit"] = f"blocked: heavy underdog spread {_number(number)} on a volume over."
        elif number is not None and number >= 6:
            result["bit"] = f"underdog spread {_number(number)}; need H2H or role to carry."
        if win_gap is not None and win_gap >= 0.25 and (number is None or number <= 0):
            result["boost"] += 0.05
            if not result["bit"]:
                result["bit"] = "stronger record entering the slate."
    elif code in {"reb", "ast", "stl"} and number is not None and number <= -8:
        result["boost"] += 0.05
        result["bit"] = f"favorite script (spread {_number(number)})."
    return result


def _team_form(
    all_history: dict | None,
    *,
    team_id: str | None = None,
    team_abbr: str | None = None,
    slate: str | None = None,
    lookback: int = FORM_LOOKBACK,
) -> dict | None:
    """Recent team win rate and margin from scored history rows."""
    if not all_history or (not team_id and not team_abbr):
        return None
    games: dict = {}
    for rows in all_history.values():
        for game in rows:
            date = game.get("slate_date") or ""
            if slate and date >= slate:
                continue
            tid = game.get("team_id")
            tabbr = game.get("team")
            on_team = False
            if team_id and tid == team_id:
                on_team = True
            if team_abbr and tabbr == team_abbr:
                on_team = True
            if not on_team:
                continue
            key = game.get("game_id") or (date, game.get("opp_id") or game.get("opponent") or "")
            if key in games:
                continue
            away_score = game.get("away_score")
            home_score = game.get("home_score")
            if away_score is None or home_score is None:
                continue
            try:
                away_score = float(away_score)
                home_score = float(home_score)
            except (TypeError, ValueError):
                continue
            home = bool(tid and tid == game.get("home_id"))
            if not home and team_abbr and not tid:
                # Fall back when only abbr is present.
                home = False
            me = home_score if home else away_score
            opp = away_score if home else home_score
            games[key] = (date, me - opp)
    ordered = sorted(games.values(), key=lambda item: item[0])[-lookback:]
    if len(ordered) < 5:
        return None
    margins = [margin for _date, margin in ordered]
    wins = sum(1 for margin in margins if margin > 0)
    return {
        "n": len(margins),
        "wp": wins / len(margins),
        "margin": mean(margins) or 0.0,
    }


def _on_team(game: dict, team_id: str | None, team_abbr: str | None) -> bool:
    if team_id and game.get("team_id") == team_id:
        return True
    if team_abbr and game.get("team") == team_abbr:
        return True
    return False


def _opp_alpha(
    all_history: dict | None,
    *,
    opp_id: str | None,
    opp_abbr: str | None,
    vs_team_id: str | None,
    vs_team_abbr: str | None,
    slate: str | None,
) -> dict | None:
    """Opposing team's season points lead: rest into slate and H2H vs this side."""
    if not all_history or (not opp_id and not opp_abbr):
        return None
    best = None
    for rows in all_history.values():
        prior = []
        for game in rows:
            date = game.get("slate_date") or ""
            if slate and date >= slate:
                continue
            prior.append(game)
        if len(prior) < 5:
            continue
        recent = prior[-8:]
        if not any(_on_team(game, opp_id, opp_abbr) for game in recent[-3:]):
            continue
        values = []
        for game in recent:
            if not _on_team(game, opp_id, opp_abbr):
                continue
            value = stat_value(game, "pts")
            if value is not None:
                values.append(float(value))
        if len(values) < 5:
            continue
        avg = mean(values)
        if avg is None:
            continue
        h2h = []
        for game in prior:
            if not _on_team(game, opp_id, opp_abbr):
                continue
            if not _same_opponent(game, vs_team_id, vs_team_abbr):
                continue
            value = stat_value(game, "pts")
            if value is not None:
                h2h.append(float(value))
        rest = _rest_days(prior, slate)
        candidate = {
            "avg": avg,
            "rest_days": rest,
            "h2h_n": len(h2h),
            "h2h_avg": mean(h2h) if h2h else None,
        }
        if best is None or candidate["avg"] > best["avg"]:
            best = candidate
    return best


def blowout_script(
    *,
    code: str,
    spread: str | None,
    team: str | None,
    team_id: str | None = None,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
    slate: str | None = None,
    all_history: dict | None = None,
    team_record: str | None = None,
    opp_record: str | None = None,
) -> dict:
    """Toss-up spread hiding a form cliff, rested opp alpha, or H2H demolition."""
    empty = {"block": False, "boost": 0.0, "against": False, "summary": "", "reasons": []}
    if code not in DOG_MINUTES_CODES:
        return empty
    number = team_spread(spread, team)
    tiny = number is not None and abs(number) <= TINY_SPREAD
    dog = number is not None and number > 0
    reasons: list[str] = []
    against = False
    boost = 0.0
    team_form = _team_form(all_history, team_id=team_id, team_abbr=team, slate=slate)
    opp_form = _team_form(all_history, team_id=opp_id, team_abbr=opp_abbr, slate=slate)
    form_cliff = False
    if team_form and opp_form:
        wp_gap = opp_form["wp"] - team_form["wp"]
        margin_gap = opp_form["margin"] - team_form["margin"]
        form_cliff = wp_gap >= FORM_WIN_GAP or margin_gap >= FORM_MARGIN_GAP
        if form_cliff and tiny:
            against = True
            reasons.append(
                f"tiny spread with L{team_form['n']} form cliff "
                f"(opp {round(opp_form['wp'] * 100)}% / {opp_form['margin']:+.1f} "
                f"vs {round(team_form['wp'] * 100)}% / {team_form['margin']:+.1f})"
            )
    win_gap = _record_win_gap(team_record, opp_record)
    if tiny and win_gap is not None and win_gap <= -0.20:
        against = True
        reasons.append(f"toss-up spread with season record gap {_number(win_gap)}.")
    alpha = _opp_alpha(
        all_history,
        opp_id=opp_id,
        opp_abbr=opp_abbr,
        vs_team_id=team_id,
        vs_team_abbr=team,
        slate=slate,
    )
    if alpha:
        rest = alpha.get("rest_days")
        if tiny and rest is not None and rest >= REST_ASYM_DAYS:
            against = True
            reasons.append(
                f"opp alpha has {rest} day{'s' if rest != 1 else ''} rest into a toss-up."
            )
        h2h_avg = alpha.get("h2h_avg")
        h2h_n = int(alpha.get("h2h_n") or 0)
        season_avg = float(alpha.get("avg") or 0)
        if (
            h2h_avg is not None
            and h2h_n >= H2H_DEMOLITION_MIN
            and h2h_avg >= season_avg + H2H_DEMOLITION_GAP
            and (tiny or dog or form_cliff)
        ):
            against = True
            reasons.append(
                f"opp alpha H2H demolition ({_number(h2h_avg)} pts over "
                f"{h2h_n} vs season {_number(season_avg)})."
            )
        if not against and not dog and number is not None and number <= -1 and form_cliff is False:
            # Slight boost when we are the fresh/form side of a soft toss-up.
            if rest is not None and rest >= REST_ASYM_DAYS and number <= 0:
                boost += 0.05
    block = bool(against and (dog or (number is not None and number >= -0.5) or form_cliff))
    # Only fade the weaker / cliff side's minutes props.
    if against and number is not None and number < -0.5 and not form_cliff:
        block = False
    summary = " ".join(reasons)
    if block and summary:
        summary = f"blocked: blowout script — {summary}"
    elif summary and not block:
        summary = f"blowout watch: {summary}"
    return {
        "block": block,
        "boost": boost,
        "against": against,
        "summary": summary,
        "reasons": reasons,
    }


def _three_volume(rows: list[dict]) -> float | None:
    attempts = [
        float(game["fg3a"])
        for game in rows[-12:]
        if game.get("fg3a") is not None
    ]
    if len(attempts) < FG3_VOLUME_GAMES:
        return None
    return mean(attempts)


def _juiced_vs_cap(profile: dict, line: float) -> float | None:
    """Return soft clearable cap when the posted number is juiced above it."""
    soft = _highest_half(profile)
    if soft is None:
        return None
    if line >= soft + CAP_JUICE_GAP:
        return soft
    return None


def _record_win_gap(team_record: str | None, opp_record: str | None) -> float | None:
    mine = _parse_record(team_record)
    theirs = _parse_record(opp_record)
    if mine is None or theirs is None:
        return None
    return mine - theirs


def _parse_record(text: str | None) -> float | None:
    if not text or "-" not in str(text):
        return None
    parts = str(text).strip().split("-")
    if len(parts) < 2:
        return None
    try:
        wins = float(parts[0])
        losses = float(parts[1])
    except ValueError:
        return None
    total = wins + losses
    if total <= 0:
        return None
    return wins / total


def _same_opponent(game: dict, opp_id: str | None, opp_abbr: str | None) -> bool:
    if opp_id:
        if game.get("opp_id") == opp_id:
            return True
        team_id = game.get("team_id")
        home_id = game.get("home_id")
        away_id = game.get("away_id")
        if team_id and home_id and away_id:
            computed = away_id if team_id == home_id else home_id
            if computed == opp_id:
                return True
    if opp_abbr and game.get("opponent") == opp_abbr:
        return True
    return False


def _opp_role_leader(
    all_history: dict,
    opp_id: str | None,
    opp_abbr: str | None,
    code: str,
    slate: str | None,
) -> float | None:
    if not all_history or code not in FIELDS:
        return None
    best = None
    for games in all_history.values():
        prior = []
        for game in games:
            date = game.get("slate_date") or ""
            if slate and date >= slate:
                continue
            prior.append(game)
        if len(prior) < 3:
            continue
        last = prior[-1]
        on_opp = False
        if opp_id and last.get("team_id") == opp_id:
            on_opp = True
        if opp_abbr and (last.get("team") == opp_abbr or last.get("team_id") == opp_abbr):
            on_opp = True
        if not on_opp:
            continue
        values = []
        for game in prior[-8:]:
            value = stat_value(game, code)
            if value is None:
                continue
            values.append(float(value))
        if len(values) < 3:
            continue
        avg = mean(values)
        if avg is None:
            continue
        if best is None or avg > best:
            best = avg
    return best


def _opponent_id_from_game(
    game: dict,
    team: str,
    history: dict | None = None,
) -> str | None:
    home_id = game.get("home_id")
    away_id = game.get("away_id")
    if home_id and away_id:
        if team == game.get("away"):
            return str(home_id)
        if team == game.get("home"):
            return str(away_id)
    opp_abbr = game.get("home") if team == game.get("away") else game.get("away")
    if not opp_abbr or not history:
        return None
    for games in history.values():
        for item in games:
            if item.get("team") == opp_abbr and item.get("team_id"):
                return str(item["team_id"])
    return None


def _opponent_id_from_history(prior: list[dict], team: str) -> str | None:
    """Unused for tonight's foe; kept so call sites can fall through to the game."""
    return None


def _slate_from_game(game: dict) -> str:
    return game.get("slate_date") or (game.get("tip") or "")[:10]


DIP_FLOOR = {"pts": 8, "pra": 10, "reb": 3.5, "ast": 3, "fg3m": 2, "stl": 1.5, "blk": 1.5}


def project_call(
    code: str,
    line: float | None,
    open_line: float | None,
    history: list[dict],
    *,
    starter: bool = False,
    spread: str | None = None,
    team: str | None = None,
) -> dict | None:
    """Project over or under from the pregame paths that actually preceded misses."""
    if line is None or code not in FIELDS:
        return None
    rows = played_rows(history)
    if len(rows) < PRIOR_GAMES:
        return None
    values = [stat_value(game, code) for game in rows]
    if any(value is None for value in values[-PRIOR_GAMES:]):
        return None
    recent = [float(value) for value in values[-PRIOR_GAMES:]]
    season = [float(value) for value in values if value is not None]
    if len(season) < PRIOR_GAMES:
        return None
    average = mean(recent) or 0
    middle = median(recent) or 0
    clears = sum(1 for value in season if value > line)
    rate = clears / len(season)
    # Walk-forward on this season: a minute cut, a three-game minute slide, or a
    # vanished shot diet finishes under about 57 to 59 percent when the number has
    # not come down with the role. Stacking a low clear rate, a half-point gap, a
    # one-point move, or a 12-point spike on their own stays at the 52 percent base.
    # Opponent, rest, and home-road splits were measured and did not beat the line.
    # A tight last-five spread, a line sitting a full season standard deviation
    # under the mean, a 90 percent clear rate, and a cold last-game z-score were
    # walk-forward tested on the same overs through Nov 22, 2026. Each cohort
    # cashed worse than the ungated 272 of 474. Those reads stay off the gate.
    # Shot volume already enters through the attempt void. A cold field-goal
    # night was measured earlier and did not beat the line either.
    # A single short night is not that cut. Points, PRA, threes, and assists came
    # back when the minutes came back, so those markets wait for a second short night.
    # Rebounds and steals can still be under when the number is at least a point
    # above the recent average, because that read does not need the minutes to stay short.
    role: list[tuple[int, str]] = []
    cut = _minute_cut(rows)
    durable = bool(cut) and _cut_is_durable(rows)
    gap = line - average
    # One short night does not tell you the next night's minutes. Points, PRA,
    # threes, and assists stay unmarked on both sides until a second short night.
    if cut and not durable and code in {"pts", "pra", "fg3m", "ast"}:
        return None
    board_night = (
        bool(cut)
        and not durable
        and code in {"reb", "stl"}
        and gap >= 1
        and rate < 0.50
    )
    if cut and durable:
        last_min, base_min = cut
        role.append((
            3,
            f"Minutes fell to {_number(last_min)} from a {_number(base_min)} last-five base, "
            "and more than one of the last three nights was short. "
            "A cut that lasts more than one game has finished under 59% of the time when the number stays up.",
        ))
    elif board_night:
        last_min, base_min = cut
        role.append((
            4,
            f"{_number(line)} is {_number(gap)} above the last five average of {_number(average)}. "
            f"He has cleared {_number(line)} in {clears} of {len(season)} games ({round(rate * 100)}%). "
            f"Last game was {_number(last_min)} minutes against a {_number(base_min)} base. "
            "That was one night, not a new minute base, so this is the board level and not a minute projection.",
        ))
    # A shot void on the same night as a minute cut is the short night counted twice.
    void = code in {"pts", "pra", "fg3m"} and _attempt_void(rows) and not cut
    if void:
        last = rows[-1]
        prior_shots = [game.get("fga") for game in rows[-6:-1] if game.get("fga") is not None]
        base_shots = mean([float(value) for value in prior_shots]) or 0
        role.append((
            2,
            f"Last game was {int(last.get('fga') or 0)} shots after a {_number(base_shots)} attempt base. "
            "The volume vanished while he was on the floor.",
        ))
    slide = _minute_slide(rows)
    if slide and not cut:
        role.append((
            2,
            f"Minutes have stepped down three games in a row, to {_number(slide)}.",
        ))
    price: list[str] = []
    if not board_night and average - line >= CUSHION_MAX:
        price.append(
            f"The last five average of {_number(average)} still sits {_number(average - line)} above {_number(line)}."
        )
    elif not board_night and line > average + 0.5:
        price.append(
            f"{_number(line)} is still {_number(line - average)} above the last five average of {_number(average)}."
        )
    if not board_night and rate < 0.45:
        price.append(
            f"He has cleared {_number(line)} in {clears} of {len(season)} games ({round(rate * 100)}%)."
        )
    spiked = code in {"pts", "pra"} and _last_is_spike(rows, code)
    cushion = average - line
    # Assists at 3.5 and higher cashed 15 of 33. Keep the under path. Do not mark the over.
    if (
        code != "ast" or line < 3.5
    ) and (
        not role
        and not spiked
        and middle > line
        and 0 < cushion < CUSHION_MAX
        and rate >= CLEAR_RATE
    ):
        bits = [(
            -3,
            f"{_number(line)} is under the last five median of {_number(middle)} "
            f"and the average of {_number(average)}, cleared in {clears} of {len(season)} games "
            f"({round(rate * 100)}%). The cushion is {_number(cushion)}. "
            "This strict over has cashed 59% of the time.",
        )]
        return _call("O", "strong", bits, rows, code, _rank("O", "strong", rate, cushion, False), rate)
    if not role or not (price or board_night):
        return None
    strength = "strong" if any(weight >= 3 for weight, _text in role) or len(role) >= 2 else "lean"
    bits = list(role) + [(1, text) for text in price]
    return _call("U", strength, bits, rows, code, _rank("U", strength, rate, gap, durable), rate)


def _rank(side: str, strength: str, rate: float, separation: float, durable: bool) -> float:
    """Higher is the call the card should show first."""
    base = 200 if strength == "strong" else 80
    if side == "O":
        return round(base + 40 + rate * 100 + max(separation, 0) * 8, 1)
    durability = 35 if durable else 0
    return round(base + durability + max(separation, 0) * 12 + (0.5 - rate) * 40, 1)


def _call(side: str, strength: str, bits: list[tuple[int, str]], rows: list[dict], code: str, score: float, rate: float) -> dict:
    word = "Under" if side == "U" else "Over"
    tone = "strong" if strength == "strong" else "a lean"
    ordered = sorted(bits, key=lambda item: -abs(item[0]))
    dips = _recent_dips(rows, code)
    dip_text = ""
    if dips and side == "U":
        shown = "; ".join(
            f"{dip['date'][5:]} finished {_number(dip['actual'])} against a {_number(dip['average'])} average"
            for dip in dips[:2]
        )
        dip_text = f" Recent deep dips on this stat: {shown}."
    why = f"{word}, {tone}. " + " ".join(text for _weight, text in ordered) + dip_text
    return {"s": side, "k": strength, "why": why, "score": score, "rate": round(rate, 3)}


def _minute_cut(rows: list[dict]) -> tuple[float, float] | None:
    minutes = _all_minutes(rows)
    if len(minutes) < PRIOR_GAMES:
        return None
    last = minutes[-1]
    base = sum(minutes[-PRIOR_GAMES:]) / PRIOR_GAMES
    if last <= base - 8 and last < 26:
        return last, base
    return None


def _cut_is_durable(rows: list[dict]) -> bool:
    """True when at least two of the last three nights were short, not just the last one."""
    minutes = _all_minutes(rows)
    if len(minutes) < PRIOR_GAMES:
        return False
    shorts = 0
    start = max(PRIOR_GAMES, len(minutes) - 2)
    for end in range(start, len(minutes) + 1):
        window = minutes[end - PRIOR_GAMES:end]
        if len(window) < PRIOR_GAMES:
            continue
        last = window[-1]
        base = sum(window) / PRIOR_GAMES
        if last <= base - 8 and last < 26:
            shorts += 1
    return shorts >= 2


def _minute_slide(rows: list[dict]) -> float | None:
    minutes = _all_minutes(rows)
    if len(minutes) < 3:
        return None
    older, middle, last = minutes[-3:]
    if older > middle > last and last < 28:
        return last
    return None


def _recent_dips(rows: list[dict], code: str) -> list[dict]:
    floor = DIP_FLOOR.get(code, 4)
    found = []
    values = []
    for game in rows:
        value = stat_value(game, code)
        if value is None:
            continue
        if len(values) >= PRIOR_GAMES:
            base = mean(values[-PRIOR_GAMES:]) or 0
            if value <= base - floor:
                found.append({
                    "date": game.get("slate_date") or "",
                    "actual": float(value),
                    "average": base,
                })
        values.append(float(value))
    recent_dates = {(game.get("slate_date") or "") for game in rows[-8:]}
    return [dip for dip in found if dip["date"] in recent_dates]


def points_pause(history: list[dict]) -> str:
    rows = played_rows(history)
    if not rows:
        return ""
    if _last_is_spike(rows, "pts"):
        return (
            "Last points game was 12 or more above the previous last five. "
            "That game is left out of the next average, and the next points star stays off."
        )
    if _attempt_void(rows):
        return (
            "Last game's shots were under 60% of his recent attempts while he was on the floor. "
            "Points star stays off until the shot volume comes back."
        )
    return ""


def ramp_text(history: list[dict], points_line: float | None) -> str:
    rows = played_rows(history)
    if points_pause(rows):
        return ""
    minutes = _recent_minutes(rows, 3)
    if len(minutes) < 3 or not (minutes[0] > minutes[1] > minutes[2] and minutes[0] >= RAMP_MINUTES):
        return ""
    recent = _raw_recent(rows, "pts", 5)
    average = mean(recent)
    path = ", ".join(_number(value) for value in reversed(minutes))
    if points_line is None or average is None:
        return (
            f"Minute ramp {path}. Last game was at least 24 minutes. "
            "This is a lean, not a star, and only if the points number is still above the last five average."
        )
    if not average < points_line:
        return ""
    return (
        f"Minute ramp {path}. Last five points average {_number(average)} is still under {_number(points_line)}. "
        "That cohort cleared 54.5%. It is a lean, not a star."
    )


def ceiling_report(
    history: list[dict],
    *,
    starter: bool,
    vacancy: float,
) -> dict | None:
    """Pregame ceiling from the inputs the box score can support."""
    rows = played_rows(history)
    if len(rows) < 8:
        return None
    minutes_slope = _ratio_slope(_recent_minutes(rows, 3), _all_minutes(rows))
    attempt_slope = _ratio_slope(_recent_numbers(rows, "fga", 3), _all_numbers(rows, "fga"))
    cold_coil = _cold_coil(rows, attempt_slope)
    role_preview = max(_role_preview(rows, "reb"), _role_preview(rows, "ast"))
    last_minutes = _recent_minutes(rows, 1)
    designated = 0.0
    if (not starter) and minutes_slope >= 0.25 and last_minutes and last_minutes[0] >= 20:
        designated = 1.0
    # Skill gap, role uniqueness, and opponent softness need a career line and a scheme tag.
    score = (
        0.16 * minutes_slope
        + 0.12 * attempt_slope
        + 0.16 * vacancy
        + 0.10 * cold_coil
        + 0.08 * role_preview
        + 0.08 * designated
    )
    if score < 0.35:
        return None
    detail = (
        f"Ceiling {_number(score)} from minutes slope {_number(minutes_slope)}, "
        f"attempt slope {_number(attempt_slope)}, vacancy {_number(vacancy)}, "
        f"three-point coil {_number(cold_coil)}, role preview {_number(role_preview)}, "
        f"designated bench {_number(designated)}. "
        "Skill gap, role uniqueness, and opponent softness are not in the feed, so this is the partial ceiling."
    )
    return {"score": round(score, 2), "detail": detail}


def script_blocks(code: str, starter: bool, spread: str | None, team: str | None) -> bool:
    if code != "pts" or not starter:
        return False
    number = team_spread(spread, team)
    if number is None:
        return False
    return number <= SCRIPT_SPREAD


def team_spread(spread: str | None, team: str | None) -> float | None:
    if not spread or not team:
        return None
    parts = str(spread).split()
    if len(parts) < 2:
        return None
    favorite = parts[0]
    try:
        number = float(parts[-1])
    except ValueError:
        return None
    if favorite == team:
        return number
    return -number


def vacancy_mass(missing_points: float, missing_rebounds: float) -> float:
    score = 0.5 * (missing_points / 80) + 0.5 * (missing_rebounds / 40)
    return max(0.0, min(1.0, score))


def favored_points_leads(games: list[dict], history: dict[str, list[dict]]) -> list[dict]:
    """Favored-team points overs ranked for parlays: P1 share/H2H, vacancy, soft rest bias."""
    found = []
    for game in games:
        spread = game.get("spread")
        away = game.get("away") or ""
        home = game.get("home") or ""
        away_s = team_spread(spread, away)
        home_s = team_spread(spread, home)
        if away_s is None or home_s is None:
            continue
        fav = away if away_s < home_s else home
        dog = home if fav == away else away
        fav_spread = away_s if fav == away else home_s
        slate = game.get("slate_date") or _slate_from_game(game)
        opp_id = _opponent_id_from_game(game, fav, history)
        night = _game_night(game, fav)
        matchup = f"{away} at {home}"
        roster = [row for row in (game.get("rows") or []) if row.get("team") == fav]
        scored = []
        for row in roster:
            prior = earlier_history(history.get(row.get("id")) or [], game)
            rows = played_rows(prior)
            values = [float(stat_value(item, "pts")) for item in rows if stat_value(item, "pts") is not None]
            if len(values) < PRIOR_GAMES:
                continue
            h2h_vals = [
                float(stat_value(item, "pts"))
                for item in rows
                if _same_opponent(item, opp_id, dog) and stat_value(item, "pts") is not None
            ]
            line = _points_line(row)
            scored.append(
                {
                    "row": row,
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "prior": prior,
                    "values": values,
                    "h2h_vals": h2h_vals,
                    "avg": mean(values),
                    "med5": median(values[-5:]),
                    "avg5": mean(values[-5:]),
                    "line": line,
                    "out": row.get("avail") == "out",
                    "risk": row.get("avail") == "risk",
                    "avail": row.get("avail") or "active",
                    "rest_days": _rest_days(prior, slate),
                }
            )
        scored.sort(key=lambda item: -(item["avg"] or 0))
        if not scored:
            continue
        share = _team_points_shares(history, fav, slate)
        share_h2h = _team_points_shares(history, fav, slate, opp_id=opp_id, opp_abbr=dog)
        primary = scored[0]
        secondary = scored[1] if len(scored) > 1 else None
        available = [item for item in scored if not item["out"]]
        if not available:
            continue
        targets: dict[str, tuple] = {}
        lead = available[0]
        if primary["out"]:
            targets[lead["id"]] = ("P2_PROMOTED" if lead is secondary else "PX_PROMOTED", lead, True)
        else:
            targets[lead["id"]] = ("P1", lead, False)
        if primary.get("risk") and secondary and not secondary["out"] and secondary["id"] not in targets:
            targets[secondary["id"]] = ("P2_IF_P1_SITS", secondary, True)
        if (
            secondary
            and not secondary["out"]
            and primary["h2h_vals"]
            and secondary["h2h_vals"]
            and mean(secondary["h2h_vals"]) > mean(primary["h2h_vals"]) + 1.0
        ):
            prev = targets.get(secondary["id"])
            if not prev or prev[0] == "P1":
                targets[secondary["id"]] = ("P2_H2H_FLIP", secondary, True)
        outs = [(item["name"], item["avg"] or 0.0) for item in scored if item["out"]]
        missing = sum(avg for _, avg in outs)
        for role, cand, green in targets.values():
            line = cand["line"]
            if line is None:
                continue
            overall = cand["avg"] or 0.0
            h2h = mean(cand["h2h_vals"]) if cand["h2h_vals"] else None
            bits = []
            h2h_ok = True
            if h2h is not None:
                if h2h + 0.5 >= overall:
                    bits.append(
                        f"H2H {_number(h2h)} on/above season {_number(overall)} "
                        f"({len(cand['h2h_vals'])} game{'s' if len(cand['h2h_vals']) != 1 else ''})"
                    )
                elif h2h >= overall * POINTS_LEAD_H2H_FLOOR:
                    bits.append(f"H2H {_number(h2h)} near season {_number(overall)}")
                else:
                    h2h_ok = False
                    bits.append(f"H2H soft {_number(h2h)} vs season {_number(overall)}")
            else:
                bits.append("No H2H sample — season and share only.")
            sh = share.get(cand["id"])
            sh_h = share_h2h.get(cand["id"])
            share_ok = True
            if sh is not None:
                bits.append(f"season team-points share {round(sh * 100)}%")
            if sh is not None and sh_h is not None:
                ranks = sorted(share.items(), key=lambda item: -item[1])
                h_ranks = sorted(share_h2h.items(), key=lambda item: -item[1])
                rank = next(i for i, (pid, _) in enumerate(ranks) if pid == cand["id"])
                h_rank = next((i for i, (pid, _) in enumerate(h_ranks) if pid == cand["id"]), 99)
                bits.append(f"share vs {dog} {round(sh_h * 100)}% (#{h_rank + 1})")
                if not (h_rank <= 1 or sh_h >= sh * POINTS_LEAD_SHARE_HOLD or sh_h >= 0.22):
                    if h_rank > rank + 1 and sh_h < sh * 0.75:
                        share_ok = False
                        bits.append("share collapsed vs opponent")
            if not h2h_ok and not green:
                continue
            if not share_ok and not green:
                continue
            bump = 0.0
            for item in scored:
                if not item["out"] or item["id"] == cand["id"]:
                    continue
                rate = POINTS_LEAD_VACANCY_RATE if (item["avg"] or 0) >= overall - 0.01 else 0.15
                bump += rate * (item["avg"] or 0)
            med5 = cand["med5"] or 0.0
            avg5 = cand["avg5"] or 0.0
            proj = overall + bump
            margin_med = med5 - line
            margin_h2h = (h2h - line) if h2h is not None else None
            margin_proj = proj - line
            margin_season = overall - line
            healthy = (
                margin_med >= 1.5
                or (margin_h2h is not None and margin_h2h >= 2.0)
                or margin_proj >= 2.5
                or (avg5 - line >= 2.0 and margin_season >= -1.0)
            )
            if not healthy and green and margin_med >= 0.5:
                healthy = True
                bits.append("green-flag roster carries a thinner raw cushion")
            if not healthy:
                continue
            if role in {"P2_PROMOTED", "PX_PROMOTED"}:
                bits.insert(0, f"GREEN FLAG: {primary['name']} out — {cand['name']} is the points lead.")
                green = True
            elif role == "P2_IF_P1_SITS":
                bits.insert(0, f"ALERT: {primary['name']} is day-to-day — {cand['name']} is next.")
                green = True
            elif role == "P2_H2H_FLIP":
                bits.insert(
                    0,
                    f"H2H flip: {cand['name']} ({_number(mean(cand['h2h_vals']))}) "
                    f"> {primary['name']} ({_number(mean(primary['h2h_vals']))}) vs {dog}.",
                )
                green = True
            if bump >= 5:
                out_text = ", ".join(f"{name} {_number(avg)}" for name, avg in outs[:3])
                bits.append(f"vacancy bump ~+{_number(bump)} from outs ({out_text})")
            rest_days = cand["rest_days"]
            if rest_days == 0:
                bits.append("back-to-back — soft rest bias only, not a hard block")
            elif rest_days is not None and rest_days >= 1:
                bits.append(f"{rest_days} day{'s' if rest_days != 1 else ''} rest")
            clear = sum(1 for value in cand["values"] if value > line) / len(cand["values"])
            h2h_clear = (
                sum(1 for value in cand["h2h_vals"] if value > line) / len(cand["h2h_vals"])
                if cand["h2h_vals"]
                else None
            )
            score = 0.0
            score += min(max(margin_med, 0.0), 10.0) * 2.0
            score += min(max(margin_proj, 0.0), 12.0) * 1.5
            if margin_h2h is not None:
                score += min(max(margin_h2h, 0.0), 12.0) * 2.2
            score += min(max(margin_season, 0.0), 6.0)
            if green:
                score += 5.0
            if "PROMOTED" in role:
                score += 8.0
            if fav_spread is not None and fav_spread <= -6:
                score += 2.0
            if fav_spread is not None and fav_spread <= -10:
                score += 2.0
            if cand["risk"]:
                score -= 4.0
                bits.append("tagged day-to-day")
            if sh_h is not None and sh is not None and sh_h >= sh:
                score += 1.5
            if clear >= 0.55:
                score += 1.0
            if h2h_clear is not None and h2h_clear >= 0.5:
                score += 1.5
            # Soft rest bias: prefer fresh legs when ranking parlays; never hard-block B2B.
            if rest_days == 0:
                score -= POINTS_LEAD_B2B_PENALTY
            elif rest_days is not None and rest_days >= 1:
                score += POINTS_LEAD_REST_BONUS
                if rest_days >= 2:
                    score += 0.5
            tier = "A" if score >= 22 else "B" if score >= 12 else "C"
            why = (
                f"Favored points lead. {_number(line)} on {fav} ({spread}). "
                f"Season {_number(overall)}, last-5 median {_number(med5)}, "
                f"proj {_number(proj)}. "
                + " ".join(bits)
            )
            found.append(
                _person(
                    cand["row"],
                    matchup,
                    {
                        **night,
                        "code": "pts",
                        "label": "Points",
                        "line": line,
                        "avg": round(overall, 2),
                        "median": round(med5, 2),
                        "avg5": round(avg5, 2),
                        "h2h_avg": round(h2h, 2) if h2h is not None else None,
                        "h2h_n": len(cand["h2h_vals"]),
                        "h2h_clear": round(h2h_clear, 3) if h2h_clear is not None else None,
                        "proj": round(proj, 2),
                        "share": round(sh * 100, 1) if sh is not None else None,
                        "share_h2h": round(sh_h * 100, 1) if sh_h is not None else None,
                        "clear_rate": round(clear, 3),
                        "margin_med": round(margin_med, 2),
                        "margin_proj": round(margin_proj, 2),
                        "role": role,
                        "green": green,
                        "tier": tier,
                        "rest_days": rest_days,
                        "b2b": rest_days == 0,
                        "missing": round(missing, 1),
                        "score": round(score, 2),
                        "primary": primary["name"],
                        "primary_avail": primary["avail"],
                        "detail": " ".join(bits),
                        "why": why,
                        "note": why,
                    },
                )
            )
    found.sort(
        key=lambda item: (
            -float(item.get("score") or 0),
            1 if item.get("b2b") else 0,
            item.get("name") or "",
        )
    )
    for index, item in enumerate(found, start=1):
        item["rank"] = index
    return found


def _points_line(row: dict) -> float | None:
    posted, _opened = _posted_line(row, "pts")
    return posted


def _rest_days(prior: list[dict], slate: str | None) -> int | None:
    if not slate:
        return None
    rows = played_rows(prior)
    if not rows:
        return None
    last = rows[-1].get("slate_date") or ""
    if not last:
        return None
    try:
        gap = (date.fromisoformat(slate) - date.fromisoformat(last)).days - 1
    except ValueError:
        return None
    return max(0, gap)


def _team_points_shares(
    history: dict[str, list[dict]],
    team: str,
    slate: str,
    *,
    opp_id: str | None = None,
    opp_abbr: str | None = None,
) -> dict[str, float]:
    by_game: dict[tuple, list[tuple[str, float]]] = {}
    for player_id, games in (history or {}).items():
        for game in games:
            if (game.get("slate_date") or "") >= slate:
                continue
            if game.get("team") != team:
                continue
            if opp_id or opp_abbr:
                if not _same_opponent(game, opp_id, opp_abbr):
                    continue
            value = stat_value(game, "pts")
            if value is None:
                continue
            key = (game.get("slate_date") or "", game.get("game_id") or "")
            by_game.setdefault(key, []).append((player_id, float(value)))
    shares: dict[str, list[float]] = {}
    for items in by_game.values():
        total = sum(points for _, points in items) or 1.0
        for player_id, points in items:
            shares.setdefault(player_id, []).append(points / total)
    out = {}
    for player_id, values in shares.items():
        avg = mean(values)
        if avg is not None:
            out[player_id] = avg
    return out


def slate_card(games: list[dict], history: dict[str, list[dict]]) -> dict:
    stars = []
    pauses = []
    ramps = []
    ceilings = []
    held = []
    heats = []
    for game in games:
        spread = game.get("spread")
        matchup = f"{game.get('away')} at {game.get('home')}"
        missing = _missing_production(game, history)
        slate = game.get("slate_date") or ""
        for row in game.get("rows") or []:
            if row.get("avail") == "out":
                continue
            player_id = row.get("id")
            prior = earlier_history(history.get(player_id) or [], game)
            starter = bool(row.get("starter") or row.get("role") == "starter")
            team = row.get("team") or ""
            night = _game_night(game, team)
            opp_abbr = game.get("home") if team == game.get("away") else game.get("away")
            opp_id = _opponent_id_from_game(game, team, history)
            team_id = game.get("away_id") if team == game.get("away") else game.get("home_id")
            context = {
                "starter": starter,
                "spread": spread,
                "team": team,
                "team_id": team_id,
                "opp_id": opp_id,
                "opp_abbr": opp_abbr,
                "slate": slate or _slate_from_game(game),
                "all_history": history,
                "team_record": night.get("record") or "",
                "opp_record": night.get("opp_record") or "",
            }
            pause = points_pause(prior)
            if pause:
                pauses.append(_person(row, matchup, {"detail": pause}))
            points_line = _posted_line(row, "pts")
            ramp = ramp_text(prior, points_line[0] if points_line else None)
            if ramp:
                ramps.append(_person(row, matchup, {"detail": ramp, "code": "pts"}))
            ceiling = ceiling_report(
                prior,
                starter=starter,
                vacancy=missing.get(team, 0.0),
            )
            if ceiling:
                ceilings.append(_person(row, matchup, ceiling))
            if script_blocks("pts", starter, spread, team):
                ignored = dict(context)
                ignored["spread"] = None
                blocked = market_cap(prior, "pts", **ignored)
                if blocked:
                    number = team_spread(spread, team)
                    held.append(
                        _person(
                            row,
                            matchup,
                            {
                                "code": "pts",
                                "label": "Points",
                                "cap": blocked["cap"],
                                "detail": f"Starter points held. Team spread is {_number(number)}.",
                            },
                        )
                    )
            for code in ("reb", "stl", "pts", "pra", "fg3m", "ast"):
                posted, opened = _posted_line(row, code)
                if code in HOT_CODES and posted is not None and row.get("avail") != "risk":
                    heat = hot_night(prior, code, posted, **{**context, "starter": starter})
                    if heat:
                        heats.append(_person(row, matchup, {**heat, **night}))
                cap = market_cap(prior, code, **context)
                if not cap:
                    continue
                decision = None
                if posted is not None:
                    decision = evaluate_line(code, posted, opened, prior, **context)
                ready = bool(decision and decision["star"])
                matchup_text = (decision or cap).get("matchup") or ""
                missed = _missed_gates(
                    code,
                    cap,
                    posted,
                    opened,
                    ready,
                    prior,
                    matchup_text=matchup_text,
                    context=context,
                    starter=starter,
                    spread=spread,
                    team=team,
                )
                note = _card_note(code, cap, posted, opened, ready, prior, missed=missed)
                if ready and decision and decision.get("matchup"):
                    note = f"{note} {decision['matchup']}"
                elif cap.get("matchup"):
                    note = f"{note} {cap['matchup']}"
                if row.get("avail") == "risk" and row.get("avail_note"):
                    label = row.get("avail_label") or "At risk"
                    note = f"{label}: {row['avail_note']}. {note}"
                stars.append(
                    _person(
                        row,
                        matchup,
                        {
                            **cap,
                            **night,
                            "posted": posted,
                            "ready": ready,
                            "note": note,
                            "missed": missed,
                            "matchup": matchup_text,
                        },
                    )
                )
    stars = [item for item in stars if _show_on_card(item)]
    stars.sort(key=lambda item: (not item.get("ready"), -item["rate"], -item["weight"], item["name"], item["code"]))
    pauses.sort(key=lambda item: item["name"])
    ramps.sort(key=lambda item: item["name"])
    ceilings.sort(key=lambda item: (-item["score"], item["name"]))
    held.sort(key=lambda item: item["name"])
    heats.sort(key=lambda item: (-item.get("heat") or 0, item["name"], item.get("code") or ""))
    ready = sum(1 for item in stars if item.get("ready"))
    calls = _strong_calls(games)
    points_leads = favored_points_leads(games, history)
    return {
        "summary": f"{ready} posted number{'s' if ready != 1 else ''} clear every gate.",
        "stars": stars,
        "calls": calls,
        "points_leads": points_leads,
        "heats": heats[:15],
        "pauses": pauses,
        "ramps": ramps,
        "ceilings": ceilings[:12],
        "held": held,
    }


def _strong_calls(games: list[dict]) -> list[dict]:
    found = []
    for game in games:
        matchup = f"{game.get('away')} at {game.get('home')}"
        for row in game.get("rows") or []:
            if row.get("avail") == "out":
                continue
            seen = set()
            for prop in row.get("props") or []:
                code = prop.get("c")
                call = prop.get("call") or {}
                if prop.get("k") == "milestone" or code not in MARKET_LABEL or code in seen or call.get("k") != "strong":
                    continue
                seen.add(code)
                found.append({
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "team": row.get("team"),
                    "game": matchup,
                    "label": MARKET_LABEL.get(code, code),
                    "side": call.get("s"),
                    "line": prop.get("line") or "",
                    "why": call.get("why") or "",
                    "score": call.get("score") or 0,
                    "rate": call.get("rate") or 0,
                })
    found.sort(key=lambda item: (-float(item.get("rate") or 0), -float(item.get("score") or 0), item.get("name") or "", item.get("label") or ""))
    return found[:40]


def _show_on_card(item: dict) -> bool:
    """The board stars every passing cell. The card keeps the lines worth reading."""
    if item.get("ready"):
        return True
    code = item.get("code")
    cap = item.get("cap") or 0
    if code in {"pts", "pra"}:
        return cap >= 8
    if code == "reb":
        return cap >= 4.5
    if code == "stl":
        return cap >= 1.5
    # Keep threes on the radar even when the posted number is 1.5+ or rose off 0.5.
    # Final parlay screening stays manual; Status lists the missed gates.
    if code == "fg3m":
        return True
    return False


def _person(row: dict, matchup: str, extra: dict) -> dict:
    payload = {
        "id": row.get("id"),
        "name": row.get("name"),
        "team": row.get("team"),
        "game": matchup,
        "starter": bool(row.get("starter")),
        "avail": row.get("avail") or "",
        "avail_note": row.get("avail_note") or "",
    }
    payload.update(extra)
    return payload


def _game_night(game: dict, team: str) -> dict:
    """Team / opponent records entering the slate, plus that night's spread and total."""
    away = game.get("away") or ""
    home = game.get("home") or ""
    away_record = game.get("away_record") or ""
    home_record = game.get("home_record") or ""
    if team == away:
        record, opp_record = away_record, home_record
        opp = home
    elif team == home:
        record, opp_record = home_record, away_record
        opp = away
    else:
        record, opp_record, opp = "", "", ""
    records = ""
    if record or opp_record:
        team_bit = f"{team} {record}".strip() if record else team
        opp_bit = f"{opp} {opp_record}".strip() if opp_record else opp
        records = f"{team_bit} / {opp_bit}".strip(" /")
    total = game.get("total")
    return {
        "record": record,
        "opp_record": opp_record,
        "records": records,
        "spread": game.get("spread") or "",
        "total": total if total is not None else "",
    }


def _posted_line(row: dict, code: str) -> tuple[float | None, float | None]:
    for prop in row.get("props") or []:
        if prop.get("k") == "milestone" or prop.get("c") != code:
            continue
        line = _as_float(prop.get("line_num"))
        if line is None:
            line = _parse_number(prop.get("line"))
        opened = _parse_number(prop.get("open"))
        if opened is None:
            opened = _parse_number(prop.get("line_open"))
        return line, opened
    return None, None


def _missed_gates(
    code: str,
    cap: dict,
    posted: float | None,
    opened: float | None,
    ready: bool,
    history: list[dict],
    *,
    matchup_text: str = "",
    context: dict | None = None,
    starter: bool = False,
    spread: str | None = None,
    team: str | None = None,
) -> list[str]:
    """Human labels for clear-star gates that the posted number failed."""
    if ready:
        return []
    missed: list[str] = []
    if code == "fg3m" and posted is not None and posted >= 1.5:
        missed.append("threes ≥ 1.5 ban")
    if code == "ast" and posted is not None and posted >= 3.5:
        missed.append("assists ≥ 3.5 ban")
    if posted is None:
        missed.append(f"waiting on line (cap {_number(cap.get('cap'))})")
        return missed
    if _moved(posted, opened) >= MOVE_MAX:
        missed.append(f"rose from open ({_number(opened)} → {_number(posted)})")
    soft_cap = cap.get("cap") if cap else None
    if soft_cap is not None and posted > soft_cap:
        gap = posted - soft_cap
        if gap >= CAP_JUICE_GAP:
            missed.append(f"juiced vs soft cap {_number(soft_cap)} (posted {_number(posted)})")
        else:
            missed.append(f"above cap {_number(soft_cap)}")
    if script_blocks(code, starter, spread, team):
        missed.append(f"starter points held (spread ≤ {SCRIPT_SPREAD:g})")
    rows = played_rows(history)
    if code == "fg3m":
        volume = _three_volume(rows)
        if volume is None:
            missed.append(f"threes volume sample < {FG3_VOLUME_GAMES}")
        elif volume < FG3_VOLUME_FLOOR:
            missed.append(f"low 3PA volume ({_number(volume)} < {FG3_VOLUME_FLOOR:g})")
    profile = _profile(rows, code)
    if profile is None:
        missed.append("under 5 prior games")
    elif profile.get("block"):
        block = profile["block"]
        if isinstance(block, str) and block and block != "spike":
            missed.append(block)
        elif block == "spike":
            missed.append("spike pause")
        else:
            missed.append("points pause")
    else:
        middle = profile["median"]
        average = profile["avg"]
        cushion = average - posted
        season = profile["season"]
        rate = sum(1 for value in season if value > posted) / len(season) if season else 0.0
        if rate < CLEAR_RATE:
            missed.append(f"clear rate {round(rate * 100)}%")
        if not (middle > posted):
            missed.append(f"median {_number(middle)} ≤ line")
        if cushion <= 0:
            missed.append("no cushion (avg ≤ line)")
        elif cushion >= CUSHION_MAX:
            missed.append(f"cushion {_number(cushion)} ≥ 4.5")
        skill = profile.get("skill")
        if skill is not None and posted - skill > MAKE_TAX_MAX:
            missed.append("make tax vs skill points")
        juiced = _juiced_vs_cap(profile, posted)
        if juiced is not None and f"juiced vs soft cap {_number(juiced)}" not in " ".join(missed):
            missed.append(f"juiced vs soft cap {_number(juiced)} (posted {_number(posted)})")
    ctx = context or {}
    matchup = matchup_equity(
        code,
        posted,
        rows,
        opp_id=ctx.get("opp_id"),
        opp_abbr=ctx.get("opp_abbr"),
        slate=ctx.get("slate"),
        all_history=ctx.get("all_history"),
        spread=ctx.get("spread") if ctx.get("spread") is not None else spread,
        team=ctx.get("team") or team,
        team_record=ctx.get("team_record"),
        opp_record=ctx.get("opp_record"),
    )
    summary = matchup.get("summary") or matchup_text or ""
    if matchup.get("block") or "blocked" in summary.lower():
        if "under this number against this opponent" in summary.lower():
            missed.append("H2H under line")
        elif "role soaks" in summary.lower():
            missed.append("opponent role absorber")
        elif "heavy underdog" in summary.lower():
            missed.append("heavy dog volume block")
        else:
            missed.append("matchup block")
    script = blowout_script(
        code=code,
        spread=ctx.get("spread") if ctx.get("spread") is not None else spread,
        team=ctx.get("team") or team,
        team_id=ctx.get("team_id") or _team_id_from_rows(rows, ctx.get("team") or team),
        opp_id=ctx.get("opp_id"),
        opp_abbr=ctx.get("opp_abbr"),
        slate=ctx.get("slate"),
        all_history=ctx.get("all_history"),
        team_record=ctx.get("team_record"),
        opp_record=ctx.get("opp_record"),
    )
    if script.get("block"):
        missed.append("blowout script (dog minutes)")
    # de-dupe while preserving order
    seen = set()
    ordered = []
    for bit in missed:
        if bit in seen:
            continue
        seen.add(bit)
        ordered.append(bit)
    return ordered or ["posted does not clear every gate"]


def _card_note(code, cap, posted, opened, ready, history, missed: list[str] | None = None) -> str:
    notes = []
    if ready:
        notes.append("Posted number passes. Star it.")
    elif missed:
        notes.append("Missed: " + "; ".join(missed) + ".")
    elif posted is None:
        notes.append(f"Star it only if the posted number is {_number(cap['cap'])} or lower and has not risen by a point.")
    elif _moved(posted, opened) >= MOVE_MAX:
        notes.append(f"Posted {_number(posted)} rose by a point or more from the open. Leave it.")
    elif posted > cap["cap"]:
        notes.append(f"Posted {_number(posted)} is above the cap.")
    else:
        notes.append(f"Posted {_number(posted)} does not clear every gate.")
    if code == "pts" and cap["avg"] - cap["cap"] < 1:
        notes.append("The cap sits inside a point of the average. Do not stack it. The make is the whole bet.")
    if code == "fg3m" and posted is not None and posted <= 0.5 and ready:
        notes.append(
            "This is one make on a high-volume shooter (4+ threes attempted). "
            "The clear rate means he made at least one three. "
            "The 3.5 cushion does not bind on 0.5. Do not stack it like a rebound."
        )
    if code == "ast" and posted is not None and posted >= 2.5 and posted < 3.5 and ready:
        notes.append("An assist at 2.5 can star. Leave it out of the parlay.")
    if code == "ast" and posted is not None and posted >= 3.5:
        notes.append("Assists at 3.5 and higher cashed 15 of 33. Leave this off the star list.")
    if code in {"pts", "pra"}:
        notes.append("One points or PRA leg per team. Do not pair a player's points with his own PRA.")
    return " ".join(notes)


def _missing_production(game: dict, history: dict[str, list[dict]]) -> dict[str, float]:
    totals: dict[str, list[float]] = {}
    for row in game.get("rows") or []:
        if row.get("avail") != "out":
            continue
        team = row.get("team") or ""
        rows = played_rows(history.get(row.get("id")) or [])
        if len(rows) < 3:
            continue
        points = mean([stat_value(item, "pts") or 0 for item in rows]) or 0
        rebounds = mean([stat_value(item, "reb") or 0 for item in rows]) or 0
        bucket = totals.setdefault(team, [0.0, 0.0])
        bucket[0] += points
        bucket[1] += rebounds
    return {team: vacancy_mass(points, rebounds) for team, (points, rebounds) in totals.items()}


def _profile(rows: list[dict], code: str) -> dict | None:
    if len(rows) < PRIOR_GAMES:
        return None
    if code == "pts" and (_last_is_spike(rows, "pts") or _attempt_void(rows)):
        return {"block": points_pause(rows)}
    if _last_is_spike(rows, code):
        return {"block": "spike"}
    spikes = _spike_indexes(rows, code)
    sample = []
    season = []
    for index in range(len(rows) - 1, -1, -1):
        value = stat_value(rows[index], code)
        if value is None:
            continue
        season.append(value)
        if index in spikes:
            continue
        if len(sample) < PRIOR_GAMES:
            sample.append(value)
    if len(sample) < PRIOR_GAMES or len(season) < PRIOR_GAMES:
        return None
    average = mean(sample)
    middle = median(sample)
    if average is None or middle is None:
        return None
    skill = _skill_points(rows) if code == "pts" else None
    return {
        "block": "",
        "avg": average,
        "median": middle,
        "season": season,
        "skill": skill,
    }


def _line_passes(profile: dict, line: float) -> bool:
    average = profile["avg"]
    middle = profile["median"]
    cushion = average - line
    if not (middle > line and 0 < cushion < CUSHION_MAX):
        return False
    skill = profile.get("skill")
    if skill is not None and line - skill > MAKE_TAX_MAX:
        return False
    clears = sum(1 for value in profile["season"] if value > line)
    played = len(profile["season"])
    rate = clears / played
    if rate < CLEAR_RATE:
        return False
    profile["clears"] = clears
    profile["played"] = played
    profile["rate"] = rate
    return True


def _highest_half(profile: dict) -> float | None:
    upper = min(profile["avg"], profile["median"])
    start = math.floor((upper - 1e-9) * 2)
    floor_line = profile["avg"] - CUSHION_MAX
    stop = math.floor(floor_line * 2) + 1
    # Books post 0.5 and up. A negative cap clears every game and is not a number.
    stop = max(stop, 1)
    units = start
    while units >= stop:
        line = units / 2
        if _line_passes(profile, line):
            return line
        units -= 1
    return None


def _why(
    code: str,
    line: float,
    open_line: float | None,
    profile: dict,
    margin: float,
    *,
    matchup: dict | None = None,
    script: dict | None = None,
) -> str:
    label = MARKET_LABEL.get(code, code)
    bits = [
        f"{label} clear star, weight {_number(MARKET_WEIGHT[code])}.",
        f"Last 5 median {_number(profile['median'])} is above {_number(line)}.",
        f"Last 5 average {_number(profile['avg'])}, cushion {_number(margin)}.",
        (
            f"Cleared {_number(line)} in {profile['clears']} of {profile['played']} games "
            f"({round(profile['rate'] * 100)}%)."
        ),
    ]
    moved = _moved(line, open_line)
    if open_line is not None and moved > 0:
        bits.append(f"Opened {_number(open_line)} and has not risen by a point.")
    if matchup and matchup.get("summary"):
        bits.append(matchup["summary"])
    if script and script.get("summary") and not script.get("block"):
        bits.append(script["summary"])
    if code == "pts" and margin < 1:
        bits.append("Within a point of his average. Do not stack it. The make is the whole bet.")
    if code in {"pts", "pra"}:
        bits.append("One points or PRA leg per team. Do not pair his points with his own PRA.")
    return " ".join(bits)


def _moved(line: float | None, open_line: float | None) -> float:
    if line is None or open_line is None:
        return 0.0
    return float(line) - float(open_line)


def _last_is_spike(rows: list[dict], code: str) -> bool:
    spikes = _spike_indexes(rows, code)
    return bool(rows) and (len(rows) - 1) in spikes


def _spike_indexes(rows: list[dict], code: str) -> set[int]:
    marks = set()
    for index in range(PRIOR_GAMES, len(rows)):
        prior = []
        for earlier in rows[index - PRIOR_GAMES:index]:
            value = stat_value(earlier, code)
            if value is None:
                prior = []
                break
            prior.append(value)
        current = stat_value(rows[index], code)
        if not prior or current is None or len(prior) < PRIOR_GAMES:
            continue
        if current >= (mean(prior) or 0) + SPIKE_GAP:
            marks.add(index)
    return marks


def _attempt_void(rows: list[dict]) -> bool:
    if len(rows) < 2:
        return False
    last = rows[-1]
    minutes = (last.get("seconds") or 0) / 60
    if minutes < VOID_MINUTES:
        return False
    last_attempts = last.get("fga")
    if last_attempts is None:
        return False
    prior = [game.get("fga") for game in rows[-6:-1] if game.get("fga") is not None]
    if len(prior) < 3:
        return False
    baseline = mean([float(value) for value in prior]) or 0
    if baseline <= 0:
        return False
    return float(last_attempts) < VOID_RATIO * baseline


def _skill_points(rows: list[dict]) -> float | None:
    field_points = 0.0
    attempts = 0.0
    free_makes = 0.0
    free_attempts = 0.0
    recent_attempts = []
    recent_free = []
    for game in rows:
        fga = game.get("fga")
        if fga is None:
            continue
        fga = float(fga)
        ftm = float(game.get("ftm") or 0)
        fta = game.get("fta")
        points = stat_value(game, "pts")
        if points is None:
            continue
        field_points += max(0.0, points - ftm)
        attempts += fga
        if fta is not None:
            free_attempts += float(fta)
            free_makes += ftm
        recent_attempts.append(fga)
        recent_free.append(float(fta or 0))
    if attempts <= 0 or len(recent_attempts) < PRIOR_GAMES:
        return None
    projected_attempts = mean(recent_attempts[-PRIOR_GAMES:]) or 0
    projected_free = mean(recent_free[-PRIOR_GAMES:]) or 0
    free_rate = (free_makes / free_attempts) if free_attempts else 0
    return projected_attempts * (field_points / attempts) + projected_free * free_rate


def _recent_minutes(rows: list[dict], count: int) -> list[float]:
    values = [((game.get("seconds") or 0) / 60) for game in rows]
    return list(reversed(values[-count:]))


def _all_minutes(rows: list[dict]) -> list[float]:
    return [((game.get("seconds") or 0) / 60) for game in rows]


def _recent_numbers(rows: list[dict], key: str, count: int) -> list[float]:
    values = [game.get(key) for game in rows if game.get(key) is not None]
    if len(values) < count:
        return []
    return [float(value) for value in values[-count:]]


def _all_numbers(rows: list[dict], key: str) -> list[float]:
    return [float(game[key]) for game in rows if game.get(key) is not None]


def _raw_recent(rows: list[dict], code: str, count: int) -> list[float]:
    values = []
    for game in reversed(rows):
        value = stat_value(game, code)
        if value is None:
            continue
        values.append(value)
        if len(values) >= count:
            break
    return values


def _ratio_slope(recent: list[float], season: list[float]) -> float:
    if len(recent) < 3 or not season:
        return 0.0
    base = mean(season) or 0
    if base <= 0:
        return 0.0
    slope = (mean(recent) or 0) / base - 1
    return max(0.0, min(1.0, slope))


def _cold_coil(rows: list[dict], attempt_slope: float) -> float:
    if attempt_slope <= 0:
        return 0.0
    made = []
    attempts = []
    for game in rows:
        if game.get("fg3a") is None:
            continue
        made.append(float(game.get("fg3m") or 0))
        attempts.append(float(game.get("fg3a") or 0))
    if len(attempts) < 3 or sum(attempts) <= 0 or sum(attempts[-3:]) <= 0:
        return 0.0
    season_rate = sum(made) / sum(attempts)
    gap = season_rate - (sum(made[-3:]) / sum(attempts[-3:]))
    return max(0.0, min(1.0, gap / 0.15))


def _role_preview(rows: list[dict], code: str) -> float:
    values = [stat_value(game, code) for game in rows]
    values = [value for value in values if value is not None]
    if len(values) < 4:
        return 0.0
    base = mean(values[:-1]) or 0
    if base <= 0:
        return 0.0
    gap = (values[-1] - base) / (base * 1.5)
    return max(0.0, min(1.0, gap))


def _as_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_number(value) -> float | None:
    if value is None or value == "":
        return None
    text = str(value).replace("+", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _number(value: float) -> str:
    text = f"{float(value):.1f}"
    if text.endswith(".0"):
        return text[:-2]
    return text


def check() -> None:
    rows = []
    for index, points in enumerate([10, 10, 10, 10, 10, 10, 10, 10, 22, 10]):
        rows.append(
            {
                "game_id": str(index),
                "slate_date": f"2026-10-{20 + index:02d}",
                "seconds": 30 * 60,
                "pts": points,
                "reb": 5,
                "ast": 4,
                "fg3m": 1,
                "stl": 1,
                "blk": 0,
                "fga": 12,
                "ftm": 2,
                "fta": 2,
            }
        )
    cap = market_cap(rows, "pts")
    if not cap or cap["cap"] != 9.5:
        raise SystemExit(f"expected points cap 9.5, got {cap}")
    star = evaluate_line("pts", 9.5, 9.5, rows)
    if not star or not star["star"]:
        raise SystemExit("9.5 should star")
    moved = evaluate_line("pts", 9.5, 8.5, rows)
    if moved:
        raise SystemExit("a number that rose by a point should not star")
    rows[-1]["pts"] = 30
    if market_cap(rows, "pts"):
        raise SystemExit("a 12-point spike should pause the next points star")
    if not points_pause(rows):
        raise SystemExit("spike pause text missing")
    rows[-1]["pts"] = 10
    rows[-1]["fga"] = 4
    if market_cap(rows, "pts"):
        raise SystemExit("an attempt void should pause points")
    rows[-1]["fga"] = 12
    if market_cap(rows, "blk"):
        raise SystemExit("blocks are not starred")
    for game in rows:
        game["stl"] = 0
    if market_cap(rows, "stl"):
        raise SystemExit("a non-positive cap is not a posted number")
    if not script_blocks("pts", True, "PHI -9.5", "PHI"):
        raise SystemExit("a starter on a big favorite should be held")
    rising = []
    for index, minutes in enumerate((18, 22, 26, 30)):
        rising.append(
            {
                "game_id": f"m{index}",
                "slate_date": f"2026-11-0{index + 1}",
                "seconds": int(minutes * 60),
                "pts": 8,
                "reb": 3,
                "ast": 2,
                "fg3m": 1,
                "stl": 0,
                "blk": 0,
            }
        )
    # Four short games do not satisfy five prior games, so the ramp can still be named.
    text = ramp_text(rising, 12.5)
    if "Minute ramp" not in text:
        raise SystemExit(f"ramp missing: {text}")
    if vacancy_mass(40, 25) < 0.55 or vacancy_mass(40, 25) > 0.57:
        raise SystemExit("vacancy mass should be 0.56 for 40 points and 25 rebounds")
    cut_games = []
    for index, minutes in enumerate((32, 33, 31, 34, 30, 14)):
        cut_games.append({
            "game_id": f"c{index}",
            "slate_date": f"2026-11-{index + 1:02d}",
            "seconds": int(minutes * 60),
            "pts": 22 if minutes > 20 else 6,
            "reb": 4,
            "ast": 3,
            "fg3m": 2,
            "stl": 1,
            "blk": 0,
            "fga": 16 if minutes > 20 else 4,
            "fgm": 8 if minutes > 20 else 2,
        })
    one_night_points = project_call("pts", 22.5, None, cut_games)
    if one_night_points:
        raise SystemExit(f"one short night should not mark points, got {one_night_points}")
    one_night_threes = project_call("fg3m", 2.5, None, cut_games)
    if one_night_threes:
        raise SystemExit(f"one short night should not mark threes, got {one_night_threes}")
    board_call = project_call("reb", 5.5, None, cut_games)
    if not board_call or board_call["s"] != "U" or board_call["k"] != "strong":
        raise SystemExit(f"a board number still above the recent average should stay a strong under, got {board_call}")
    if "one night" not in board_call["why"] or "59%" in board_call["why"]:
        raise SystemExit(f"the board under should not read as a minute projection, got {board_call['why']}")
    priced_in = project_call("pts", 16.5, None, cut_games)
    if priced_in:
        raise SystemExit("a minute cut whose number is already under the average should stay unmarked")
    durable_games = []
    for index, minutes in enumerate((32, 33, 31, 34, 18, 15)):
        durable_games.append({
            "game_id": f"d{index}",
            "slate_date": f"2026-11-{index + 10:02d}",
            "seconds": int(minutes * 60),
            "pts": 22 if minutes > 20 else 8,
            "reb": 4,
            "ast": 3,
            "fg3m": 2,
            "stl": 1,
            "blk": 0,
            "fga": 16 if minutes > 20 else 4,
            "fgm": 8 if minutes > 20 else 2,
        })
    durable_call = project_call("pts", 22.5, None, durable_games)
    if not durable_call or durable_call["s"] != "U" or durable_call["k"] != "strong" or "59%" not in durable_call["why"]:
        raise SystemExit(f"a cut across more than one game should stay a strong points under, got {durable_call}")
    steady = []
    for index in range(8):
        steady.append({
            "game_id": f"s{index}",
            "slate_date": f"2026-10-{20 + index:02d}",
            "seconds": 34 * 60,
            "pts": 20,
            "reb": 5,
            "ast": 4,
            "fg3m": 2,
            "stl": 1,
            "blk": 0,
            "fga": 14,
            "fgm": 8,
        })
    over_call = project_call("pts", 17.5, None, steady)
    if not over_call or over_call["s"] != "O" or over_call["k"] != "strong":
        raise SystemExit(f"a number under a steady clear profile should be a strong over, got {over_call}")
    soft = []
    for index, points in enumerate((20, 20, 20, 20, 12, 12, 12, 20)):
        soft.append({
            "game_id": f"m{index}",
            "slate_date": f"2026-10-{10 + index:02d}",
            "seconds": 34 * 60,
            "pts": points,
            "reb": 5,
            "ast": 4,
            "fg3m": 2,
            "stl": 1,
            "blk": 0,
            "fga": 14,
            "fgm": 8,
        })
    if project_call("pts", 15.0, None, soft):
        raise SystemExit("a sub-80% clear rate should not get an over mark")
    tossup = project_call("pts", 20.5, None, steady)
    if tossup:
        raise SystemExit("a number a half point over a flat average should stay unmarked")
    spiked = []
    for index, points in enumerate((14, 15, 14, 16, 15, 30)):
        spiked.append({
            "game_id": f"k{index}",
            "slate_date": f"2026-11-{index + 1:02d}",
            "seconds": 34 * 60,
            "pts": points,
            "reb": 4,
            "ast": 3,
            "fg3m": 2,
            "stl": 1,
            "blk": 0,
            "fga": 14,
            "fgm": 6,
        })
    if project_call("pts", 16.5, None, spiked):
        raise SystemExit("a spike by itself should not mark an under")
    made = []
    for index in range(8):
        made.append({
            "game_id": f"t{index}",
            "slate_date": f"2026-10-{20 + index:02d}",
            "seconds": 30 * 60,
            "pts": 12,
            "reb": 3,
            "ast": 2,
            "fg3m": 2,
            "fg3a": 6,
            "stl": 1,
            "blk": 0,
            "fga": 10,
            "fgm": 5,
            "ftm": 1,
            "fta": 1,
        })
    three_cap = market_cap(made, "fg3m")
    if not three_cap or three_cap["cap"] != 0.5:
        raise SystemExit(f"a three cap above 0.5 should come down to one make, got {three_cap}")
    if evaluate_line("fg3m", 1.5, 1.5, made):
        raise SystemExit("a 1.5 three should not star")
    if not evaluate_line("fg3m", 0.5, 0.5, made):
        raise SystemExit("a 0.5 three with a steady make should still star")
    creators = []
    for index in range(8):
        creators.append({
            "game_id": f"a{index}",
            "slate_date": f"2026-10-{20 + index:02d}",
            "seconds": 34 * 60,
            "pts": 22,
            "reb": 6,
            "ast": 5,
            "fg3m": 2,
            "fg3a": 6,
            "stl": 1,
            "blk": 0,
            "fga": 16,
            "fgm": 8,
            "ftm": 2,
            "fta": 2,
        })
    assist_cap = market_cap(creators, "ast")
    if not assist_cap or assist_cap["cap"] != 2.5:
        raise SystemExit(f"an assist cap above 2.5 should come down, got {assist_cap}")
    if evaluate_line("ast", 4.5, 4.5, creators):
        raise SystemExit("a 4.5 assist line should not star")
    if project_call("ast", 4.5, None, creators):
        raise SystemExit("a 4.5 assist line should not be a path-call over")
    if not evaluate_line("ast", 2.5, 2.5, creators):
        raise SystemExit("a 2.5 assist line with a tight creator profile should still star")
    cold_games = []
    for index in range(8):
        cold_games.append({
            "game_id": f"c{index}",
            "slate_date": f"2026-10-{index + 1:02d}",
            "seconds": 34 * 60,
            "pts": 28,
            "reb": 8,
            "ast": 8,
            "fg3m": 4,
            "fg3a": 10,
            "fga": 20,
            "stl": 1,
        })
    for index, makes in enumerate((2, 2, 2)):
        cold_games.append({
            "game_id": f"c{index + 8}",
            "slate_date": f"2026-10-{index + 12:02d}",
            "seconds": 34 * 60,
            "pts": 22,
            "reb": 8,
            "ast": 8,
            "fg3m": makes,
            "fg3a": 10,
            "fga": 20,
            "stl": 1,
        })
    if not cold_line(cold_games, "fg3m", 2.5):
        raise SystemExit("a line that followed a cold three stretch should be marked")
    short_minutes = [dict(game) for game in cold_games]
    for game in short_minutes[-3:]:
        game["seconds"] = 10 * 60
    if cold_line(short_minutes, "fg3m", 2.5):
        raise SystemExit("a cold stretch with lost minutes should stay unmarked")
    hot_games = []
    # High sits earlier in the last ten so the recent five stay tight while ceiling room is large.
    for index, points in enumerate((34, 22, 21, 23, 22, 20, 21, 22)):
        hot_games.append({
            "game_id": f"h{index}",
            "slate_date": f"2026-10-{index + 1:02d}",
            "seconds": 34 * 60,
            "pts": points,
            "reb": 6,
            "ast": 5,
            "fg3m": 2,
            "fg3a": 6,
            "fga": 16,
            "stl": 1,
            "blk": 0,
        })
    hot = hot_night(hot_games, "pts", 19.5, starter=True)
    if not hot or hot["heat"] < HOT_HEAT_MARK:
        raise SystemExit(f"a starter with a tall high above the line should be a hot night, got {hot}")
    if hot_night(hot_games, "pts", 19.5, starter=False):
        raise SystemExit("a bench player should not get the hot-night gate")
    if hot_night(hot_games, "pts", 30.5, starter=True):
        raise SystemExit("a line above the demonstrated high should stay unmarked")
    if hot_night(hot_games, "fg3m", 1.5, starter=True):
        raise SystemExit("threes stay off the hot-night gate")
    # Season profile clears 5.5 boards; H2H vs SAC sits under that number.
    h2h_rows = []
    for index in range(8):
        h2h_rows.append({
            "game_id": f"m{index}",
            "slate_date": f"2026-10-{index + 1:02d}",
            "seconds": 32 * 60,
            "pts": 14,
            "reb": 8,
            "ast": 3,
            "fg3m": 1,
            "stl": 1,
            "blk": 0,
            "fga": 12,
            "opp_id": "other",
            "opponent": "OTH",
        })
    for index, boards in enumerate((3, 2, 4)):
        h2h_rows.append({
            "game_id": f"msac{index}",
            "slate_date": f"2026-10-{index + 20:02d}",
            "seconds": 32 * 60,
            "pts": 12,
            "reb": boards,
            "ast": 2,
            "fg3m": 1,
            "stl": 1,
            "blk": 0,
            "fga": 11,
            "opp_id": "sac",
            "opponent": "SAC",
        })
    for index in range(5):
        h2h_rows.append({
            "game_id": f"mlate{index}",
            "slate_date": f"2026-11-{index + 1:02d}",
            "seconds": 32 * 60,
            "pts": 14,
            "reb": 8,
            "ast": 3,
            "fg3m": 1,
            "stl": 1,
            "blk": 0,
            "fga": 12,
            "opp_id": "other",
            "opponent": "OTH",
        })
    clean = evaluate_line("reb", 5.5, 5.5, h2h_rows)
    if not clean or not clean["star"]:
        raise SystemExit("season rebound profile should still star without the SAC matchup")
    if evaluate_line("reb", 5.5, 5.5, h2h_rows, opp_id="sac", opp_abbr="SAC", slate="2026-11-20"):
        raise SystemExit("H2H under the rebound number should block the star")
    soak = {
        "sabonis": [
            {
                "game_id": f"sab{index}",
                "slate_date": f"2026-11-{index + 1:02d}",
                "seconds": 34 * 60,
                "team_id": "sac",
                "team": "SAC",
                "pts": 18,
                "reb": 12,
                "ast": 6,
                "fg3m": 0,
                "stl": 1,
                "blk": 0,
            }
            for index in range(8)
        ]
    }
    # Same season boards, no weak H2H sample — absorber alone should block.
    season_only = [game for game in h2h_rows if game.get("opp_id") != "sac"]
    blocked = matchup_equity(
        "reb",
        5.5,
        season_only,
        opp_id="sac",
        opp_abbr="SAC",
        slate="2026-11-20",
        all_history=soak,
    )
    if not blocked.get("block"):
        raise SystemExit("a Sabonis-level rebound absorber should block the matchup")
    dog = matchup_equity(
        "pts",
        18.5,
        h2h_rows,
        spread="OTH -12.0",
        team="MIN",
        team_record="8-12",
        opp_record="14-6",
    )
    if not dog.get("block"):
        raise SystemExit("a heavy underdog volume over should block")
    fav = matchup_equity(
        "pts",
        18.5,
        h2h_rows,
        spread="MIN -7.5",
        team="MIN",
        team_record="14-6",
        opp_record="8-12",
    )
    if fav.get("boost", 0) <= 0:
        raise SystemExit("a dominant favorite should gain matchup weight")
    if _rest_days([{"slate_date": "2026-11-29", "seconds": 1800, "pts": 20}], "2026-11-30") != 0:
        raise SystemExit("adjacent slate dates should count as a back-to-back")
    if _rest_days([{"slate_date": "2026-11-28", "seconds": 1800, "pts": 20}], "2026-11-30") != 1:
        raise SystemExit("a skipped day should count as one day of rest")
    lead_game = {
        "away": "DEN",
        "home": "DET",
        "away_id": "den",
        "home_id": "det",
        "spread": "DET -2.5",
        "slate_date": "2026-11-30",
        "away_record": "10-8",
        "home_record": "12-6",
        "rows": [
            {
                "id": "cade",
                "name": "Cade Cunningham",
                "team": "DET",
                "avail": "out",
                "starter": True,
                "props": [],
            },
            {
                "id": "joe",
                "name": "Isaiah Joe",
                "team": "DET",
                "avail": "active",
                "starter": True,
                "props": [{"k": "ou", "c": "pts", "line": "15.5", "line_num": 15.5}],
            },
        ],
    }
    lead_history = {
        "cade": [
            {
                "slate_date": f"2026-11-{index:02d}",
                "seconds": 34 * 60,
                "pts": 24,
                "team": "DET",
                "team_id": "det",
                "opp_id": "orl",
                "opponent": "ORL",
                "game_id": f"cade{index}",
            }
            for index in range(10, 18)
        ],
        "joe": [
            {
                "slate_date": f"2026-11-{index:02d}",
                "seconds": 30 * 60,
                "pts": 14 if index < 15 else 22,
                "team": "DET",
                "team_id": "det",
                "opp_id": "orl",
                "opponent": "ORL",
                "game_id": f"joe{index}",
            }
            for index in range(10, 18)
        ],
    }
    # Last Joe game on Nov 29 so Nov 30 is a B2B; still promotes on vacancy.
    lead_history["joe"][-1]["slate_date"] = "2026-11-29"
    leads = favored_points_leads([lead_game], lead_history)
    if not leads or leads[0]["name"] != "Isaiah Joe":
        raise SystemExit(f"vacancy should promote the available points lead, got {leads}")
    if not leads[0].get("green") or not leads[0].get("b2b"):
        raise SystemExit("promoted lead on a B2B should stay green-flagged, not hard-blocked")
    low_volume = []
    for index in range(8):
        low_volume.append({
            "game_id": f"lv{index}",
            "slate_date": f"2026-10-{20 + index:02d}",
            "seconds": 28 * 60,
            "pts": 8,
            "reb": 3,
            "ast": 2,
            "fg3m": 1,
            "fg3a": 2,
            "stl": 1,
            "blk": 0,
            "fga": 7,
            "fgm": 3,
            "ftm": 1,
            "fta": 1,
        })
    if evaluate_line("fg3m", 0.5, 0.5, low_volume):
        raise SystemExit("a 0.5 three on low attempt volume should not star")
    if market_cap(low_volume, "fg3m"):
        raise SystemExit("low 3PA volume should also remove the threes cap")
    # Soft clearable rebound cap vs juiced posted number shows on missed gates.
    glass = []
    for index, boards in enumerate((9, 10, 8, 11, 9, 10, 8, 12, 9, 10)):
        glass.append({
            "game_id": f"gl{index}",
            "slate_date": f"2026-11-{index + 1:02d}",
            "seconds": 32 * 60,
            "pts": 14,
            "reb": boards,
            "ast": 3,
            "fg3m": 0,
            "stl": 1,
            "blk": 1,
            "fga": 10,
        })
    glass_cap = market_cap(glass, "reb")
    if not glass_cap or glass_cap["cap"] is None:
        raise SystemExit("steady rebound profile should still publish a soft cap")
    glass_missed = _missed_gates(
        "reb",
        glass_cap,
        9.5,
        9.5,
        False,
        glass,
    )
    if not any("juiced vs soft cap" in bit or "above cap" in bit for bit in glass_missed):
        raise SystemExit(f"juiced posted rebound should miss soft-cap gate, got {glass_missed}")
    # Blowout script: toss-up spread, L8 form cliff, dog minutes prop blocked.
    weak_hist = {
        "dogstar": [
            {
                "game_id": f"dog{index}",
                "slate_date": f"2026-11-{index + 1:02d}",
                "seconds": 34 * 60,
                "team_id": "cle",
                "team": "CLE",
                "home_id": "cle" if index % 2 == 0 else "mia",
                "away_id": "mia" if index % 2 == 0 else "cle",
                "home_score": 100 if index % 2 == 0 else 118,
                "away_score": 118 if index % 2 == 0 else 100,
                "pts": 22,
                "reb": 5,
                "ast": 4,
                "fg3m": 2,
                "fg3a": 6,
                "stl": 1,
                "blk": 0,
                "fga": 16,
                "opp_id": "mia",
                "opponent": "MIA",
            }
            for index in range(8)
        ],
        "alpha": [
            {
                "game_id": f"alpha{index}",
                "slate_date": f"2026-11-{index + 1:02d}",
                "seconds": 34 * 60,
                "team_id": "mia",
                "team": "MIA",
                "home_id": "mia" if index % 2 == 0 else "oth",
                "away_id": "oth" if index % 2 == 0 else "mia",
                "home_score": 120 if index % 2 == 0 else 95,
                "away_score": 95 if index % 2 == 0 else 120,
                "pts": 36 if index >= 6 else 30,
                "reb": 10,
                "ast": 5,
                "fg3m": 1,
                "fg3a": 3,
                "stl": 1,
                "blk": 1,
                "fga": 20,
                "opp_id": "cle" if index >= 6 else "oth",
                "opponent": "CLE" if index >= 6 else "OTH",
            }
            for index in range(8)
        ],
    }
    # Alpha last played Nov 5 so Dec 10 slate is a long rest into the toss-up.
    weak_hist["alpha"][-1]["slate_date"] = "2026-11-05"
    weak_hist["alpha"][-2]["slate_date"] = "2026-11-04"
    weak_hist["alpha"][-1]["opp_id"] = "cle"
    weak_hist["alpha"][-1]["opponent"] = "CLE"
    weak_hist["alpha"][-2]["opp_id"] = "cle"
    weak_hist["alpha"][-2]["opponent"] = "CLE"
    dog_rows = weak_hist["dogstar"]
    scripted = blowout_script(
        code="pra",
        spread="MIA -2.5",
        team="CLE",
        team_id="cle",
        opp_id="mia",
        opp_abbr="MIA",
        slate="2026-12-10",
        all_history=weak_hist,
        team_record="10-13",
        opp_record="14-8",
    )
    if not scripted.get("block"):
        raise SystemExit(f"CLE@MIA-style toss-up should block dog minutes props, got {scripted}")
    if evaluate_line(
        "pra",
        27.5,
        27.5,
        dog_rows,
        spread="MIA -2.5",
        team="CLE",
        team_id="cle",
        opp_id="mia",
        opp_abbr="MIA",
        slate="2026-12-10",
        all_history=weak_hist,
        team_record="10-13",
        opp_record="14-8",
    ):
        raise SystemExit("dog PRA inside a blowout script should not star")
    # Favorite side of the same script should still be allowed to star.
    fav_rows = []
    for index in range(10):
        fav_rows.append({
            "game_id": f"fav{index}",
            "slate_date": f"2026-11-{index + 1:02d}",
            "seconds": 34 * 60,
            "team_id": "mia",
            "team": "MIA",
            "pts": 28,
            "reb": 12,
            "ast": 6,
            "fg3m": 1,
            "fg3a": 3,
            "stl": 1,
            "blk": 1,
            "fga": 18,
            "opp_id": "cle",
            "opponent": "CLE",
        })
    fav = evaluate_line(
        "pra",
        42.5,
        42.5,
        fav_rows,
        spread="MIA -2.5",
        team="MIA",
        team_id="mia",
        opp_id="cle",
        opp_abbr="CLE",
        slate="2026-12-10",
        all_history=weak_hist,
        team_record="14-8",
        opp_record="10-13",
    )
    if not fav or not fav["star"]:
        raise SystemExit("favorite PRA outside the dog fade should still be able to star")
