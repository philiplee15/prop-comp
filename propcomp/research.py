"""Nightly research card that mirrors the manual selection stack.

Order is the user's own process, cascading rather than a rigid checklist:
top producers, season vs last-five, own outs (benefit vs harm), opponent outs,
lineup-aware H2H, blowout / minute security, 65–80% floors, and stacked
qualitative edges the book has not fully priced.

The v1.10–v1.14 ChatGPT ledger adds opportunity checks on the same card:
shot volume versus conversion, three-point attempt/make frequencies, PRA
compensation, workload sensitivity, concurrent-absence splits, and H2H
collapse diagnosis. Those notes stay proposed until the Report split-half
test adopts a score or gate.

The living-model chat also asks for conditional usage displacement: a star
floor can fail when a teammate takes the night's shots. That stays a
current-season research note until both halves agree.

Veterans 35 and older are read as a separate minutes case: restricted,
controlled loads, and earlier fourth-quarter sits for health, fatigue, and
injury risk. Current-season minutes already cap the mean; the card still
has to stop treating a former star as a 36-minute closer.

Trades and debuts are a roster shock: old-team floors do not travel cleanly,
and remaining teammates can see usage move on the first night.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import date

from propcomp.ramp import detect_team_ramps, ramp_summary
from propcomp import trades

PRODUCER_CODES = (
    ("pra", "PRA"),
    ("pts", "PTS"),
    ("fg3m", "3PM"),
    ("reb", "REB"),
)
MAP_CODES = (
    ("pts", "PTS"),
    ("reb", "REB"),
    ("ast", "AST"),
    ("fg3m", "3PM"),
    ("fg3a", "3PA"),
)
FLOOR_LOW = 0.65
FLOOR_HIGH = 0.80
ROLE_MINUTES = 20.0
MIN_GAMES = 8
VETERAN_AGE = 35
YOUNGER_STAR_AGE = 32
RESTRICTED_MINUTES = 33.0
Q4_EARLY_SECONDS = 6 * 60
Q4_CLOSE_MARGIN = 12
SPIKE_PRIOR = 5
SPIKE_POINTS = 8.0
SPIKE_FLOOR = 18.0
SPIKE_GAMES = 4
STAR_POINTS = 16.0


def _mean(values):
    return statistics.mean(values) if values else 0.0


def _sd(values):
    return statistics.pstdev(values) if len(values) >= 2 else 0.0


def _minutes(row: dict) -> float:
    if row.get("min") is not None:
        return float(row["min"])
    return (row.get("seconds") or 0) / 60.0


def _stat(row: dict, code: str) -> float:
    if code == "pra":
        return (row.get("pts") or 0) + (row.get("reb") or 0) + (row.get("ast") or 0)
    if code == "pr":
        return (row.get("pts") or 0) + (row.get("reb") or 0)
    if code == "pa":
        return (row.get("pts") or 0) + (row.get("ast") or 0)
    if code == "ra":
        return (row.get("reb") or 0) + (row.get("ast") or 0)
    if code == "min":
        return _minutes(row)
    return float(row.get(code) or 0)


def _prior(rows: list[dict], slate: str, team_id: str | None = None) -> list[dict]:
    out = []
    for row in rows:
        day = row.get("slate_date") or row.get("date") or ""
        if day and day >= slate:
            continue
        if team_id and row.get("team_id") != team_id:
            continue
        if _minutes(row) <= 0:
            continue
        out.append(row)
    return out


def _games_played(hist, pid) -> set:
    return {row.get("game_id") for row in hist.get(pid, []) if _minutes(row) > 0 and row.get("game_id")}


def age_on(person: dict | None, slate: str) -> int | None:
    """Age on the slate date from birth date, falling back to the stored ESPN age."""
    person = person or {}
    raw = person.get("birth_date") or ""
    if raw and slate:
        try:
            born = date.fromisoformat(str(raw)[:10])
            day = date.fromisoformat(str(slate)[:10])
            years = day.year - born.year - ((day.month, day.day) < (born.month, born.day))
            return years
        except ValueError:
            pass
    if person.get("age") is not None:
        try:
            return int(person["age"])
        except (TypeError, ValueError):
            return None
    return None


def _q4_minutes(row: dict) -> float | None:
    if row.get("q4_seconds") is None:
        return None
    return float(row["q4_seconds"]) / 60.0


def _margin(row: dict) -> float | None:
    if row.get("margin") is not None:
        return float(row["margin"])
    home = row.get("home_score")
    away = row.get("away_score")
    team_id = row.get("team_id")
    home_id = row.get("home_id")
    if home is None or away is None or not team_id or not home_id:
        return None
    if str(team_id) == str(home_id):
        return float(home) - float(away)
    return float(away) - float(home)


def veteran_profile(rows: list[dict], person: dict | None, slate: str) -> dict:
    """Current-season load for a 35+ player. Empty when he is younger or unaged."""
    age = age_on(person, slate)
    if age is None or age < VETERAN_AGE or not rows:
        return {}
    minutes = [_minutes(row) for row in rows]
    pts = [_stat(row, "pts") for row in rows]
    min_mean = _mean(minutes)
    min_max = max(minutes) if minutes else 0.0
    short_share = sum(1 for item in minutes if item <= 30) / len(minutes)
    restricted = bool(
        min_mean <= RESTRICTED_MINUTES
        or min_max <= 34
        or short_share >= 0.40
    )
    q4_vals = [_q4_minutes(row) for row in rows]
    q4_known = [item for item in q4_vals if item is not None]
    q4_mean = _mean(q4_known) if q4_known else None
    early_n = 0
    close_early_n = 0
    close_n = 0
    finish_n = 0
    for row, q4 in zip(rows, q4_vals):
        if q4 is None:
            continue
        sat_q4 = q4 <= 0.05
        short_q4 = q4 * 60 <= Q4_EARLY_SECONDS
        if short_q4 or sat_q4:
            early_n += 1
        if row.get("q4_finish"):
            finish_n += 1
        margin = _margin(row)
        if margin is not None and abs(margin) < Q4_CLOSE_MARGIN:
            close_n += 1
            # Close-game sits are the health/fatigue case, not garbage-time rest.
            if short_q4 or sat_q4 or row.get("q4_finish") == 0:
                close_early_n += 1
    early_share = (early_n / len(q4_known)) if q4_known else None
    close_early_share = (close_early_n / close_n) if close_n else None
    sat_share = (sum(1 for item in q4_known if item <= 0.05) / len(q4_known)) if q4_known else None
    q4_early = bool(
        q4_known
        and (
            (q4_mean is not None and q4_mean <= 7.0)
            or (sat_share is not None and sat_share >= 0.25)
            or (close_early_share is not None and close_n >= 4 and close_early_share >= 0.40)
        )
    )
    pts_mean = _mean(pts)
    role_line = bool(restricted and (pts_mean < 16 or min_mean < 28))
    return {
        "age": age,
        "n": len(rows),
        "min": round(min_mean, 1),
        "min_max": round(min_max, 1),
        "pts": round(pts_mean, 1),
        "short_share": round(short_share, 3),
        "restricted": restricted,
        "role_line": role_line,
        "q4_n": len(q4_known),
        "q4": None if q4_mean is None else round(q4_mean, 1),
        "q4_early": q4_early,
        "early_share": None if early_share is None else round(early_share, 3),
        "sat_share": None if sat_share is None else round(sat_share, 3),
        "close_n": close_n,
        "close_early_share": None if close_early_share is None else round(close_early_share, 3),
        "finish_share": round(finish_n / len(q4_known), 3) if q4_known else None,
    }


def opportunity_flags(rows: list[dict], code: str = "pra", line=None, opp_id: str | None = None) -> dict:
    """Walk-forward opportunity profile from current-season games only."""
    if len(rows) < MIN_GAMES:
        return {}
    fga = [_stat(row, "fga") for row in rows]
    minutes = [_minutes(row) for row in rows]
    vals = [_stat(row, code) for row in rows]
    fgm = [_stat(row, "fgm") for row in rows]
    fga_mean = _mean(fga)
    fga5 = _mean(fga[-5:])
    min_mean = _mean(minutes)
    min5 = _mean(minutes[-5:])
    fga36 = (fga_mean * 36.0 / min_mean) if min_mean else None
    fga36_5 = (fga5 * 36.0 / min5) if min5 else None
    low_cut = 0.75 * fga_mean if fga_mean else None
    low_n = sum(1 for item in fga if low_cut is not None and item <= low_cut)
    fg_pct = (_mean(fgm) / fga_mean) if fga_mean and any(fgm) else None
    fg_pct5 = (_mean(fgm[-5:]) / fga5) if fga5 and any(fgm[-5:]) else None
    season = _mean(vals)
    l5 = vals[-5:]
    l5_mean = _mean(l5)
    trimmed = list(l5)
    if trimmed:
        trimmed.remove(max(trimmed))
    l5_ex = _mean(trimmed) if trimmed else l5_mean
    outlier = bool(l5) and (l5_mean - l5_ex) >= max(2.0, 0.12 * (season or 1.0))
    if line is not None and l5:
        outlier = outlier or (l5_mean + 1e-9 >= line and l5_ex < line)
    h2h_rows = [row for row in rows if opp_id and row.get("opp_id") == opp_id]
    last_h2h = h2h_rows[-1] if h2h_rows else None
    collapse = False
    if last_h2h and season:
        last_val = _stat(last_h2h, code)
        last_min = _minutes(last_h2h)
        last_fga = _stat(last_h2h, "fga")
        collapse = last_val <= season - max(4.0, 0.6 * _sd(vals)) and (
            last_min <= min_mean - 6 or (fga_mean and last_fga <= 0.75 * fga_mean)
        )
    return {
        "fga": round(fga_mean, 1),
        "fga5": round(fga5, 1),
        "fga_hold": round(fga5 / fga_mean, 3) if fga_mean else None,
        "fga_cv": round(_sd(fga) / fga_mean, 3) if fga_mean else None,
        "low_fga": round(low_n / len(fga), 3) if fga else None,
        "low_fga_n": low_n,
        "n": len(rows),
        "fga36": None if fga36 is None else round(fga36, 1),
        "fga36_5": None if fga36_5 is None else round(fga36_5, 1),
        "fg_pct": None if fg_pct is None else round(fg_pct, 3),
        "fg_pct5": None if fg_pct5 is None else round(fg_pct5, 3),
        "min": round(min_mean, 1),
        "min5": round(min5, 1),
        "season": round(season, 1),
        "l5": round(l5_mean, 1),
        "l5_ex_max": round(l5_ex, 1),
        "low": min(vals),
        "high": max(vals),
        "volume_slip": bool(fga_mean and fga5 <= 0.85 * fga_mean),
        "unstable": bool(fga_mean and (low_n / len(fga) >= 0.30 or (_sd(fga) / fga_mean) >= 0.35)),
        "outlier_l5": outlier,
        "h2h_collapse": collapse,
        "h2h_n": len(h2h_rows),
        "h2h_last": None if not last_h2h else {
            "date": last_h2h.get("slate_date") or last_h2h.get("date"),
            "val": _stat(last_h2h, code),
            "min": round(_minutes(last_h2h), 1),
            "fga": _stat(last_h2h, "fga"),
        },
    }


def displacement_index(hist, slate: str) -> dict:
    """Map (team, game) to teammate points using only games before the slate."""
    index = defaultdict(dict)
    for pid, rows in (hist or {}).items():
        for row in rows:
            day = row.get("slate_date") or row.get("date") or ""
            if day and day >= slate:
                continue
            if _minutes(row) <= 0:
                continue
            team_id = row.get("team_id")
            game_id = row.get("game_id")
            if team_id and game_id:
                index[(team_id, game_id)][pid] = float(row.get("pts") or 0)
    return index


def _teammate_spike(hist, mate_id: str, team_id: str, game_day: str, pts: float) -> bool:
    prior = [_stat(row, "pts") for row in _prior(hist.get(mate_id, []), game_day, team_id)]
    if len(prior) < SPIKE_PRIOR:
        return False
    mean = _mean(prior)
    return pts >= max(SPIKE_FLOOR, mean + max(SPIKE_POINTS, _sd(prior)))


def displacement_profile(
    hist,
    player_id: str,
    code: str,
    slate: str,
    team_id: str,
    index: dict | None = None,
    players: dict | None = None,
) -> dict:
    """Walk-forward star production on nights a teammate spiked."""
    own = _prior((hist or {}).get(player_id, []), slate, team_id)
    if len(own) < MIN_GAMES or not team_id:
        return {}
    index = index if index is not None else displacement_index(hist, slate)
    spike_vals = []
    other_vals = []
    partners = Counter()
    for row in own:
        game_day = row.get("slate_date") or row.get("date") or ""
        mates = index.get((team_id, row.get("game_id")), {})
        spiked = False
        for mate_id, mate_pts in mates.items():
            if mate_id == player_id:
                continue
            if _teammate_spike(hist, mate_id, team_id, game_day, mate_pts):
                spiked = True
                partners[mate_id] += 1
        value = _stat(row, code)
        if spiked:
            spike_vals.append(value)
        else:
            other_vals.append(value)
    if len(spike_vals) < SPIKE_GAMES or not other_vals:
        return {
            "displacement": False,
            "disp_n": len(spike_vals),
            "disp_other_n": len(other_vals),
        }
    spike_mean = _mean(spike_vals)
    other_mean = _mean(other_vals)
    gap = other_mean - spike_mean
    fragile = gap >= max(2.0, 0.10 * other_mean) if other_mean else False
    names = []
    for mate_id, _count in partners.most_common(3):
        names.append(((players or {}).get(mate_id) or {}).get("name") or mate_id)
    return {
        "displacement": fragile,
        "disp_n": len(spike_vals),
        "disp_other_n": len(other_vals),
        "disp_spike": round(spike_mean, 1),
        "disp_other": round(other_mean, 1),
        "disp_gap": round(gap, 1),
        "disp_mates": names,
    }


def pra_offset(rows: list[dict]) -> dict | None:
    """When scoring lands in the bottom quartile, do rebounds and assists cover?"""
    if len(rows) < MIN_GAMES:
        return None
    ranked = sorted(rows, key=lambda row: (_stat(row, "pts"), _minutes(row)))
    bottom = ranked[: max(3, len(rows) // 4)]
    cutoff = _stat(bottom[-1], "pts")
    if len(bottom) < 3:
        return None
    other_all = _mean([_stat(row, "reb") + _stat(row, "ast") for row in rows])
    other_bot = _mean([_stat(row, "reb") + _stat(row, "ast") for row in bottom])
    pra_all = _mean([_stat(row, "pra") for row in rows])
    pra_bot = _mean([_stat(row, "pra") for row in bottom])
    return {
        "n": len(bottom),
        "cutoff": cutoff,
        "other_all": round(other_all, 1),
        "other_bot": round(other_bot, 1),
        "pra_all": round(pra_all, 1),
        "pra_bot": round(pra_bot, 1),
        "compensates": other_bot >= other_all + 1.0 and pra_all and pra_bot >= 0.85 * pra_all,
        "exposed": pra_all and pra_bot < 0.75 * pra_all and other_bot <= other_all + 0.3,
    }


def three_screen(rows: list[dict]) -> dict | None:
    if len(rows) < MIN_GAMES:
        return None
    makes = [_stat(row, "fg3m") for row in rows]
    atts = [_stat(row, "fg3a") for row in rows]
    mean_make = _mean(makes)
    mean_att = _mean(atts)
    n = len(rows)
    return {
        "fg3a": round(mean_att, 2),
        "fg3m": round(mean_make, 2),
        "pct": round(mean_make / mean_att, 3) if mean_att else None,
        "zero": sum(1 for item in makes if item <= 0),
        "one_plus": sum(1 for item in makes if item >= 1),
        "two_plus": sum(1 for item in makes if item >= 2),
        "n": n,
        "low": min(makes),
        "high": max(makes),
        "l5": [int(item) for item in makes[-5:]],
        "l5_att": round(_mean(atts[-5:]), 1),
        "screen": mean_att >= 5.0 and mean_make >= 2.0,
    }


def _producer_table(hist, players, active_ids, team_id, slate) -> dict:
    table = {}
    pool = []
    for pid in active_ids:
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < MIN_GAMES:
            continue
        if _mean([_minutes(row) for row in rows]) < ROLE_MINUTES:
            continue
        pool.append((pid, rows))
    for code, label in PRODUCER_CODES:
        ranked = sorted(
            pool,
            key=lambda pair: -_mean([_stat(row, code) for row in pair[1]]),
        )[:3]
        table[code] = {
            "label": label,
            "players": [
                {
                    "id": pid,
                    "name": (players.get(pid) or {}).get("name") or pid,
                    "season": round(_mean([_stat(row, code) for row in rows]), 1),
                    "l5": round(_mean([_stat(row, code) for row in rows[-5:]]), 1),
                    "min": round(_mean([_minutes(row) for row in rows]), 1),
                    "min5": round(_mean([_minutes(row) for row in rows[-5:]]), 1),
                }
                for pid, rows in ranked
            ],
        }
    return table


def _profile(hist, pid, team_id, slate) -> dict:
    rows = _prior(hist.get(pid, []), slate, team_id)
    if not rows:
        return {}
    return {
        "pts": _mean([_stat(row, "pts") for row in rows]),
        "reb": _mean([_stat(row, "reb") for row in rows]),
        "ast": _mean([_stat(row, "ast") for row in rows]),
        "fg3a": _mean([_stat(row, "fg3a") for row in rows]),
        "blk": _mean([_stat(row, "blk") for row in rows]),
        "min": _mean([_minutes(row) for row in rows]),
        "n": len(rows),
    }


def _own_out_notes(hist, players, outs, active_ids, team_id, slate) -> list[dict]:
    notes = []
    for item in outs:
        pid = item.get("id")
        prof = _profile(hist, pid, team_id, slate) if pid else {}
        name = item.get("name") or (players.get(pid) or {}).get("name") or pid
        benefit = []
        harm = []
        if (prof.get("pts") or item.get("pts") or 0) >= 14:
            benefit.append("usage and shot volume can concentrate on the remaining cores")
            harm.append("the leftover star may see extra doubles and a harder shot diet")
        if (prof.get("ast") or 0) >= 5:
            benefit.append("secondary ballhandlers can inherit creation")
            harm.append("spot-up scorers can lose assisted looks")
        if (prof.get("reb") or 0) >= 8 or (prof.get("blk") or 0) >= 1.2:
            benefit.append("remaining bigs can pick up boards and rim attempts")
            harm.append("a leaned-out frontcourt can lose interior protection and second-chance looks")
        if (prof.get("fg3a") or 0) >= 6:
            benefit.append("perimeter volume can shift to the next shooter")
        if (prof.get("min") or item.get("min") or 0) >= 30:
            harm.append("the remaining rotation can get overworked if the bench is thin")
        if not benefit and not harm:
            benefit.append("minutes open up; check whether the replacement role is real")
        notes.append({
            "id": pid,
            "name": name,
            "pts": item.get("pts"),
            "benefit": benefit[:3],
            "harm": harm[:3],
        })
    return notes


def _opp_out_notes(hist, players, outs, team_id, slate) -> list[dict]:
    notes = []
    for item in outs:
        pid = item.get("id")
        prof = _profile(hist, pid, team_id, slate) if pid else {}
        name = item.get("name") or pid
        up, down = [], []
        if (prof.get("pts") or item.get("pts") or 0) >= 14:
            up.append("opposing scoring gravity is gone — more clean looks")
        if (prof.get("reb") or 0) >= 8 or (prof.get("blk") or 0) >= 1.2:
            up.append("interior scoring and rebounding get easier")
        else:
            down.append("if the remaining defense is still stout by position, outs alone are not a green light")
        if (prof.get("ast") or 0) >= 6:
            up.append("their half-court creation is thinner, which can slow the game or open transition")
        notes.append({
            "id": pid,
            "name": name,
            "pts": item.get("pts"),
            "up": up[:3],
            "down": down[:2],
        })
    return notes


def _h2h_notes(hist, players, team_id, opp_id, active_ids, slate) -> dict:
    meetings = {}
    for pid, rows in hist.items():
        for row in _prior(rows, slate, team_id):
            faced = row.get("opp_id")
            if not faced:
                home, away = row.get("home_id"), row.get("away_id")
                if home and away:
                    faced = away if row.get("team_id") == home else home
            if faced != opp_id:
                continue
            gid = row.get("game_id")
            meetings.setdefault(gid, {"date": row.get("slate_date") or row.get("date"), "box": {}})
            meetings[gid]["box"][pid] = row
    ordered = sorted(meetings.items(), key=lambda pair: pair[1]["date"] or "")
    if not ordered:
        return {"n": 0, "notes": ["No prior meeting this season."], "games": []}

    season_rank = []
    for pid in active_ids:
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < MIN_GAMES:
            continue
        season_rank.append((
            _mean([_stat(row, "pra") for row in rows]),
            pid,
            _mean([_stat(row, "pts") for row in rows]),
        ))
    season_rank.sort(reverse=True)
    top3 = [pid for _, pid, _ in season_rank[:3]]
    season_avg = {
        pid: {
            "pra": avg,
            "pts": pts,
        }
        for avg, pid, pts in season_rank
    }

    games = []
    notes = []
    for gid, payload in ordered[-3:]:
        box = payload["box"]
        leaders = sorted(
            (
                (_stat(row, "pra"), pid, _stat(row, "pts"), _minutes(row))
                for pid, row in box.items()
                if _minutes(row) >= 16
            ),
            reverse=True,
        )
        lead = leaders[0] if leaders else None
        lead_name = (players.get(lead[1]) or {}).get("name") if lead else None
        usual = lead and lead[1] in top3
        cleared = []
        cooled = []
        for pid in top3:
            row = box.get(pid)
            avg = (season_avg.get(pid) or {}).get("pra")
            if not row or avg is None:
                continue
            pra = _stat(row, "pra")
            name = (players.get(pid) or {}).get("name") or pid
            if pra + 0.05 >= avg:
                cleared.append(name)
            else:
                why = [f"{name} {pra:.0f} vs {avg:.1f}"]
                minutes = _minutes(row)
                season_min = _mean([_minutes(item) for item in _prior(hist.get(pid, []), slate, team_id)])
                fga = _stat(row, "fga")
                season_fga = _mean([_stat(item, "fga") for item in _prior(hist.get(pid, []), slate, team_id)])
                if season_min and minutes <= season_min - 6:
                    why.append(f"{minutes:.0f} min vs {season_min:.1f}")
                if season_fga and fga <= 0.75 * season_fga:
                    why.append(f"{fga:.0f} FGA vs {season_fga:.1f}")
                cooled.append(" · ".join(why))
        inverse = None
        if leaders and top3:
            hot = [item for item in leaders[:3] if item[1] in top3 and season_avg.get(item[1]) and item[0] >= season_avg[item[1]]["pra"] + 4]
            cold = [pid for pid in top3 if box.get(pid) and season_avg.get(pid) and _stat(box[pid], "pra") <= season_avg[pid]["pra"] - 4]
            if hot and cold:
                inverse = (
                    f"{(players.get(hot[0][1]) or {}).get('name')} carried "
                    f"while {', '.join((players.get(pid) or {}).get('name') or pid for pid in cold)} cooled off"
                )
        outlier = bool(lead and not usual)
        game_note = {
            "date": payload["date"],
            "leader": lead_name,
            "leader_pra": round(lead[0], 1) if lead else None,
            "usual_top3": usual,
            "cleared": cleared,
            "cooled": cooled,
            "inverse": inverse,
            "outlier": outlier,
        }
        games.append(game_note)
        if outlier:
            notes.append(
                f"{payload['date']}: {lead_name} led PRA ({lead[0]:.0f}) outside tonight's usual top 3 — "
                "treat as a possible one-off unless the same vacancy/script is back."
            )
        elif cleared and len(cleared) == len([pid for pid in top3 if pid in box]):
            notes.append(f"{payload['date']}: usual top producers all cleared their PRA averages.")
        elif inverse:
            notes.append(f"{payload['date']}: {inverse}.")
        if cooled:
            notes.append(
                f"{payload['date']}: {', '.join(cooled)}. "
                "A collapse needs minutes, attempts, and script before it counts as a matchup fade."
            )
    last_gid, last_payload = ordered[-1]
    last_box = last_payload["box"]
    for pid in active_ids:
        if pid in top3:
            continue
        row = last_box.get(pid)
        rows = _prior(hist.get(pid, []), slate, team_id)
        if not row or len(rows) < MIN_GAMES:
            continue
        season_pra = _mean([_stat(item, "pra") for item in rows])
        season_min = _mean([_minutes(item) for item in rows])
        pra = _stat(row, "pra")
        minutes = _minutes(row)
        if season_pra and pra <= season_pra - 6 and season_min and minutes <= season_min - 6:
            name = (players.get(pid) or {}).get("name") or pid
            notes.append(
                f"{last_payload['date']}: {name} {pra:.0f} PRA vs {season_pra:.1f} in {minutes:.0f} min "
                f"vs {season_min:.1f}. Read the minutes cut before treating this as a matchup fade."
            )
            break
    if not notes:
        notes.append("Prior meetings exist; read them with tonight's lineup, not as a carbon copy.")
    notes.append("Current-season H2H only. Small samples shrink; H2H is context, not a lock.")
    return {"n": len(ordered), "notes": notes[:6], "games": games}


def _blowout_notes(script, team, last_margin, rematch_margin) -> dict:
    spread = script.get("spread")
    fav = script.get("fav")
    risk = script.get("risk") or "low"
    notes = []
    if spread is not None and fav:
        notes.append(f"{fav} {spread:g}: {script.get('label') or 'script'} · blowout risk {risk}.")
    if last_margin is not None and abs(last_margin) >= 15:
        notes.append(
            f"{team} last margin {last_margin:+.0f}. Check whether a short night was garbage time or a real role cut."
        )
    if rematch_margin is not None and abs(rematch_margin) >= 12:
        notes.append(
            f"Last meeting vs this opponent finished {rematch_margin:+.0f}. Same mismatch can clip minutes again."
        )
    if not notes:
        notes.append("No loud blowout flag from spread or recent margins. Still confirm starters are locked.")
    return {"risk": risk, "notes": notes}


def _floors(hist, players, active_ids, team_id, slate, legs) -> list[dict]:
    """Season vs L5 floors whose historical clear sits in the 65–80% band."""
    by_player = {}
    for leg in legs or []:
        if leg.get("team") and leg.get("code") in {"pts", "reb", "ast", "pra", "fg3m"}:
            by_player.setdefault(leg["id"], []).append(leg)
    out = []
    for pid in active_ids:
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < MIN_GAMES:
            continue
        if _mean([_minutes(row) for row in rows]) < ROLE_MINUTES:
            continue
        name = (players.get(pid) or {}).get("name") or pid
        for code, label in (("pts", "PTS"), ("pra", "PRA"), ("reb", "REB"), ("ast", "AST"), ("fg3m", "3PM")):
            vals = [_stat(row, code) for row in rows]
            l5 = _mean(vals[-5:])
            season = _mean(vals)
            # Walk integer floors near the 70–80% clear band.
            target = None
            for floor in range(int(max(vals) + 1), 0, -1):
                clear = sum(value >= floor for value in vals) / len(vals)
                if FLOOR_LOW <= clear <= FLOOR_HIGH + 0.05:
                    target = (floor, clear)
                    break
            if not target:
                continue
            floor, clear = target
            if l5 + 0.4 < season * 0.85 and l5 < floor:
                continue
            posted = None
            for leg in by_player.get(pid, []):
                if leg.get("code") == code and leg.get("line") is not None:
                    posted = leg["line"]
                    break
            out.append({
                "id": pid,
                "name": name,
                "code": code,
                "label": label,
                "floor": floor,
                "clear": round(clear, 3),
                "season": round(season, 1),
                "l5": round(l5, 1),
                "line": posted,
            })
    out.sort(key=lambda item: (-item["clear"], -item["season"], item["name"]))
    return out[:8]


def _role_pool(hist, players, active_ids, team_id, slate):
    pool = []
    for pid in active_ids:
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < MIN_GAMES:
            continue
        if _mean([_minutes(row) for row in rows]) < ROLE_MINUTES:
            continue
        pool.append((pid, rows, (players.get(pid) or {}).get("name") or pid))
    return pool


def _opportunity_notes(hist, players, active_ids, team_id, slate) -> list[dict]:
    notes = []
    for pid, rows, name in _role_pool(hist, players, active_ids, team_id, slate):
        flags = opportunity_flags(rows, "pts")
        if not flags:
            continue
        bits = []
        if flags.get("volume_slip"):
            bits.append(
                f"last-five shots {flags['fga5']} vs season {flags['fga']} "
                f"({flags['fga36_5']} vs {flags['fga36']} FGA/36)"
            )
        if flags.get("unstable"):
            bits.append(
                f"{flags['low_fga_n']}/{flags['n']} games at or under 75% of his shot volume"
            )
        if flags.get("fg_pct") is not None and flags.get("fg_pct5") is not None:
            vol_up = flags["fga5"] >= flags["fga"] + 1.0
            conv_down = flags["fg_pct5"] <= flags["fg_pct"] - 0.04
            conv_up = flags["fg_pct5"] >= flags["fg_pct"] + 0.04
            vol_flat = abs(flags["fga5"] - flags["fga"]) < 1.0
            if vol_up and conv_down:
                bits.append("recent scoring is attempt-driven; efficiency is down")
            elif vol_flat and conv_up and not flags.get("volume_slip"):
                bits.append("recent scoring is conversion-driven; attempts did not rise")
            elif flags.get("volume_slip") and flags["fg_pct5"] + 0.02 >= flags["fg_pct"]:
                bits.append("the dip is volume, not a sudden shooting collapse")
        if not bits:
            continue
        notes.append({
            "id": pid,
            "name": name,
            "note": f"{name}: {'; '.join(bits)}. Season range {flags['low']:.0f}–{flags['high']:.0f} PTS.",
            "flags": flags,
        })
    notes.sort(key=lambda item: (not item["flags"].get("volume_slip"), not item["flags"].get("unstable"), item["name"]))
    return notes[:6]


def _three_notes(hist, players, active_ids, team_id, slate) -> list[dict]:
    notes = []
    for pid, rows, name in _role_pool(hist, players, active_ids, team_id, slate):
        screen = three_screen(rows)
        if not screen or not screen["screen"]:
            continue
        notes.append({
            "id": pid,
            "name": name,
            **screen,
            "note": (
                f"{name}: {screen['fg3m']:.2f} threes on {screen['fg3a']:.1f} attempts "
                f"({screen['two_plus']}/{screen['n']} at 2+, {screen['zero']} zero-make games, "
                f"range {screen['low']:.0f}–{screen['high']:.0f}, L5 makes {', '.join(str(item) for item in screen['l5'])})."
            ),
        })
    notes.sort(key=lambda item: (-item["two_plus"] / item["n"], -item["fg3a"], item["name"]))
    return notes[:6]


def _pra_notes(hist, players, active_ids, team_id, slate) -> list[dict]:
    notes = []
    for pid, rows, name in _role_pool(hist, players, active_ids, team_id, slate):
        offset = pra_offset(rows)
        if not offset:
            continue
        if offset["compensates"]:
            text = (
                f"{name}: in the {offset['n']} lowest-scoring games, boards+assists rose to "
                f"{offset['other_bot']} from {offset['other_all']} and PRA held at {offset['pra_bot']} vs {offset['pra_all']}."
            )
        elif offset["exposed"]:
            text = (
                f"{name}: scoring slumps did not get a rebound/assist offset "
                f"(PRA {offset['pra_bot']} vs {offset['pra_all']} season)."
            )
        else:
            continue
        notes.append({"id": pid, "name": name, "note": text, **offset})
    notes.sort(key=lambda item: (not item.get("exposed"), not item.get("compensates"), item["name"]))
    return notes[:5]


def _workload_notes(hist, players, active_ids, team_id, slate) -> list[dict]:
    notes = []
    for pid, rows, name in _role_pool(hist, players, active_ids, team_id, slate):
        flags = opportunity_flags(rows, "pra")
        if not flags or not flags.get("outlier_l5"):
            continue
        notes.append({
            "id": pid,
            "name": name,
            "note": (
                f"{name}: last-five PRA {flags['l5']} drops to {flags['l5_ex_max']} without the biggest game. "
                f"Season {flags['season']} (range {flags['low']:.0f}–{flags['high']:.0f})."
            ),
            **flags,
        })
    return notes[:5]


def _younger_stars(hist, players, active_ids, team_id, slate) -> list[dict]:
    stars = []
    for pid in active_ids:
        person = players.get(pid) or {}
        age = age_on(person, slate)
        if age is None or age >= YOUNGER_STAR_AGE:
            continue
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < 6:
            continue
        minutes = _mean([_minutes(row) for row in rows])
        pts = _mean([_stat(row, "pts") for row in rows])
        if minutes < 28 or pts < 16:
            continue
        q4_vals = [_q4_minutes(row) for row in rows]
        q4_known = [item for item in q4_vals if item is not None]
        stars.append({
            "id": pid,
            "name": person.get("name") or pid,
            "age": age,
            "min": round(minutes, 1),
            "q4": round(_mean(q4_known), 1) if q4_known else None,
        })
    stars.sort(key=lambda item: -item["min"])
    return stars


def _trade_notes(hist, players, meta, team_id, slate, abbr) -> list[dict]:
    """Debuts, thin new-team samples, and stars who just left the roster."""
    notes = []
    abbr = abbr or {}
    for item in meta.get("arrivals") or []:
        pid = item.get("id")
        person = players.get(pid) or {}
        info = trades.context(hist.get(pid, []), slate, team_id, trades.SHINE_SAMPLE)
        from_abbr = abbr.get(info.get("from_team") or item.get("from") or "", info.get("from_team") or "")
        prior = trades.display_rows(hist.get(pid, []), slate, team_id, trades.SHINE_SAMPLE)
        pts = round(_mean([_stat(row, "pts") for row in prior]), 1) if prior else item.get("pts")
        mins = round(_mean([_minutes(row) for row in prior]), 1) if prior else None
        if info.get("debut"):
            lead = f"{item.get('name') or person.get('name')} debuts from {from_abbr}"
            body = (
                f"Previous-team sample {pts} PTS"
                + (f" in {mins} min" if mins is not None else "")
                + f" over {info.get('prior_n') or len(prior)} games. "
                "Treat that as context, not a new-team floor. Debut minutes and usage can move."
            )
        else:
            lead = f"{item.get('name') or person.get('name')} has {info.get('n_new')} games on this team"
            body = (
                f"Still short of a trusted new-team sample. Previous club {from_abbr} was {pts} PTS. "
                "Keep him off parlays until the new role settles."
            )
        notes.append({
            "id": pid,
            "name": item.get("name") or person.get("name") or pid,
            "note": f"{lead}: {body}",
            "debut": bool(info.get("debut")),
            "n_new": info.get("n_new"),
        })
    for item in meta.get("departed") or []:
        to_abbr = abbr.get(item.get("to") or "", item.get("to") or "")
        notes.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "note": (
                f"{item.get('name')} left for {to_abbr} after {item.get('pts')} PTS a night. "
                "Remaining usage can move, especially on the first game without him. "
                "Do not auto-boost a teammate until a with/without split shows the absorb."
            ),
            "departed": True,
        })
    return notes[:8]


def _displacement_notes(hist, players, active_ids, team_id, slate, index) -> list[dict]:
    notes = []
    for pid, rows, name in _role_pool(hist, players, active_ids, team_id, slate):
        pts_mean = _mean([_stat(row, "pts") for row in rows])
        if pts_mean < STAR_POINTS:
            continue
        profile = displacement_profile(hist, pid, "pts", slate, team_id, index, players)
        if not profile.get("displacement"):
            continue
        mates = ", ".join(profile.get("disp_mates") or []) or "a teammate"
        notes.append({
            "id": pid,
            "name": name,
            "note": (
                f"{name}: {profile['disp_spike']} PTS on {profile['disp_n']} nights a teammate spiked, "
                f"against {profile['disp_other']} otherwise. Watch {mates}. "
                "A season average can hide that floor. Proposed until split-half."
            ),
            "flags": profile,
        })
    notes.sort(key=lambda item: (-(item["flags"].get("disp_gap") or 0), item["name"]))
    return notes[:4]


def _veteran_notes(hist, players, active_ids, team_id, slate) -> list[dict]:
    """Restricted veteran loads and earlier Q4 sits versus younger stars."""
    notes = []
    younger = _younger_stars(hist, players, active_ids, team_id, slate)
    younger_q4 = [item["q4"] for item in younger if item.get("q4") is not None]
    younger_mean = _mean(younger_q4) if younger_q4 else None
    for pid in active_ids:
        person = players.get(pid) or {}
        rows = _prior(hist.get(pid, []), slate, team_id)
        if len(rows) < 2:
            continue
        profile = veteran_profile(rows, person, slate)
        if not profile:
            continue
        name = person.get("name") or pid
        bits = [
            f"age {profile['age']}, {profile['min']} min (max {profile['min_max']}) and {profile['pts']} PTS"
        ]
        if profile["restricted"]:
            bits.append("minutes are capped and controlled")
        if profile["role_line"]:
            bits.append("treat the current line as an alternative role, not a prime-star workload")
        elif profile["restricted"]:
            bits.append("scoring can still be star-level, but the night is a shorter shift")
        if profile.get("q4") is not None:
            bits.append(
                f"Q4 {profile['q4']} min, finished {int(round((profile.get('finish_share') or 0) * profile['q4_n']))}/{profile['q4_n']}"
            )
        if younger_mean is not None and profile.get("q4") is not None and profile["q4"] + 1.0 < younger_mean:
            names = ", ".join(item["name"] for item in younger[:2])
            bits.append(
                f"younger stars ({names}) average {younger_mean:.1f} Q4 min; he is pulled earlier"
            )
        if profile.get("close_early_share") is not None and profile["close_n"] >= 3:
            bits.append(
                f"in {profile['close_n']} close games he sat most of Q4 or left early "
                f"{profile['close_early_share']:.0%} of the time"
            )
        if not (profile["restricted"] or profile["q4_early"] or (
            younger_mean is not None and profile.get("q4") is not None and profile["q4"] + 1.0 < younger_mean
        )):
            continue
        notes.append({
            "id": pid,
            "name": name,
            "note": f"{name}: {'; '.join(bits)}. Health, fatigue, and leftover energy come before a late counting-stat chase.",
            **profile,
        })
    notes.sort(key=lambda item: (not item.get("role_line"), not item.get("q4_early"), item["name"]))
    return notes[:6]


def _absence_splits(hist, players, outs, active_ids, team_id, slate) -> list[dict]:
    """With/without splits, then a second split that holds other current outs constant."""
    notes = []
    notable = [
        item for item in outs
        if item.get("id") and ((item.get("pts") or 0) >= 12 or (item.get("min") or 0) >= 26)
    ]
    pool = _role_pool(hist, players, active_ids, team_id, slate)
    pool.sort(key=lambda item: -_mean([_stat(row, "pts") for row in item[1]]))
    for missing in notable[:3]:
        mate_games = _games_played(hist, missing["id"])
        other_ids = [item["id"] for item in notable if item.get("id") and item["id"] != missing["id"]]
        other_played = {pid: _games_played(hist, pid) for pid in other_ids}
        for pid, rows, name in pool[:4]:
            without = [row for row in rows if row.get("game_id") not in mate_games]
            with_him = [row for row in rows if row.get("game_id") in mate_games]
            if len(without) < 2 or len(with_him) < 3:
                continue
            pts_wo = _mean([_stat(row, "pts") for row in without])
            pts_w = _mean([_stat(row, "pts") for row in with_him])
            fga_wo = _mean([_stat(row, "fga") for row in without])
            fga_w = _mean([_stat(row, "fga") for row in with_him])
            text = (
                f"{name} without {missing['name']}: {pts_wo:.1f} PTS / {fga_wo:.1f} FGA in {len(without)}g; "
                f"with him {pts_w:.1f} / {fga_w:.1f} in {len(with_him)}g."
            )
            concurrent = None
            if other_ids:
                held_wo = [
                    row for row in without
                    if all(row.get("game_id") not in other_played[oid] for oid in other_ids)
                ]
                held_w = [
                    row for row in with_him
                    if all(row.get("game_id") not in other_played[oid] for oid in other_ids)
                ]
                if len(held_wo) >= 2 and len(held_w) >= 2:
                    concurrent = {
                        "without": round(_mean([_stat(row, "pts") for row in held_wo]), 1),
                        "with": round(_mean([_stat(row, "pts") for row in held_w]), 1),
                        "n_without": len(held_wo),
                        "n_with": len(held_w),
                    }
                    held_names = ", ".join(
                        (players.get(oid) or {}).get("name") or oid for oid in other_ids[:2]
                    )
                    text += (
                        f" Holding {held_names} also out: {concurrent['without']} vs {concurrent['with']} PTS "
                        f"({concurrent['n_without']}g / {concurrent['n_with']}g)."
                    )
            if abs(pts_wo - pts_w) < 2.0 and not concurrent:
                continue
            notes.append({
                "id": pid,
                "name": name,
                "missing": missing["name"],
                "n_without": len(without),
                "without": round(pts_wo, 1),
                "with": round(pts_w, 1),
                "concurrent": concurrent,
                "note": text + " A teammate absence is not an automatic role bump.",
            })
    return notes[:6]


def _stacked_edges(ramps, own_outs, opp_outs, script, producers, floors) -> list[str]:
    edges = []
    if ramps:
        early = [item for item in ramps if item.get("early")]
        if early:
            edges.append(
                "Early ramp: "
                + "; ".join(ramp_summary(item) for item in early[:3])
            )
    if own_outs:
        edges.append(
            "Own outs: " + ", ".join(item["name"] for item in own_outs[:4])
            + " — vacancy only counts if the remaining core actually absorbs it."
        )
    if opp_outs:
        edges.append(
            "Opp outs: " + ", ".join(item["name"] for item in opp_outs[:4])
            + ". Cross-check positional defense before treating this as a soft night."
        )
    if (script or {}).get("risk") == "low":
        edges.append("Competitive script: minutes more likely to hold through the fourth.")
    if floors:
        stacked = [item for item in floors if item["l5"] >= item["floor"] and item["season"] >= item["floor"]]
        if len(stacked) >= 2:
            edges.append(
                f"{len(stacked)} floors sit under both season and last-five averages in the 65–80% clear band."
            )
    pra = ((producers or {}).get("away") or {}).get("pra", {}).get("players") or []
    if pra:
        edges.append(
            "Start with top PRA / PTS / 3PM / REB producers, then check whether the opportunity behind the average is still there."
        )
    edges.append("Two independent supports, then the most dangerous failure. Schedule alone is not a fatigue penalty.")
    return edges[:7]


def coverage_rows(hist, players, active_ids, team, opp, team_id, slate, legs) -> list[dict]:
    """One row per rotation player with PTS / REB / AST / 3PM / 3PA visible together."""
    pegs_by = {}
    for leg in legs or []:
        pegs_by[(leg["id"], leg["code"])] = leg
    rows = []
    for pid in active_ids:
        own = _prior(hist.get(pid, []), slate, team_id)
        if len(own) < MIN_GAMES:
            # Debut / thin new-team sample: keep the previous-club row visible as context.
            info = trades.context(hist.get(pid, []), slate, team_id, trades.SHINE_SAMPLE)
            if not info.get("thin"):
                continue
            own = trades.display_rows(hist.get(pid, []), slate, team_id, trades.SHINE_SAMPLE)
            if len(own) < MIN_GAMES:
                continue
        minutes = _mean([_minutes(row) for row in own])
        if minutes < ROLE_MINUTES:
            continue
        stats = {}
        for code, label in MAP_CODES:
            vals = [_stat(row, code) for row in own]
            season = _mean(vals)
            l5 = _mean(vals[-5:])
            leg = pegs_by.get((pid, code))
            line = leg.get("line") if leg else None
            clear = None
            if line is not None:
                clear = sum(value > line for value in vals) / len(vals)
            elif code != "fg3a":
                floor = max(1, int(round(season)))
                clear = sum(value >= floor for value in vals) / len(vals)
            stats[code] = {
                "label": label,
                "season": round(season, 1),
                "l5": round(l5, 1),
                "line": line,
                "clear": None if clear is None else round(clear, 3),
                "vals": vals[-10:],
            }
        rows.append({
            "id": pid,
            "name": (players.get(pid) or {}).get("name") or pid,
            "team": team,
            "opp": opp,
            "min": round(minutes, 1),
            "stats": stats,
        })
    rows.sort(key=lambda item: -item["stats"]["pts"]["season"])
    return rows


def game_research(
    *,
    hist,
    players,
    game,
    abbr,
    team_meta,
    script,
    legs,
) -> dict:
    slate = game["slate_date"]
    teams = {}
    all_ramps = []
    all_floors = []
    coverage = []
    disp_index = displacement_index(hist, slate)
    for team_id in (game["away_id"], game["home_id"]):
        opp_id = game["home_id"] if team_id == game["away_id"] else game["away_id"]
        meta = team_meta[team_id]
        team = abbr.get(team_id, "")
        opp = abbr.get(opp_id, "")
        active = set(meta.get("active") or [])
        outs = meta.get("outs") or []
        opp_outs = team_meta[opp_id].get("outs") or []
        missing = [
            {"id": item.get("id"), "name": item.get("name"), "team_id": team_id, "pts": item.get("pts"), "min": item.get("min")}
            for item in outs
            if (item.get("pts") or 0) >= 12 or (item.get("min") or 0) >= 26
        ]
        ramps = detect_team_ramps(hist, players, team_id, missing, slate, active)
        producers = _producer_table(hist, players, active, team_id, slate)
        own_notes = _own_out_notes(hist, players, outs, active, team_id, slate)
        opp_notes = _opp_out_notes(hist, players, opp_outs, opp_id, slate)
        h2h = _h2h_notes(hist, players, team_id, opp_id, active, slate)
        blowout = _blowout_notes(script, team, meta.get("last_margin"), meta.get("rematch_margin"))
        team_legs = [leg for leg in (legs or []) if leg.get("team") == team]
        floors = _floors(hist, players, active, team_id, slate, team_legs)
        cover = coverage_rows(hist, players, active, team, opp, team_id, slate, team_legs)
        opportunity = _opportunity_notes(hist, players, active, team_id, slate)
        threes = _three_notes(hist, players, active, team_id, slate)
        pra_offset_notes = _pra_notes(hist, players, active, team_id, slate)
        workload = _workload_notes(hist, players, active, team_id, slate)
        absences = _absence_splits(hist, players, outs, active, team_id, slate)
        veterans = _veteran_notes(hist, players, active, team_id, slate)
        trade_notes = _trade_notes(hist, players, meta, team_id, slate, abbr)
        displacement = _displacement_notes(hist, players, active, team_id, slate, disp_index)
        teams[team] = {
            "opp": opp,
            "producers": producers,
            "outs": own_notes,
            "opp_outs": opp_notes,
            "h2h": h2h,
            "blowout": blowout,
            "floors": floors,
            "ramps": ramps,
            "opportunity": opportunity,
            "threes": threes,
            "pra_offset": pra_offset_notes,
            "workload": workload,
            "absences": absences,
            "veterans": veterans,
            "trades": trade_notes,
            "displacement": displacement,
        }
        all_ramps.extend(ramps)
        all_floors.extend(floors)
        coverage.extend(cover)
    edges = _stacked_edges(
        all_ramps,
        [item for team in teams.values() for item in team["outs"]],
        [item for team in teams.values() for item in team["opp_outs"]],
        script,
        {"away": teams.get(abbr.get(game["away_id"], ""), {})},
        all_floors,
    )
    veteran_roles = [
        item["name"]
        for team in teams.values()
        for item in team.get("veterans") or []
        if item.get("restricted") or item.get("q4_early")
    ]
    if veteran_roles:
        edges.append(
            "Veteran minutes: "
            + ", ".join(veteran_roles[:4])
            + " — use the current capped load and earlier fourth-quarter sits, not a prime-star close."
        )
        edges = edges[:7]
    trade_names = [
        item["name"]
        for team in teams.values()
        for item in team.get("trades") or []
        if item.get("name")
    ]
    if trade_names:
        edges.append(
            "Roster shock: "
            + ", ".join(trade_names[:4])
            + " — debut and first games on a new team can move minutes and counting stats. Keep thin new-team samples off parlays."
        )
        edges = edges[:8]
    disp_names = [
        item["name"]
        for team in teams.values()
        for item in team.get("displacement") or []
        if item.get("name")
    ]
    if disp_names:
        edges.append(
            "Usage displacement: "
            + ", ".join(disp_names[:4])
            + " — a teammate spike has pulled this floor down before. Treat the season average as fragile until split-half says otherwise."
        )
        edges = edges[:9]
    return {
        "teams": teams,
        "ramps": all_ramps,
        "floors": all_floors[:10],
        "edges": edges,
        "coverage": coverage,
    }
