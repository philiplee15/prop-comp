"""Nightly wire: trades, debuts, returns, big outs, and ESPN headlines that change the slate.

Shown as a short marquee at the top of the board. Built from roster flips in our
box scores, tonight's availability, return gaps, and ESPN HeadlineNews — not a
full news desk.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date as _date

from propcomp import espn

NEWS_KEEP = {"HeadlineNews", "Story", "MediaStory"}
NEWS_DROP = {"Recap", "Media", "Preview"}
BIG_PTS = 12.0
DEBUT_WINDOW = 21  # days since last game on another team still counts as new
RETURN_GAP = 7     # days since last box score → comeback / soak alert
RETURN_STAR = 14.0


def _mean(values):
    values = [item for item in values if item is not None]
    return sum(values) / len(values) if values else None


def _abbr(teams: dict, team_id: str) -> str:
    return (teams.get(team_id) or {}).get("abbr") or team_id


def _name(players: dict, player_id: str) -> str:
    return (players.get(player_id) or {}).get("name") or player_id


def _pos_bucket(position: str | None) -> str:
    text = (position or "").upper()
    if "G" in text and "F" not in text:
        return "G"
    if "C" in text and "F" not in text and "G" not in text:
        return "C"
    return "F"


def fetch_espn_headlines(limit: int = 20) -> list[dict]:
    """Live ESPN NBA headlines. Soft-fails to [] when the feed is down."""
    try:
        payload = espn.get_json(
            f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/news?limit={limit}",
            timeout=20,
            retries=2,
        )
    except Exception:
        return []
    out = []
    for article in (payload or {}).get("articles") or []:
        kind = article.get("type") or ""
        if kind in NEWS_DROP:
            continue
        if kind and kind not in NEWS_KEEP and kind != "HeadlineNews":
            # Keep unknown text types; skip pure highlight reels already filtered.
            if kind.lower() in {"videohighlight", "highlight"}:
                continue
        headline = (article.get("headline") or "").strip()
        if not headline:
            continue
        links = article.get("links") or {}
        web = links.get("web") if isinstance(links.get("web"), dict) else {}
        link = web.get("href") or article.get("link")
        categories = [
            (cat.get("description") or cat.get("name") or "").strip()
            for cat in (article.get("categories") or [])
            if (cat.get("description") or cat.get("name"))
        ]
        out.append({
            "id": str(article.get("id") or headline),
            "kind": "news",
            "tag": "News",
            "title": headline,
            "note": (article.get("description") or "").strip()[:220] or None,
            "url": link,
            "teams": [name for name in categories if name and name not in {"NBA", "news"}],
            "published": article.get("published") or article.get("lastModified"),
        })
    return out


def _last_played(stats_by_game, games, before: str) -> dict[str, dict]:
    """player_id -> last final game before the slate (team, date, pts)."""
    by_date = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= before:
            continue
        by_date[game["slate_date"]].append(game)
    last = {}
    for slate in sorted(by_date):
        for game in by_date[slate]:
            for player_id, row in (stats_by_game.get(game["id"]) or {}).items():
                if (row.get("seconds") or 0) <= 0:
                    continue
                last[player_id] = {
                    "team_id": row.get("team_id"),
                    "date": slate,
                    "pts": row.get("pts") or 0,
                    "reb": row.get("reb") or 0,
                    "ast": row.get("ast") or 0,
                }
    return last


def _team_scorers(stats_by_game, games, team_id: str, before: str, n: int = 8, players: dict | None = None) -> list[dict]:
    totals = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= before:
            continue
        if team_id not in {game.get("home_id"), game.get("away_id")}:
            continue
        for player_id, row in (stats_by_game.get(game["id"]) or {}).items():
            if row.get("team_id") != team_id or (row.get("seconds") or 0) <= 0:
                continue
            if players is not None and (players.get(player_id) or {}).get("team_id") not in {None, team_id}:
                continue
            totals[player_id].append(row.get("pts") or 0)
    ranked = sorted(
        ((player_id, _mean(vals), len(vals)) for player_id, vals in totals.items() if len(vals) >= 3),
        key=lambda item: -item[1],
    )
    return [{"id": player_id, "pts": round(avg, 1), "n": count} for player_id, avg, count in ranked[:n]]


def _roster_flips(
    slate: str,
    slate_games: list[dict],
    teams: dict,
    players: dict,
    stats_by_game,
    games,
    avail_by_game,
) -> list[dict]:
    """Players on tonight's roster who last played for somebody else."""
    last = _last_played(stats_by_game, games, slate)
    slate_day = _date.fromisoformat(slate)
    items = []
    for game in slate_games:
        game_id = game["id"]
        away = _abbr(teams, game["away_id"])
        home = _abbr(teams, game["home_id"])
        avail = {row["player_id"]: row for row in avail_by_game.get(game_id, [])}
        for side in (game["away_id"], game["home_id"]):
            opp = game["home_id"] if side == game["away_id"] else game["away_id"]
            for player_id, person in players.items():
                if person.get("team_id") != side:
                    continue
                prior = last.get(player_id)
                if not prior or prior["team_id"] == side:
                    continue
                try:
                    gap = (slate_day - _date.fromisoformat(prior["date"])).days
                except ValueError:
                    continue
                if gap > DEBUT_WINDOW:
                    continue
                status = (avail.get(player_id) or {}).get("status") or "active"
                if status == "out":
                    continue
                from_abbr = _abbr(teams, prior["team_id"])
                to_abbr = _abbr(teams, side)
                scorers = _team_scorers(stats_by_game, games, side, slate, players=players)
                # Who he is most likely to soak: same-bucket lead scorers still on the roster.
                bucket = _pos_bucket(person.get("position"))
                soaked = []
                for mate in scorers:
                    if mate["id"] == player_id or mate["pts"] < BIG_PTS:
                        continue
                    mate_person = players.get(mate["id"]) or {}
                    if mate_person.get("team_id") != side:
                        continue
                    if _pos_bucket(mate_person.get("position")) != bucket and mate["pts"] < 18:
                        continue
                    soaked.append({
                        "id": mate["id"],
                        "name": _name(players, mate["id"]),
                        "pts": mate["pts"],
                    })
                    if len(soaked) >= 2:
                        break
                soak_bit = ""
                if soaked:
                    names = " and ".join(f"{item['name']} ({item['pts']:g} a night)" for item in soaked)
                    soak_bit = f" Watch the volume on {names}."
                title = f"{_name(players, player_id)} debuts for {to_abbr} (from {from_abbr})"
                if status == "risk":
                    title += " — listed day-to-day"
                items.append({
                    "id": f"flip:{player_id}:{game_id}",
                    "kind": "trade",
                    "tag": "New teammate",
                    "title": title,
                    "note": (
                        f"Last played for {from_abbr} on {prior['date']} "
                        f"({prior['pts']} / {prior['reb']} / {prior['ast']}). "
                        "Debut and first games on a new team can move minutes and counting stats. "
                        "Old-team floors stay off Shine picks and parlays until a new-team sample exists."
                        f"{soak_bit}"
                    ),
                    "game": game_id,
                    "matchup": f"{away} @ {home}",
                    "player": _name(players, player_id),
                    "team": to_abbr,
                    "from": from_abbr,
                    "soaks": soaked,
                    "rank": 0 if soaked else 1,
                })
    items.sort(key=lambda item: (item["rank"], item["title"]))
    return items


def _availability_hits(
    slate_games: list[dict],
    teams: dict,
    players: dict,
    avail_by_game,
    stats_by_game,
    games,
    slate: str,
) -> list[dict]:
    """Big outs and day-to-day names that move usage tonight."""
    season_pts = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        for player_id, row in (stats_by_game.get(game["id"]) or {}).items():
            if (row.get("seconds") or 0) > 0:
                season_pts[player_id].append(row.get("pts") or 0)

    items = []
    for game in slate_games:
        away = _abbr(teams, game["away_id"])
        home = _abbr(teams, game["home_id"])
        for row in avail_by_game.get(game["id"], []):
            status = (row.get("status") or "").lower()
            if status not in {"out", "risk"}:
                continue
            player_id = row["player_id"]
            avg = _mean(season_pts.get(player_id) or [])
            if avg is None or avg < BIG_PTS:
                continue
            team = _abbr(teams, row.get("team_id") or (players.get(player_id) or {}).get("team_id"))
            detail = (row.get("detail") or row.get("label") or "").strip()
            tag = "Out" if status == "out" else "Day-to-day"
            title = f"{_name(players, player_id)} {tag.lower()} for {team}"
            if detail:
                title += f" ({detail})"
            note = f"Averages {avg:.1f} points. {away} @ {home}."
            if status == "out":
                note += " That usage has to land somewhere else on the floor."
            items.append({
                "id": f"avail:{player_id}:{game['id']}",
                "kind": "injury",
                "tag": tag,
                "title": title,
                "note": note,
                "game": game["id"],
                "matchup": f"{away} @ {home}",
                "player": _name(players, player_id),
                "team": team,
                "pts": round(avg, 1),
                "rank": 0 if status == "out" and avg >= 18 else 1 if status == "out" else 2,
            })
    items.sort(key=lambda item: (item["rank"], -(item.get("pts") or 0)))
    return items


def _return_hits(
    slate: str,
    slate_games: list[dict],
    teams: dict,
    players: dict,
    avail_by_game,
    stats_by_game,
    games,
) -> list[dict]:
    """Stars back after a multi-game gap — comeback smash + who they soak."""
    last = _last_played(stats_by_game, games, slate)
    season_pts = defaultdict(list)
    for game in games:
        if game.get("status") != "final" or (game.get("slate_date") or "") >= slate:
            continue
        for player_id, row in (stats_by_game.get(game["id"]) or {}).items():
            if (row.get("seconds") or 0) > 0:
                season_pts[player_id].append(row.get("pts") or 0)

    slate_day = _date.fromisoformat(slate)
    items = []
    for game in slate_games:
        away = _abbr(teams, game["away_id"])
        home = _abbr(teams, game["home_id"])
        avail = {row["player_id"]: row for row in avail_by_game.get(game["id"], [])}
        for side in (game["away_id"], game["home_id"]):
            for player_id, person in players.items():
                if person.get("team_id") != side:
                    continue
                prior = last.get(player_id)
                if not prior:
                    continue
                try:
                    gap = (slate_day - _date.fromisoformat(prior["date"])).days
                except ValueError:
                    continue
                if gap < RETURN_GAP:
                    continue
                status = (avail.get(player_id) or {}).get("status") or "active"
                if status == "out":
                    continue
                avg = _mean(season_pts.get(player_id) or [])
                if avg is None or avg < 8:
                    continue
                scorers = _team_scorers(stats_by_game, games, side, slate, players=players)
                soaked = []
                for mate in scorers:
                    if mate["id"] == player_id or mate["pts"] < BIG_PTS:
                        continue
                    if (players.get(mate["id"]) or {}).get("team_id") not in {None, side}:
                        continue
                    mate_status = (avail.get(mate["id"]) or {}).get("status") or "active"
                    if mate_status == "out":
                        continue
                    soaked.append({
                        "id": mate["id"],
                        "name": _name(players, mate["id"]),
                        "pts": mate["pts"],
                    })
                    if len(soaked) >= 2:
                        break
                team = _abbr(teams, side)
                title = f"{_name(players, player_id)} returns for {team} ({gap}d)"
                if status == "risk":
                    title += " — listed day-to-day"
                soak_bit = ""
                if soaked and avg >= RETURN_STAR:
                    names = " and ".join(f"{item['name']} ({item['pts']:g} a night)" for item in soaked)
                    soak_bit = f" Likely soaks volume from {names}."
                items.append({
                    "id": f"return:{player_id}:{game['id']}",
                    "kind": "return",
                    "tag": "Returning",
                    "title": title,
                    "note": (
                        f"Last played {prior['date']} ({prior['pts']} / {prior['reb']} / {prior['ast']}). "
                        f"Averages {avg:.1f} points.{soak_bit}"
                    ),
                    "game": game["id"],
                    "matchup": f"{away} @ {home}",
                    "player": _name(players, player_id),
                    "team": team,
                    "pts": round(avg, 1),
                    "gap": gap,
                    "soaks": soaked,
                    "rank": 0 if avg >= RETURN_STAR else 1,
                })
    items.sort(key=lambda item: (item["rank"], -(item.get("pts") or 0), -item.get("gap", 0)))
    return items


TRADE_WORDS = (
    "trade", "traded", "trading", "deal", "acquire", "acquired", "swap",
    "rumor", "rumour", "talks", "buzz", "pending", "sign-off", "sign off",
)


def _trade_talks(news: list[dict], players: dict, teams: dict) -> list[dict]:
    """Important trade headlines, including talks that have not flipped a roster yet."""
    names = sorted(
        (
            ((person.get("name") or "").strip(), player_id)
            for player_id, person in players.items()
            if (person.get("name") or "").strip()
        ),
        key=lambda item: -len(item[0]),
    )
    items = []
    for article in news or []:
        blob = " ".join([
            article.get("title") or "",
            article.get("note") or "",
            " ".join(article.get("teams") or []),
        ])
        low = blob.lower()
        if not any(word in low for word in TRADE_WORDS):
            continue
        mentioned = []
        for name, player_id in names:
            if name.lower() in low:
                mentioned.append({
                    "id": player_id,
                    "name": name,
                    "team": _abbr(teams, (players.get(player_id) or {}).get("team_id")),
                })
            if len(mentioned) >= 4:
                break
        title = article.get("title") or "Trade talk"
        note = article.get("note") or "Trade talks can move usage before the roster officially flips."
        if mentioned:
            who = ", ".join(
                f"{item['name']}" + (f" ({item['team']})" if item.get("team") else "")
                for item in mentioned[:3]
            )
            note = f"{note} Watch {who} and the teammates whose usage would move."
        items.append({
            "id": f"talk:{article.get('id') or title}",
            "kind": "trade",
            "tag": "Trade talk",
            "title": title,
            "note": note[:280],
            "url": article.get("url"),
            "player": mentioned[0]["name"] if mentioned else None,
            "rank": 0,
        })
    return items[:6]


def _incoming_no_sample(
    slate: str,
    slate_games: list[dict],
    teams: dict,
    players: dict,
    stats_by_game,
    games,
    news: list[dict],
    avail_by_game,
) -> list[dict]:
    """Rostered names with no games this season who show up in trade headlines."""
    last = _last_played(stats_by_game, games, slate)
    blob = " ".join(
        f"{item.get('title') or ''} {item.get('note') or ''}"
        for item in (news or [])
    ).lower()
    if not blob:
        return []
    items = []
    for game in slate_games:
        away = _abbr(teams, game["away_id"])
        home = _abbr(teams, game["home_id"])
        avail = {row["player_id"]: row for row in avail_by_game.get(game["id"], [])}
        for side in (game["away_id"], game["home_id"]):
            for player_id, person in players.items():
                if person.get("team_id") != side:
                    continue
                if last.get(player_id):
                    continue
                name = (person.get("name") or "").strip()
                if not name or name.lower() not in blob:
                    continue
                status = (avail.get(player_id) or {}).get("status") or "active"
                if status == "out":
                    title = f"{name} joins {_abbr(teams, side)} — listed out"
                else:
                    title = f"{name} joins {_abbr(teams, side)} with no games this season"
                items.append({
                    "id": f"join:{player_id}:{game['id']}",
                    "kind": "trade",
                    "tag": "New teammate",
                    "title": title,
                    "note": (
                        "No current-season sample on this club. Keep him off parlays "
                        "until a role and minutes show up."
                    ),
                    "game": game["id"],
                    "matchup": f"{away} @ {home}",
                    "player": name,
                    "team": _abbr(teams, side),
                    "rank": 1,
                })
    return items


def _filter_news(news: list[dict], slate_games: list[dict], teams: dict) -> list[dict]:
    names = set()
    for game in slate_games:
        for team_id in (game["home_id"], game["away_id"]):
            team = teams.get(team_id) or {}
            for key in ("name", "abbr"):
                value = (team.get(key) or "").strip()
                if value:
                    names.add(value.lower())
            # "New Orleans Pelicans" -> also match "Pelicans"
            display = (team.get("name") or "").strip()
            if display and " " in display:
                names.add(display.split()[-1].lower())
    if not names:
        return news[:8]
    kept = []
    for item in news:
        blob = " ".join([item.get("title") or "", item.get("note") or "", * (item.get("teams") or [])]).lower()
        if any(name and name in blob for name in names):
            kept.append(item)
    return kept or news[:6]


def build(
    slate: str,
    slate_games: list[dict],
    teams: dict,
    players: dict,
    avail_by_game,
    stats_by_game,
    games,
    news: list[dict] | None = None,
) -> dict:
    """Consolidate tonight's situational changes into a short wire."""
    flips = _roster_flips(slate, slate_games, teams, players, stats_by_game, games, avail_by_game)
    returns = _return_hits(slate, slate_games, teams, players, avail_by_game, stats_by_game, games)
    injuries = _availability_hits(slate_games, teams, players, avail_by_game, stats_by_game, games, slate)
    if news is None:
        news = fetch_espn_headlines()
    talks = _trade_talks(news, players, teams)
    joins = _incoming_no_sample(
        slate, slate_games, teams, players, stats_by_game, games, news, avail_by_game,
    )
    news = _filter_news(news, slate_games, teams)

    # Cap so the marquee stays scannable.
    items = []
    items.extend(returns[:8])
    items.extend(flips[:6])
    items.extend(joins[:4])
    items.extend(talks[:4])
    items.extend(injuries[:10])
    for article in news[:8]:
        items.append({
            **article,
            "rank": 3,
        })

    # De-dupe by title stem.
    seen = set()
    unique = []
    for item in items:
        key = (item.get("kind"), (item.get("title") or "").lower()[:80])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)

    return {
        "date": slate,
        "items": unique,
        "counts": {
            "return": sum(1 for item in unique if item["kind"] == "return"),
            "trade": sum(1 for item in unique if item["kind"] == "trade"),
            "talk": sum(1 for item in unique if item.get("tag") == "Trade talk"),
            "injury": sum(1 for item in unique if item["kind"] == "injury"),
            "news": sum(1 for item in unique if item["kind"] == "news"),
        },
    }
