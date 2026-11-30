"""Leaguewide player production and salary-cap efficiency summaries."""

from __future__ import annotations

from datetime import date

import polars as pl

OFFENSIVE_POSITION_GROUPS = ("QB", "RB", "TE", "WR")
DEFENSIVE_POSITION_GROUPS = ("DB", "DL", "LB")

PLAYER_VALUE_SCHEMA = {
    "player_id": pl.String,
    "player_name": pl.String,
    "team": pl.String,
    "position_group": pl.String,
    "games": pl.Int64,
    "seasons": pl.Int64,
    "age_years": pl.Int64,
    "last_season": pl.Int64,
    "played_latest_completed_season": pl.Boolean,
    "cap_hit_m": pl.Float64,
    "estimated_cap_hit_m": pl.Float64,
    "offensive_yards": pl.Float64,
    "offensive_touchdowns": pl.Float64,
    "qb_td_int_ratio": pl.Float64,
    "tackles": pl.Float64,
    "sacks": pl.Float64,
    "defensive_interceptions": pl.Float64,
    "forced_fumbles": pl.Float64,
    "fumble_recoveries": pl.Float64,
    "defensive_takeaways": pl.Float64,
    "is_active": pl.Boolean,
    "is_steelers": pl.Boolean,
    "is_rostered": pl.Boolean,
    "roster_status_known": pl.Boolean,
    "is_retired": pl.Boolean,
    "retirement_status_known": pl.Boolean,
}


def current_active_player_ids(rosters: pl.DataFrame) -> set[str]:
    """Return player IDs listed as active on the latest roster week."""
    required_columns = {"week", "status", "gsis_id"}
    missing_columns = sorted(required_columns - set(rosters.columns))
    if missing_columns:
        raise ValueError(f"rosters are missing required columns: {missing_columns}")
    if rosters.is_empty():
        raise ValueError("the current-season roster data is empty")

    latest_week = rosters.get_column("week").max()
    return set(
        rosters.filter(
            (pl.col("week") == latest_week)
            & (pl.col("status") == "ACT")
            & pl.col("gsis_id").is_not_null()
        )
        .get_column("gsis_id")
        .cast(pl.String)
        .to_list()
    )


def current_rostered_player_ids(rosters: pl.DataFrame) -> set[str]:
    """Return player IDs on an active, reserve, or practice-squad roster."""
    required_columns = {"week", "status", "gsis_id"}
    missing_columns = sorted(required_columns - set(rosters.columns))
    if missing_columns:
        raise ValueError(f"rosters are missing required columns: {missing_columns}")
    if rosters.is_empty():
        raise ValueError("the current-season roster data is empty")

    latest_week = rosters.get_column("week").max()
    return set(
        rosters.filter(
            (pl.col("week") == latest_week)
            & pl.col("status").is_in(["ACT", "RES", "DEV"])
            & pl.col("gsis_id").is_not_null()
        )
        .get_column("gsis_id")
        .cast(pl.String)
        .to_list()
    )


def current_roster_status_ids(rosters: pl.DataFrame) -> set[str]:
    """Return all player IDs with a status in the latest roster week."""
    required_columns = {"week", "status", "gsis_id"}
    missing_columns = sorted(required_columns - set(rosters.columns))
    if missing_columns:
        raise ValueError(f"rosters are missing required columns: {missing_columns}")
    if rosters.is_empty():
        raise ValueError("the current-season roster data is empty")

    latest_week = rosters.get_column("week").max()
    return set(
        rosters.filter(
            (pl.col("week") == latest_week)
            & pl.col("status").is_not_null()
            & pl.col("gsis_id").is_not_null()
        )
        .get_column("gsis_id")
        .cast(pl.String)
        .to_list()
    )


def current_retired_player_ids(rosters: pl.DataFrame) -> set[str]:
    """Return player IDs explicitly marked retired in the latest roster week."""
    required_columns = {"week", "status", "gsis_id"}
    missing_columns = sorted(required_columns - set(rosters.columns))
    if missing_columns:
        raise ValueError(f"rosters are missing required columns: {missing_columns}")
    if rosters.is_empty():
        raise ValueError("the current-season roster data is empty")

    latest_week = rosters.get_column("week").max()
    return set(
        rosters.filter(
            (pl.col("week") == latest_week)
            & (pl.col("status") == "RET")
            & pl.col("gsis_id").is_not_null()
        )
        .get_column("gsis_id")
        .cast(pl.String)
        .to_list()
    )


def current_steelers_roster_ids(rosters: pl.DataFrame) -> set[str]:
    """Return player IDs on Pittsburgh's latest listed active/reserve roster."""
    required_columns = {"week", "team", "status", "gsis_id"}
    missing_columns = sorted(required_columns - set(rosters.columns))
    if missing_columns:
        raise ValueError(f"rosters are missing required columns: {missing_columns}")
    if rosters.is_empty():
        raise ValueError("the current-season roster data is empty")

    latest_week = rosters.get_column("week").max()
    return set(
        rosters.filter(
            (pl.col("week") == latest_week)
            & (pl.col("team") == "PIT")
            & pl.col("status").is_in(["ACT", "RES", "DEV"])
            & pl.col("gsis_id").is_not_null()
        )
        .get_column("gsis_id")
        .cast(pl.String)
        .to_list()
    )


def player_age_years(birth_date: object, as_of: date) -> int | None:
    """Return a player's age on a date, or None for a missing/invalid birth date."""
    if birth_date is None:
        return None
    try:
        parsed_birth_date = (
            birth_date
            if isinstance(birth_date, date)
            else date.fromisoformat(str(birth_date))
        )
    except ValueError:
        return None
    return as_of.year - parsed_birth_date.year - (
        (as_of.month, as_of.day) < (parsed_birth_date.month, parsed_birth_date.day)
    )


def summarize_player_value(
    player_stats: pl.DataFrame,
    contracts: pl.DataFrame,
    seasons: list[int],
    current_steelers_ids: set[str] | None = None,
    current_active_ids: set[str] | None = None,
    current_rostered_ids: set[str] | None = None,
    current_roster_status_ids: set[str] | None = None,
    current_retired_ids: set[str] | None = None,
    player_directory: pl.DataFrame | None = None,
    latest_completed_season: int | None = None,
    as_of_date: date | None = None,
) -> pl.DataFrame:
    """Aggregate player production and cap hits for the selected seasons.

    Offensive yards and touchdowns use passing plus rushing stats for QBs,
    rushing plus receiving stats for RBs, and receiving stats for WRs and TEs.
    Defensive takeaways count interceptions and opponent-fumble recoveries;
    forced fumbles are also reported, whether or not the defense recovered them.
    """
    required_stats = {
        "player_id",
        "player_display_name",
        "position_group",
        "season",
        "recent_team",
        "games",
        "passing_yards",
        "rushing_yards",
        "receiving_yards",
        "passing_tds",
        "passing_interceptions",
        "rushing_tds",
        "receiving_tds",
        "def_interceptions",
        "def_fumbles_forced",
        "fumble_recovery_opp",
        "def_tackles_solo",
        "def_tackle_assists",
        "def_sacks",
    }
    missing_stats = sorted(required_stats - set(player_stats.columns))
    if missing_stats:
        raise ValueError(f"player stats are missing required columns: {missing_stats}")
    if not {"gsis_id", "season_history"}.issubset(contracts.columns):
        raise ValueError("contracts are missing required player and season history columns")

    selected_seasons = {int(season) for season in seasons}
    if not selected_seasons:
        return pl.DataFrame(schema=PLAYER_VALUE_SCHEMA)
    if player_directory is not None:
        required_player_columns = {"gsis_id", "birth_date", "last_season"}
        missing_player_columns = sorted(
            required_player_columns - set(player_directory.columns)
        )
        if missing_player_columns:
            raise ValueError(
                f"player directory is missing required columns: {missing_player_columns}"
            )
        if latest_completed_season is None:
            raise ValueError(
                "latest_completed_season is required with the player directory"
            )
        as_of = as_of_date or date.today()
        profile_by_player: dict[str, dict[str, int | None]] = {}
        for profile in player_directory.select(
            "gsis_id", "birth_date", "last_season"
        ).to_dicts():
            player_id = profile["gsis_id"]
            if not player_id:
                continue
            try:
                last_season = int(profile["last_season"])
            except (TypeError, ValueError):
                last_season = None
            profile_by_player[str(player_id)] = {
                "age_years": player_age_years(profile["birth_date"], as_of),
                "last_season": last_season,
            }
    else:
        profile_by_player = {}

    cap_hits: dict[tuple[str, int, str], float] = {}
    latest_cap_hits: dict[tuple[str, int, str], float] = {}
    for contract in contracts.select("gsis_id", "season_history").to_dicts():
        player_id = contract["gsis_id"]
        if not player_id:
            continue
        for season_entry in contract["season_history"] or []:
            try:
                season = int(season_entry.get("year"))
                cap_hit = float(season_entry.get("cap_number"))
            except (TypeError, ValueError):
                continue
            team = season_entry.get("team")
            if not team:
                continue
            player_key = str(player_id)
            key = (player_key, season, str(team))
            latest_cap_hits[key] = max(latest_cap_hits.get(key, cap_hit), cap_hit)
            if season in selected_seasons:
                cap_hits[key] = max(cap_hits.get(key, cap_hit), cap_hit)

    latest_season_by_player: dict[str, int] = {}
    for player_id, season, _ in latest_cap_hits:
        latest_season_by_player[player_id] = max(
            latest_season_by_player.get(player_id, season), season
        )
    latest_cap_hit_by_player: dict[str, float] = {}
    for (player_id, season, _), cap_hit in latest_cap_hits.items():
        if season == latest_season_by_player[player_id]:
            latest_cap_hit_by_player[player_id] = (
                latest_cap_hit_by_player.get(player_id, 0.0) + cap_hit
            )

    cap_rows = [
        {
            "player_id": player_id,
            "season": season,
            "cap_hit_m": cap_hit,
        }
        for (player_id, season, team), cap_hit in cap_hits.items()
    ]
    if cap_rows:
        cap_by_player_season = pl.DataFrame(cap_rows).group_by(
            ["player_id", "season"]
        ).agg(pl.col("cap_hit_m").sum())
    else:
        cap_by_player_season = pl.DataFrame(
            schema={
                "player_id": pl.String,
                "season": pl.Int64,
                "cap_hit_m": pl.Float64,
            }
        )

    stats = player_stats.filter(
        pl.col("season").is_in(sorted(selected_seasons))
        & pl.col("position_group").is_in(
            [*OFFENSIVE_POSITION_GROUPS, *DEFENSIVE_POSITION_GROUPS]
        )
        & pl.col("player_id").is_not_null()
    ).with_columns(
        pl.col("player_id").cast(pl.String),
        pl.col("player_display_name").fill_null("").alias("player_name"),
        pl.col("recent_team").fill_null("").alias("team"),
        pl.col("passing_yards").fill_null(0).cast(pl.Float64),
        pl.col("rushing_yards").fill_null(0).cast(pl.Float64),
        pl.col("receiving_yards").fill_null(0).cast(pl.Float64),
        pl.col("passing_tds").fill_null(0).cast(pl.Float64),
        pl.col("passing_interceptions").fill_null(0).cast(pl.Float64),
        pl.col("rushing_tds").fill_null(0).cast(pl.Float64),
        pl.col("receiving_tds").fill_null(0).cast(pl.Float64),
        pl.col("def_interceptions").fill_null(0).cast(pl.Float64),
        pl.col("def_fumbles_forced").fill_null(0).cast(pl.Float64),
        pl.col("fumble_recovery_opp").fill_null(0).cast(pl.Float64),
        pl.col("def_tackles_solo").fill_null(0).cast(pl.Float64),
        pl.col("def_tackle_assists").fill_null(0).cast(pl.Float64),
        pl.col("def_sacks").fill_null(0).cast(pl.Float64),
        pl.col("games").fill_null(0).cast(pl.Int64),
    ).with_columns(
        pl.when(pl.col("position_group") == "QB")
        .then(pl.col("passing_yards") + pl.col("rushing_yards"))
        .when(pl.col("position_group") == "RB")
        .then(pl.col("rushing_yards") + pl.col("receiving_yards"))
        .when(pl.col("position_group").is_in(["WR", "TE"]))
        .then(pl.col("receiving_yards"))
        .otherwise(0.0)
        .alias("offensive_yards"),
        pl.when(pl.col("position_group") == "QB")
        .then(pl.col("passing_tds") + pl.col("rushing_tds"))
        .when(pl.col("position_group") == "RB")
        .then(pl.col("rushing_tds") + pl.col("receiving_tds"))
        .when(pl.col("position_group").is_in(["WR", "TE"]))
        .then(pl.col("receiving_tds"))
        .otherwise(0.0)
        .alias("offensive_touchdowns"),
        (pl.col("def_interceptions") + pl.col("fumble_recovery_opp")).alias(
            "defensive_takeaways"
        ),
        (pl.col("def_tackles_solo") + pl.col("def_tackle_assists")).alias(
            "tackles"
        ),
    )

    by_player_season = stats.group_by(
        ["player_id", "season", "position_group"]
    ).agg(
        pl.col("player_name").filter(pl.col("player_name") != "").first(),
        pl.col("team").filter(pl.col("team") != "").unique().sort().str.join("/").alias("team"),
        pl.col("games").sum(),
        pl.col("offensive_yards").sum(),
        pl.col("offensive_touchdowns").sum(),
        pl.col("passing_tds").sum().alias("qb_passing_tds"),
        pl.col("passing_interceptions").sum().alias("qb_passing_interceptions"),
        pl.col("tackles").sum(),
        pl.col("def_sacks").sum().alias("sacks"),
        pl.col("def_interceptions").sum().alias("defensive_interceptions"),
        pl.col("def_fumbles_forced").sum().alias("forced_fumbles"),
        pl.col("fumble_recovery_opp").sum().alias("fumble_recoveries"),
        pl.col("defensive_takeaways").sum(),
    )
    valued = by_player_season.join(
        cap_by_player_season,
        on=["player_id", "season"],
        how="left",
    ).with_columns(
        pl.col("cap_hit_m").fill_null(0.0),
        pl.col("player_id")
        .replace_strict(latest_cap_hit_by_player, default=None, return_dtype=pl.Float64)
        .alias("estimated_cap_hit_m"),
        pl.col("player_id")
        .replace_strict(
            {
                player_id: profile["age_years"]
                for player_id, profile in profile_by_player.items()
            },
            default=None,
            return_dtype=pl.Int64,
        )
        .alias("age_years"),
        pl.col("player_id")
        .replace_strict(
            {
                player_id: profile["last_season"]
                for player_id, profile in profile_by_player.items()
            },
            default=None,
            return_dtype=pl.Int64,
        )
        .alias("last_season"),
        pl.col("player_id")
        .replace_strict(
            {
                player_id: profile["last_season"] is not None
                and profile["last_season"] >= latest_completed_season
                for player_id, profile in profile_by_player.items()
            },
            default=False,
            return_dtype=pl.Boolean,
        )
        .alias("played_latest_completed_season"),
        pl.col("player_id")
        .is_in(sorted(current_steelers_ids or set()))
        .alias("is_steelers"),
        pl.col("player_id")
        .is_in(sorted(current_active_ids or set()))
        .alias("is_active"),
        pl.col("player_id")
        .is_in(sorted(current_rostered_ids or set()))
        .alias("is_rostered"),
        pl.col("player_id")
        .is_in(sorted(current_roster_status_ids or set()))
        .alias("roster_status_known"),
        pl.col("player_id")
        .is_in(sorted(current_retired_ids or set()))
        .alias("is_retired"),
        pl.col("player_id")
        .is_in(sorted(current_roster_status_ids or set()))
        .alias("retirement_status_known"),
    )
    if not valued.height:
        return pl.DataFrame(schema=PLAYER_VALUE_SCHEMA)

    return (
        valued.group_by(["player_id", "position_group"])
        .agg(
            pl.col("player_name").filter(pl.col("player_name") != "").first(),
            pl.col("team").filter(pl.col("team") != "").unique().sort().str.join(", "),
            pl.col("games").sum(),
            pl.col("season").n_unique().alias("seasons"),
            pl.col("age_years").drop_nulls().first(),
            pl.col("last_season").drop_nulls().max(),
            pl.col("played_latest_completed_season").any(),
            pl.col("cap_hit_m").sum(),
            pl.col("estimated_cap_hit_m").max(),
            pl.col("offensive_yards").sum(),
            pl.col("offensive_touchdowns").sum(),
            pl.col("qb_passing_tds").sum(),
            pl.col("qb_passing_interceptions").sum(),
            pl.col("tackles").sum(),
            pl.col("sacks").sum(),
            pl.col("defensive_interceptions").sum(),
            pl.col("forced_fumbles").sum(),
            pl.col("fumble_recoveries").sum(),
            pl.col("defensive_takeaways").sum(),
            pl.col("is_active").any(),
            pl.col("is_steelers").any(),
            pl.col("is_rostered").any(),
            pl.col("roster_status_known").all(),
            pl.col("is_retired").any(),
            pl.col("retirement_status_known").all(),
        )
        .with_columns(
            (
                (pl.col("qb_passing_tds") + 1)
                / (pl.col("qb_passing_interceptions") + 1)
            ).alias("qb_td_int_ratio")
        )
        .select(list(PLAYER_VALUE_SCHEMA))
        .sort(["position_group", "player_name"])
    )


def rank_player_values(
    player_values: pl.DataFrame,
    position_groups: tuple[str, ...],
    metric_column: str,
    minimum_games: int,
    scope: str,
    position_filter: str = "All",
) -> pl.DataFrame:
    """Rank free-agent candidates by production and other players by cap efficiency."""
    is_free_agent_scope = scope == "Free-agent candidates"
    filtered = player_values.filter(
        pl.col("position_group").is_in(position_groups)
        & (pl.col("games") >= minimum_games)
    )
    older_unconfirmed_or_retired = (
        pl.col("age_years").is_not_null()
        & (pl.col("age_years") > 35)
        & (
            ~pl.col("roster_status_known")
            | ~pl.col("retirement_status_known")
            | pl.col("is_retired")
        )
    )
    filtered = filtered.filter(~older_unconfirmed_or_retired)
    if is_free_agent_scope:
        filtered = filtered.filter(
            ~pl.col("is_rostered")
            & ~pl.col("is_retired")
            & pl.col("roster_status_known")
            & pl.col("retirement_status_known")
            & pl.col("played_latest_completed_season")
            & pl.col("age_years").is_not_null()
            & (pl.col("age_years") <= 35)
            & (pl.col("games") > 0)
        )
    else:
        filtered = filtered.filter(pl.col("cap_hit_m") * 1_000_000 > 1)
    if scope == "Currently active players":
        filtered = filtered.filter(pl.col("is_active"))
    if position_filter != "All":
        filtered = filtered.filter(pl.col("position_group") == position_filter)

    rank_production = pl.col(metric_column)
    if metric_column in {
        "offensive_yards",
        "offensive_touchdowns",
        "tackles",
        "sacks",
        "defensive_takeaways",
    }:
        rank_production = (
            pl.when(
                (pl.col("position_group") == "QB")
                & (metric_column == "offensive_touchdowns")
            )
            .then(pl.col("qb_td_int_ratio"))
            .when(pl.col("games") > 0)
            .then(pl.col(metric_column) / pl.col("games"))
            .otherwise(0.0)
        )
    ranked = (
        filtered.with_columns(rank_production.alias("Rank production"))
        .filter(pl.col("Rank production") > 0)
        .sort(
            ["position_group", "Rank production", "player_name"],
            descending=[False, True, False],
        )
        .with_columns(
            pl.when(
                (pl.col("estimated_cap_hit_m") * 1_000_000 > 1)
                & is_free_agent_scope
            )
            .then(
                pl.col("Rank production")
                / (pl.col("estimated_cap_hit_m") * 1_000_000).log()
            )
            .when(is_free_agent_scope)
            .then(None)
            .otherwise(
                pl.col("Rank production")
                / (pl.col("cap_hit_m") * 1_000_000).log()
            )
            .alias("Rank score")
        )
        .with_columns(
            pl.col("Rank score")
            .rank(method="ordinal", descending=True)
            .over("position_group")
            .alias("Position rank")
        )
        .sort(
            ["position_group", "Position rank", "player_name"],
            nulls_last=True,
        )
    )
    if scope == "Steelers players only":
        ranked = ranked.filter(pl.col("is_steelers"))
    if is_free_agent_scope:
        ranked = ranked.with_columns(
            pl.when(
                pl.col("roster_status_known")
                & pl.col("retirement_status_known")
            )
            .then(pl.lit("Confirmed not rostered"))
            .otherwise(pl.lit("Unconfirmed"))
            .alias("candidate_status")
        )
    return ranked