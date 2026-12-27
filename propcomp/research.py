"""Nightly research card that mirrors the manual selection stack.

Order is the user's own process, cascading rather than a rigid checklist:
top producers, season vs last-five, own outs (benefit vs harm), opponent outs,
lineup-aware H2H, blowout / minute security, 65–80% floors, and stacked
qualitative edges the book has not fully priced.
"""

from __future__ import annotations

import statistics

from propcomp.ramp import detect_team_ramps, ramp_summary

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


def _mean(values):
    return statistics.mean(values) if values else 0.0


def _minutes(row: dict) -> float:
    if row.get("min") is not None:
        return float(row["min"])
    return (row.get("seconds") or 0) / 60.0


def _stat(row: dict, code: str) -> float:
    if code == "pra":
        return (row.get("pts") or 0) + (row.get("reb") or 0) + (row.get("ast") or 0)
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
                cooled.append(f"{name} {pra:.0f} vs {avg:.1f}")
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
        elif cooled:
            notes.append(f"{payload['date']}: {', '.join(cooled)}.")
    if not notes:
        notes.append("Prior meetings exist; read them with tonight's lineup, not as a carbon copy.")
    notes.append("Season-over-season lineups change. H2H is context, not a lock.")
    return {"n": len(ordered), "notes": notes[:5], "games": games}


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
        edges.append("Start with top PRA / PTS / 3PM / REB producers, then ask who is out and whether H2H still applies.")
    return edges[:6]


def coverage_rows(hist, players, active_ids, team, opp, team_id, slate, legs) -> list[dict]:
    """One row per rotation player with PTS / REB / AST / 3PM / 3PA visible together."""
    pegs_by = {}
    for leg in legs or []:
        pegs_by[(leg["id"], leg["code"])] = leg
    rows = []
    for pid in active_ids:
        own = _prior(hist.get(pid, []), slate, team_id)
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
        teams[team] = {
            "opp": opp,
            "producers": producers,
            "outs": own_notes,
            "opp_outs": opp_notes,
            "h2h": h2h,
            "blowout": blowout,
            "floors": floors,
            "ramps": ramps,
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
    return {
        "teams": teams,
        "ramps": all_ramps,
        "floors": all_floors[:10],
        "edges": edges,
        "coverage": coverage,
    }
