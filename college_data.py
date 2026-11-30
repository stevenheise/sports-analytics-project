"""CollegeFootballData API access for sourced player-season statistics."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from dotenv import load_dotenv

CFBD_API_ROOT = "https://api.collegefootballdata.com"

_STAT_ALIASES = {
    "games": "games",
    "gamesplayed": "games",
    "gp": "games",
    "passattempts": "pass_attempts",
    "passingattempts": "pass_attempts",
    "completions": "pass_completions",
    "passcompletions": "pass_completions",
    "passingcompletions": "pass_completions",
    "passyards": "passing_yards",
    "passingyards": "passing_yards",
    "passtd": "passing_tds",
    "passtds": "passing_tds",
    "passingtouchdowns": "passing_tds",
    "passint": "interceptions",
    "passints": "interceptions",
    "interceptions": "interceptions",
    "rushattempts": "rush_attempts",
    "carries": "rush_attempts",
    "rushyards": "rushing_yards",
    "rushingyards": "rushing_yards",
    "rushtd": "rushing_tds",
    "rushtds": "rushing_tds",
    "rushingtouchdowns": "rushing_tds",
    "receptions": "receptions",
    "recyards": "receiving_yards",
    "receivingyards": "receiving_yards",
    "rectd": "receiving_tds",
    "rectds": "receiving_tds",
    "receivingtouchdowns": "receiving_tds",
    "targets": "targets",
    "yardsaftercatch": "yards_after_catch",
    "yac": "yards_after_catch",
    "rushingyardsaftercontact": "yards_after_contact",
    "yardsaftercontact": "yards_after_contact",
    "sackstaken": "sacks_taken",
    "quarterbacksacks": "sacks_taken",
    "missedtacklesforced": "missed_tackles_forced",
    "tackles": "tackles",
    "totaltackles": "tackles",
    "tacklesforloss": "tackles_for_loss",
    "sacks": "sacks",
    "passesdefended": "passes_defended",
    "passdeflections": "passes_defended",
    "forcedfumbles": "forced_fumbles",
}


class CollegeDataSourceError(RuntimeError):
    """Raised when the configured college-data source cannot supply a response."""


def fetch_team_player_season(
    player_name: str,
    school: str,
    season: int,
) -> dict[str, object] | None:
    """Fetch one player's season line; returns None if the source has no match."""
    load_dotenv()
    api_key = os.getenv("CFBD_API_KEY", "").strip()
    if not api_key:
        raise CollegeDataSourceError(
            "CollegeFootballData is not configured. Add CFBD_API_KEY to the local .env file."
        )
    params = urlencode({"year": season, "team": school})
    url = f"{CFBD_API_ROOT}/stats/player/season?{params}"
    request = Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "SteelersAnalytics/1.0",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in {401, 403}:
            raise CollegeDataSourceError(
                "CollegeFootballData rejected the API key. Check CFBD_API_KEY."
            ) from exc
        raise CollegeDataSourceError(
            f"CollegeFootballData request failed with HTTP {exc.code}."
        ) from exc
    except (OSError, URLError, json.JSONDecodeError) as exc:
        raise CollegeDataSourceError(
            "Could not retrieve valid player statistics from CollegeFootballData."
        ) from exc

    if not isinstance(payload, list):
        raise CollegeDataSourceError(
            "CollegeFootballData returned an unexpected player-statistics response."
        )
    matching_rows = [
        row
        for row in payload
        if isinstance(row, Mapping)
        and _normalized_name(row.get("player")) == _normalized_name(player_name)
    ]
    if not matching_rows:
        return None

    stats: dict[str, float] = {}
    source_fields: dict[str, str] = {}
    for row in matching_rows:
        stat_name = _canonical_stat(row.get("category"), row.get("statType"))
        stat_value = _number(row.get("stat"))
        if stat_name is None or stat_value is None:
            continue
        stats[stat_name] = stats.get(stat_name, 0.0) + stat_value
        source_fields[stat_name] = url
    games = stats.pop("games", None)
    if games is not None:
        source_fields["games"] = url
    return {
        "season": season,
        "games": games,
        "stats": stats,
        "sources": source_fields,
        "source_url": url,
        "source": "CollegeFootballData API",
        "data_status": "available" if stats else "unavailable",
    }


def fetch_player_seasons(
    player_name: str,
    school: str,
    seasons: Sequence[int],
) -> list[dict[str, object]]:
    """Fetch season rows without substituting missing source data with zeros."""
    rows = []
    for season in sorted(set(int(year) for year in seasons)):
        row = fetch_team_player_season(player_name, school, season)
        if row is None:
            source_url = (
                f"{CFBD_API_ROOT}/stats/player/season?"
                f"{urlencode({'year': season, 'team': school})}"
            )
            rows.append(
                {
                    "season": season,
                    "games": None,
                    "stats": {},
                    "sources": {"lookup": source_url},
                    "source_url": source_url,
                    "source": "CollegeFootballData API",
                    "data_status": "unavailable",
                }
            )
        else:
            rows.append(row)
    return rows


def _canonical_stat(category: object, value: object) -> str | None:
    normalized = "".join(
        character.lower() for character in str(value or "") if character.isalnum()
    )
    normalized_category = "".join(
        character.lower()
        for character in str(category or "")
        if character.isalnum()
    )
    if normalized_category in {"defense", "defensive"} and normalized in {
        "int",
        "ints",
        "interception",
        "interceptions",
        "passint",
        "passints",
    }:
        return "defensive_interceptions"
    if normalized_category in {"defense", "defensive"} and normalized in {
        "sack",
        "sacks",
    }:
        return "sacks"
    if normalized_category == "passing" and normalized in {"sack", "sacks"}:
        return "sacks_taken"
    return _STAT_ALIASES.get(normalized)


def _normalized_name(value: object) -> str:
    return "".join(
        character.lower()
        for character in str(value or "")
        if character.isalnum()
    )


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
