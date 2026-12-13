"""Lookup tables that stay beside the board.

The hourly sync rewrites these files. A Google Sheet can pull them with
IMPORTDATA, so the backfill and the later slates stay in one place.
"""

from __future__ import annotations

import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

from propcomp.db import DOCS, connect
from propcomp.signals import cold_line, heat_score, hot_night

CORE = ("pts", "reb", "ast", "fg3m", "pra", "stl", "blk")
LABELS = {
    "pts": "Points",
    "reb": "Rebounds",
    "ast": "Assists",
    "fg3m": "Threes",
    "pra": "PRA",
    "stl": "Steals",
    "blk": "Blocks",
}
SHEET = DOCS / "data" / "sheet"


def publish(conn) -> None:
    teams = {row["id"]: row["abbr"] for row in conn.execute("SELECT id, abbr FROM teams")}
    names = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM players")}
    history = _history(conn, teams)
    days = _days()
    SHEET.mkdir(parents=True, exist_ok=True)
    _write(SHEET / "guide.csv", _guide())
    _write(SHEET / "board.csv", _board_rows(days, history))
    line_rows = _line_rows(days, history)
    _write(SHEET / "lines.csv", line_rows)
    _write(SHEET / "overs.csv", _over_rows(line_rows))
    _write(SHEET / "logs.csv", _log_rows(history, names))
    pair_rows = _pair_rows(history, names)
    _write(SHEET / "pairs.csv", pair_rows)
    _write(SHEET / "grades.csv", _grade_rows(days))
    marked = _marked_pairs(days, pair_rows)
    _write_json(DOCS / "data" / "pairs.json", marked)
    from propcomp.share import publish as publish_shares

    publish_shares(conn)
    print(
        f"Sheet tables: {len(pair_rows) - 1} teammate pairs, "
        f"{len(list(SHEET.glob('*.csv')))} files"
    )


def _history(conn, teams: dict[str, str]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    rows = conn.execute(
        """
        SELECT pg.player_id, pg.team_id, pg.minutes, pg.seconds, pg.starter,
               pg.pts, pg.reb, pg.ast, pg.fg3m, pg.fg3a, pg.stl, pg.blk, pg.fgm, pg.fga,
               g.slate_date, g.home_id, g.away_id, g.away_score, g.home_score, g.tip_utc
        FROM player_games pg
        JOIN games g ON g.id = pg.game_id
        WHERE g.status = 'final' AND pg.seconds > 0
        ORDER BY g.slate_date, g.tip_utc, g.id
        """
    )
    for row in rows:
        item = dict(row)
        item["team"] = teams.get(item["team_id"]) or ""
        opponent_id = item["away_id"] if item["team_id"] == item["home_id"] else item["home_id"]
        item["opp_id"] = opponent_id
        item["opponent"] = teams.get(opponent_id) or ""
        item["home"] = "home" if item["team_id"] == item["home_id"] else "away"
        item["pra"] = _sum(item["pts"], item["reb"], item["ast"])
        grouped[item["player_id"]].append(item)
    return grouped


def _days() -> list[dict]:
    import json

    found = []
    for path in sorted((DOCS / "data" / "days").glob("*.json")):
        found.append(json.loads(path.read_text(encoding="utf-8")))
    return found


def _guide() -> list[list]:
    from propcomp.share import guide_rows

    return [
        ["Topic", "Meaning", "What to do"],
        [
            "Where this comes from",
            "These tabs are rewritten when the board syncs. Open the tab, filter a column, and the rows match the site.",
            "Use Board for tonight's card. Use Lines to search a player or filter Hot night / Heat. Use Logs for the box score. Use Pairs before you stack teammates. Use Shares for points/rebounds/assists mix and Share proj for tonight's projected cut.",
        ],
        [
            "Shine picks",
            "The site's nightly picks. A top-three scorer on his team whose number is low for tonight: under his recent lines, moved down, on the road, under his average, or teammates out. Ranked by the chance of going over the main line. Points, PRA, P+R and P+A only.",
            "They lead each date on Board as Shine pick. Line shows the over and its price. Detail gives the safer rung under the line and the reach rung over it. The record and the coverage map are on the site.",
        ],
        [
            "Mean and median",
            "The average is pulled up by a big game. The median is the middle game. The board already requires the last five median to sit over the number.",
            "If the average is above the median, the typical game is quieter than the average. Do not treat the average as the line.",
        ],
        [
            "Skew",
            "Season skew is the average minus the median across games already played. A positive number is a right tail: a few monster games. NBA counting stats usually gap by well under a point. Football yardage gaps are larger.",
            "A gap under a point is ordinary. It does not add a star and it does not cancel one.",
        ],
        [
            "Standard deviation",
            "This is how far a typical last-five game sat from that average. A wide number means the same line can miss on an ordinary night.",
            "Read it next to the cushion. A one-point cushion inside a wide spread is a thin edge.",
        ],
        [
            "Last 10 min",
            "Average minutes over the ten games before that slate. It is blank until a player has ten played games.",
            "Use it as the minute base. It does not move a star or a path call.",
        ],
        [
            "Threes",
            "A 0.5 three is one make. The clear rate means he made at least one, and the 3.5 cushion does not bind. Through Nov 22 that group cashed 19 of 29. Threes at 1.5 and up cashed 36 of 72.",
            "A 0.5 can stay a star and still miss about one night in three. Bet it as a single. Do not parlay a three at 1.5 or higher. The higher number does not star.",
        ],
        [
            "Assists",
            "Ready-star assists cashed 15 of 25 at 2.5 and 15 of 33 at 3.5 and higher.",
            "A 2.5 can star and stays a single. A 3.5 or higher does not star.",
        ],
        [
            "Parlay",
            "The parlay is two rebounds or steals, in two different games. A day-to-day tag stays off it.",
            "A 0.5 three and a 2.5 assist stay singles. Do not pair a player's points with his own PRA.",
        ],
        [
            "Grades",
            "Each ready star is graded after the game. Cleared means the posted over won.",
            "Read this tab before adding a rule. A rule has to beat the current strict over on slates it did not see.",
        ],
        [
            "Same-game pairs",
            "The board only shows a positive link from one player's assists to a teammate's points. An inverse link on the same stat, such as two scorers moving in opposite directions, stays off that section.",
            "Eight to fourteen shared games is a short sample. Use the pair as a stacking check at the bottom of the card. It is not a star. The number columns here keep the raw correlations.",
        ],
        [
            "Path calls and stars",
            "A path call is a strong over or a strong under. A clear star is the over side, and the posted number still has to clear every gate.",
            "The Board tab copies those sections. The site remains the place the call is explained.",
        ],
        [
            "Refresh",
            "The sheet copies these files when the board syncs.",
            "The board syncs every hour, and every half hour from 10am to 8pm Pacific. The sheet follows on the next publish.",
        ],
        [
            "Low and high",
            "The lowest and highest of that stat over the last 10 played games, or fewer when that is all he has played.",
            "Read it beside the line. It does not move a star.",
        ],
        [
            "Over by",
            "On Lines, how far the actual sat above the posted number, as a fraction of that number. 0.3 means 30% over. Rows that clear by 30% or more are highlighted green.",
            "Scan the green rows for big clears. Filter Over by for 0.3 and up once that column is on the tab. Blank means the game is not graded yet.",
        ],
        [
            "Cold line",
            "The last three games sit under his longer mean, the minutes and the attempts held, and the posted number followed the cold stretch down. Through Nov 23 this cashed 13 of 23.",
            "It is a look on the board, marked cold. It is not a star and it does not raise the hit rate of the book.",
        ],
        [
            "Hot night",
            "A separate upside look from clear stars. Starter, 30-minute base, stable minutes, last-10 high at least two last-five SDs above the line, season clear at least 50%, cushion not worse than a point under, either a wider season spread or a 2.5 SD ceiling, and a meaningful line floor (points 12, PRA 20, reb 5, ast 2.5, steals 1). Points and PRA also need recent shot volume to hold. Opponent H2H and role absorbers can block or boost. Holdout after Nov 15 cashed 96 of 167 and cleared by a full last-five SD on 54 of 167.",
            "Use it next to clear stars when building a parlay. Scan Heat on Lines, or the Hot night section on Board. It is a look for an outsized clear, not a 70% gate.",
        ],
        [
            "Clear stars",
            "Five prior games, 80% season clear, last-five median over the number, cushion under 4.5, number not risen by a point. Opponent matchup is a hard screen: H2H under the number blocks; a Sabonis/Wembanyama-style rebound or assist absorber blocks; favorites and better records get weight on scoring. Blowout-script gate (Dec 10 CLE@MIA): a toss-up spread with an L8 form cliff, rested opp alpha, or H2H demolition blocks dog minutes props. Threes need 4+ attempt volume. Posted numbers juiced 2+ over the soft clearable cap stay off. Sorted by clear rate, high to low.",
            "Read Matchup / missed gates on the board. Fail H2H, role soak, blowout script, low 3PA volume, or juiced-vs-cap and it stays off even when the season profile looks clean.",
        ],
        [
            "Matchup",
            "Every prior game vs this opponent feeds H2H. Role leaders on the other team (rebounds, assists) are checked against his recent average. Team spread and entering records mark dominant vs dog scripts. Blowout script adds tiny-spread + form/rest/H2H demolition fades for the weaker side. History covers upsets when H2H still clears.",
            "Treat a matchup or blowout-script block as final. Prefer overs where H2H and role equity line up with the number, and skip dog volume in fake toss-ups.",
        ],
        [
            "Points leads",
            "Favored-team points overs ranked for parlays. Takes the side laying points, keeps the season points lead (or promotes #2 when #1 is out / day-to-day), requires H2H on/near season average and a held team-points share vs tonight's opponent, then a healthy median / H2H / vacancy margin over the posted line. Rest is a soft bias: prefer fresh legs when ranking, but a back-to-back is not a hard block (Joe and Murphy cleared on B2Bs Nov 30).",
            "Use the Points leads section on Board / the site card for points parlays. Green flag means a primary scorer is out or questionable. Rest and B2B show in the note.",
        ],
    ] + guide_rows()


def _grade_rows(days: list[dict]) -> list[list]:
    header = ["Date", "Player", "Team", "Market", "Line", "Result", "Actual", "Cleared"]
    rows = [header]
    for day in days:
        played = {}
        for game in day.get("games") or []:
            for row in game.get("rows") or []:
                for prop in row.get("props") or []:
                    if prop.get("k") == "milestone":
                        continue
                    played[(row.get("id"), prop.get("c"))] = prop
        for item in (day.get("card") or {}).get("stars") or []:
            if not item.get("ready"):
                continue
            prop = played.get((item.get("id"), item.get("code"))) or {}
            result = prop.get("r") or ""
            if result not in {"over", "under", "push"}:
                continue
            rows.append([
                day["date"],
                item.get("name") or "",
                item.get("team") or "",
                item.get("label") or "",
                item.get("posted") if item.get("posted") is not None else "",
                result,
                prop.get("act") if prop.get("act") is not None else "",
                "yes" if result == "over" else "no",
            ])
    return rows


def _anchor_picks(day: dict) -> list[dict]:
    anchor = day.get("anchor") or {}
    legs = {
        (leg["game"], leg["id"], leg["code"]): leg
        for game in (anchor.get("games") or {}).values()
        for leg in game.get("legs") or []
    }
    return [
        legs[key]
        for ref in anchor.get("picks") or []
        if (key := (ref["game"], ref["id"], ref["code"])) in legs
    ]


def _board_rows(days: list[dict], history: dict[str, list[dict]]) -> list[list]:
    header = [
        "Date", "Section", "Game", "Team", "Player", "Record", "Spread", "Total", "Market", "Line", "Call",
        "Last 5 average", "Last 5 median", "Season skew", "Last 5 spread", "Clear", "Detail",
        "Last 10 min", "Low", "High", "Cold line", "Heat", "Hot night",
    ]
    rows = [header]
    for day in days:
        card = day.get("card") or {}
        slate = day["date"]
        for leg in _anchor_picks(day):
            play = leg.get("play") or {}
            pegs = leg.get("pegs") or []
            main = pegs[play["main"]] if play.get("main") is not None else None
            if not main:
                continue
            shape = _shape(history.get(leg["id"]) or [], slate, leg["code"])
            notes = [f"Over in {main['k']} of {leg['n']} games, {main['k10']} of the last ten."]
            if leg.get("p_over") is not None:
                notes.append(f"Estimated chance {leg['p_over'] * 100:.0f}%.")
            notes.append(f"Edge {(leg.get('setup') or {}).get('score', 0):+d}.")
            if leg.get("p_pred") is not None:
                notes.append(f"Predictive clear {leg['p_pred'] * 100:.0f}%.")
            for tier, word in (("safer", "Safer"), ("reach", "Reach")):
                if play.get(tier) is not None:
                    peg = pegs[play[tier]]
                    price = peg.get("price") or "no price"
                    notes.append(f"{word}: {peg['line']:g}+ at {price}, cleared {peg['k']} of {leg['n']}.")
            mark = leg.get("line")
            mark_text = (
                f"{mark:g} at {main['price'] or 'no price'}"
                if mark is not None
                else f"no line yet · mark {main['line']:g}"
            )
            rows.append([
                slate, "Shine pick", f"{leg['team']} vs {leg['opp']}", leg["team"], leg["name"],
                "", "", "",
                leg["label"], mark_text, f"Over, pick {leg['pick']}",
                shape["mean"], shape["median"], shape["skew"], shape["spread"],
                _percent(main["k"] / leg["n"]),
                " ".join(notes),
                _last_minutes(history.get(leg["id"]) or [], slate),
                *_extra(history.get(leg["id"]) or [], slate, leg["code"], leg.get("line")),
            ])
        for item in card.get("calls") or []:
            shape = _shape(history.get(item.get("id")) or [], slate, _code(item.get("label")))
            rows.append([
                slate, "Path call", item.get("game") or "", item.get("team") or "", item.get("name") or "",
                "", "", "",
                item.get("label") or "", item.get("line") or "",
                "Under" if item.get("side") == "U" else "Over",
                shape["mean"], shape["median"], shape["skew"], shape["spread"],
                _percent(item.get("rate")),
                item.get("why") or "",
                _last_minutes(history.get(item.get("id")) or [], slate),
                *_extra(history.get(item.get("id")) or [], slate, _code(item.get("label")), item.get("line")),
            ])
        for item in card.get("stars") or []:
            shape = _shape(history.get(item.get("id")) or [], slate, item.get("code"))
            rows.append([
                slate, "Clear star", item.get("game") or "", item.get("team") or "", item.get("name") or "",
                item.get("records") or "", item.get("spread") or "",
                item.get("total") if item.get("total") not in (None, "") else "",
                item.get("label") or "", item.get("posted") if item.get("posted") is not None else item.get("cap"),
                "Star" if item.get("ready") else "Cap",
                shape["mean"], shape["median"], shape["skew"], shape["spread"],
                _percent(item.get("rate")), item.get("note") or "",
                _last_minutes(history.get(item.get("id")) or [], slate),
                *_extra(history.get(item.get("id")) or [], slate, item.get("code"), item.get("posted")),
            ])
        for item in card.get("points_leads") or []:
            shape = _shape(history.get(item.get("id")) or [], slate, "pts")
            call = item.get("tier") or "Look"
            if item.get("green"):
                call = f"Green {call}"
            rows.append([
                slate, "Points lead", item.get("game") or "", item.get("team") or "", item.get("name") or "",
                item.get("records") or "", item.get("spread") or "",
                item.get("total") if item.get("total") not in (None, "") else "",
                "Points", item.get("line") if item.get("line") is not None else "",
                call,
                shape["mean"], shape["median"], shape["skew"], shape["spread"],
                _percent(item.get("clear_rate")), item.get("why") or item.get("detail") or "",
                _last_minutes(history.get(item.get("id")) or [], slate),
                *_extra(
                    history.get(item.get("id")) or [],
                    slate,
                    "pts",
                    item.get("line"),
                    starter=bool(item.get("starter")),
                ),
            ])
        for item in card.get("heats") or []:
            shape = _shape(history.get(item.get("id")) or [], slate, item.get("code"))
            rows.append([
                slate, "Hot night", item.get("game") or "", item.get("team") or "", item.get("name") or "",
                item.get("records") or "", item.get("spread") or "",
                item.get("total") if item.get("total") not in (None, "") else "",
                item.get("label") or "", item.get("line") if item.get("line") is not None else "",
                "Look",
                shape["mean"], shape["median"], shape["skew"], shape["spread"],
                _percent(item.get("clear_rate")), item.get("why") or "",
                _last_minutes(history.get(item.get("id")) or [], slate),
                *_extra(
                    history.get(item.get("id")) or [],
                    slate,
                    item.get("code"),
                    item.get("line"),
                    starter=bool(item.get("starter")),
                    heat_value=item.get("heat"),
                    hot_mark=True,
                ),
            ])
        for section, key in (
            ("Points paused", "pauses"),
            ("Minute ramp", "ramps"),
            ("Pregame ceiling", "ceilings"),
            ("Held for the spread", "held"),
        ):
            for item in card.get(key) or []:
                rows.append([
                    slate, section, item.get("game") or "", item.get("team") or "", item.get("name") or "",
                    "", "", "",
                    item.get("label") or "", item.get("cap") if item.get("cap") is not None else "",
                    "", "", "", "", "", "", item.get("detail") or "",
                    _last_minutes(history.get(item.get("id")) or [], slate),
                    *_extra(history.get(item.get("id")) or [], slate, item.get("code") or _code(item.get("label")), None),
                ])
        listed = {
            (item.get("id"), item.get("code") or _code(item.get("label")))
            for item in (card.get("calls") or []) + (card.get("stars") or []) + (card.get("heats") or [])
        }
        for game in day.get("games") or []:
            matchup = f"{game.get('away')} at {game.get('home')}"
            for player in game.get("rows") or []:
                if player.get("avail") == "out":
                    continue
                prior = [item for item in history.get(player.get("id")) or [] if item["slate_date"] < slate]
                starter = bool(player.get("starter") or player.get("role") == "starter")
                team = player.get("team") or ""
                away = game.get("away") or ""
                home = game.get("home") or ""
                opp_abbr = home if team == away else away if team == home else ""
                team_record = game.get("away_record") if team == away else game.get("home_record") if team == home else ""
                opp_record = game.get("home_record") if team == away else game.get("away_record") if team == home else ""
                opp_id = game.get("home_id") if team == away else game.get("away_id") if team == home else None
                team_id = game.get("away_id") if team == away else game.get("home_id") if team == home else None
                heat_kwargs = {
                    "starter": starter,
                    "opp_id": str(opp_id) if opp_id else None,
                    "opp_abbr": opp_abbr or None,
                    "slate": slate,
                    "all_history": history,
                    "spread": game.get("spread"),
                    "team": team,
                    "team_id": str(team_id) if team_id else None,
                    "team_record": team_record or "",
                    "opp_record": opp_record or "",
                }
                for prop in player.get("props") or []:
                    if prop.get("k") != "ou" or prop.get("c") not in CORE:
                        continue
                    if (player.get("id"), prop.get("c")) in listed:
                        continue
                    line = _number(prop.get("line"))
                    found = cold_line(prior, prop.get("c"), line)
                    heat = (
                        hot_night(prior, prop.get("c"), line, **heat_kwargs)
                        if player.get("avail") != "risk"
                        else None
                    )
                    if not found and not heat:
                        continue
                    section = "Hot night" if heat else "Cold line"
                    detail = (heat or found)["why"]
                    if team == away:
                        records = f"{team} {game.get('away_record') or ''} / {home} {game.get('home_record') or ''}".strip()
                    elif team == home:
                        records = f"{team} {game.get('home_record') or ''} / {away} {game.get('away_record') or ''}".strip()
                    else:
                        records = ""
                    rows.append([
                        slate, section, matchup, team, player.get("name") or "",
                        records, game.get("spread") or "",
                        game.get("total") if game.get("total") is not None else "",
                        LABELS.get(prop.get("c"), prop.get("c")), prop.get("line") or "", "Look",
                        "", "", "", "", _percent((heat or {}).get("clear_rate")), detail,
                        _last_minutes(history.get(player.get("id")) or [], slate),
                        *_extra(
                            prior,
                            slate,
                            prop.get("c"),
                            prop.get("line"),
                            already_prior=True,
                            starter=starter,
                            heat_value=(heat or {}).get("heat"),
                            hot_mark=bool(heat),
                        ),
                    ])
    return rows


def _line_rows(days: list[dict], history: dict[str, list[dict]]) -> list[list]:
    header = [
        "Date", "Game", "Team", "Opponent", "Player", "Pos", "Market", "Line",
        "Result", "Actual", "Over by", "Last 5 average", "Last 5 median", "Season skew", "Last 5 spread", "Season clear",
        "Last 10 min", "Low", "High", "Cold line", "Heat", "Hot night",
    ]
    rows = [header]
    for day in days:
        slate = day["date"]
        for game in day.get("games") or []:
            matchup = f"{game.get('away')} at {game.get('home')}"
            for row in game.get("rows") or []:
                prior = [item for item in history.get(row.get("id")) or [] if item["slate_date"] < slate]
                starter = bool(row.get("starter") or row.get("role") == "starter")
                team = row.get("team") or ""
                away = game.get("away") or ""
                home = game.get("home") or ""
                opponent = home if team == away else away
                team_record = game.get("away_record") if team == away else game.get("home_record") if team == home else ""
                opp_record = game.get("home_record") if team == away else game.get("away_record") if team == home else ""
                opp_id = game.get("home_id") if team == away else game.get("away_id") if team == home else None
                matchup_kwargs = {
                    "opp_id": str(opp_id) if opp_id else None,
                    "opp_abbr": opponent or None,
                    "slate": slate,
                    "all_history": history,
                    "spread": game.get("spread"),
                    "team": team,
                    "team_record": team_record or "",
                    "opp_record": opp_record or "",
                }
                for prop in row.get("props") or []:
                    if prop.get("k") != "ou" or prop.get("c") not in CORE:
                        continue
                    shape = _shape(prior, slate, prop.get("c"), line=_number(prop.get("line")), already_prior=True)
                    line = prop.get("line")
                    actual = prop.get("act")
                    rows.append([
                        slate, matchup, team, opponent or "", row.get("name") or "",
                        row.get("pos") or "", LABELS.get(prop.get("c"), prop.get("c")),
                        line if line is not None else "", prop.get("r") or "",
                        actual if actual is not None else "",
                        _over_by(line, actual),
                        shape["mean"], shape["median"], shape["skew"], shape["spread"], shape["clear"],
                        _last_minutes(history.get(row.get("id")) or [], slate),
                        *_extra(
                            prior,
                            slate,
                            prop.get("c"),
                            prop.get("line"),
                            already_prior=True,
                            starter=starter and row.get("avail") != "risk",
                            matchup=matchup_kwargs,
                        ),
                    ])
    return rows


def _log_rows(history: dict[str, list[dict]], names: dict[str, str]) -> list[list]:
    header = [
        "Date", "Team", "Opponent", "Home", "Player", "Minutes", "Points", "Rebounds",
        "Assists", "Threes", "Steals", "Blocks", "FGM", "FGA", "FG%", "PRA",
    ]
    rows = [header]
    for player_id, games in history.items():
        for game in games:
            shots = game.get("fga") or 0
            made = game.get("fgm")
            percent = round(made / shots, 3) if shots and made is not None else ""
            rows.append([
                game["slate_date"], game["team"], game["opponent"], game["home"],
                names.get(player_id) or player_id, _minutes(game),
                _blank(game.get("pts")), _blank(game.get("reb")), _blank(game.get("ast")),
                _blank(game.get("fg3m")), _blank(game.get("stl")), _blank(game.get("blk")),
                _blank(made), _blank(game.get("fga")), percent, _blank(game.get("pra")),
            ])
    rows[1:] = sorted(rows[1:], key=lambda item: (item[0], item[1], item[4]))
    return rows


def _pair_rows(history: dict[str, list[dict]], names: dict[str, str]) -> list[list]:
    header = [
        "Team", "Player A", "Player B", "Shared games", "Points correlation",
        "A points vs B assists", "B points vs A assists", "Read",
    ]
    by_game: dict[tuple, list] = defaultdict(list)
    for player_id, games in history.items():
        for game in games:
            by_game[(game["slate_date"], game["team"])].append((player_id, game))
    series: dict[tuple, dict] = defaultdict(lambda: {"pts": [[], []], "a_ast": [[], []], "b_ast": [[], []]})
    teams: dict[tuple, str] = {}
    for grouped in by_game.values():
        for index, (left_id, left) in enumerate(grouped):
            for right_id, right in grouped[index + 1:]:
                key = tuple(sorted((left_id, right_id)))
                first, second = (left, right) if key[0] == left_id else (right, left)
                bucket = series[key]
                teams[key] = left["team"]
                bucket["pts"][0].append(first.get("pts") or 0)
                bucket["pts"][1].append(second.get("pts") or 0)
                bucket["a_ast"][0].append(first.get("pts") or 0)
                bucket["a_ast"][1].append(second.get("ast") or 0)
                bucket["b_ast"][0].append(second.get("pts") or 0)
                bucket["b_ast"][1].append(first.get("ast") or 0)
    rows = [header]
    for key, bucket in series.items():
        count = len(bucket["pts"][0])
        if count < 8:
            continue
        points = _corr(*bucket["pts"])
        a_ast = _corr(*bucket["a_ast"])
        b_ast = _corr(*bucket["b_ast"])
        rows.append([
            teams.get(key) or "",
            names.get(key[0]) or key[0],
            names.get(key[1]) or key[1],
            count,
            _round(points),
            _round(a_ast),
            _round(b_ast),
            _pair_read(names.get(key[0]) or key[0], names.get(key[1]) or key[1], points, a_ast, b_ast, count),
        ])
    rows[1:] = sorted(rows[1:], key=lambda item: (-abs(item[4] or 0), item[0], item[1], item[2]))
    return rows


def _marked_pairs(days: list[dict], pair_rows: list[list]) -> dict:
    by_team: dict[tuple, list] = defaultdict(list)
    for row in pair_rows[1:]:
        by_team[(row[0], row[1])].append(row)
        by_team[(row[0], row[2])].append(row)
    marked = {}
    for day in days:
        card = day.get("card") or {}
        active = {}
        for game in day.get("games") or []:
            for row in game.get("rows") or []:
                if row.get("avail") == "out":
                    continue
                active[(row.get("team"), row.get("name"))] = True
        focus = {}
        for item in card.get("calls") or []:
            focus[(item.get("team"), item.get("name"))] = True
        for item in card.get("stars") or []:
            if item.get("ready"):
                focus[(item.get("team"), item.get("name"))] = True
        notes = []
        seen = set()
        for team, name in focus:
            best = None
            best_strength = 0
            for row in by_team.get((team, name), []):
                other = row[2] if row[1] == name else row[1]
                if not active.get((team, other)):
                    continue
                link = _strongest_link(name, other, row)
                if link and link["strength"] > best_strength:
                    best = link
                    best_strength = link["strength"]
            if not best:
                continue
            key = tuple(sorted((name, best["other"])))
            if key in seen:
                continue
            seen.add(key)
            notes.append(best["note"])
        notes.sort(key=lambda item: -(item.get("link") or 0))
        if notes:
            marked[day["date"]] = notes[:8]
    return marked


def _strongest_link(name: str, other: str, row: list) -> dict | None:
    # Same-stat movement, including an inverse points link, stays off this card.
    # The story that belongs here is one player's assists feeding a teammate's points.
    games = row[3]
    feed = _feed_link(row[1], row[2], row[5], row[6], games)
    if feed is None or feed["passer"] not in {name, other}:
        return None
    return {
        "strength": feed["link"],
        "other": other,
        "note": {
            "team": row[0],
            "a": feed["passer"],
            "b": feed["scorer"],
            "games": games,
            "link": feed["link"],
            "detail": feed["detail"],
        },
    }


def _feed_link(left_name: str, right_name: str, left_points_right_assists, right_points_left_assists, games: int):
    candidates = []
    if isinstance(left_points_right_assists, (int, float)) and left_points_right_assists >= 0.5:
        candidates.append((left_points_right_assists, right_name, left_name))
    if isinstance(right_points_left_assists, (int, float)) and right_points_left_assists >= 0.5:
        candidates.append((right_points_left_assists, left_name, right_name))
    if not candidates:
        return None
    link, passer, scorer = max(candidates, key=lambda item: item[0])
    return {
        "link": link,
        "passer": passer,
        "scorer": scorer,
        "detail": (
            f"{passer}'s assists have lined up with {scorer}'s points across {games} shared games (r {_round(link)}). "
            "Pairing check, not a star."
        ),
    }


def _shape(
    games: list[dict],
    slate: str,
    code: str | None,
    line: float | None = None,
    already_prior: bool = False,
) -> dict:
    empty = {"mean": "", "median": "", "skew": "", "spread": "", "clear": ""}
    if not code:
        return empty
    prior = games if already_prior else [game for game in games if game["slate_date"] < slate]
    values = []
    for game in prior:
        value = game.get(code)
        if value is None:
            continue
        values.append(float(value))
    if len(values) < 5:
        return empty
    recent = values[-5:]
    season_mean = statistics.mean(values)
    season_median = statistics.median(values)
    clear = ""
    if line is not None:
        clear = _percent(sum(value > line for value in values) / len(values))
    return {
        "mean": round(statistics.mean(recent), 1),
        "median": statistics.median(recent),
        "skew": round(season_mean - season_median, 1),
        "spread": round(statistics.pstdev(recent), 1),
        "clear": clear,
    }


def _number(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _corr(left: list[float], right: list[float]) -> float | None:
    count = len(left)
    if count < 8:
        return None
    mean_left = statistics.mean(left)
    mean_right = statistics.mean(right)
    num = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right))
    spread_left = math.sqrt(sum((a - mean_left) ** 2 for a in left))
    spread_right = math.sqrt(sum((b - mean_right) ** 2 for b in right))
    if spread_left == 0 or spread_right == 0:
        return None
    return num / (spread_left * spread_right)


def _pair_read(left_name: str, right_name: str, points, a_ast, b_ast, count: int) -> str:
    feed = _feed_link(left_name, right_name, a_ast, b_ast, count)
    if feed:
        return feed["detail"]
    return f"No assist-to-points link across {count} shared games. The correlation columns still show the raw numbers."


def _code(label: str | None) -> str | None:
    for code, name in LABELS.items():
        if name == label:
            return code
    return None


def _percent(rate) -> str:
    if rate is None:
        return ""
    return f"{round(float(rate) * 100)}%"


def _over_by(line, actual):
    """How far actual sat above the posted number, as a fraction of the line."""
    try:
        posted = float(line)
        value = float(actual)
    except (TypeError, ValueError):
        return ""
    if posted <= 0:
        return ""
    return round((value - posted) / posted, 3)


def _over_rows(line_rows: list[list], floor: float = 0.3) -> list[list]:
    """Lines where the player cleared the number by at least ``floor`` (30% by default)."""
    if not line_rows:
        return []
    header = line_rows[0]
    try:
        over_i = header.index("Over by")
    except ValueError:
        return [header]
    kept = [header]
    body = []
    for row in line_rows[1:]:
        try:
            if float(row[over_i]) >= floor:
                body.append(row)
        except (TypeError, ValueError, IndexError):
            continue
    body.sort(key=lambda row: (-float(row[over_i]), str(row[0]), str(row[4])))
    kept.extend(body)
    return kept


def _extra(
    games: list[dict],
    slate: str,
    code: str | None,
    line,
    already_prior: bool = False,
    *,
    starter: bool = False,
    heat_value=None,
    hot_mark: bool | None = None,
    matchup: dict | None = None,
) -> list:
    low, high = _stat_span(games, slate, code, already_prior=already_prior)
    prior = games if already_prior else [game for game in games if game["slate_date"] < slate]
    found = cold_line(prior, code, _number(line)) if code else None
    heat = heat_value
    marked = hot_mark
    heat_kwargs = {"starter": starter, **(matchup or {})}
    if heat is None and code:
        heat = heat_score(prior, code, _number(line), starter=starter)
    if marked is None and code:
        marked = bool(hot_night(prior, code, _number(line), **heat_kwargs))
    return [
        _count_text(low),
        _count_text(high),
        "yes" if found else "",
        heat if heat is not None else "",
        "yes" if marked else "",
    ]


def _stat_span(games: list[dict], slate: str, code: str | None, already_prior: bool = False) -> tuple:
    if not code:
        return "", ""
    prior = games if already_prior else [game for game in games if game["slate_date"] < slate and (game.get("seconds") or 0) > 0]
    values = []
    for game in prior:
        if (game.get("seconds") or 0) <= 0:
            continue
        if code == "pra":
            total = _sum(game.get("pts"), game.get("reb"), game.get("ast"))
        else:
            total = game.get(code)
        if total is not None:
            values.append(float(total))
    if not values:
        return "", ""
    sample = values[-10:]
    return min(sample), max(sample)


def _count_text(value) -> float | str:
    if value == "":
        return ""
    number = float(value)
    if number == int(number):
        return int(number)
    return round(number, 1)


def _last_minutes(games: list[dict], slate: str, count: int = 10) -> float | str:
    prior = [game for game in games if game["slate_date"] < slate and (game.get("seconds") or 0) > 0]
    recent = prior[-count:]
    if len(recent) < count:
        return ""
    return round(sum((game.get("seconds") or 0) / 60 for game in recent) / count, 1)


def _minutes(game: dict) -> float | str:
    seconds = game.get("seconds") or 0
    if seconds <= 0:
        return ""
    return round(seconds / 60, 1)


def _sum(*values):
    if any(value is None for value in values):
        return None
    return sum(values)


def _blank(value):
    return "" if value is None else value


def _round(value):
    if value is None:
        return ""
    return round(value, 2)


def _write(path: Path, rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)


def _write_json(path: Path, payload) -> None:
    import json

    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def main() -> None:
    conn = connect()
    try:
        publish(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
