"""TiDB persistence for generated Steelers analysis summaries."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse
from uuid import uuid4

import certifi
import mysql.connector
import polars as pl
from dotenv import load_dotenv
from mysql.connector import errorcode

DATABASE_NAME = "steelers_analytics"
TABLE_NAME = "touchdown_summaries"
TURNOVER_OUTCOMES_TABLE_NAME = "turnover_margin_outcomes"
DEFENSIVE_TURNOVERS_TABLE_NAME = "defensive_turnovers_by_blitz"
PLAYER_VALUES_TABLE_NAME = "player_value_summaries"
COLLEGE_COMPARISON_PROFILES_TABLE_NAME = "college_comparison_players"
COLLEGE_COMPARISON_STATS_TABLE_NAME = "college_comparison_season_stats"

CREATE_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
    run_id CHAR(36) NOT NULL,
    seasons VARCHAR(255) NOT NULL,
    down_filter TINYINT NULL,
    distance_band VARCHAR(20) NOT NULL,
    play_category VARCHAR(64) NOT NULL,
    plays INT UNSIGNED NOT NULL,
    touchdowns INT UNSIGNED NULL,
    touchdown_rate DECIMAL(5, 1) NULL,
    saved_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id, distance_band, play_category),
    INDEX idx_touchdown_summaries_saved_at (saved_at)
)
"""
CREATE_TURNOVER_OUTCOMES_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {TURNOVER_OUTCOMES_TABLE_NAME} (
    run_id CHAR(36) NOT NULL,
    seasons VARCHAR(255) NOT NULL,
    turnover_margin VARCHAR(32) NOT NULL,
    games INT UNSIGNED NOT NULL,
    wins INT UNSIGNED NOT NULL,
    losses INT UNSIGNED NOT NULL,
    ties INT UNSIGNED NOT NULL,
    win_rate DECIMAL(5, 1) NULL,
    saved_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id, turnover_margin),
    INDEX idx_turnover_margin_outcomes_saved_at (saved_at)
)
"""
CREATE_DEFENSIVE_TURNOVERS_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {DEFENSIVE_TURNOVERS_TABLE_NAME} (
    run_id CHAR(36) NOT NULL,
    seasons VARCHAR(255) NOT NULL,
    blitz_pressure VARCHAR(40) NOT NULL,
    pass_plays INT UNSIGNED NOT NULL,
    interceptions INT UNSIGNED NOT NULL,
    strip_sacks_forced INT UNSIGNED NOT NULL,
    strip_sacks_recovered INT UNSIGNED NOT NULL,
    interception_rate DECIMAL(5, 1) NULL,
    strip_sack_rate DECIMAL(5, 1) NULL,
    saved_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id, blitz_pressure),
    INDEX idx_defensive_turnovers_by_blitz_saved_at (saved_at)
)
"""
CREATE_PLAYER_VALUES_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {PLAYER_VALUES_TABLE_NAME} (
    run_id CHAR(36) NOT NULL,
    seasons VARCHAR(255) NOT NULL,
    player_id VARCHAR(20) NOT NULL,
    player_name VARCHAR(128) NOT NULL,
    team VARCHAR(128) NOT NULL,
    position_group VARCHAR(8) NOT NULL,
    games INT UNSIGNED NOT NULL,
    seasons_count TINYINT UNSIGNED NOT NULL,
    age_years TINYINT UNSIGNED NULL,
    last_season SMALLINT UNSIGNED NULL,
    played_latest_completed_season BOOLEAN NOT NULL DEFAULT FALSE,
    cap_hit_m DECIMAL(12, 3) NOT NULL,
    estimated_cap_hit_m DECIMAL(12, 3) NULL,
    offensive_yards BIGINT NOT NULL,
    offensive_touchdowns INT UNSIGNED NOT NULL,
    qb_td_int_ratio DECIMAL(12, 4) NOT NULL,
    tackles BIGINT UNSIGNED NOT NULL,
    sacks BIGINT UNSIGNED NOT NULL,
    defensive_interceptions INT UNSIGNED NOT NULL,
    forced_fumbles INT UNSIGNED NOT NULL,
    fumble_recoveries INT UNSIGNED NOT NULL,
    defensive_takeaways INT UNSIGNED NOT NULL,
    is_active BOOLEAN NOT NULL,
    is_steelers BOOLEAN NOT NULL,
    is_rostered BOOLEAN NOT NULL DEFAULT TRUE,
    roster_status_known BOOLEAN NOT NULL DEFAULT FALSE,
    is_retired BOOLEAN NOT NULL DEFAULT FALSE,
    retirement_status_known BOOLEAN NOT NULL DEFAULT FALSE,
    saved_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id, player_id, position_group),
    INDEX idx_player_value_summaries_saved_at (saved_at)
)
"""


class DatabaseConfigurationError(ValueError):
    """Raised when TiDB connection details are missing or invalid."""


def _connection_options(database: str) -> dict[str, object]:
    load_dotenv()
    connection_url = os.getenv("TIDB_DATABASE_URL")
    if connection_url:
        parsed = urlparse(connection_url)
        if parsed.scheme not in {"mysql", "mysql+mysqlconnector"}:
            raise DatabaseConfigurationError(
                "TIDB_DATABASE_URL must use the mysql:// scheme."
            )
        username = unquote(parsed.username or "")
        url_password = unquote(parsed.password or "")
        password = (
            url_password
            if url_password and url_password != "[Password]"
            else os.getenv("TIDB_PASSWORD", os.getenv("data_base_password", ""))
        )
        host = parsed.hostname or ""
        port = parsed.port or 4000
    else:
        username = os.getenv("TIDB_USER", "3TPNC1.root")
        password = os.getenv("TIDB_PASSWORD") or os.getenv("data_base_password", "")
        host = os.getenv(
            "TIDB_HOST", "gateway01.us-east-1.prod.aws.tidbcloud.com"
        )
        port = int(os.getenv("TIDB_PORT", "4000"))

    if not username or not host or not password or password == "[Password]":
        raise DatabaseConfigurationError(
            "TiDB credentials are not configured. Set TIDB_DATABASE_URL or "
            "TIDB_USER, TIDB_PASSWORD, and TIDB_HOST in the local .env file."
        )

    return {
        "host": host,
        "port": port,
        "user": username,
        "password": password,
        "database": database,
        "ssl_ca": certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True,
        "connection_timeout": 15,
    }


def _connect_to_database() -> mysql.connector.MySQLConnection:
    try:
        return mysql.connector.connect(**_connection_options(DATABASE_NAME))
    except mysql.connector.Error as exc:
        if exc.errno != errorcode.ER_BAD_DB_ERROR:
            raise

    bootstrap = mysql.connector.connect(**_connection_options("sys"))
    try:
        with bootstrap.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DATABASE_NAME}")
    finally:
        bootstrap.close()
    return mysql.connector.connect(**_connection_options(DATABASE_NAME))


def initialize_college_comparison_tables() -> None:
    """Create separate college-comparison tables and seed the requested legends."""
    from vercel.college_comparisons import historical_player_seeds

    connection = _connect_to_database()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {COLLEGE_COMPARISON_PROFILES_TABLE_NAME} (
                    player_key VARCHAR(96) NOT NULL PRIMARY KEY,
                    player_type VARCHAR(16) NOT NULL,
                    player_name VARCHAR(128) NOT NULL,
                    position_group VARCHAR(8) NOT NULL,
                    college VARCHAR(128) NULL,
                    draft_class SMALLINT NULL,
                    height_inches DECIMAL(5, 2) NULL,
                    weight_lb DECIMAL(6, 2) NULL,
                    combine_results_json LONGTEXT NULL,
                    accomplishments_json LONGTEXT NULL,
                    profile_sources_json LONGTEXT NULL,
                    updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
                        ON UPDATE CURRENT_TIMESTAMP(6),
                    INDEX idx_college_comparison_position (position_group, player_type)
                )
                """
            )
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {COLLEGE_COMPARISON_STATS_TABLE_NAME} (
                    player_key VARCHAR(96) NOT NULL,
                    season SMALLINT NOT NULL,
                    games SMALLINT NULL,
                    stats_json LONGTEXT NOT NULL,
                    sources_json LONGTEXT NOT NULL,
                    data_status VARCHAR(24) NOT NULL,
                    updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
                        ON UPDATE CURRENT_TIMESTAMP(6),
                    PRIMARY KEY (player_key, season),
                    INDEX idx_college_comparison_season (season)
                )
                """
            )
            cursor.executemany(
                f"""
                INSERT IGNORE INTO {COLLEGE_COMPARISON_PROFILES_TABLE_NAME}
                    (player_key, player_type, player_name, position_group)
                VALUES (%s, %s, %s, %s)
                """,
                [
                    (
                        player["player_key"],
                        player["player_type"],
                        player["player_name"],
                        player["position_group"],
                    )
                    for player in historical_player_seeds()
                ],
            )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_college_comparison_profile(
    player_key: str,
    player_type: str,
    player_name: str,
    position_group: str,
    college: str | None = None,
    draft_class: int | None = None,
    height_inches: float | None = None,
    weight_lb: float | None = None,
    combine_results: dict[str, float] | None = None,
    accomplishments: list[dict[str, str]] | None = None,
    sources: dict[str, str] | None = None,
) -> None:
    """Insert or update a sourced historical or prospect profile."""
    if player_type not in {"historical", "prospect"}:
        raise ValueError("player_type must be 'historical' or 'prospect'")
    if position_group not in {"QB", "RB", "WR", "LB", "DB", "DL"}:
        raise ValueError(f"unsupported college comparison position: {position_group}")

    connection = _connect_to_database()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT profile_sources_json
                FROM {COLLEGE_COMPARISON_PROFILES_TABLE_NAME}
                WHERE player_key = %s
                """,
                (player_key,),
            )
            existing = cursor.fetchone()
            existing_sources = (
                _decode_json(existing[0], {})
                if existing and existing[0] is not None
                else {}
            )
            merged_sources = (
                dict(existing_sources)
                if isinstance(existing_sources, dict)
                else {}
            )
            merged_sources.update(sources or {})
            cursor.execute(
                f"""
                INSERT INTO {COLLEGE_COMPARISON_PROFILES_TABLE_NAME} (
                    player_key, player_type, player_name, position_group, college,
                    draft_class, height_inches, weight_lb, combine_results_json,
                    accomplishments_json, profile_sources_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    player_type = VALUES(player_type),
                    player_name = VALUES(player_name),
                    position_group = VALUES(position_group),
                    college = COALESCE(VALUES(college), college),
                    draft_class = COALESCE(VALUES(draft_class), draft_class),
                    height_inches = COALESCE(VALUES(height_inches), height_inches),
                    weight_lb = COALESCE(VALUES(weight_lb), weight_lb),
                    combine_results_json = COALESCE(
                        VALUES(combine_results_json), combine_results_json
                    ),
                    accomplishments_json = COALESCE(
                        VALUES(accomplishments_json), accomplishments_json
                    ),
                    profile_sources_json = COALESCE(
                        VALUES(profile_sources_json), profile_sources_json
                    )
                """,
                (
                    player_key,
                    player_type,
                    player_name,
                    position_group,
                    college,
                    draft_class,
                    height_inches,
                    weight_lb,
                    json.dumps(combine_results) if combine_results else None,
                    json.dumps(accomplishments) if accomplishments is not None else None,
                    json.dumps(merged_sources) if merged_sources else None,
                ),
            )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_college_comparison_seasons(
    player_key: str,
    seasons: list[dict[str, object]],
) -> None:
    """Persist season stats and the source URL for every available metric."""
    if not seasons:
        return
    connection = _connect_to_database()
    try:
        with connection.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO {COLLEGE_COMPARISON_STATS_TABLE_NAME} (
                    player_key, season, games, stats_json, sources_json, data_status
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    games = VALUES(games),
                    stats_json = VALUES(stats_json),
                    sources_json = VALUES(sources_json),
                    data_status = VALUES(data_status)
                """,
                [
                    (
                        player_key,
                        int(season["season"]),
                        season.get("games"),
                        json.dumps(season.get("stats", {})),
                        json.dumps(season.get("sources", {})),
                        season.get(
                            "data_status",
                            "available" if season.get("stats") else "unavailable",
                        ),
                    )
                    for season in seasons
                ],
            )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def sync_college_comparison_player_pool(
    profiles: list[dict[str, object]],
) -> None:
    """Upsert one season's automatically sourced college-player profiles."""
    profile_rows = []
    season_rows = []
    for profile in profiles:
        season = profile.get("season_stats")
        if not isinstance(season, dict):
            continue
        player_key = str(profile["player_key"])
        source_url = str(season.get("source_url") or "")
        profile_rows.append(
            (
                player_key,
                "college_player",
                str(profile["player_name"]),
                str(profile["position_group"]),
                str(profile["college"]),
                json.dumps({"college_stats": source_url}) if source_url else None,
            )
        )
        season_rows.append(
            (
                player_key,
                int(season["season"]),
                season.get("games"),
                json.dumps(season.get("stats", {})),
                json.dumps(season.get("sources", {})),
                season.get(
                    "data_status",
                    "available" if season.get("stats") else "unavailable",
                ),
            )
        )
    if not profile_rows:
        return

    connection = _connect_to_database()
    try:
        with connection.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO {COLLEGE_COMPARISON_PROFILES_TABLE_NAME} (
                    player_key, player_type, player_name, position_group,
                    college, profile_sources_json
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    player_type = VALUES(player_type),
                    player_name = VALUES(player_name),
                    position_group = VALUES(position_group),
                    college = VALUES(college),
                    profile_sources_json = VALUES(profile_sources_json)
                """,
                profile_rows,
            )
            cursor.executemany(
                f"""
                INSERT INTO {COLLEGE_COMPARISON_STATS_TABLE_NAME} (
                    player_key, season, games, stats_json, sources_json, data_status
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    games = VALUES(games),
                    stats_json = VALUES(stats_json),
                    sources_json = VALUES(sources_json),
                    data_status = VALUES(data_status)
                """,
                season_rows,
            )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def load_college_comparison_profiles(
    position_group: str | None = None,
) -> list[dict[str, object]]:
    """Read comparison profiles and their source-attributed college seasons."""
    connection = _connect_to_database()
    try:
        with connection.cursor(dictionary=True) as cursor:
            query = f"""
                SELECT player_key, player_type, player_name, position_group,
                       college, draft_class, height_inches, weight_lb,
                       combine_results_json, accomplishments_json,
                       profile_sources_json
                FROM {COLLEGE_COMPARISON_PROFILES_TABLE_NAME}
            """
            params: tuple[object, ...] = ()
            if position_group:
                query += " WHERE position_group = %s"
                params = (position_group,)
            query += " ORDER BY player_type, player_name"
            cursor.execute(query, params)
            profiles = cursor.fetchall()
            cursor.execute(
                f"""
                SELECT player_key, season, games, stats_json, sources_json, data_status
                FROM {COLLEGE_COMPARISON_STATS_TABLE_NAME}
                ORDER BY season
                """
            )
            season_rows = cursor.fetchall()
    finally:
        connection.close()

    seasons_by_player: dict[str, list[dict[str, object]]] = {}
    for row in season_rows:
        seasons_by_player.setdefault(str(row["player_key"]), []).append(
            {
                "season": row["season"],
                "games": row["games"],
                "stats": _decode_json(row["stats_json"], {}),
                "sources": _decode_json(row["sources_json"], {}),
                "data_status": row["data_status"],
            }
        )
    for profile in profiles:
        profile["accomplishments"] = _decode_json(
            profile.pop("accomplishments_json"), []
        )
        profile["combine_results"] = _decode_json(
            profile.pop("combine_results_json"), {}
        )
        profile["profile_sources"] = _decode_json(
            profile.pop("profile_sources_json"), {}
        )
        profile["season_stats"] = seasons_by_player.get(
            str(profile["player_key"]), []
        )
    return profiles


def _decode_json(value: object, default: object) -> object:
    if isinstance(value, (dict, list)):
        return value
    if value is None:
        return default
    if not isinstance(value, str):
        raise TypeError(f"Expected stored JSON text, received {type(value).__name__}.")
    return json.loads(value)


def save_touchdown_summary(
    summary: pl.DataFrame,
    seasons: list[int],
    down: int | None,
) -> str:
    """Persist all generated summary rows and return the saved run ID."""
    connection = _connect_to_database()
    run_id = str(uuid4())
    saved_at = datetime.now(timezone.utc).replace(tzinfo=None)
    season_selection = ",".join(map(str, sorted(seasons)))
    rows = [
        (
            run_id,
            season_selection,
            down,
            row["Situation"],
            row["Play type"],
            row["Plays"],
            row["Touchdowns"],
            row["Touchdown rate (%)"],
            saved_at,
        )
        for row in summary.to_dicts()
    ]
    insert_sql = f"""
    INSERT INTO {TABLE_NAME} (
        run_id, seasons, down_filter, distance_band, play_category,
        plays, touchdowns, touchdown_rate, saved_at
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute(CREATE_TABLE_SQL)
            connection.start_transaction()
            cursor.executemany(insert_sql, rows)
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()
    return run_id


def save_analysis_summaries(
    touchdown_summary: pl.DataFrame,
    turnover_outcomes: pl.DataFrame,
    defensive_turnovers: pl.DataFrame,
    seasons: list[int],
    down: int | None,
    player_values: pl.DataFrame,
) -> str:
    """Persist dashboard summaries and leaguewide player values in one run."""
    connection = _connect_to_database()
    run_id = str(uuid4())
    saved_at = datetime.now(timezone.utc).replace(tzinfo=None)
    season_selection = ",".join(map(str, sorted(seasons)))
    touchdown_rows = [
        (
            run_id,
            season_selection,
            down,
            row["Situation"],
            row["Play type"],
            row["Plays"],
            row["Touchdowns"],
            row["Touchdown rate (%)"],
            saved_at,
        )
        for row in touchdown_summary.to_dicts()
    ]
    turnover_rows = [
        (
            run_id,
            season_selection,
            row["Turnover margin"],
            row["Games"],
            row["Wins"],
            row["Losses"],
            row["Ties"],
            row["Win rate (%)"],
            saved_at,
        )
        for row in turnover_outcomes.to_dicts()
    ]
    defensive_rows = [
        (
            run_id,
            season_selection,
            row["Blitz pressure"],
            row["Pass plays"],
            row["Interceptions"],
            row["Strip sacks (forced)"],
            row["Strip sacks recovered"],
            row["Interception rate (%)"],
            row["Strip-sack rate (%)"],
            saved_at,
        )
        for row in defensive_turnovers.to_dicts()
    ]
    player_value_rows = [
        (
            run_id,
            season_selection,
            row["player_id"],
            row["player_name"],
            row["team"],
            row["position_group"],
            row["games"],
            row["seasons"],
            row["age_years"],
            row["last_season"],
            row["played_latest_completed_season"],
            row["cap_hit_m"],
            row["estimated_cap_hit_m"],
            row["offensive_yards"],
            row["offensive_touchdowns"],
            row["qb_td_int_ratio"],
            row["tackles"],
            row["sacks"],
            row["defensive_interceptions"],
            row["forced_fumbles"],
            row["fumble_recoveries"],
            row["defensive_takeaways"],
            row["is_active"],
            row["is_steelers"],
            row["is_rostered"],
            row["roster_status_known"],
            row["is_retired"],
            row["retirement_status_known"],
            saved_at,
        )
        for row in player_values.to_dicts()
    ]
    inserts = [
        (
            CREATE_TABLE_SQL,
            f"""
            INSERT INTO {TABLE_NAME} (
                run_id, seasons, down_filter, distance_band, play_category,
                plays, touchdowns, touchdown_rate, saved_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            touchdown_rows,
        ),
        (
            CREATE_TURNOVER_OUTCOMES_TABLE_SQL,
            f"""
            INSERT INTO {TURNOVER_OUTCOMES_TABLE_NAME} (
                run_id, seasons, turnover_margin, games, wins, losses, ties,
                win_rate, saved_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            turnover_rows,
        ),
        (
            CREATE_DEFENSIVE_TURNOVERS_TABLE_SQL,
            f"""
            INSERT INTO {DEFENSIVE_TURNOVERS_TABLE_NAME} (
                run_id, seasons, blitz_pressure, pass_plays, interceptions,
                strip_sacks_forced, strip_sacks_recovered, interception_rate,
                strip_sack_rate, saved_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            defensive_rows,
        ),
        (
            CREATE_PLAYER_VALUES_TABLE_SQL,
            f"""
            INSERT INTO {PLAYER_VALUES_TABLE_NAME} (
                run_id, seasons, player_id, player_name, team, position_group,
                games, seasons_count, age_years, last_season,
                played_latest_completed_season, cap_hit_m, estimated_cap_hit_m,
                offensive_yards, offensive_touchdowns, qb_td_int_ratio,
                tackles, sacks, defensive_interceptions,
                forced_fumbles, fumble_recoveries, defensive_takeaways,
                is_active, is_steelers, is_rostered, roster_status_known,
                is_retired, retirement_status_known, saved_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            player_value_rows,
        ),
    ]
    try:
        with connection.cursor() as cursor:
            for create_sql, _, _ in inserts:
                cursor.execute(create_sql)
            cursor.execute(f"SHOW COLUMNS FROM {PLAYER_VALUES_TABLE_NAME}")
            existing_columns: set[str] = set()
            for column in cursor.fetchall():
                if isinstance(column, dict):
                    existing_columns.add(str(column["Field"]))
                else:
                    existing_columns.add(str(column[0]))
            for column_name, column_definition in (
                ("qb_td_int_ratio", "DECIMAL(12, 4) NOT NULL DEFAULT 0"),
                ("tackles", "BIGINT UNSIGNED NOT NULL DEFAULT 0"),
                ("sacks", "BIGINT UNSIGNED NOT NULL DEFAULT 0"),
                ("is_active", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("is_rostered", "BOOLEAN NOT NULL DEFAULT TRUE"),
                ("roster_status_known", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("is_retired", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("retirement_status_known", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("estimated_cap_hit_m", "DECIMAL(12, 3) NULL"),
                ("age_years", "TINYINT UNSIGNED NULL"),
                ("last_season", "SMALLINT UNSIGNED NULL"),
                (
                    "played_latest_completed_season",
                    "BOOLEAN NOT NULL DEFAULT FALSE",
                ),
            ):
                if column_name not in existing_columns:
                    cursor.execute(
                        f"ALTER TABLE {PLAYER_VALUES_TABLE_NAME} "
                        f"ADD COLUMN {column_name} {column_definition}"
                    )
            cursor.execute(
                f"ALTER TABLE {PLAYER_VALUES_TABLE_NAME} "
                "MODIFY COLUMN offensive_yards BIGINT NOT NULL"
            )
            connection.start_transaction()
            for _, insert_sql, rows in inserts:
                cursor.executemany(insert_sql, rows)
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        connection.close()
    return run_id
