"""Graduated ramp-up after a teammate sits for an extended stretch.

Books often lag a 1–3 game minutes and volume step-up. Flag that window —
including 3PA / 3PM — before the line fully catches up. Examples this season:
Wagner out → Desmond Bane; Ty Jerome out → Cedric Coward on threes, points,
PRA, and minutes.

This is a detector, not a Challenge promotion for fringe heaters. Role cores
can pick up a score bump; everyone who ramps shows on the nightly card.
"""

from __future__ import annotations

import statistics
from datetime import date as _date

EXTENDED_GAMES = 3
EXTENDED_DAYS = 8
STAR_MINUTES = 8.0
PLAYER_MINUTES = 16.0
MIN_SEASON = 8
MINUTE_LIFT = 2.0
MINUTE_HOLD = -1.0
STAT_LIFTS = {
    "pts": 1.4,
    "reb": 0.8,
    "ast": 0.7,
    "pra": 2.0,
    "fg3a": 0.9,
    "fg3m": 0.45,
    "fga": 1.2,
}
STAT_CODES = ("pts", "reb", "ast", "pra", "fg3a", "fg3m", "fga")


def _minutes(row: dict) -> float:
    if row.get("min") is not None:
        return float(row["min"])
    return (row.get("seconds") or 0) / 60.0


def _stat(row: dict, code: str) -> float:
    if code == "min":
        return _minutes(row)
    if code == "pra":
        return (row.get("pts") or 0) + (row.get("reb") or 0) + (row.get("ast") or 0)
    return float(row.get(code) or 0)


def _mean(values: list[float]) -> float:
    return statistics.mean(values) if values else 0.0


def _date_of(row: dict) -> str:
    return row.get("slate_date") or row.get("date") or ""


def team_calendar(hist: dict[str, list[dict]], team_id: str, slate: str) -> list[dict]:
    """Unique team games before the slate, oldest first."""
    seen: dict[str, dict] = {}
    for rows in hist.values():
        for row in rows:
            if row.get("team_id") != team_id:
                continue
            day = _date_of(row)
            if not day or day >= slate:
                continue
            gid = row.get("game_id")
            if gid and gid not in seen:
                seen[gid] = {"game_id": gid, "slate_date": day}
    return sorted(seen.values(), key=lambda item: (item["slate_date"], item["game_id"]))


def _star_minutes(hist: dict[str, list[dict]], star_id: str, game_id: str) -> float:
    for row in hist.get(star_id, []):
        if row.get("game_id") == game_id:
            return _minutes(row)
    return 0.0


def absence_window(
    hist: dict[str, list[dict]],
    star_id: str,
    team_id: str,
    slate: str,
    calendar: list[dict] | None = None,
) -> dict | None:
    """Consecutive recent team games the star missed, plus idle days into tonight."""
    calendar = calendar if calendar is not None else team_calendar(hist, team_id, slate)
    if not calendar:
        return None
    # A debut or newly traded star has not played for this club yet. Counting
    # every prior team game as an absence invents a fake 30-game ramp.
    played_here = any(
        row.get("team_id") == team_id and _minutes(row) >= STAR_MINUTES
        for row in hist.get(star_id, [])
        if _date_of(row) and _date_of(row) < slate
    )
    if not played_here:
        return None
    missed = []
    for game in reversed(calendar):
        if _star_minutes(hist, star_id, game["game_id"]) >= STAR_MINUTES:
            break
        missed.append(game)
    missed.reverse()
    last_played = None
    played_ids = set()
    for game in calendar:
        if _star_minutes(hist, star_id, game["game_id"]) >= STAR_MINUTES:
            played_ids.add(game["game_id"])
            last_played = game["slate_date"]
    days_out = None
    if last_played:
        days_out = (_date.fromisoformat(slate) - _date.fromisoformat(last_played)).days
    elif calendar:
        days_out = (_date.fromisoformat(slate) - _date.fromisoformat(calendar[0]["slate_date"])).days
    games_out = len(missed)
    extended = games_out >= EXTENDED_GAMES or (days_out is not None and days_out >= EXTENDED_DAYS)
    if not extended or games_out < 1:
        return None
    return {
        "games_out": games_out,
        "days_out": days_out or 0,
        "missed": missed,
        "missed_ids": {game["game_id"] for game in missed},
        "played_ids": played_ids,
        "started": missed[0]["slate_date"] if missed else last_played,
        "last_played": last_played,
    }


def _non_decreasing(values: list[float], slack: float = 0.6) -> bool:
    return all(values[i] + slack >= values[i - 1] for i in range(1, len(values)))


def player_ramp(
    rows: list[dict],
    absence: dict,
    team_id: str,
) -> dict | None:
    """1–3 game minutes + any-stat ramp during the teammate's absence."""
    own = [
        row for row in rows
        if row.get("team_id") == team_id and _minutes(row) > 0
    ]
    if len(own) < MIN_SEASON:
        return None
    played_ids = absence.get("played_ids") or set()
    baseline = [row for row in own if row.get("game_id") in played_ids] if played_ids else [
        row for row in own if row.get("game_id") not in absence["missed_ids"]
    ]
    if len(baseline) < 5:
        baseline = own[:-max(1, absence["games_out"])] or own
    during = [row for row in own if row.get("game_id") in absence["missed_ids"]]
    if not during:
        return None
    during.sort(key=lambda row: (_date_of(row), row.get("game_id") or ""))
    base_min = _mean([_minutes(row) for row in baseline])
    if base_min < PLAYER_MINUTES:
        return None
    base = {code: _mean([_stat(row, code) for row in baseline]) for code in STAT_CODES}

    def _window_hit(window: list[dict], graduated: bool) -> dict | None:
        mins = [_minutes(row) for row in window]
        min_mean = _mean(mins)
        minutes_up = min_mean >= base_min + MINUTE_LIFT
        minutes_held = min_mean >= base_min + MINUTE_HOLD
        if not minutes_held:
            return None
        if graduated and len(window) > 1 and minutes_up and not _non_decreasing(mins, slack=1.5):
            # Still allow a volume ramp if minutes held even when the path is noisy.
            if min_mean < base_min + 1.0:
                minutes_up = False
        lifted = []
        for code, lift in STAT_LIFTS.items():
            recent = _mean([_stat(row, code) for row in window])
            if recent >= base[code] + lift:
                lifted.append({
                    "code": code,
                    "season": round(base[code], 1),
                    "ramp": round(recent, 1),
                    "delta": round(recent - base[code], 1),
                    "path": [round(_stat(row, code), 1) for row in window],
                })
        if not lifted:
            return None
        volume_codes = {item["code"] for item in lifted}
        volume_up = bool(volume_codes & {"pts", "pra", "fg3a", "fg3m", "fga"})
        # Classic path: minutes step up and any counting stat follows.
        # Coward path: minutes hold and threes / scoring volume step up.
        if not minutes_up and not (minutes_held and volume_up and min_mean >= base_min + 0.5):
            return None
        if not minutes_up and min_mean < base_min + 0.5:
            return None
        return {
            "n": len(window),
            "minutes": {
                "season": round(base_min, 1),
                "ramp": round(min_mean, 1),
                "delta": round(min_mean - base_min, 1),
                "path": [round(minutes, 1) for minutes in mins],
            },
            "stats": lifted,
            "minutes_up": minutes_up,
        }

    best = None
    n_max = min(3, len(during))
    windows = []
    for n in range(1, n_max + 1):
        windows.append(("early", during[:n]))
        windows.append(("live", during[-n:]))
    seen = set()
    for kind, window in windows:
        key = tuple(row.get("game_id") for row in window)
        if key in seen:
            continue
        seen.add(key)
        hit = _window_hit(window, graduated=(kind == "live"))
        if not hit:
            continue
        hit["early"] = absence["games_out"] <= 4 or kind == "early" and len(during) <= 3
        hit["kind"] = kind
        score = (
            (hit["minutes"]["delta"] or 0)
            + sum(stat["delta"] for stat in hit["stats"] if stat["code"] in {"pts", "fg3a", "fg3m", "pra"})
            + (1.5 if hit["early"] else 0)
        )
        hit["score"] = score
        if best is None or score > best["score"]:
            best = hit
    if best:
        best.pop("score", None)
    return best


def detect_team_ramps(
    hist: dict[str, list[dict]],
    players: dict,
    team_id: str,
    missing: list[dict],
    slate: str,
    active_ids: set[str] | None = None,
) -> list[dict]:
    """Players on this team whose minutes and a counting stat ramped while a star sat."""
    calendar = team_calendar(hist, team_id, slate)
    flags = []
    for star in missing:
        if star.get("team_id") and star["team_id"] != team_id:
            continue
        star_id = star.get("id") or star.get("player_id")
        if not star_id:
            continue
        star_pts = star.get("pts")
        star_min = star.get("min")
        if star_pts is not None or star_min is not None:
            if (star_pts or 0) < 12 and (star_min or 0) < 26:
                continue
        window = absence_window(hist, star_id, team_id, slate, calendar)
        if not window:
            continue
        for pid, rows in hist.items():
            if pid == star_id:
                continue
            if active_ids is not None and pid not in active_ids:
                continue
            team_rows = [row for row in rows if row.get("team_id") == team_id]
            ramp = player_ramp(team_rows, window, team_id)
            if not ramp:
                continue
            name = (players.get(pid) or {}).get("name") or pid
            flags.append({
                "id": pid,
                "name": name,
                "team_id": team_id,
                "out": star.get("name") or star_id,
                "out_id": star_id,
                "games_out": window["games_out"],
                "days_out": window["days_out"],
                "n": ramp["n"],
                "early": ramp["early"],
                "minutes": ramp["minutes"],
                "stats": ramp["stats"],
                "kind": ramp.get("kind"),
                "label": f"Ramp {ramp['n']}g · {star.get('name') or 'star'} out",
                "out_pts": star.get("pts") or 0,
            })
    flags.sort(key=lambda item: (
        -int(item["early"]),
        -(item.get("out_pts") or 0),
        -(item["minutes"]["delta"] or 0),
        -sum(stat["delta"] for stat in item["stats"] if stat["code"] in {"pts", "pra", "fg3a", "fg3m"}),
        item["name"],
    ))
    # One row per player: keep the strongest star absence.
    seen = set()
    unique = []
    for item in flags:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        unique.append(item)
    return unique[:6]


def ramp_for_player(flags: list[dict], player_id: str) -> dict | None:
    return next((item for item in flags if item["id"] == player_id), None)


def ramp_summary(flag: dict) -> str:
    mins = flag.get("minutes") or {}
    path = " → ".join(str(value) for value in (mins.get("path") or []))
    bits = [f"{stat['code']} {stat['season']}→{stat['ramp']}" for stat in (flag.get("stats") or [])[:3]]
    extra = f"; {', '.join(bits)}" if bits else ""
    return (
        f"{flag['name']} minutes {mins.get('season')}→{mins.get('ramp')} "
        f"({path}) over {flag['n']} game{'s' if flag['n'] != 1 else ''} "
        f"with {flag['out']} out {flag['games_out']}g/{flag['days_out']}d{extra}."
    )


if __name__ == "__main__":
    hist = {
        "star": [
            {"game_id": f"g{i}", "team_id": "T", "slate_date": f"2026-11-{i:02d}", "seconds": 34 * 60, "pts": 22, "reb": 5, "ast": 4, "fg3a": 6, "fg3m": 2, "fga": 16}
            for i in range(1, 9)
        ],
        "wing": [
            {"game_id": f"g{i}", "team_id": "T", "slate_date": f"2026-11-{i:02d}", "seconds": 24 * 60, "pts": 11, "reb": 3, "ast": 2, "fg3a": 4, "fg3m": 1, "fga": 9}
            for i in range(1, 9)
        ]
        + [
            {"game_id": "g9", "team_id": "T", "slate_date": "2026-11-09", "seconds": 29 * 60, "pts": 16, "reb": 4, "ast": 3, "fg3a": 7, "fg3m": 3, "fga": 13},
            {"game_id": "g10", "team_id": "T", "slate_date": "2026-11-10", "seconds": 32 * 60, "pts": 18, "reb": 4, "ast": 3, "fg3a": 8, "fg3m": 3, "fga": 14},
            {"game_id": "g11", "team_id": "T", "slate_date": "2026-11-11", "seconds": 33 * 60, "pts": 19, "reb": 4, "ast": 3, "fg3a": 8, "fg3m": 4, "fga": 15},
        ],
    }
    # Star sits g9–g11 (tonight is 11-12, 3 missed games).
    flags = detect_team_ramps(
        hist,
        {"wing": {"name": "Wing"}, "star": {"name": "Star"}},
        "T",
        [{"id": "star", "name": "Star", "team_id": "T"}],
        "2026-11-12",
        {"wing"},
    )
    if not flags or flags[0]["n"] < 1:
        raise SystemExit(f"expected a ramp, got {flags}")
    codes = {stat["code"] for stat in flags[0]["stats"]}
    if "fg3a" not in codes or "pts" not in codes:
        raise SystemExit(f"ramp missed threes/points: {flags[0]}")
    print("ramp ok", flags[0]["label"], ramp_summary(flags[0]))
