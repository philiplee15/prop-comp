"""Team share of points, rebounds, and assists.

Builds per-game raw totals and intra-team proportions, then measures how those
shares move with teammates, opponents, and opponent-conditioned inverse links.
Projections for upcoming games fold in who is out and who they face.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
STATS = ("pts", "reb", "ast")
CHART_STATS = ("pts", "reb", "ast", "pra")
LABELS = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "pra": "PRA"}
MIN_PAIR = 8
MIN_OPP = 3
MIN_ABSORB = 4
SIG_CORR = 0.55
SIG_Z = 1.96


def publish(conn) -> dict:
    """Compute share tables and write CSVs + shares.json. Returns the JSON payload."""
    from propcomp.db import DOCS
    from propcomp.sheet import SHEET, _write, _write_json

    teams = {row["id"]: row["abbr"] for row in conn.execute("SELECT id, abbr FROM teams")}
    names = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM players")}
    rows = _load_played(conn, teams)
    shares = _attach_shares(rows)
    links = _teammate_share_links(shares, names)
    opp = _opponent_effects(shares, names, teams)
    absorb = _absence_effects(shares, names)
    conditioned = _opponent_conditioned_inverse(shares, names, teams)
    findings = _findings(links, opp, absorb, conditioned)
    projections = _project(conn, shares, absorb, opp, names, teams)

    SHEET.mkdir(parents=True, exist_ok=True)
    _write(SHEET / "shares.csv", _share_rows(shares, names))
    _write(SHEET / "share_links.csv", _link_rows(links))
    _write(SHEET / "share_opp.csv", _opp_rows(opp))
    _write(SHEET / "share_absorb.csv", _absorb_rows(absorb))
    _write(SHEET / "share_proj.csv", _proj_rows(projections))

    payload = {
        "generated_at": datetime.now(EASTERN).isoformat(timespec="seconds"),
        "stats": list(STATS),
        "counts": {
            "player_games": len(shares),
            "links": len(links),
            "opponent_effects": len(opp),
            "absence_effects": len(absorb),
            "conditioned": len(conditioned),
            "projections": len(projections),
        },
        "findings": findings,
        "links": [
            {
                "team": item["team"],
                "a": item["a"],
                "b": item["b"],
                "stat": item["stat"],
                "stat_label": LABELS[item["stat"]],
                "games": item["games"],
                "r": item["r"],
                "read": item["read"],
            }
            for item in links[:80]
        ],
        "opponent": [
            {
                "player": item["player"],
                "team": item["team"],
                "opponent": item["opponent"],
                "stat": item["stat"],
                "stat_label": LABELS[item["stat"]],
                "games": item["games"],
                "share_vs": item["share_vs"],
                "share_else": item["share_else"],
                "delta": item["delta"],
                "z": item["z"],
                "read": item["read"],
            }
            for item in opp[:80]
        ],
        "absorb": [
            {
                "team": item["team"],
                "out": item["out"],
                "gainer": item["gainer"],
                "stat": item["stat"],
                "stat_label": LABELS[item["stat"]],
                "games_out": item["games_out"],
                "games_in": item["games_in"],
                "delta": item["delta"],
                "z": item["z"],
                "read": item["read"],
            }
            for item in absorb[:60]
        ],
        "conditioned": [
            {
                "team": item["team"],
                "opponent": item["opponent"],
                "a": item["a"],
                "b": item["b"],
                "stat": item["stat"],
                "stat_label": LABELS[item["stat"]],
                "games": item["games"],
                "r": item["r"],
                "read": item["read"],
            }
            for item in conditioned[:60]
        ],
        "projections": _proj_payload(projections),
        "charts": _chart_payload(shares, projections, names),
    }
    _write_json(DOCS / "data" / "shares.json", payload)
    print(
        f"Share tables: {len(shares)} player-games, {len(links)} links, "
        f"{len(opp)} opponent effects, {len(projections)} projections"
    )
    return payload


def _load_played(conn, teams: dict[str, str]) -> list[dict]:
    found = []
    for row in conn.execute(
        """
        SELECT pg.player_id, pg.team_id, pg.minutes, pg.seconds, pg.starter,
               pg.pts, pg.reb, pg.ast, g.id AS game_id, g.slate_date,
               g.home_id, g.away_id, g.tip_utc
        FROM player_games pg
        JOIN games g ON g.id = pg.game_id
        WHERE g.status = 'final' AND pg.seconds > 0
        ORDER BY g.slate_date, g.tip_utc, g.id, pg.team_id
        """
    ):
        item = dict(row)
        item["team"] = teams.get(item["team_id"]) or ""
        opp_id = item["away_id"] if item["team_id"] == item["home_id"] else item["home_id"]
        item["opp_id"] = opp_id
        item["opponent"] = teams.get(opp_id) or ""
        item["home"] = "home" if item["team_id"] == item["home_id"] else "away"
        found.append(item)
    return found


def _attach_shares(rows: list[dict]) -> list[dict]:
    totals: dict[tuple, dict] = defaultdict(lambda: {code: 0 for code in STATS})
    for row in rows:
        key = (row["game_id"], row["team_id"])
        for code in STATS:
            totals[key][code] += int(row.get(code) or 0)
    out = []
    for row in rows:
        item = dict(row)
        team_tot = totals[(row["game_id"], row["team_id"])]
        for code in STATS:
            raw = int(row.get(code) or 0)
            team = team_tot[code]
            item[code] = raw
            item[f"team_{code}"] = team
            item[f"share_{code}"] = (raw / team) if team else 0.0
        pra = item["pts"] + item["reb"] + item["ast"]
        team_pra = team_tot["pts"] + team_tot["reb"] + team_tot["ast"]
        item["pra"] = pra
        item["team_pra"] = team_pra
        item["share_pra"] = (pra / team_pra) if team_pra else 0.0
        out.append(item)
    return out


def _corr(left: list[float], right: list[float]) -> float | None:
    count = len(left)
    if count < MIN_PAIR:
        return None
    mean_left = statistics.mean(left)
    mean_right = statistics.mean(right)
    num = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right))
    spread_left = math.sqrt(sum((a - mean_left) ** 2 for a in left))
    spread_right = math.sqrt(sum((b - mean_right) ** 2 for b in right))
    if spread_left == 0 or spread_right == 0:
        return None
    return num / (spread_left * spread_right)


def _welch_z(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2 or len(b) < 2:
        return None
    mean_a = statistics.mean(a)
    mean_b = statistics.mean(b)
    var_a = statistics.pvariance(a)
    var_b = statistics.pvariance(b)
    denom = math.sqrt(var_a / len(a) + var_b / len(b))
    if denom == 0:
        return None
    return (mean_a - mean_b) / denom


def _teammate_share_links(shares: list[dict], names: dict[str, str]) -> list[dict]:
    by_game: dict[tuple, list] = defaultdict(list)
    for row in shares:
        by_game[(row["game_id"], row["team_id"])].append(row)

    series: dict[tuple, dict] = defaultdict(lambda: {code: [[], []] for code in STATS})
    meta: dict[tuple, dict] = {}
    for group in by_game.values():
        for i, left in enumerate(group):
            for right in group[i + 1 :]:
                key = tuple(sorted((left["player_id"], right["player_id"])))
                first, second = (left, right) if key[0] == left["player_id"] else (right, left)
                meta[key] = {"team": first["team"], "a": key[0], "b": key[1]}
                for code in STATS:
                    series[key][code][0].append(first[f"share_{code}"])
                    series[key][code][1].append(second[f"share_{code}"])

    # Prefer pairs where both players usually hold a real cut of the pie.
    share_samples: dict[tuple, list] = defaultdict(list)
    for row in shares:
        for code in STATS:
            share_samples[(row["player_id"], code)].append(row[f"share_{code}"])
    mean_share = {
        key: statistics.mean(vals) for key, vals in share_samples.items() if vals
    }

    links = []
    for key, bucket in series.items():
        info = meta[key]
        a_name = names.get(info["a"]) or info["a"]
        b_name = names.get(info["b"]) or info["b"]
        for code in STATS:
            r = _corr(*bucket[code])
            if r is None:
                continue
            if mean_share.get((info["a"], code), 0) < 0.05:
                continue
            if mean_share.get((info["b"], code), 0) < 0.05:
                continue
            games = len(bucket[code][0])
            direction = "inverse" if r < 0 else "together"
            read = (
                f"{a_name} and {b_name} move {direction} on {LABELS[code].lower()} share "
                f"across {games} shared games (r {_round(r)})."
            )
            links.append(
                {
                    "team": info["team"],
                    "a_id": info["a"],
                    "b_id": info["b"],
                    "a": a_name,
                    "b": b_name,
                    "stat": code,
                    "games": games,
                    "r": round(r, 3),
                    "read": read,
                }
            )
    links.sort(key=lambda item: (-abs(item["r"]), item["team"], item["a"], item["b"], item["stat"]))
    return links


def _opponent_effects(shares: list[dict], names: dict[str, str], teams: dict[str, str]) -> list[dict]:
    by_player: dict[str, list] = defaultdict(list)
    for row in shares:
        by_player[row["player_id"]].append(row)

    effects = []
    for player_id, games in by_player.items():
        if len(games) < MIN_OPP + 4:
            continue
        by_opp: dict[str, list] = defaultdict(list)
        for game in games:
            by_opp[game["opp_id"]].append(game)
        for opp_id, sample in by_opp.items():
            if len(sample) < MIN_OPP:
                continue
            rest = [game for game in games if game["opp_id"] != opp_id]
            if len(rest) < 4:
                continue
            name = names.get(player_id) or player_id
            team = sample[0]["team"]
            opp = teams.get(opp_id) or sample[0]["opponent"]
            for code in STATS:
                vs = [game[f"share_{code}"] for game in sample]
                else_vals = [game[f"share_{code}"] for game in rest]
                z = _welch_z(vs, else_vals)
                if z is None:
                    continue
                delta = statistics.mean(vs) - statistics.mean(else_vals)
                if abs(z) < SIG_Z and abs(delta) < 0.04:
                    continue
                verb = "rises" if delta > 0 else "falls"
                read = (
                    f"{name}'s {LABELS[code].lower()} share {verb} vs {opp}: "
                    f"{_pct(statistics.mean(vs))} vs {_pct(statistics.mean(else_vals))} else "
                    f"({len(sample)} games, z {_round(z)})."
                )
                effects.append(
                    {
                        "player_id": player_id,
                        "player": name,
                        "team": team,
                        "opp_id": opp_id,
                        "opponent": opp,
                        "stat": code,
                        "games": len(sample),
                        "share_vs": round(statistics.mean(vs), 4),
                        "share_else": round(statistics.mean(else_vals), 4),
                        "delta": round(delta, 4),
                        "z": round(z, 2),
                        "read": read,
                    }
                )
    effects.sort(key=lambda item: (-abs(item["z"]), -abs(item["delta"]), item["player"]))
    return effects


def _absence_effects(shares: list[dict], names: dict[str, str]) -> list[dict]:
    """When teammate X is out, how does Y's share change?"""
    by_game_team: dict[tuple, set] = defaultdict(set)
    players_by_team: dict[str, set] = defaultdict(set)
    for row in shares:
        by_game_team[(row["game_id"], row["team_id"])].add(row["player_id"])
        players_by_team[row["team_id"]].add(row["player_id"])

    games_by_player: dict[str, list] = defaultdict(list)
    for row in shares:
        games_by_player[row["player_id"]].append(row)

    team_dates: dict[str, list] = defaultdict(list)
    seen = set()
    for row in shares:
        key = (row["game_id"], row["team_id"])
        if key in seen:
            continue
        seen.add(key)
        team_dates[row["team_id"]].append(key)

    effects = []
    for team_id, roster in players_by_team.items():
        team_abbr = None
        for out_id in roster:
            out_games = {row["game_id"] for row in games_by_player.get(out_id, [])}
            for gainer_id in roster:
                if gainer_id == out_id:
                    continue
                gainer_games = games_by_player.get(gainer_id) or []
                if len(gainer_games) < MIN_ABSORB + 2:
                    continue
                when_out = []
                when_in = []
                for game in gainer_games:
                    if game["team_id"] != team_id:
                        continue
                    team_abbr = game["team"]
                    if game["game_id"] in out_games:
                        when_in.append(game)
                    else:
                        # Teammate missed this team game (gainer played, out did not)
                        teammates = by_game_team.get((game["game_id"], team_id)) or set()
                        if out_id not in teammates:
                            when_out.append(game)
                if len(when_out) < MIN_ABSORB or len(when_in) < MIN_ABSORB:
                    continue
                out_name = names.get(out_id) or out_id
                gainer_name = names.get(gainer_id) or gainer_id
                for code in STATS:
                    # Out player needs a real share when available, or the "sit" signal is noise.
                    out_when_in = [
                        game[f"share_{code}"]
                        for game in games_by_player.get(out_id, [])
                        if game["team_id"] == team_id
                    ]
                    if len(out_when_in) < 6 or statistics.mean(out_when_in) < 0.07:
                        continue
                    out_vals = [game[f"share_{code}"] for game in when_out]
                    in_vals = [game[f"share_{code}"] for game in when_in]
                    if statistics.mean(in_vals) < 0.04 and statistics.mean(out_vals) < 0.04:
                        continue
                    z = _welch_z(out_vals, in_vals)
                    if z is None:
                        continue
                    delta = statistics.mean(out_vals) - statistics.mean(in_vals)
                    if abs(z) < SIG_Z and abs(delta) < 0.035:
                        continue
                    verb = "absorbs" if delta > 0 else "cedes"
                    read = (
                        f"When {out_name} sits, {gainer_name} {verb} {LABELS[code].lower()} share "
                        f"({_pct(statistics.mean(out_vals))} vs {_pct(statistics.mean(in_vals))}, "
                        f"{len(when_out)} out / {len(when_in)} in, z {_round(z)})."
                    )
                    effects.append(
                        {
                            "team_id": team_id,
                            "team": team_abbr or "",
                            "out_id": out_id,
                            "out": out_name,
                            "gainer_id": gainer_id,
                            "gainer": gainer_name,
                            "stat": code,
                            "games_out": len(when_out),
                            "games_in": len(when_in),
                            "share_out": round(statistics.mean(out_vals), 4),
                            "share_in": round(statistics.mean(in_vals), 4),
                            "delta": round(delta, 4),
                            "z": round(z, 2),
                            "read": read,
                        }
                    )
    effects.sort(key=lambda item: (-abs(item["z"]), -abs(item["delta"]), item["team"]))
    return effects


def _opponent_conditioned_inverse(
    shares: list[dict], names: dict[str, str], teams: dict[str, str]
) -> list[dict]:
    """Among games vs a specific opponent, do two teammates' shares trade off?"""
    by_game: dict[tuple, list] = defaultdict(list)
    for row in shares:
        by_game[(row["game_id"], row["team_id"], row["opp_id"])].append(row)

    # Collect per (pair, opp, stat) aligned share series across games vs that opp
    series: dict[tuple, dict] = defaultdict(lambda: {code: [[], []] for code in STATS})
    meta: dict[tuple, dict] = {}
    for (game_id, team_id, opp_id), group in by_game.items():
        if len(group) < 2:
            continue
        for i, left in enumerate(group):
            for right in group[i + 1 :]:
                pair = tuple(sorted((left["player_id"], right["player_id"])))
                key = (pair[0], pair[1], opp_id, team_id)
                first, second = (left, right) if pair[0] == left["player_id"] else (right, left)
                meta[key] = {
                    "team": first["team"],
                    "opp_id": opp_id,
                    "opponent": teams.get(opp_id) or first["opponent"],
                    "a": pair[0],
                    "b": pair[1],
                }
                for code in STATS:
                    series[key][code][0].append(first[f"share_{code}"])
                    series[key][code][1].append(second[f"share_{code}"])

    found = []
    for key, bucket in series.items():
        info = meta[key]
        a_name = names.get(info["a"]) or info["a"]
        b_name = names.get(info["b"]) or info["b"]
        for code in STATS:
            left, right = bucket[code]
            if len(left) < 4:
                continue
            r = _corr_loose(left, right)
            if r is None or r >= -0.5:
                continue
            read = (
                f"Vs {info['opponent']}, {a_name} and {b_name} trade {LABELS[code].lower()} share "
                f"(r {_round(r)} over {len(left)} games)."
            )
            found.append(
                {
                    "team": info["team"],
                    "opponent": info["opponent"],
                    "opp_id": info["opp_id"],
                    "a_id": info["a"],
                    "b_id": info["b"],
                    "a": a_name,
                    "b": b_name,
                    "stat": code,
                    "games": len(left),
                    "r": round(r, 3),
                    "read": read,
                }
            )
    found.sort(key=lambda item: (item["r"], -item["games"], item["team"]))
    return found


def _corr_loose(left: list[float], right: list[float]) -> float | None:
    """Pearson with a 5-game floor for opponent-conditioned samples."""
    count = len(left)
    if count < 5:
        return None
    mean_left = statistics.mean(left)
    mean_right = statistics.mean(right)
    num = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right))
    spread_left = math.sqrt(sum((a - mean_left) ** 2 for a in left))
    spread_right = math.sqrt(sum((b - mean_right) ** 2 for b in right))
    if spread_left == 0 or spread_right == 0:
        return None
    return num / (spread_left * spread_right)


def _season_shares(shares: list[dict]) -> dict[str, dict]:
    """player_id -> {pts/reb/ast/pra mean share, team_id, n}"""
    buckets: dict[str, dict] = defaultdict(
        lambda: {"team_id": "", "n": 0, "pts": [], "reb": [], "ast": [], "pra": []}
    )
    for row in shares:
        bucket = buckets[row["player_id"]]
        bucket["team_id"] = row["team_id"]
        bucket["n"] += 1
        for code in CHART_STATS:
            bucket[code].append(row[f"share_{code}"])
    out = {}
    for player_id, bucket in buckets.items():
        out[player_id] = {
            "team_id": bucket["team_id"],
            "n": bucket["n"],
            **{code: (statistics.mean(bucket[code]) if bucket[code] else 0.0) for code in CHART_STATS},
        }
    return out


def _project(conn, shares, absorb, opp, names, teams) -> list[dict]:
    """Project share mix for non-final games using base share + opponent + absences."""
    base = _season_shares(shares)
    absorb_index: dict[tuple, list] = defaultdict(list)
    for item in absorb:
        if item["delta"] > 0 and abs(item["z"]) >= SIG_Z:
            absorb_index[(item["out_id"], item["stat"])].append(item)

    opp_index: dict[tuple, dict] = {}
    for item in opp:
        if abs(item["z"]) >= SIG_Z:
            key = (item["player_id"], item["opp_id"], item["stat"])
            if key not in opp_index or abs(item["z"]) > abs(opp_index[key]["z"]):
                opp_index[key] = item

    upcoming = [
        dict(row)
        for row in conn.execute(
            """
            SELECT id, slate_date, tip_utc, status, home_id, away_id
            FROM games
            WHERE status != 'final'
            ORDER BY slate_date, tip_utc, id
            """
        )
    ]
    avail_by_game: dict[str, list] = defaultdict(list)
    for row in conn.execute("SELECT * FROM availability"):
        avail_by_game[row["game_id"]].append(dict(row))

    projections = []
    for game in upcoming:
        for team_id, opp_id in ((game["home_id"], game["away_id"]), (game["away_id"], game["home_id"])):
            roster = avail_by_game.get(game["id"]) or []
            team_roster = [row for row in roster if row["team_id"] == team_id]
            if not team_roster:
                # Fall back to players with history on this team
                team_roster = [
                    {"player_id": pid, "team_id": team_id, "status": "active", "role": "", "label": ""}
                    for pid, info in base.items()
                    if info["team_id"] == team_id and info["n"] >= 3
                ]
            out_ids = {row["player_id"] for row in team_roster if row.get("status") == "out"}
            active = [row for row in team_roster if row.get("status") != "out"]
            # Seed shares from season means
            raw = {}
            drivers = {}
            for row in active:
                pid = row["player_id"]
                info = base.get(pid)
                if not info or info["n"] < 2:
                    continue
                raw[pid] = {code: info[code] for code in STATS}
                drivers[pid] = []
                for code in STATS:
                    bump = 0.0
                    notes = []
                    opp_hit = opp_index.get((pid, opp_id, code))
                    if opp_hit:
                        bump += opp_hit["delta"] * 0.7
                        notes.append(
                            f"vs {opp_hit['opponent']} {LABELS[code]} Δ{_signed_pct(opp_hit['delta'])}"
                        )
                    for out_id in out_ids:
                        for hit in absorb_index.get((out_id, code), []):
                            if hit["gainer_id"] != pid:
                                continue
                            bump += hit["delta"] * 0.85
                            notes.append(
                                f"{hit['out']} out → +{_pct(hit['delta'])} {LABELS[code]}"
                            )
                    raw[pid][code] = max(0.0, info[code] + bump)
                    if notes:
                        drivers[pid].extend(notes)
            # Renormalize per stat among active projected players
            for code in STATS:
                total = sum(vals[code] for vals in raw.values())
                if total <= 0:
                    continue
                for pid in raw:
                    raw[pid][code] = raw[pid][code] / total
            # PRA share follows the three counting stats after each is renormalized.
            for pid, vals in raw.items():
                info = base.get(pid) or {}
                bump = (
                    (vals["pts"] - (info.get("pts") or 0))
                    + (vals["reb"] - (info.get("reb") or 0))
                    + (vals["ast"] - (info.get("ast") or 0))
                ) / 3
                vals["pra"] = max(0.0, (info.get("pra") or 0) + bump)
            pra_total = sum(vals["pra"] for vals in raw.values())
            if pra_total > 0:
                for pid in raw:
                    raw[pid]["pra"] = raw[pid]["pra"] / pra_total
            team = teams.get(team_id) or ""
            opponent = teams.get(opp_id) or ""
            game_label = f"{teams.get(game['away_id']) or '?'}@{teams.get(game['home_id']) or '?'}"
            for row in active:
                pid = row["player_id"]
                if pid not in raw:
                    continue
                projections.append(
                    {
                        "date": game["slate_date"],
                        "game_id": game["id"],
                        "game": game_label,
                        "team": team,
                        "opponent": opponent,
                        "player_id": pid,
                        "player": names.get(pid) or pid,
                        "avail": row.get("status") or "active",
                        "role": row.get("role") or "",
                        "pts": round(raw[pid]["pts"], 4),
                        "reb": round(raw[pid]["reb"], 4),
                        "ast": round(raw[pid]["ast"], 4),
                        "pra": round(raw[pid]["pra"], 4),
                        "base_pts": round((base.get(pid) or {}).get("pts") or 0, 4),
                        "base_reb": round((base.get(pid) or {}).get("reb") or 0, 4),
                        "base_ast": round((base.get(pid) or {}).get("ast") or 0, 4),
                        "base_pra": round((base.get(pid) or {}).get("pra") or 0, 4),
                        "drivers": "; ".join(drivers.get(pid) or []) or "season share",
                    }
                )
    projections.sort(key=lambda item: (item["date"], item["game"], item["team"], -item["pts"]))
    return projections


def _findings(links, opp, absorb, conditioned) -> list[dict]:
    notes = []
    inverse = [item for item in links if item["r"] <= -SIG_CORR]
    together = [item for item in links if item["r"] >= SIG_CORR]
    if inverse:
        top = inverse[:5]
        notes.append(
            {
                "kind": "inverse_teammates",
                "title": "Teammates who trade share",
                "detail": " ".join(item["read"] for item in top),
                "count": len(inverse),
            }
        )
    if together:
        top = together[:5]
        notes.append(
            {
                "kind": "together_teammates",
                "title": "Teammates who rise together",
                "detail": " ".join(item["read"] for item in top),
                "count": len(together),
            }
        )
    shine = [item for item in opp if item["delta"] > 0 and abs(item["z"]) >= SIG_Z]
    fade = [item for item in opp if item["delta"] < 0 and abs(item["z"]) >= SIG_Z]
    if shine:
        notes.append(
            {
                "kind": "opp_shine",
                "title": "Players who take a larger share vs certain opponents",
                "detail": " ".join(item["read"] for item in shine[:6]),
                "count": len(shine),
            }
        )
    if fade:
        notes.append(
            {
                "kind": "opp_fade",
                "title": "Players who lose share vs certain opponents",
                "detail": " ".join(item["read"] for item in fade[:6]),
                "count": len(fade),
            }
        )
    # Team-wide dip: many players on same team with negative delta vs same opp
    team_opp: dict[tuple, list] = defaultdict(list)
    for item in fade:
        team_opp[(item["team"], item["opponent"], item["stat"])].append(item)
    smothered = [
        (key, items)
        for key, items in team_opp.items()
        if len(items) >= 3
    ]
    smothered.sort(key=lambda pair: -len(pair[1]))
    if smothered:
        lines = []
        for (team, opponent, stat), items in smothered[:4]:
            names_list = ", ".join(item["player"] for item in items[:4])
            lines.append(
                f"{team} vs {opponent} on {LABELS[stat].lower()}: {len(items)} rotation players "
                f"lose share ({names_list})."
            )
        notes.append(
            {
                "kind": "team_smothered",
                "title": "Teams that lose share across the roster vs an opponent",
                "detail": " ".join(lines),
                "count": len(smothered),
            }
        )
    if absorb:
        gainers = [item for item in absorb if item["delta"] > 0][:6]
        notes.append(
            {
                "kind": "absence_absorb",
                "title": "Who absorbs share when a teammate sits",
                "detail": " ".join(item["read"] for item in gainers),
                "count": len(absorb),
            }
        )
    if conditioned:
        notes.append(
            {
                "kind": "conditioned_inverse",
                "title": "Opponent-specific share trades inside a roster",
                "detail": " ".join(item["read"] for item in conditioned[:6]),
                "count": len(conditioned),
            }
        )
    return notes


def _share_rows(shares: list[dict], names: dict[str, str]) -> list[list]:
    header = [
        "Date", "Team", "Opponent", "Home", "Player", "Minutes",
        "Points", "PTS share", "Team PTS",
        "Rebounds", "REB share", "Team REB",
        "Assists", "AST share", "Team AST",
    ]
    rows = [header]
    for row in shares:
        rows.append(
            [
                row["slate_date"],
                row["team"],
                row["opponent"],
                row["home"],
                names.get(row["player_id"]) or row["player_id"],
                round((row.get("seconds") or 0) / 60, 1),
                row["pts"],
                _pct(row["share_pts"]),
                row["team_pts"],
                row["reb"],
                _pct(row["share_reb"]),
                row["team_reb"],
                row["ast"],
                _pct(row["share_ast"]),
                row["team_ast"],
            ]
        )
    rows[1:] = sorted(rows[1:], key=lambda item: (item[0], item[1], item[4]))
    return rows


def _link_rows(links: list[dict]) -> list[list]:
    header = [
        "Team", "Player A", "Player B", "Stat", "Shared games",
        "Share correlation", "Direction", "Read",
    ]
    rows = [header]
    for item in links:
        if abs(item["r"]) < 0.4:
            continue
        rows.append(
            [
                item["team"],
                item["a"],
                item["b"],
                LABELS[item["stat"]],
                item["games"],
                item["r"],
                "inverse" if item["r"] < 0 else "together",
                item["read"],
            ]
        )
    return rows


def _opp_rows(opp: list[dict]) -> list[list]:
    header = [
        "Player", "Team", "Opponent", "Stat", "Games vs",
        "Share vs opp", "Share else", "Delta", "Z", "Read",
    ]
    rows = [header]
    for item in opp:
        rows.append(
            [
                item["player"],
                item["team"],
                item["opponent"],
                LABELS[item["stat"]],
                item["games"],
                _pct(item["share_vs"]),
                _pct(item["share_else"]),
                _signed_pct(item["delta"]),
                item["z"],
                item["read"],
            ]
        )
    return rows


def _absorb_rows(absorb: list[dict]) -> list[list]:
    header = [
        "Team", "Out player", "Gainer", "Stat", "Games out", "Games in",
        "Share when out", "Share when in", "Delta", "Z", "Read",
    ]
    rows = [header]
    for item in absorb:
        rows.append(
            [
                item["team"],
                item["out"],
                item["gainer"],
                LABELS[item["stat"]],
                item["games_out"],
                item["games_in"],
                _pct(item["share_out"]),
                _pct(item["share_in"]),
                _signed_pct(item["delta"]),
                item["z"],
                item["read"],
            ]
        )
    return rows


def _proj_rows(projections: list[dict]) -> list[list]:
    header = [
        "Date", "Game", "Team", "Opponent", "Player", "Avail", "Role",
        "PTS share", "REB share", "AST share", "PRA share",
        "Base PTS", "Base REB", "Base AST", "Base PRA", "Drivers",
    ]
    rows = [header]
    for item in projections:
        rows.append(
            [
                item["date"],
                item["game"],
                item["team"],
                item["opponent"],
                item["player"],
                item["avail"],
                item["role"],
                _pct(item["pts"]),
                _pct(item["reb"]),
                _pct(item["ast"]),
                _pct(item.get("pra")),
                _pct(item["base_pts"]),
                _pct(item["base_reb"]),
                _pct(item["base_ast"]),
                _pct(item.get("base_pra")),
                item["drivers"],
            ]
        )
    return rows


def _proj_payload(projections: list[dict]) -> dict:
    by_date: dict[str, list] = defaultdict(list)
    for item in projections:
        by_date[item["date"]].append(
            {
                "game": item["game"],
                "team": item["team"],
                "opponent": item["opponent"],
                "player": item["player"],
                "player_id": item["player_id"],
                "avail": item["avail"],
                "role": item["role"],
                "pts": item["pts"],
                "reb": item["reb"],
                "ast": item["ast"],
                "pra": item.get("pra"),
                "base_pts": item["base_pts"],
                "base_reb": item["base_reb"],
                "base_ast": item["base_ast"],
                "base_pra": item.get("base_pra"),
                "drivers": item["drivers"],
            }
        )
    return dict(by_date)


def _team_avg_totals(shares: list[dict]) -> dict[str, dict]:
    """Season average team counting totals, used to turn projected shares into raw counts."""
    seen: dict[tuple, dict] = {}
    for row in shares:
        key = (row["team"], row["game_id"])
        if key in seen:
            continue
        seen[key] = {
            "pts": row["team_pts"],
            "reb": row["team_reb"],
            "ast": row["team_ast"],
            "pra": row["team_pra"],
        }
    by_team: dict[str, list] = defaultdict(list)
    for (team, _), totals in seen.items():
        by_team[team].append(totals)
    out = {}
    for team, games in by_team.items():
        out[team] = {
            code: statistics.mean(game[code] for game in games) if games else 0.0
            for code in CHART_STATS
        }
    return out


def _chart_payload(shares: list[dict], projections: list[dict], names: dict[str, str]) -> list[dict]:
    """One chart per team: teammates aligned on the same game axis so shares can be compared."""
    by_team_games: dict[str, dict] = defaultdict(dict)
    by_team_player: dict[str, dict] = defaultdict(lambda: defaultdict(dict))
    minutes: dict[str, list] = defaultdict(list)
    team_avg = _team_avg_totals(shares)

    for row in shares:
        team = row["team"]
        key = (row["slate_date"], row["game_id"])
        by_team_games[team][key] = {
            "date": row["slate_date"],
            "opp": row["opponent"],
            "game_id": row["game_id"],
            "kind": "actual",
        }
        by_team_player[team][row["player_id"]][key] = {
            "pts": round(row["share_pts"], 4),
            "reb": round(row["share_reb"], 4),
            "ast": round(row["share_ast"], 4),
            "pra": round(row["share_pra"], 4),
            "pts_raw": row["pts"],
            "reb_raw": row["reb"],
            "ast_raw": row["ast"],
            "pra_raw": row["pra"],
        }
        minutes[row["player_id"]].append((row.get("seconds") or 0) / 60)

    proj_keys: dict[str, dict] = defaultdict(dict)
    for item in projections:
        team = item["team"]
        key = (item["date"], item["game_id"])
        avg = team_avg.get(team) or {}
        shares_point = {
            "pts": round(item["pts"], 4),
            "reb": round(item["reb"], 4),
            "ast": round(item["ast"], 4),
            "pra": round(item.get("pra") or 0, 4),
        }
        proj_keys[team][key] = {
            "date": item["date"],
            "opp": item["opponent"],
            "game_id": item["game_id"],
            "kind": "proj",
        }
        by_team_player[team][item["player_id"]][key] = {
            **shares_point,
            "pts_raw": round(shares_point["pts"] * (avg.get("pts") or 0), 1),
            "reb_raw": round(shares_point["reb"] * (avg.get("reb") or 0), 1),
            "ast_raw": round(shares_point["ast"] * (avg.get("ast") or 0), 1),
            "pra_raw": round(shares_point["pra"] * (avg.get("pra") or 0), 1),
            "drivers": item["drivers"],
        }

    chart_rows = []
    for team in sorted(set(by_team_games) | set(proj_keys)):
        actual_keys = sorted(by_team_games.get(team, {}), key=lambda item: (item[0], item[1]))
        upcoming_keys = sorted(proj_keys.get(team, {}), key=lambda item: (item[0], item[1]))
        axis = actual_keys + upcoming_keys
        if not axis:
            continue
        games = [
            (by_team_games[team] if key in by_team_games.get(team, {}) else proj_keys[team])[key]
            for key in axis
        ]

        players = []
        for player_id, points in by_team_player.get(team, {}).items():
            actual_vals = [points[key]["pts"] for key in actual_keys if key in points]
            if len(actual_vals) < 3 and not any(key in points for key in upcoming_keys):
                continue
            mean_pts = statistics.mean(actual_vals) if actual_vals else 0.0
            mean_min = statistics.mean(minutes.get(player_id) or [0])
            if mean_pts < 0.05 and mean_min < 18 and len(actual_vals) >= 3:
                continue
            if not actual_vals and max((points[key]["pts"] for key in upcoming_keys if key in points), default=0) < 0.05:
                continue
            series = {code: [] for code in CHART_STATS}
            raw = {code: [] for code in CHART_STATS}
            for key in axis:
                point = points.get(key)
                for code in CHART_STATS:
                    series[code].append(None if point is None else point.get(code))
                    raw[code].append(None if point is None else point.get(f"{code}_raw"))
            players.append(
                {
                    "id": player_id,
                    "name": names.get(player_id) or player_id,
                    "games": len(actual_vals),
                    "mean_pts": round(mean_pts, 4),
                    "series": series,
                    "raw": raw,
                }
            )
        players = sorted(players, key=lambda item: (-item["mean_pts"], item["name"]))[:10]
        if not players:
            continue
        chart_rows.append({"team": team, "games": games, "players": players})
    return chart_rows


def guide_rows() -> list[list]:
    return [
        [
            "Team shares",
            "Shares is each player's cut of his team's points, rebounds, and assists that night. Raw totals sit beside the proportion so you can see both the box and the mix.",
            "Use Shares for the backtest. Use Share links for teammates who trade or rise together. Use Share opp for matchup bumps. Use Share proj for tonight's projected mix.",
        ],
        [
            "Share links",
            "Pearson correlation of two teammates' shares of the same counting stat across nights both played. A negative number means they trade the pie. A positive number means the night gets bigger for both.",
            "Filter Direction for inverse when stacking two overs on the same team and same stat. Eight shared games is still a short sample.",
        ],
        [
            "Share opp",
            "A player's mean share vs one opponent compared with every other opponent. Z is a Welch-style gap. Positive delta means he takes a larger cut against that team.",
            "Read it next to Share proj. A shine vs tonight's opponent can lift the projected share even when the season base is flat.",
        ],
        [
            "Share absorb",
            "When a listed teammate sits, how much share another player gains or loses. Games out and games in are separate samples of the same season.",
            "When Share proj lists a driver like 'X out → +share', this tab is the evidence.",
        ],
        [
            "Share proj",
            "Upcoming slate mix. Starts from season share, nudges for a significant opponent effect, adds absence absorption for teammates tagged out, then renormalizes so active players sum to 100% per stat.",
            "Proportions should move night to night. Compare Base columns to the projected columns to see what the model changed.",
        ],
    ]


def _pct(value) -> str:
    if value is None or value == "":
        return ""
    return f"{round(float(value) * 100, 1)}%"


def _signed_pct(value) -> str:
    if value is None or value == "":
        return ""
    number = float(value) * 100
    sign = "+" if number > 0 else ""
    return f"{sign}{round(number, 1)}%"


def _round(value):
    if value is None:
        return ""
    return round(float(value), 2)


def main() -> None:
    from propcomp.db import connect

    conn = connect()
    try:
        publish(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
