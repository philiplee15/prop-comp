"""Trade and debut context for legs, research cards, and parlays.

A roster flip moves usage before a new-team sample exists. Until that sample
is large enough, old-team floors stay research context and stay off Shine
picks, locked safe, and Challenge Double.
"""

from __future__ import annotations

DEBUT_WINDOW = 21
STAR_PTS = 12.0
SHINE_SAMPLE = 10
CHALLENGE_SAMPLE = 8


def _day(row: dict) -> str:
    return row.get("slate_date") or row.get("date") or ""


def prior_rows(hist_rows: list[dict], slate: str) -> list[dict]:
    return [row for row in hist_rows or [] if _day(row) and _day(row) < slate]


def team_rows(hist_rows: list[dict], slate: str, team_id: str) -> list[dict]:
    return [row for row in prior_rows(hist_rows, slate) if row.get("team_id") == team_id]


def last_played(hist_rows: list[dict], slate: str) -> dict | None:
    rows = prior_rows(hist_rows, slate)
    return rows[-1] if rows else None


def tonight_team(player_id: str, avail: dict, players: dict, fallback: str | None = None) -> str | None:
    row = (avail or {}).get(player_id) or {}
    return row.get("team_id") or (players.get(player_id) or {}).get("team_id") or fallback


def switched(hist_rows: list[dict], slate: str, team_id: str) -> bool:
    last = last_played(hist_rows, slate)
    return bool(last and last.get("team_id") and last.get("team_id") != team_id)


def context(hist_rows: list[dict], slate: str, team_id: str, min_sample: int = SHINE_SAMPLE) -> dict:
    """New-team sample versus the club he last played for."""
    own = team_rows(hist_rows, slate, team_id)
    last = last_played(hist_rows, slate)
    from_team = last.get("team_id") if last else None
    moved = bool(from_team and from_team != team_id)
    n_new = len(own)
    debut = moved and n_new == 0
    thin = moved and n_new < min_sample
    prior_team = [row for row in prior_rows(hist_rows, slate) if row.get("team_id") == from_team] if from_team else []
    return {
        "moved": moved,
        "debut": debut,
        "thin": thin,
        "n_new": n_new,
        "from_team": from_team,
        "prior_n": len(prior_team),
        "block": thin,
    }


def display_rows(hist_rows: list[dict], slate: str, team_id: str, min_sample: int = SHINE_SAMPLE) -> list[dict]:
    """Use the new-team sample once it is trusted; otherwise keep old-team context."""
    info = context(hist_rows, slate, team_id, min_sample)
    own = team_rows(hist_rows, slate, team_id)
    if info["n_new"] >= min_sample:
        return own
    if info["moved"]:
        prior = [row for row in prior_rows(hist_rows, slate) if row.get("team_id") == info["from_team"]]
        return prior or prior_rows(hist_rows, slate)
    return own or prior_rows(hist_rows, slate)


def sample_rows(hist_rows: list[dict], slate: str, team_id: str) -> list[dict]:
    """Floors for a player already on this team. Empty until he has played here."""
    own = team_rows(hist_rows, slate, team_id)
    return own
