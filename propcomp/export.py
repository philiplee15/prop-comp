from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from propcomp import anchor, challenge, chatgpt_loop, postmortem, wire
from propcomp.db import DOCS
from propcomp.grade import CORE_MARKETS, parse_line
from propcomp.signals import earlier_history, points_pause, project_call, qualifying_stars, ramp_text, slate_card

EASTERN = ZoneInfo("America/New_York")
WIRE_LOOKBACK = timedelta(days=2)
CORE_OU = ["pts", "reb", "ast", "fg3m", "pra", "stl", "blk"]
YES_CODES = ["dd", "first"]
TRACKED = set(CORE_OU + YES_CODES + ["pr", "pa", "ra"])


def build(conn) -> None:
    generated = datetime.now(EASTERN).isoformat(timespec="seconds")
    teams = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM teams")}
    players = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM players")}
    games = [
        dict(row)
        for row in conn.execute("SELECT * FROM games ORDER BY slate_date, tip_utc, id")
    ]
    props_by_game = defaultdict(list)
    for row in conn.execute("SELECT * FROM props"):
        props_by_game[row["game_id"]].append(dict(row))
    stats_by_game = defaultdict(dict)
    for row in conn.execute("SELECT * FROM player_games"):
        stats_by_game[row["game_id"]][row["player_id"]] = dict(row)
    avail_by_game = defaultdict(list)
    for row in conn.execute("SELECT * FROM availability"):
        avail_by_game[row["game_id"]].append(dict(row))
    kalshi_by_game = defaultdict(list)
    for row in conn.execute("SELECT * FROM kalshi_props"):
        kalshi_by_game[row["game_id"]].append(dict(row))
    history = defaultdict(list)
    for row in conn.execute(
        """
        SELECT pg.*, g.slate_date, g.tip_utc, g.home_id, g.away_id, g.away_score, g.home_score
        FROM player_games pg
        JOIN games g ON g.id = pg.game_id
        WHERE g.status='final' AND pg.seconds > 0
        ORDER BY g.slate_date DESC, g.tip_utc DESC
        """
    ):
        item = dict(row)
        if item.get("team_id") and item.get("home_id") and item.get("away_id"):
            opp_id = item["away_id"] if item["team_id"] == item["home_id"] else item["home_id"]
            item["opp_id"] = opp_id
            item["team"] = abbr(teams, item["team_id"])
            item["opponent"] = abbr(teams, opp_id)
        history[item["player_id"]].append(item)

    day_dir = DOCS / "data" / "days"
    day_dir.mkdir(parents=True, exist_ok=True)
    for stale in day_dir.glob("*.json"):
        stale.unlink()

    dates = []
    season_players = defaultdict(lambda: defaultdict(lambda: {"o": 0, "u": 0, "p": 0, "y": 0, "n": 0}))
    league = defaultdict(lambda: {"o": 0, "u": 0, "p": 0, "y": 0, "n": 0})
    logs = defaultdict(lambda: defaultdict(list))
    blotter = []

    by_date = defaultdict(list)
    for game in games:
        by_date[game["slate_date"]].append(game)

    anchor_days, anchor_record = anchor.build(
        games, props_by_game, stats_by_game, teams, players, avail_by_game
    )
    anchor_record["generated_at"] = generated
    write_json(DOCS / "data" / "anchor.json", anchor_record)
    postmortem_payload = postmortem.build(anchor_days, anchor_record, games, stats_by_game, teams, players)
    write_json(DOCS / "data" / "postmortem.json", postmortem_payload)
    findings, brief = chatgpt_loop.refresh(postmortem_payload, generated)
    write_json(DOCS / "data" / "chatgpt_findings.json", findings)
    write_json(DOCS / "data" / "chatgpt_brief.json", brief)
    print(f"ChatGPT loop: {findings.get('ingest', {}).get('detail')}")
    games_by_id = {game["id"]: game for game in games}
    challenge_days = challenge.build(
        games, props_by_game, stats_by_game, teams, players, avail_by_game,
        kalshi_by_game=kalshi_by_game,
    )
    for slate, payload in list(challenge_days.items()):
        challenge_days[slate] = challenge.enrich_with_shine(
            payload,
            anchor_days.get(slate),
            kalshi_by_game=kalshi_by_game,
            stats_by_game=stats_by_game,
            games_by_id=games_by_id,
        )

    # One ESPN pull for the whole export; open / recent slates reuse it.
    wire_news = wire.fetch_espn_headlines()
    wire_days = {}
    wire_floor = (datetime.now(EASTERN).date() - WIRE_LOOKBACK).isoformat()
    for slate, slate_games in by_date.items():
        openish = any(game.get("status") != "final" for game in slate_games)
        if not openish and slate < wire_floor:
            continue
        wire_days[slate] = wire.build(
            slate, slate_games, teams, players, avail_by_game, stats_by_game, games, wire_news,
        )

    standings: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for slate, slate_games in by_date.items():
        payload_games = []
        final_games = 0
        records = {abbr: f"{wins}-{losses}" for abbr, (wins, losses) in standings.items()}
        for game in slate_games:
            packed = pack_game(
                game,
                props_by_game.get(game["id"], []),
                stats_by_game.get(game["id"], {}),
                teams,
                players,
                avail_by_game.get(game["id"], []),
                history,
                records=records,
            )
            payload_games.append(packed)
            if game["status"] == "final":
                final_games += 1
            for row in packed["rows"]:
                for prop in row["props"]:
                    if game["status"] != "final" or prop["k"] == "milestone" or prop["c"] not in TRACKED:
                        continue
                    bucket = season_players[row["id"]][prop["c"]]
                    tally(bucket, prop["r"])
                    tally(league[prop["c"]], prop["r"])
                    if prop["c"] in CORE_OU and prop["r"] in {"over", "under", "push"}:
                        logs[row["id"]][prop["c"]].append(
                            [
                                slate,
                                prop.get("line"),
                                prop.get("open") or None,
                                prop.get("act"),
                                prop["r"][0],
                            ]
                        )
                    elif prop["c"] in YES_CODES and prop["r"] in {"yes", "no"}:
                        logs[row["id"]][prop["c"]].append([slate, prop["r"][0]])
            if game["status"] == "final":
                for player_id, stat in (stats_by_game.get(game["id"]) or {}).items():
                    played = played_minutes(stat)
                    if played is None:
                        continue
                    logs[player_id]["min"].append(
                        [slate, expected_minutes(stat), None, played, None]
                    )
                blotter.append(
                    {
                        "date": slate,
                        "away": abbr(teams, game["away_id"]),
                        "home": abbr(teams, game["home_id"]),
                        "away_score": game["away_score"],
                        "home_score": game["home_score"],
                        "over": ou_game_count(packed, "over"),
                        "under": ou_game_count(packed, "under"),
                    }
                )
                apply_result(standings, teams, game)
        dates.append(
            {
                "date": slate,
                "games": len(slate_games),
                "final": final_games,
                "scheduled": sum(1 for game in slate_games if game["status"] != "final"),
            }
        )
        write_json(
            day_dir / f"{slate}.json",
            {
                "date": slate,
                "games": payload_games,
                "card": slate_card(payload_games, history),
                "anchor": anchor_days.get(slate),
                "challenge": challenge_days.get(slate),
                "wire": wire_days.get(slate),
            },
        )

    season_rows = []
    for player_id, markets in season_players.items():
        person = players.get(player_id) or {}
        team = teams.get(person.get("team_id") or "", {})
        played = max((sum(item.values()) for item in markets.values()), default=0)
        if played == 0:
            continue
        season_rows.append(
            {
                "id": player_id,
                "name": person.get("name") or f"Player {player_id}",
                "team": team.get("abbr") or "",
                "pos": person.get("position") or "",
                "markets": {code: counts for code, counts in markets.items() if sum(counts.values())},
            }
        )
    season_rows.sort(key=lambda item: item["name"])

    manifest = {
        "name": "Prop Comp",
        "season": "2026-27",
        "generated_at": generated,
        "today": datetime.now(EASTERN).date().isoformat(),
        "source": "DraftKings lines via ESPN, graded from ESPN box scores and play-by-play",
        "core": CORE_MARKETS,
        "dates": dates,
        "teams": [
            {"id": team["id"], "abbr": team["abbr"], "name": team["name"], "color": team["color"]}
            for team in sorted(teams.values(), key=lambda item: item["abbr"] or "")
        ],
        "counts": {
            "games": len(games),
            "final": sum(1 for game in games if game["status"] == "final"),
            "props": sum(len(items) for items in props_by_game.values()),
        },
    }
    write_json(DOCS / "data" / "manifest.json", manifest)
    write_json(
        DOCS / "data" / "season.json",
        {"players": season_rows, "league": {code: dict(counts) for code, counts in league.items()}},
    )
    _attach_box_logs(logs, history)
    _attach_fg3a_logs(logs, history)
    _fill_core_logs_from_box(logs, history)
    write_json(DOCS / "data" / "logs.json", logs)
    write_snapshot(
        manifest,
        season_rows,
        league,
        blotter,
        by_date,
        props_by_game,
        stats_by_game,
        teams,
        players,
        avail_by_game,
        history,
        anchor_days,
        wire_days,
    )
    print(
        f"Exported {manifest['counts']['games']} games, "
        f"{manifest['counts']['props']} props, {len(dates)} slates"
    )
    from propcomp.sheet import publish

    publish(conn)


def tally(bucket: dict, result: str) -> None:
    key = {"over": "o", "under": "u", "push": "p", "yes": "y", "no": "n"}.get(result)
    if key:
        bucket[key] += 1


def ou_game_count(packed: dict, result: str) -> int:
    total = 0
    for row in packed["rows"]:
        for prop in row["props"]:
            if prop["c"] in CORE_OU and prop["r"] == result:
                total += 1
    return total


def apply_result(standings: dict, teams: dict, game: dict) -> None:
    away = abbr(teams, game["away_id"])
    home = abbr(teams, game["home_id"])
    away_score = game.get("away_score")
    home_score = game.get("home_score")
    if away_score is None or home_score is None or away_score == home_score:
        return
    if away_score > home_score:
        standings[away][0] += 1
        standings[home][1] += 1
    else:
        standings[home][0] += 1
        standings[away][1] += 1


def pack_game(game, props, stats, teams, players, avail_rows=None, history=None, records=None) -> dict:
    avail_rows = avail_rows or []
    history = history or {}
    records = records or {}
    avail_by_player = {row["player_id"]: row for row in avail_rows}
    upcoming = game["status"] != "final"
    away = abbr(teams, game["away_id"])
    home = abbr(teams, game["home_id"])
    grouped = defaultdict(list)
    for prop in props:
        grouped[prop["player_id"]].append(prop)
    rows = []
    seen_ids = set()
    for player_id, player_props in grouped.items():
        person = players.get(player_id) or {}
        stat = stats.get(player_id) or {}
        avail = avail_by_player.get(player_id) or {}
        team_id = avail.get("team_id") or stat.get("team_id") or person.get("team_id")
        packed_props = []
        star_candidates = []
        prior = earlier_history(history.get(player_id) or [], game)
        team = abbr(teams, team_id)
        for prop in player_props:
            packed = compact_prop(prop)
            packed_props.append(packed)
            if packed["k"] != "ou" or avail.get("status") == "out":
                continue
            opened = prop.get("line_open") or ""
            open_num = parse_line(opened) if opened and opened != prop.get("line") else None
            star_candidates.append((packed, prop.get("line_num"), open_num))
        if star_candidates and avail.get("status") != "out":
            starter = avail.get("role") == "starter" or bool(stat.get("starter"))
            opp_id = None
            if team_id and game.get("home_id") and game.get("away_id"):
                opp_id = (
                    game["away_id"] if str(team_id) == str(game["home_id"]) else game["home_id"]
                )
            opp_abbr = home if team == away else away if team == home else ""
            team_record = records.get(team) or ""
            opp_record = records.get(opp_abbr) or ""
            choices = {
                (item["code"], item["line"]): item["why"]
                for item in qualifying_stars(
                    [(packed["c"], line, open_num) for packed, line, open_num in star_candidates],
                    prior,
                    starter=starter,
                    spread=game.get("spread"),
                    team=team,
                    team_id=str(team_id) if team_id else None,
                    opp_id=str(opp_id) if opp_id else None,
                    opp_abbr=opp_abbr or None,
                    slate=game.get("slate_date") or "",
                    all_history=history,
                    team_record=team_record,
                    opp_record=opp_record,
                )
            }
            for packed, line, open_num in star_candidates:
                why = choices.get((packed["c"], line))
                if why:
                    packed["why"] = why
                if packed["c"] == "pts":
                    lean = ramp_text(prior, line)
                    if lean:
                        packed["lean"] = lean
                call = project_call(
                    packed["c"],
                    line,
                    open_num,
                    prior,
                    starter=starter,
                    spread=game.get("spread"),
                    team=team,
                )
                if call:
                    packed["call"] = call
        seen_ids.add(player_id)
        rows.append(
            {
                "id": player_id,
                "name": person.get("name") or avail.get("name") or f"Player {player_id}",
                "team": abbr(teams, team_id),
                "pos": avail.get("pos") or person.get("position") or "",
                "min": stat.get("minutes") or "",
                "starter": avail.get("role") == "starter" or bool(stat.get("starter")),
                "role": avail.get("role") or "",
                "rank": avail.get("rank") if avail.get("rank") is not None else 90,
                "avail": avail.get("status") or "",
                "avail_label": avail.get("label") or "",
                "avail_note": avail.get("detail") or "",
                "stat": {
                    "pts": stat.get("pts"),
                    "reb": stat.get("reb"),
                    "ast": stat.get("ast"),
                    "fg3m": stat.get("fg3m"),
                    "stl": stat.get("stl"),
                    "blk": stat.get("blk"),
                    "tov": stat.get("tov"),
                }
                if stat
                else None,
                "props": sorted(packed_props, key=lambda item: (item["k"], item["m"], item.get("line") or "")),
            }
        )
    if upcoming:
        for avail in avail_rows:
            player_id = avail["player_id"]
            if player_id in seen_ids:
                continue
            if avail.get("status") not in {"out", "risk"} and avail.get("role") != "starter":
                prior = earlier_history(history.get(player_id) or [], game)
                if not points_pause(prior):
                    continue
            person = players.get(player_id) or {}
            rows.append(blank_row(player_id, person, avail, teams))
    rows.sort(key=lambda row: display_sort_key(row, upcoming, away, home))
    return {
        "id": game["id"],
        "status": game["status"],
        "tip": game["tip_utc"],
        "slate_date": game.get("slate_date") or "",
        "away": away,
        "home": home,
        "away_id": game.get("away_id"),
        "home_id": game.get("home_id"),
        "away_score": game["away_score"],
        "home_score": game["home_score"],
        "away_record": records.get(away) or "0-0",
        "home_record": records.get(home) or "0-0",
        "spread": game["spread"],
        "total": game["total"],
        "note": game["props_note"],
        "rows": rows,
    }


def compact_prop(prop: dict) -> dict:
    actual = prop["actual"]
    if isinstance(actual, float) and actual.is_integer():
        actual = int(actual)
    packed = {
        "m": prop["market"],
        "c": prop["code"],
        "k": prop["kind"],
        "line": prop["line"] or "",
        "r": prop["result"] or "pending",
    }
    if prop["line_open"] and prop["line_open"] != prop["line"]:
        packed["open"] = prop["line_open"]
    if prop["price_a"]:
        packed["a"] = prop["price_a"]
    if prop["price_b"]:
        packed["b"] = prop["price_b"]
    if actual is not None:
        packed["act"] = actual
    return packed


def blank_row(player_id: str, person: dict, avail: dict, teams: dict) -> dict:
    return {
        "id": player_id,
        "name": person.get("name") or f"Player {player_id}",
        "team": abbr(teams, avail.get("team_id") or person.get("team_id")),
        "pos": avail.get("pos") or person.get("position") or "",
        "min": "",
        "starter": avail.get("role") == "starter",
        "role": avail.get("role") or "",
        "rank": avail.get("rank") if avail.get("rank") is not None else 90,
        "avail": avail.get("status") or "",
        "avail_label": avail.get("label") or "",
        "avail_note": avail.get("detail") or "",
        "stat": None,
        "props": [],
    }


def display_sort_key(row: dict, upcoming: bool, away: str = "", home: str = ""):
    if not upcoming:
        return row_sort_key(row)
    if row.get("team") == away:
        side = 0
    elif row.get("team") == home:
        side = 1
    else:
        side = 2
    role_order = {"starter": 0, "rotation": 1}.get(row.get("role") or "", 2)
    rank = row.get("rank") if row.get("rank") is not None else 90
    if row.get("avail") == "out":
        return (3, side, role_order, rank, row["name"])
    return (side, role_order, rank, row["name"])


def row_sort_key(row: dict):
    points = next((prop for prop in row["props"] if prop["c"] == "pts"), None)
    line = 0
    if points and points.get("line"):
        try:
            line = float(str(points["line"]).replace("+", ""))
        except ValueError:
            line = 0
    return (-line, row["name"])


def abbr(teams: dict, team_id: str | None) -> str:
    if not team_id:
        return ""
    team = teams.get(str(team_id))
    return team["abbr"] if team else str(team_id)


def played_minutes(stat: dict) -> float | None:
    seconds = stat.get("seconds") or 0
    if seconds <= 0:
        return None
    return round(seconds / 60, 1)


def expected_minutes(stat: dict) -> float | None:
    # The box score has minutes played and no expected-minutes field.
    # The chart uses this slot when a later feed stores the number.
    raw = stat.get("expected_minutes")
    if raw in (None, ""):
        return None
    try:
        return round(float(raw), 1)
    except (TypeError, ValueError):
        return None


def _attach_box_logs(logs, history) -> None:
    """Every played game, not only nights that had a posted line."""
    for player_id, rows in history.items():
        ordered = sorted(
            rows,
            key=lambda row: (row["slate_date"] or "", row["tip_utc"] or "", row["game_id"] or ""),
        )
        series = []
        opp = {}
        for row in ordered:
            if (row["seconds"] or 0) <= 0 or row["pts"] is None:
                continue
            opponent = row.get("opponent") or ""
            if opponent and row.get("slate_date"):
                opp[row["slate_date"]] = opponent
            series.append([
                row["slate_date"],
                row["pts"],
                row["reb"],
                row["ast"],
                row["fg3m"],
                row["stl"],
                row["blk"],
                row["fga"],
                row["fg3a"],
                opponent,
            ])
        bucket = logs.setdefault(player_id, {})
        if series:
            bucket["box"] = series
        if opp:
            bucket["opp"] = opp


def _attach_fg3a_logs(logs, history) -> None:
    """Player-page 3PA chart from box scores. Not a betting market."""
    for player_id, rows in history.items():
        ordered = sorted(
            rows,
            key=lambda row: (row["slate_date"] or "", row["tip_utc"] or "", row["game_id"] or ""),
        )
        series = []
        for row in ordered:
            if (row["seconds"] or 0) <= 0 or row["pts"] is None:
                continue
            attempts = row.get("fg3a")
            if attempts is None or not row.get("slate_date"):
                continue
            series.append([row["slate_date"], None, None, attempts, None])
        if series:
            logs.setdefault(player_id, {})["fg3a"] = series


def _box_actual(row: dict, code: str):
    if code == "pra":
        pts, reb, ast = row.get("pts"), row.get("reb"), row.get("ast")
        if pts is None or reb is None or ast is None:
            return None
        return pts + reb + ast
    value = row.get(code)
    return value if value is not None else None


def _fill_core_logs_from_box(logs, history) -> None:
    """Fill gaps in prop charts with box-score actuals for nights the book skipped.

    Player charts are built from graded O/U lines. When DraftKings only posts
    milestones (or nothing) for a market that night, that game used to drop out
    of the series — and a zero night omitted makes the chart look healthier than
    the box score. Backfill actuals with a null line/result so the point shows.
    Only markets that already have at least one graded line are filled, so we
    do not invent charts for markets the book never posted on the player.
    """
    for player_id, rows in history.items():
        bucket = logs.get(player_id)
        if not bucket:
            continue
        ordered = sorted(
            rows,
            key=lambda row: (row["slate_date"] or "", row["tip_utc"] or "", row["game_id"] or ""),
        )
        for code in CORE_OU:
            series = bucket.get(code)
            if not series:
                continue
            seen = {row[0] for row in series}
            added = False
            for row in ordered:
                if (row["seconds"] or 0) <= 0 or row["pts"] is None:
                    continue
                slate = row.get("slate_date")
                if not slate or slate in seen:
                    continue
                actual = _box_actual(row, code)
                if actual is None:
                    continue
                series.append([slate, None, None, actual, None])
                seen.add(slate)
                added = True
            if added:
                series.sort(key=lambda item: item[0] or "")


def write_json(path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def rate_style(over: int, under: int) -> str:
    sample = over + under
    if sample < 3:
        return "background:#2c3344;color:#c5ccda"
    rate = over / sample
    red, green, blue = 232, 92, 108
    target = (61, 196, 132)
    mix_r = int(red + (target[0] - red) * rate)
    mix_g = int(green + (target[1] - green) * rate)
    mix_b = int(blue + (target[2] - blue) * rate)
    return f"background:rgb({mix_r},{mix_g},{mix_b});color:#10140f"


def record_text(counts: dict, kind: str) -> str:
    if kind == "yes":
        yes = counts.get("y", 0)
        no = counts.get("n", 0)
        sample = yes + no
        if not sample:
            return ""
        return f"{yes}-{no}"
    over = counts.get("o", 0)
    under = counts.get("u", 0)
    push = counts.get("p", 0)
    sample = over + under + push
    if not sample:
        return ""
    text = f"{over}-{under}"
    if push:
        text += f"-{push}"
    return text


def write_snapshot(
    manifest,
    season_rows,
    league,
    blotter,
    by_date,
    props_by_game,
    stats_by_game,
    teams,
    players,
    avail_by_game,
    history,
    anchor_days,
    wire_days=None,
) -> None:
    upcoming = [item["date"] for item in manifest["dates"] if item["scheduled"]]
    focus_dates = upcoming[-3:] if upcoming else manifest["dates"][-1:]
    leaders = []
    for row in season_rows:
        counts = row["markets"].get("pts") or {}
        sample = counts.get("o", 0) + counts.get("u", 0)
        if sample < 5:
            continue
        leaders.append((counts.get("o", 0) / sample, sample, row))
    leaders.sort(key=lambda item: (-item[0], -item[1], item[2]["name"]))

    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Prop Comp snapshot</title>",
        '<link rel="stylesheet" href="styles.css">',
        "</head>",
        "<body>",
        '<header class="top">',
        '<div><p class="mark">Prop Comp</p><h1>Season snapshot</h1></div>',
        f"<p class=\"meta\">Updated {escape(manifest['generated_at'])} ET<br>{escape(manifest['source'])}</p>",
        "</header>",
        '<p class="jump"><a href="index.html">Open the interactive board</a></p>',
        '<section class="panel">',
        f"<h2>{manifest['counts']['final']} finals, {manifest['counts']['props']} stored props</h2>",
        '<div class="bars">',
    ]
    for market in CORE_MARKETS:
        counts = league.get(market["code"]) or {}
        if market["code"] in YES_CODES:
            yes = counts.get("y", 0)
            no = counts.get("n", 0)
            sample = yes + no
            width = 0 if not sample else round(100 * yes / sample)
            label = f"{yes}-{no}" if sample else "n/a"
        else:
            over = counts.get("o", 0)
            under = counts.get("u", 0)
            sample = over + under
            width = 0 if not sample else round(100 * over / sample)
            label = f"{over}-{under}" if sample else "n/a"
        parts.append(
            "<div class=\"bar-row\">"
            f"<span>{escape(market['label'])}</span>"
            f"<span class=\"track\"><span class=\"fill\" style=\"width:{width}%\"></span></span>"
            f"<span class=\"rec\">{width}% {escape(label)}</span>"
            "</div>"
        )
    parts.append("</div></section>")
    parts.append('<section class="panel"><h2>Points over rate, at least 5 graded games</h2>')
    parts.append(leaders_table(leaders[:40]))
    parts.append("</section>")
    parts.append('<section class="panel"><h2>Every final, main-line overs and unders</h2><div class="blotter">')
    for game in blotter:
        parts.append(
            "<a class=\"game-link\" href=\"index.html#/board/"
            f"{escape(game['date'])}\">"
            f"<span>{escape(game['date'][5:])}</span>"
            f"<span>{escape(game['away'])} {game['away_score']}</span>"
            f"<span>{escape(game['home'])} {game['home_score']}</span>"
            f"<span>{game['over']}-{game['under']}</span>"
            "</a>"
        )
    parts.append("</div></section>")
    for slate in focus_dates:
        parts.append(f'<section class="panel"><h2>{escape(slate)} lines</h2>')
        parts.append(static_wire((wire_days or {}).get(slate)))
        parts.append(static_anchor(anchor_days.get(slate)))
        packed_games = []
        for game in by_date.get(slate, []):
            packed = pack_game(
                game,
                props_by_game.get(game["id"], []),
                stats_by_game.get(game["id"], {}),
                teams,
                players,
                avail_by_game.get(game["id"], []),
                history,
            )
            packed_games.append(packed)
            parts.append(static_game(packed))
        if packed_games:
            parts.append(static_card(slate_card(packed_games, history)))
        else:
            parts.append("<p>No games on this slate.</p>")
        parts.append("</section>")
    parts.append(
        '<footer class="foot">Lines are the DraftKings open and current number ESPN still publishes. '
        "The two prices are the two sides of that number. ESPN does not label which price is the over. "
        "A player who did not play is void, not a miss. "
        '<a href="index.html">Interactive board</a></footer></body></html>'
    )
    (DOCS / "snapshot.html").write_text("\n".join(parts), encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")


def leaders_table(leaders) -> str:
    columns = [market for market in CORE_MARKETS if market["code"] in CORE_OU or market["code"] in YES_CODES]
    head = "".join(f"<th>{escape(market['label'])}</th>" for market in columns)
    body = []
    for _rate, _sample, row in leaders:
        cells = [f"<td class=\"name\">{escape(row['team'])} {escape(row['name'])}</td>"]
        for market in columns:
            counts = row["markets"].get(market["code"]) or {}
            kind = "yes" if market["code"] in YES_CODES else "ou"
            text = record_text(counts, kind)
            if kind == "yes":
                style = rate_style(counts.get("y", 0), counts.get("n", 0))
            else:
                style = rate_style(counts.get("o", 0), counts.get("u", 0))
            cells.append(f"<td style=\"{style}\">{escape(text)}</td>" if text else "<td></td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div class="table-wrap"><table class="heat"><thead><tr><th>Player</th>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def static_game(game: dict) -> str:
    score = ""
    if game["status"] == "final":
        score = f"{game['away_score']}-{game['home_score']} final"
    elif game["status"] == "live":
        score = f"{game['away_score']}-{game['home_score']} live"
    else:
        score = "lines"
    meta = " ".join(
        bit
        for bit in [game.get("spread") or "", f"total {game['total']}" if game.get("total") else ""]
        if bit
    )
    columns = CORE_MARKETS
    head = "".join(f"<th>{escape(market['label'])}</th>" for market in columns)
    body = []
    if not game["rows"]:
        body.append('<tr><td class="name" colspan="10">Lines are not posted yet.</td></tr>')
    for row in game["rows"]:
        tag = status_tag(row)
        star = row_star(row)
        cells = [
            f"<td class=\"name\">{escape(row['team'])} {escape(row['name'])} {tag}{star}</td>"
        ]
        indexed = {prop["c"]: prop for prop in row["props"] if prop["k"] != "milestone"}
        for market in columns:
            prop = indexed.get(market["code"])
            cells.append(f"<td>{static_cell(prop)}</td>")
        extras = [prop for prop in row["props"] if prop["c"] not in {market["code"] for market in columns}]
        extra_html = ""
        if extras:
            bits = []
            for prop in extras:
                why = " ".join(prop.get("why") or [])
                star = f' <span class="star" title="{escape(why)}">★</span>' if why else ""
                bits.append(
                    f"<li>{escape(prop['m'])} {escape(prop.get('line') or '')} "
                    f"{escape(result_word(prop['r']))}{star}</li>"
                )
            extra_html = (
                '<tr class="extra"><td colspan="10"><details><summary>'
                f"{len(extras)} more lines</summary><ul>"
                + "".join(bits)
                + "</ul></details></td></tr>"
            )
        row_class = {"out": "out", "risk": "risk"}.get(row.get("avail") or "", "")
        body.append(f"<tr class=\"{row_class}\">" + "".join(cells) + "</tr>" + extra_html)
    return (
        '<article class="game">'
        f"<h3>{escape(game['away'])} at {escape(game['home'])}</h3>"
        f"<p class=\"meta\">{escape(score)} {escape(meta)}</p>"
        '<div class="table-wrap"><table><thead><tr><th>Player</th>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div></article>"
    )


def static_cell(prop: dict | None) -> str:
    if not prop:
        return ""
    line = escape(prop.get("line") or "")
    result = prop.get("r") or "pending"
    actual = prop.get("act")
    actual_text = "" if actual is None else escape(str(actual))
    word = escape(result_word(result))
    css = {"over": "hit", "yes": "hit", "under": "miss", "no": "miss", "push": "push", "void": "void"}.get(
        result, "wait"
    )
    open_line = f" open {escape(prop['open'])}" if prop.get("open") else ""
    prices = " / ".join(escape(prop[key]) for key in ("a", "b") if prop.get(key))
    price_bit = f"<small>{prices}</small>" if prices else ""
    why = " ".join(prop.get("why") or [])
    star = f'<span class="star" title="{escape(why)}">★</span>' if why else ""
    return f'<span class="cell {css}">{star}{actual_text} <b>{word} {line}</b>{open_line}{price_bit}</span>'


def status_tag(row: dict) -> str:
    if row.get("avail") == "out":
        return '<span class="tag out">OUT</span>'
    if row.get("avail") == "risk":
        label = escape(row.get("avail_label") or "RISK")
        note = escape(row.get("avail_note") or "")
        return f'<span class="tag risk" title="{note}">{label}</span>'
    if row.get("role") == "starter":
        return '<span class="tag start">START</span>'
    return ""


def row_star(row: dict) -> str:
    reasons = []
    for prop in row.get("props") or []:
        if prop.get("why"):
            reasons.append(f"{prop['m']} {prop.get('line') or ''}: {' '.join(prop['why'])}")
    if not reasons:
        return ""
    return f'<span class="star" title="{escape(" ".join(reasons))}">★</span>'


def static_wire(payload: dict | None) -> str:
    """Tonight's trades, outs, and headlines as a plain list."""
    items = (payload or {}).get("items") or []
    if not items:
        return ""
    parts = ['<div class="card-block"><h3>Wire</h3>']
    parts.append(
        '<p class="card-note">Trades, debuts, big outs, and ESPN headlines that can move volume before tip.</p>'
    )
    parts.append("<ul>")
    for item in items:
        title = escape(item.get("title") or "")
        note = escape(item.get("note") or "")
        tag = escape(item.get("tag") or item.get("kind") or "Note")
        url = item.get("url")
        head = f'<a href="{escape(url)}">{title}</a>' if url else title
        parts.append(f"<li><b>{tag}.</b> {head}{f' — {note}' if note else ''}</li>")
    parts.append("</ul></div>")
    return "".join(parts)


def static_anchor(day: dict | None) -> str:
    """Tonight's picks as a plain table: the line, then the rung under it and the rung over it."""
    if not day:
        return ""
    legs = {
        (leg["game"], leg["id"], leg["code"]): leg
        for game in (day.get("games") or {}).values()
        for leg in game.get("legs") or []
    }
    picks = [legs[key] for ref in day.get("picks") or [] if (key := (ref["game"], ref["id"], ref["code"])) in legs]
    parts = ['<div class="card-block"><h3>Shine picks</h3>']
    parts.append(
        '<p class="card-note">One market per player: the mix of points, rebounds, and assists that holds when one category goes quiet. '
        "Shine is that number. Safe is a lower rung of the same market, not a different stat. "
        "Five legs. Favored lead and support scorers, ranked by season clear and predictive edge.</p>"
    )

    def rung(leg: dict, tier: str) -> str:
        index = (leg.get("play") or {}).get(tier)
        if index is None:
            return ""
        peg = leg["pegs"][index]
        chance = f", {peg['est'] * 100:.0f}%" if peg.get("est") is not None else ""
        price = f" {peg['price']}" if peg.get("price") else ""
        mark = "" if peg.get("hit") is None else (" hit" if peg["hit"] else " miss")
        return f"{_card_num(peg['line'])}+{price}{chance}{mark}"

    def over(leg: dict) -> str:
        index = (leg.get("play") or {}).get("main")
        peg = leg["pegs"][index] if index is not None else {}
        return f"{peg.get('price') or 'not posted'}"

    def season(leg: dict) -> str:
        index = (leg.get("play") or {}).get("main")
        return f"{leg['pegs'][index]['k']}/{leg['n']}" if index is not None else ""

    def result(leg: dict) -> str:
        if leg.get("hit") is None:
            return "pending"
        return f"{'over' if leg['hit'] else 'under'} ({_card_num(leg.get('act'))})"

    parts.append(_card_table(
        picks,
        ["Pick", "Player", "Against", "Over", "Price", "Chance", "Setup", "Season", "Average", "Safer", "Reach", "Result"],
        lambda leg: [
            str(leg.get("pick") or ""),
            f"{leg['team']} {leg['name']}",
            leg.get("opp") or "",
            f"{_card_num(leg.get('line'))} {leg.get('short') or ''}",
            over(leg),
            f"{leg['p_over'] * 100:.0f}%" if leg.get("p_over") is not None else "",
            f"{(leg.get('setup') or {}).get('score', 0):+d}",
            season(leg),
            _card_num(leg.get("mean")),
            rung(leg, "safer"),
            rung(leg, "reach"),
            result(leg),
        ],
    ))
    for leg in picks:
        copy = leg.get("writeup") or []
        if not copy:
            continue
        parts.append(
            f"<p class=\"card-note\"><b>{escape(leg['name'])} {escape(leg.get('short') or '')}.</b> "
            f"{escape(' '.join(copy))}</p>"
        )
    parts.append("</div>")
    return "".join(parts)


def static_card(card: dict) -> str:
    parts = ['<div class="card-block"><h3>Clear stars</h3>']
    parts.append(
        "<p class=\"card-note\">The main-line screen behind the stars in the tables above. "
        "A star needs five prior games, an 80% clear rate, "
        "the last five median over the number, a cushion under 4.5, and a number that has not risen by a point. "
        "Blocks are not starred. Threes at 1.5 and up and assists at 3.5 and up do not star. "
        "Sorted by clear rate, high to low. Missed gates show on Status for numbers that do not star.</p>"
    )
    parts.append(_card_table(
        card.get("stars") or [],
        ["Player", "Game", "Market", "Cap", "Last 5", "Median", "Clear", "Posted", "Status"],
        lambda item: [
            f"{item['team']} {item['name']}",
            _game_label(item),
            item.get("label") or "",
            _card_num(item.get("cap")),
            _card_num(item.get("avg")),
            _card_num(item.get("median")),
            f"{round((item.get('rate') or 0) * 100)}%",
            _card_num(item.get("posted")) if item.get("posted") is not None else "waiting",
            (
                "Clears every gate."
                if item.get("ready")
                else (
                    "Missed: " + "; ".join(item.get("missed") or []) + "."
                    if item.get("missed")
                    else (item.get("note") or "")
                )
            ),
        ],
    ))
    parts.append("</div>")
    return "".join(parts)


def _game_label(item: dict) -> str:
    """AWAY (rec) @ HOME (rec), total, SPREAD — same syntax as the live Board card."""
    raw = str(item.get("game") or "")
    parts = re.split(r"\s+(?:at|@)\s+", raw, maxsplit=1)
    away = (parts[0] if parts else "").strip()
    home = (parts[1] if len(parts) > 1 else "").strip()
    rec_parts = [bit.strip() for bit in str(item.get("records") or "").split("/")]
    away_rec = ""
    home_rec = ""
    if rec_parts:
        match = re.search(r"(\d+\s*-\s*\d+)", rec_parts[0])
        away_rec = match.group(1).replace(" ", "") if match else ""
    if len(rec_parts) > 1:
        match = re.search(r"(\d+\s*-\s*\d+)", rec_parts[1])
        home_rec = match.group(1).replace(" ", "") if match else ""
    left = f"{away} ({away_rec})" if away and away_rec else away
    right = f"{home} ({home_rec})" if home and home_rec else home
    bits = []
    if left or right:
        bits.append(f"{left} @ {right}".strip(" @"))
    total = item.get("total")
    if total not in (None, ""):
        bits.append(_card_num(total))
    spread = item.get("spread") or ""
    if spread:
        bits.append(spread)
    return ", ".join(bits) if bits else raw


def _card_table(rows: list[dict], headers: list[str], cells) -> str:
    if not rows:
        return "<p class=\"card-note\">None on this slate.</p>"
    limited = rows[:15]
    note = ""
    if len(rows) > 15:
        note = f"<p class=\"card-note\">Showing top 15 of {len(rows)}.</p>"
    head = "".join(f"<th>{escape(header)}</th>" for header in headers)
    body = []
    for item in limited:
        body.append("<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in cells(item)) + "</tr>")
    return (
        f"{note}<div class=\"table-wrap\"><table><thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


def _card_num(value) -> str:
    if value is None:
        return ""
    text = f"{float(value):.1f}"
    if text.endswith(".0"):
        return text[:-2]
    return text


def result_word(result: str) -> str:
    return {
        "over": "o",
        "under": "u",
        "push": "push",
        "yes": "yes",
        "no": "no",
        "void": "void",
        "pending": "line",
        "ungraded": "line",
    }.get(result, result)
