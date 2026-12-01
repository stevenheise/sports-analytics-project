"""Vercel-hosted read-only dashboard for summaries saved in TiDB."""

from __future__ import annotations

import logging
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlparse
from uuid import UUID

import certifi
import mysql.connector
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

if __package__:
    from .college_comparisons import compare_profiles
else:
    from college_comparisons import compare_profiles

DATABASE_NAME = "steelers_analytics"
PLAYER_VALUES_TABLE_NAME = "player_value_summaries"
logger = logging.getLogger(__name__)
COLLEGE_COMPARISON_PROFILES_TABLE_NAME = "college_comparison_players"
COLLEGE_COMPARISON_STATS_TABLE_NAME = "college_comparison_season_stats"
app = FastAPI(title="Steelers Analytics")


def _connection_options() -> dict[str, object]:
    connection_url = os.getenv("TIDB_DATABASE_URL")
    if connection_url:
        parsed = urlparse(connection_url)
        if parsed.scheme not in {"mysql", "mysql+mysqlconnector"}:
            raise HTTPException(
                status_code=503,
                detail="TIDB_DATABASE_URL must use the mysql:// scheme.",
            )
        username = unquote(parsed.username or "")
        password = unquote(parsed.password or "")
        host = parsed.hostname or ""
        port = parsed.port or 4000
        database = unquote(parsed.path.lstrip("/")) or DATABASE_NAME
    else:
        username = os.getenv("TIDB_USER", "")
        password = os.getenv("TIDB_PASSWORD", "")
        host = os.getenv("TIDB_HOST", "")
        try:
            port = int(os.getenv("TIDB_PORT", "4000"))
        except ValueError as exc:
            raise HTTPException(
                status_code=503,
                detail="TIDB_PORT must be a valid port number.",
            ) from exc
        database = DATABASE_NAME

    if not username or not password or not host:
        raise HTTPException(
            status_code=503,
            detail=(
                "TiDB is not configured. Set TIDB_DATABASE_URL or "
                "TIDB_USER, TIDB_PASSWORD, and TIDB_HOST in Vercel's "
                "environment variables."
            ),
        )
    if database != DATABASE_NAME:
        raise HTTPException(
            status_code=503,
            detail=f"TIDB_DATABASE_URL must select the {DATABASE_NAME} database.",
        )
    return {
        "host": host,
        "port": port,
        "user": username,
        "password": password,
        "database": DATABASE_NAME,
        "ssl_ca": certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True,
        "connection_timeout": 10,
    }


def _query_rows(
    query: str, params: tuple[object, ...] = ()
) -> list[dict[str, object]]:
    try:
        connection = mysql.connector.connect(**_connection_options())
    except HTTPException:
        raise
    except mysql.connector.Error as exc:
        logger.exception("Could not connect to TiDB")
        raise HTTPException(
            status_code=503,
            detail="Could not connect to TiDB. Check Vercel variables and TiDB network access.",
        ) from exc

    try:
        with connection.cursor(dictionary=True) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    except mysql.connector.Error as exc:
        logger.exception("TiDB dashboard query failed")
        raise HTTPException(
            status_code=503,
            detail=(
                "Could not read the required TiDB tables. Initialize the requested "
                "analytics data in the local app, then check database permissions."
            ),
        ) from exc
    finally:
        connection.close()


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    """Serve the Vercel dashboard page."""
    page_path = Path(__file__).with_name("index.html")
    return page_path.read_text(encoding="utf-8")


@app.get("/api/runs")
def list_runs() -> dict[str, list[dict[str, object]]]:
    """Return recent saved dashboard runs."""
    runs = _query_rows(
        """
        SELECT run_id, seasons, down_filter, MAX(saved_at) AS saved_at
        FROM touchdown_summaries
        GROUP BY run_id, seasons, down_filter
        ORDER BY saved_at DESC
        LIMIT 50
        """
    )
    return {"runs": runs}


@app.get("/api/college-comparisons")
def list_college_comparisons(
    position_group: str | None = None,
    subject_key: str | None = None,
    include_measurements: bool = False,
    candidate_season: int | None = None,
) -> dict[str, object]:
    """Return stored college-comparison profiles and their season-level sources."""
    valid_positions = {"QB", "RB", "WR", "LB", "DB", "DL"}
    if position_group is not None and position_group not in valid_positions:
        raise HTTPException(status_code=400, detail="Invalid position group.")
    profile_filter = (
        " WHERE position_group = %s" if position_group is not None else ""
    )
    profile_params = (position_group,) if position_group is not None else ()
    profiles = _query_rows(
        f"""
        SELECT player_key, player_type, player_name, position_group, college,
               draft_class, height_inches, weight_lb, accomplishments_json,
               combine_results_json, profile_sources_json
        FROM {COLLEGE_COMPARISON_PROFILES_TABLE_NAME}
        {profile_filter}
        ORDER BY player_type, player_name
        """,
        profile_params,
    )
    seasons = _query_rows(
        f"""
        SELECT player_key, season, games, stats_json, sources_json, data_status
        FROM {COLLEGE_COMPARISON_STATS_TABLE_NAME}
        ORDER BY season
        """
    )
    by_player: dict[str, list[dict[str, object]]] = {}
    try:
        for season in seasons:
            by_player.setdefault(str(season["player_key"]), []).append(
                {
                    "season": season["season"],
                    "games": season["games"],
                    "stats": json.loads(str(season["stats_json"])),
                    "sources": json.loads(str(season["sources_json"])),
                    "data_status": season["data_status"],
                }
            )
        for profile in profiles:
            profile["accomplishments"] = json.loads(
                str(profile.pop("accomplishments_json") or "[]")
            )
            profile["combine_results"] = json.loads(
                str(profile.pop("combine_results_json") or "{}")
            )
            profile["profile_sources"] = json.loads(
                str(profile.pop("profile_sources_json") or "{}")
            )
            profile["season_stats"] = by_player.get(
                str(profile["player_key"]), []
            )
    except json.JSONDecodeError as exc:
        logger.exception("Invalid JSON in college-comparison data")
        raise HTTPException(
            status_code=503,
            detail="College-comparison data contains invalid stored JSON.",
        ) from exc
    response: dict[str, object] = {"profiles": profiles}
    college_player_profiles = [
        profile
        for profile in profiles
        if profile["player_type"] == "college_player"
    ]
    candidate_seasons = sorted(
        {
            int(season["season"])
            for profile in college_player_profiles
            for season in profile.get("season_stats", [])
            if season.get("data_status") == "available"
        }
    )
    response["candidate_seasons"] = candidate_seasons
    response["candidate_season"] = (
        candidate_season
        if candidate_season in candidate_seasons
        else (candidate_seasons[-1] if candidate_seasons else None)
    )
    if subject_key is not None:
        subject = next(
            (profile for profile in profiles if profile["player_key"] == subject_key),
            None,
        )
        if subject is None:
            raise HTTPException(
                status_code=404, detail="College-comparison profile not found."
            )
        if subject["player_type"] == "historical":
            candidate_type = (
                "college_player" if college_player_profiles else "prospect"
            )
            season = response["candidate_season"]
            candidates = [
                profile
                for profile in profiles
                if profile["player_type"] == candidate_type
                and (
                    candidate_type != "college_player"
                    or any(
                        int(row["season"]) == season
                        and row["data_status"] == "available"
                        for row in profile.get("season_stats", [])
                    )
                )
            ]
        else:
            candidates = [
                profile
                for profile in profiles
                if profile["player_type"] == "historical"
            ]
        response["comparisons"] = compare_profiles(
            subject,
            candidates,
            include_measurements=include_measurements,
        )
    return response


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, object]:
    """Return all saved dashboard summaries for one validated run ID."""
    try:
        canonical_run_id = str(UUID(run_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid run ID.") from exc

    touchdown = _query_rows(
        """
        SELECT distance_band AS situation, play_category, plays, touchdowns,
               touchdown_rate
        FROM touchdown_summaries
        WHERE run_id = %s
        ORDER BY FIELD(distance_band, '1-5', '6-10', '11-20', '21-30',
                       '31-40', '41-50', '50+'),
                 play_category
        """,
        (canonical_run_id,),
    )
    if not touchdown:
        raise HTTPException(status_code=404, detail="Saved run not found.")

    turnover_outcomes = _query_rows(
        """
        SELECT turnover_margin, games, wins, losses, ties, win_rate
        FROM turnover_margin_outcomes
        WHERE run_id = %s
        ORDER BY FIELD(turnover_margin, 'Lost by 3+', 'Lost by 2',
                       'Lost by 1', 'Even', 'Won by 1', 'Won by 2',
                       'Won by 3+')
        """,
        (canonical_run_id,),
    )
    defensive_turnovers = _query_rows(
        """
        SELECT blitz_pressure, pass_plays, interceptions, strip_sacks_forced,
               strip_sacks_recovered, interception_rate, strip_sack_rate
        FROM defensive_turnovers_by_blitz
        WHERE run_id = %s
        ORDER BY FIELD(blitz_pressure, 'No charted blitzers',
                       '1 charted blitzer', '2+ charted blitzers',
                       'Blitz count unavailable')
        """,
        (canonical_run_id,),
    )
    player_columns = _query_rows(
        f"SHOW COLUMNS FROM {PLAYER_VALUES_TABLE_NAME}"
    )
    column_names = {str(column["Field"]) for column in player_columns}
    has_qb_ratio = "qb_td_int_ratio" in column_names
    qb_ratio_column = (
        "qb_td_int_ratio" if has_qb_ratio else "0 AS qb_td_int_ratio"
    )
    has_roster_status = {
        "is_rostered",
        "roster_status_known",
    }.issubset(column_names)
    roster_columns = (
        "is_rostered, roster_status_known"
        if has_roster_status
        else "1 AS is_rostered, 0 AS roster_status_known"
    )
    has_retirement_status = {
        "is_retired",
        "retirement_status_known",
    }.issubset(column_names)
    retirement_columns = (
        "is_retired, retirement_status_known"
        if has_retirement_status
        else "0 AS is_retired, 0 AS retirement_status_known"
    )
    estimated_cap_hit_column = (
        "estimated_cap_hit_m"
        if "estimated_cap_hit_m" in column_names
        else "NULL AS estimated_cap_hit_m"
    )
    age_column = "age_years" if "age_years" in column_names else "NULL AS age_years"
    last_season_column = (
        "last_season" if "last_season" in column_names else "NULL AS last_season"
    )
    recent_season_column = (
        "played_latest_completed_season"
        if "played_latest_completed_season" in column_names
        else "0 AS played_latest_completed_season"
    )
    player_values = _query_rows(
        f"""
        SELECT player_id, player_name, team, position_group, games,
               seasons_count AS seasons, {age_column}, {last_season_column},
               {recent_season_column}, cap_hit_m, {estimated_cap_hit_column},
               offensive_yards,
               offensive_touchdowns, {qb_ratio_column}, tackles, sacks,
               defensive_interceptions, forced_fumbles, fumble_recoveries,
               defensive_takeaways, is_active, is_steelers, {roster_columns},
               {retirement_columns}
        FROM player_value_summaries
        WHERE run_id = %s
        ORDER BY player_name
        """,
        (canonical_run_id,),
    )
    qb_ratio_available = has_qb_ratio and any(
        row["position_group"] == "QB" and float(row["qb_td_int_ratio"]) > 0
        for row in player_values
    )
    roster_status_available = has_roster_status and any(
        bool(row["roster_status_known"]) for row in player_values
    )
    retirement_status_available = has_retirement_status and any(
        bool(row["retirement_status_known"]) for row in player_values
    )
    player_profile_available = "age_years" in column_names
    return {
        "run_id": canonical_run_id,
        "touchdown_summary": touchdown,
        "turnover_outcomes": turnover_outcomes,
        "defensive_turnovers": defensive_turnovers,
        "player_values": player_values,
        "qb_td_int_ratio_available": qb_ratio_available,
        "roster_status_available": roster_status_available,
        "retirement_status_available": retirement_status_available,
        "player_profile_available": player_profile_available,
    }
