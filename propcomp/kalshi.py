"""Fetch open NBA player prop markets from Kalshi's public read API.

No authentication is required. Stores matched markets in `kalshi_props` so
Challenge Double (Safe parlay) can select directly from legs actually available
on Kalshi with live YES ask pricing.
"""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
BASE = "https://external-api-read.kalshi.com/trade-api/v2"
USER_AGENT = "prop-comp/1.0 (+https://github.com/philiplee15/prop-comp)"

# Kalshi NBA player-prop series -> Challenge Double market code.
SERIES = {
    "KXNBAPTS": "pts",
    "KXNBAREB": "reb",
    "KXNBAAST": "ast",
    "KXNBAPRA": "pra",
}

# Kalshi 3-letter team codes -> ESPN team abbreviations in `teams`.
TEAM_ALIAS = {
    "GSW": "GS",
    "NYK": "NY",
    "SAS": "SA",
    "NOP": "NO",
    "UTA": "UTAH",
    "WAS": "WSH",
    "PHO": "PHX",
    "BRK": "BKN",
    "CHO": "CHA",
}

MONTHS = {
    "JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
    "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
    "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12",
}

EVENT_RE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})([A-Z]{6})$")
SUFFIX_RE = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b\.?", re.IGNORECASE)
PUNCT_RE = re.compile(r"[^a-z0-9\s]")


def _norm_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().strip()
    text = PUNCT_RE.sub(" ", text)
    text = SUFFIX_RE.sub("", text)
    return " ".join(text.split())


def _parse_event(event_ticker: str) -> tuple[str, str, str] | None:
    match = EVENT_RE.search((event_ticker or "").upper())
    if not match:
        return None
    yy, mon, dd, teams = match.groups()
    month = MONTHS.get(mon)
    if not month:
        return None
    slate_date = f"20{yy}-{month}-{dd}"
    away = TEAM_ALIAS.get(teams[:3], teams[:3])
    home = TEAM_ALIAS.get(teams[3:], teams[3:])
    return slate_date, away, home


def _parse_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_player_and_line(market: dict) -> tuple[str, float] | None:
    sub = (market.get("yes_sub_title") or market.get("title") or "").strip()
    if ":" not in sub:
        return None
    player_name, rest = sub.split(":", 1)
    player_name = player_name.strip()
    floor = _parse_float(market.get("floor_strike"))
    if floor is not None:
        line_num = round(floor + 0.5, 1)
        if float(line_num).is_integer():
            line_num = float(int(line_num))
    else:
        num = re.search(r"(\d+(?:\.\d+)?)\+", rest)
        if not num:
            return None
        line_num = float(num.group(1))
    if not player_name or line_num <= 0:
        return None
    return player_name, line_num


def _fetch_series(series_ticker: str, timeout: int = 15) -> list[dict]:
    markets = []
    cursor = None
    while True:
        url = f"{BASE}/markets?series_ticker={series_ticker}&status=open&limit=200"
        if cursor:
            url += f"&cursor={cursor}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        batch = payload.get("markets") or []
        markets.extend(batch)
        cursor = payload.get("cursor")
        if not cursor or not batch:
            break
    return markets


def american_from_prob(prob: float) -> str:
    """Convert Kalshi YES probability (0 < p < 1) to American odds string."""
    if prob <= 0 or prob >= 1:
        return ""
    if prob >= 0.5:
        odds = -round((prob / (1.0 - prob)) * 100)
        return str(odds)
    odds = round(((1.0 - prob) / prob) * 100)
    return f"+{odds}"


def refresh(conn) -> int:
    """Fetch open Kalshi NBA player prop markets and upsert matched rows."""
    now = datetime.now(EASTERN).isoformat(timespec="seconds")
    abbr_by_id = {
        row["id"]: row["abbr"]
        for row in conn.execute("SELECT id, abbr FROM teams")
    }
    # Index games by (slate_date, frozenset({away, home})) so team order quirks still match.
    game_index: dict[tuple[str, frozenset[str]], dict] = {}
    for row in conn.execute("SELECT id, slate_date, home_id, away_id, status FROM games"):
        home = abbr_by_id.get(row["home_id"], "")
        away = abbr_by_id.get(row["away_id"], "")
        if home and away:
            game_index[(row["slate_date"], frozenset({away, home}))] = dict(row)

    # Index players by normalized name, preferring exact team match when ambiguous.
    by_name: dict[str, list[dict]] = {}
    for row in conn.execute("SELECT id, name, team_id FROM players"):
        key = _norm_name(row["name"])
        if key:
            by_name.setdefault(key, []).append(dict(row))

    def match_player(name: str, game: dict) -> str | None:
        key = _norm_name(name)
        hits = by_name.get(key) or []
        if len(hits) == 1:
            return hits[0]["id"]
        if len(hits) > 1:
            game_teams = {game["home_id"], game["away_id"]}
            for hit in hits:
                if hit.get("team_id") in game_teams:
                    return hit["id"]
            return hits[0]["id"]
        # Fallback: match last name + first initial within the two teams in this game.
        parts = key.split()
        if len(parts) >= 2:
            first_i, last = parts[0][0], parts[-1]
            game_teams = {game["home_id"], game["away_id"]}
            for cand_key, cand_list in by_name.items():
                cparts = cand_key.split()
                if len(cparts) >= 2 and cparts[-1] == last and cparts[0][0] == first_i:
                    for hit in cand_list:
                        if hit.get("team_id") in game_teams:
                            return hit["id"]
        return None

    rows_to_upsert = []
    seen_open_games: set[str] = set()
    for series_ticker, code in SERIES.items():
        try:
            markets = _fetch_series(series_ticker)
        except Exception as err:
            print(f"Kalshi {series_ticker} fetch skipped: {err}")
            continue
        for market in markets:
            parsed_ev = _parse_event(market.get("event_ticker") or "")
            if not parsed_ev:
                continue
            slate_date, away, home = parsed_ev
            game = game_index.get((slate_date, frozenset({away, home})))
            if not game:
                continue
            parsed_pl = _parse_player_and_line(market)
            if not parsed_pl:
                continue
            player_name, line_num = parsed_pl
            player_id = match_player(player_name, game)
            if not player_id:
                continue
            yes_ask = _parse_float(market.get("yes_ask_dollars"))
            yes_bid = _parse_float(market.get("yes_bid_dollars"))
            volume = _parse_float(market.get("volume_fp"))
            # Skip unpriced / dead asks (0 or 1.00).
            if yes_ask is None or yes_ask <= 0.01 or yes_ask >= 0.99:
                continue
            if game.get("status") != "final":
                seen_open_games.add(game["id"])
            rows_to_upsert.append((
                game["id"],
                player_id,
                code,
                line_num,
                market.get("ticker") or "",
                round(yes_ask, 4),
                round(yes_bid, 4) if yes_bid is not None else None,
                round(volume, 2) if volume is not None else None,
                now,
            ))

    if rows_to_upsert:
        # Refresh open games cleanly so delisted rungs drop, while preserving finished games.
        for gid in seen_open_games:
            conn.execute("DELETE FROM kalshi_props WHERE game_id=?", (gid,))
        conn.executemany(
            """
            INSERT INTO kalshi_props (
                game_id, player_id, code, line_num, ticker,
                yes_ask, yes_bid, volume, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id, player_id, code, line_num) DO UPDATE SET
                ticker=excluded.ticker,
                yes_ask=excluded.yes_ask,
                yes_bid=excluded.yes_bid,
                volume=excluded.volume,
                updated_at=excluded.updated_at
            """,
            rows_to_upsert,
        )
        conn.commit()
    print(f"Kalshi props stored: {len(rows_to_upsert)} across {len(seen_open_games)} open games")
    return len(rows_to_upsert)
