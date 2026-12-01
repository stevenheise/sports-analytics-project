"""Streamlit dashboard for Pittsburgh Steelers play and game analysis."""

from datetime import date
import html
import math
import re
from uuid import uuid4

import nflreadpy as nfl
import mysql.connector
import polars as pl
import streamlit as st

from vercel.college_comparisons import (
    POSITION_GROUPS,
    POSITION_METRICS,
    compare_profiles,
    derive_college_metrics,
    historical_player_seeds,
)
from college_data import (
    CollegeDataSourceError,
    fetch_player_seasons,
    fetch_season_player_pool,
    parse_sourced_season_csv,
)
from database import (
    DatabaseConfigurationError,
    initialize_college_comparison_tables,
    load_college_comparison_profiles,
    save_analysis_summaries,
    save_college_comparison_profile,
    save_college_comparison_seasons,
    sync_college_comparison_player_pool,
)
from nfl_data import DATA_DIR, load_ftn_charting as read_ftn_charting
from nfl_data import load_play_by_play as read_play_by_play
from player_analysis import (
    DEFENSIVE_POSITION_GROUPS,
    OFFENSIVE_POSITION_GROUPS,
    current_active_player_ids,
    current_retired_player_ids,
    current_roster_status_ids,
    current_rostered_player_ids,
    current_steelers_roster_ids,
    rank_player_values,
    summarize_player_value,
)
from play_analysis import (
    summarize_defensive_turnovers_by_blitz,
    summarize_plays,
    summarize_turnover_margin_outcomes,
)


def _render_college_comparisons() -> None:
    st.subheader("Historical Steelers player matches")
    st.caption(
        "Select a historical Steelers player to rank the 10 closest same-position "
        "players from a sourced college season. Candidates are not confirmed "
        "NFL Draft entrants, and similarity is not a prediction of NFL success."
    )
    try:
        initialize_college_comparison_tables()
        profiles = load_college_comparison_profiles()
    except DatabaseConfigurationError as exc:
        st.error(str(exc))
        return
    except mysql.connector.Error as exc:
        st.error(
            "TiDB could not load college-comparison data "
            f"(MySQL error {exc.errno}). Check the connection and permissions."
        )
        return

    position = st.selectbox("Position group", POSITION_GROUPS, key="college_position")
    candidate_season = st.number_input(
        "College season for player matches",
        min_value=2000,
        max_value=date.today().year,
        value=max(2000, date.today().year - 1),
        step=1,
        key="college_candidate_season",
        help=(
            "The pool includes same-position players with statistics in that "
            "season; it is not a list of confirmed NFL draft entrants."
        ),
    )
    if st.button("Load college players for this season", key="college_pool_refresh"):
        try:
            with st.spinner("Loading sourced college player statistics…"):
                player_pool = fetch_season_player_pool(int(candidate_season))
                sync_college_comparison_player_pool(player_pool)
        except CollegeDataSourceError as exc:
            st.error(str(exc))
        except (DatabaseConfigurationError, mysql.connector.Error) as exc:
            st.error(f"Could not save the college player pool: {exc}")
        else:
            st.success(
                f"Loaded {len(player_pool):,} sourced college player profiles "
                f"for the {int(candidate_season)} season."
            )
            st.rerun()

    position_profiles = [
        profile for profile in profiles
        if profile["position_group"] == position
    ]
    if not any(
        profile.get("player_type") == "historical"
        for profile in position_profiles
    ):
        st.info("No historical Steelers profiles are registered for this position.")

    with st.expander("Add or update a historical Steelers profile"):
        with st.form("college_profile_form", clear_on_submit=True):
            name = st.text_input("Player name")
            college = st.text_input("College")
            profile_position = st.selectbox(
                "Position group",
                POSITION_GROUPS,
                index=POSITION_GROUPS.index(position),
                key="college_profile_position",
            )
            height_inches = st.number_input(
                "Height (inches; leave 0 if unavailable)",
                min_value=0.0,
                max_value=100.0,
                value=0.0,
                step=0.1,
            )
            weight_lb = st.number_input(
                "Weight (lb; leave 0 if unavailable)",
                min_value=0.0,
                max_value=1000.0,
                value=0.0,
                step=0.1,
            )
            forty_yard_dash = st.number_input(
                "40-yard dash (seconds; leave 0 if unavailable)",
                min_value=0.0,
                max_value=30.0,
                value=0.0,
                step=0.01,
            )
            bench_press = st.number_input(
                "Bench press reps (leave 0 if unavailable)",
                min_value=0.0,
                max_value=100.0,
                value=0.0,
                step=1.0,
            )
            vertical_jump = st.number_input(
                "Vertical jump (inches; leave 0 if unavailable)",
                min_value=0.0,
                max_value=100.0,
                value=0.0,
                step=0.1,
            )
            broad_jump = st.number_input(
                "Broad jump (inches; leave 0 if unavailable)",
                min_value=0.0,
                max_value=500.0,
                value=0.0,
                step=0.1,
            )
            three_cone = st.number_input(
                "3-cone drill (seconds; leave 0 if unavailable)",
                min_value=0.0,
                max_value=60.0,
                value=0.0,
                step=0.01,
            )
            shuttle = st.number_input(
                "20-yard shuttle (seconds; leave 0 if unavailable)",
                min_value=0.0,
                max_value=60.0,
                value=0.0,
                step=0.01,
            )
            accomplishments_text = st.text_area(
                "NFL accomplishments (reference only; separate from college stats)"
            )
            profile_source = st.text_input(
                "Source URL for profile details (optional)"
            )
            if st.form_submit_button("Save profile"):
                if not name.strip():
                    st.error("Enter a player name before saving.")
                elif (
                    (
                        college.strip()
                        or height_inches
                        or weight_lb
                        or forty_yard_dash
                        or bench_press
                        or vertical_jump
                        or broad_jump
                        or three_cone
                        or shuttle
                        or accomplishments_text.strip()
                    )
                    and not profile_source.strip().startswith(("https://", "http://"))
                ):
                    st.error(
                        "Add an http(s) source URL when entering college, "
                        "measurement, combine, or accomplishment details."
                    )
                else:
                    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
                    key_prefix = "historical"
                    slug = slug[:48] or uuid4().hex
                    known_profile = next(
                        (
                            profile
                            for profile in historical_player_seeds()
                            if profile["player_name"].casefold()
                            == name.strip().casefold()
                            and profile["position_group"] == profile_position
                        ),
                        None,
                    )
                    player_key = (
                        str(known_profile["player_key"])
                        if key_prefix == "historical" and known_profile
                        else f"historical:{slug}"
                    )
                    try:
                        save_college_comparison_profile(
                            player_key=player_key,
                            player_type=key_prefix,
                            player_name=name.strip(),
                            position_group=profile_position,
                            college=college.strip() or None,
                            draft_class=None,
                            height_inches=height_inches or None,
                            weight_lb=weight_lb or None,
                            combine_results={
                                key: value
                                for key, value in (
                                    ("forty_yard_dash_seconds", forty_yard_dash),
                                    ("bench_press_reps", bench_press),
                                    ("vertical_jump_inches", vertical_jump),
                                    ("broad_jump_inches", broad_jump),
                                    ("three_cone_seconds", three_cone),
                                    ("twenty_yard_shuttle_seconds", shuttle),
                                )
                                if value
                            },
                            accomplishments=(
                                [
                                    {
                                        "description": item.strip(),
                                        "source": profile_source.strip(),
                                    }
                                    for item in accomplishments_text.splitlines()
                                    if item.strip()
                                ]
                                if accomplishments_text.strip()
                                else None
                            ),
                            sources={
                                field: profile_source.strip()
                                for field, value in (
                                    ("college", college.strip()),
                                    ("height_inches", height_inches),
                                    ("weight_lb", weight_lb),
                                    ("combine_results", any(
                                        (
                                            forty_yard_dash,
                                            bench_press,
                                            vertical_jump,
                                            broad_jump,
                                            three_cone,
                                            shuttle,
                                        )
                                    )),
                                    ("nfl_accomplishments", accomplishments_text.strip()),
                                )
                                if value and profile_source.strip()
                            },
                        )
                    except (DatabaseConfigurationError, mysql.connector.Error) as exc:
                        st.error(f"Could not save this profile: {exc}")
                    else:
                        st.success(
                            f"Saved {name.strip()}. Refresh the page to select it."
                        )

    if not position_profiles:
        return
    historical_profiles = [
        profile
        for profile in position_profiles
        if profile.get("player_type") == "historical"
    ]
    if not historical_profiles:
        return
    profile_labels = {
        str(profile["player_key"]): (
            str(profile["player_name"])
        )
        for profile in historical_profiles
    }
    selected_key = st.selectbox(
        "Historical Steelers player",
        list(profile_labels),
        format_func=profile_labels.__getitem__,
        key="college_selected_profile",
    )
    subject = next(
        profile for profile in historical_profiles
        if profile["player_key"] == selected_key
    )
    college = str(subject.get("college") or "")
    with st.expander("Refresh this profile from CollegeFootballData"):
        st.caption(
            "The API key is read from the local .env file as CFBD_API_KEY and is "
            "never sent to the browser. Enter the college seasons to query."
        )
        seasons_text = st.text_input(
            "College seasons (comma-separated years)",
            key="college_refresh_seasons",
        )
        if st.button("Fetch college season stats", key="college_refresh_button"):
            if not college:
                st.error("Add the player's college to the profile before refreshing.")
            else:
                try:
                    seasons = [
                        int(year.strip())
                        for year in seasons_text.split(",")
                        if year.strip()
                    ]
                    if not seasons:
                        raise ValueError("Enter at least one season year.")
                    if any(year < 1869 or year > date.today().year for year in seasons):
                        raise ValueError("Enter valid college football season years.")
                    with st.spinner("Fetching sourced college statistics…"):
                        season_rows = fetch_player_seasons(
                            str(subject["player_name"]), college, seasons
                        )
                    if season_rows:
                        save_college_comparison_seasons(
                            str(subject["player_key"]), season_rows
                        )
                        available_count = sum(
                            row["data_status"] == "available"
                            for row in season_rows
                        )
                        unavailable_count = len(season_rows) - available_count
                        if available_count:
                            st.success(
                                f"Saved source data for {available_count} season(s); "
                                f"{unavailable_count} season(s) were unavailable."
                            )
                        else:
                            st.warning(
                                "No matching player statistics were found. Saved "
                                "the attempted seasons as unavailable, without "
                                "substituting zeroes."
                            )
                        st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
                except CollegeDataSourceError as exc:
                    st.error(str(exc))
                except (DatabaseConfigurationError, mysql.connector.Error) as exc:
                    st.error(f"Could not save college statistics: {exc}")

    with st.expander("Import historical stats with sources"):
        st.caption(
            "Use this for seasons or statistics unavailable from CFBD. Each row "
            "must include the season, games played, one raw statistic total, and "
            "a source URL for that statistic. Do not enter NFL statistics."
        )
        st.download_button(
            "Download CSV template",
            data="season,games,stat,value,source_url\n",
            file_name="historical_college_stats_template.csv",
            mime="text/csv",
        )
        historical_csv = st.file_uploader(
            "Sourced college-stat CSV",
            type=["csv"],
            key=f"historical_stats_csv_{selected_key}",
        )
        if st.button(
            "Import sourced college stats",
            key=f"historical_stats_import_{selected_key}",
            disabled=historical_csv is None,
        ):
            try:
                if historical_csv is None:
                    raise ValueError("Choose a CSV file to import.")
                season_rows = parse_sourced_season_csv(historical_csv.getvalue())
                existing_rows = {
                    int(row["season"]): row
                    for row in subject.get("season_stats", [])
                    if isinstance(row, dict)
                }
                for season_row in season_rows:
                    existing = existing_rows.get(int(season_row["season"]))
                    if not existing:
                        continue
                    existing_games = existing.get("games")
                    if (
                        existing_games is not None
                        and int(existing_games) != int(season_row["games"])
                    ):
                        raise ValueError(
                            "Imported games-played count conflicts with the "
                            f"stored count for season {season_row['season']}."
                        )
                    merged_stats = dict(existing.get("stats") or {})
                    merged_stats.update(season_row["stats"])
                    merged_sources = dict(existing.get("sources") or {})
                    merged_sources.update(season_row["sources"])
                    season_row["stats"] = merged_stats
                    season_row["sources"] = merged_sources
                save_college_comparison_seasons(
                    str(subject["player_key"]), season_rows
                )
            except ValueError as exc:
                st.error(str(exc))
            except (DatabaseConfigurationError, mysql.connector.Error) as exc:
                st.error(f"Could not save historical college statistics: {exc}")
            else:
                st.success(
                    f"Imported cited statistics for {len(season_rows)} "
                    f"college season(s) for {subject['player_name']}."
                )
                st.rerun()

    season_rows = subject.get("season_stats")
    if isinstance(season_rows, list) and season_rows:
        metrics = derive_college_metrics(position, season_rows)
        available_seasons = sum(
            row.get("data_status", "available") == "available"
            for row in season_rows
        )
        st.write(
            f"**College:** {subject.get('college') or 'Unavailable'} · "
            f"**Seasons with source data:** {available_seasons}/"
            f"{len(season_rows)} · "
            f"**Games:** {sum(int(row.get('games') or 0) for row in season_rows)}"
        )
        if metrics:
            st.dataframe(
                [
                    {"College metric": metric, "Value": round(value, 3)}
                    for metric, value in metrics.items()
                ],
                hide_index=True,
                width="stretch",
            )
            st.markdown("**College-statistic similarity heatmap**")
            st.markdown(
                _comparison_heatmap_html(ranked[:3]),
                unsafe_allow_html=True,
            )
        else:
            st.info("The available source rows do not include comparable metrics.")
        with st.expander("Season data, sources, and completeness"):
            st.dataframe(
                [
                    {
                        "Season": row.get("season"),
                        "Games": row.get("games"),
                        "Statistics": ", ".join(
                            f"{key}: {value}"
                            for key, value in (row.get("stats") or {}).items()
                        ),
                        "Source": ", ".join(
                            set((row.get("sources") or {}).values())
                        ),
                        "Data status": row.get("data_status", "available"),
                    }
                    for row in season_rows
                ],
                hide_index=True,
                width="stretch",
            )
    else:
        st.info(
            "College statistics are not loaded for this profile. Add a verified "
            "source or configure CFBD_API_KEY and refresh the profile."
        )
    with st.expander("Profile measurements, combine results, and NFL accomplishments"):
        st.write(
            f"Height: {subject.get('height_inches') or 'Unavailable'} inches · "
            f"Weight: {subject.get('weight_lb') or 'Unavailable'} lb"
        )
        st.json(
            {
                "Combine results": subject.get("combine_results") or {},
                "NFL accomplishments (reference only)": (
                    subject.get("accomplishments") or []
                ),
                "Profile sources": subject.get("profile_sources") or {},
            }
        )

    candidates = [
        profile for profile in position_profiles
        if profile.get("player_type") == "college_player"
        and any(
            int(row.get("season") or 0) == int(candidate_season)
            for row in profile.get("season_stats", [])
        )
    ]
    if not candidates:
        st.info(
            f"No college-player pool is loaded for {int(candidate_season)}. "
            "Load the season above to generate automatic same-position matches."
        )
        return
    weight_names = list(POSITION_METRICS[position])
    with st.expander("Adjust comparison metric weights"):
        weights = {
            metric: st.slider(
                metric.replace("_", " ").title(),
                min_value=0.0,
                max_value=3.0,
                value=1.0,
                step=0.25,
                key=f"college_weight_{position}_{metric}",
            )
            for metric in weight_names
        }
    comparisons = compare_profiles(
        subject,
        candidates,
        weights=weights,
        include_measurements=False,
    )
    ranked = [row for row in comparisons if row["similarity_score"] is not None]
    if not ranked:
        st.info(
            "No scores are available yet. The selected historical player needs "
            "sourced college statistics that overlap with the loaded player pool."
        )
        return
    st.subheader("Top 10 college player matches")
    st.caption(
        "Candidates are players with statistics in the selected season, not "
        "verified NFL Draft entrants. Similarity uses college statistics only."
    )
    st.dataframe(
        [
            {
                "Rank": rank,
                "Player": result["player_name"],
                "College": next(
                    (
                        str(profile.get("college") or "Unavailable")
                        for profile in candidates
                        if profile.get("player_key") == result["player_key"]
                    ),
                    "Unavailable",
                ),
                "Overall similarity": result["similarity_score"],
                "Statistical similarity": result["statistical_similarity_score"],
                "Metrics used": result["metrics_used"],
            }
            for rank, result in enumerate(ranked[:10], start=1)
        ],
        hide_index=True,
        width="stretch",
    )
    comparison_key = st.selectbox(
        "Detailed comparison",
        [str(result["player_key"]) for result in ranked[:10]],
        format_func=lambda key: next(
            str(result["player_name"])
            for result in ranked
            if result["player_key"] == key
        ),
        key="college_detailed_comparison",
    )
    detail = next(
        result for result in ranked if result["player_key"] == comparison_key
    )
    contributions = detail["statistical_contributions"]
    if contributions:
        st.bar_chart(
            [
                {
                    "Metric": item["metric"],
                    "Selected player percentile": item["subject_percentile"],
                    "Comparison percentile": item["candidate_percentile"],
                }
                for item in contributions
            ],
            x="Metric",
            y=["Selected player percentile", "Comparison percentile"],
            width="stretch",
        )
        st.markdown(
            _comparison_radar_svg(
                contributions,
                str(subject["player_name"]),
                str(detail["player_name"]),
            ),
            unsafe_allow_html=True,
        )
        st.dataframe(
            [
                {
                    "Metric": item["metric"],
                    "College player": round(item["candidate_value"], 3),
                    "Historical player": round(
                        item["subject_value"], 3
                    ),
                    "Higher metric value": (
                        "Equal"
                        if item["subject_value"] == item["candidate_value"]
                        else (
                            "Historical player"
                            if item["subject_value"] > item["candidate_value"]
                            else "College player"
                        )
                    ),
                    "Metric similarity": item["similarity"],
                    "Peer count": item["benchmark_count"],
                    "Normalization": item["era_normalization"],
                }
                for item in contributions
            ],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "A higher value is not inherently better for every metric "
            "(for example, interceptions or sack rate); compare the underlying "
            "college statistic and its position-specific context."
        )
    if detail["physical_contributions"]:
        st.caption(
            "Physical similarity is calculated separately from college production."
        )
        st.dataframe(
            [
                {
                    "Measurement": item["metric"],
                    "Selected player": item["subject_value"],
                    "Comparison": item["candidate_value"],
                    "Similarity": item["similarity"],
                }
                for item in detail["physical_contributions"]
            ],
            hide_index=True,
            width="stretch",
        )


def _comparison_radar_svg(
    contributions: list[dict[str, object]],
    subject_name: str,
    candidate_name: str,
) -> str:
    if len(contributions) < 3:
        return ""
    center_x = center_y = 150
    radius = 105
    points = []
    labels = []
    count = len(contributions)
    for index, item in enumerate(contributions):
        angle = -math.pi / 2 + 2 * math.pi * index / count
        for key, target in (
            ("subject_percentile", points),
            ("candidate_percentile", labels),
        ):
            value = max(0.0, min(100.0, float(item[key]))) / 100
            x = center_x + math.cos(angle) * radius * value
            y = center_y + math.sin(angle) * radius * value
            target.append(f"{x:.1f},{y:.1f}")
    metric_labels = []
    for index, item in enumerate(contributions):
        angle = -math.pi / 2 + 2 * math.pi * index / count
        x = center_x + math.cos(angle) * (radius + 22)
        y = center_y + math.sin(angle) * (radius + 22)
        metric_labels.append(
            f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" '
            f'font-size="10">{html.escape(str(item["metric"]))}</text>'
        )
    subject = " ".join(points)
    candidate = " ".join(labels)
    return (
        '<div style="max-width:520px;margin:1rem auto;text-align:center">'
        '<svg viewBox="0 0 300 300" role="img" aria-label="Percentile radar comparison">'
        '<circle cx="150" cy="150" r="105" fill="none" stroke="#d7dbe0"/>'
        '<circle cx="150" cy="150" r="52.5" fill="none" stroke="#e6e9ed"/>'
        f'<polygon points="{subject}" fill="#ffb61266" stroke="#c89000" stroke-width="2"/>'
        f'<polygon points="{candidate}" fill="#10101022" stroke="#101010" stroke-width="2"/>'
        + "".join(metric_labels)
        + "</svg><p>"
        f'<span style="color:#c89000;font-weight:700">{html.escape(subject_name)}</span>'
        " · "
        f'<span style="color:#101010;font-weight:700">{html.escape(candidate_name)}</span>'
        "</p></div>"
    )


def _comparison_heatmap_html(
    comparisons: list[dict[str, object]],
) -> str:
    metric_names = sorted(
        {
            str(item["metric"])
            for result in comparisons
            for item in result["statistical_contributions"]
        }
    )
    if not metric_names:
        return "<p>No shared college statistics are available for this heatmap.</p>"
    header = "<tr><th>Metric</th>" + "".join(
        f"<th>{html.escape(str(result['player_name']))}</th>"
        for result in comparisons
    ) + "</tr>"
    rows = []
    for metric in metric_names:
        cells = [f"<th>{html.escape(metric)}</th>"]
        for result in comparisons:
            contribution = next(
                (
                    item
                    for item in result["statistical_contributions"]
                    if item["metric"] == metric
                ),
                None,
            )
            if contribution is None:
                cells.append("<td>Unavailable</td>")
                continue
            similarity = max(
                0.0, min(100.0, float(contribution["similarity"]))
            )
            opacity = 0.15 + similarity / 100 * 0.7
            cells.append(
                f'<td style="background:rgba(255,182,18,{opacity:.2f});'
                f'text-align:center">{similarity:.1f}%</td>'
            )
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div style="overflow-x:auto"><table style="width:100%;'
        'border-collapse:collapse"><thead>'
        + header
        + "</thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_play_by_play(seasons: tuple[int, ...]) -> pl.DataFrame:
    """Read local play-by-play files, downloading and caching missing seasons."""
    return read_play_by_play(seasons)


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_ftn_charting(seasons: tuple[int, ...]) -> pl.DataFrame:
    """Read local FTN files, downloading and caching missing seasons."""
    return read_ftn_charting(seasons)


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_player_stats(seasons: tuple[int, ...]) -> pl.DataFrame:
    """Load and cache regular-season leaguewide player statistics."""
    return nfl.load_player_stats(list(seasons), summary_level="reg")


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_contracts() -> pl.DataFrame:
    """Load and cache historical player contract cap hits."""
    return nfl.load_contracts()


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_player_directory() -> pl.DataFrame:
    """Load current player profiles, including birth dates and last played season."""
    return nfl.load_players()


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_current_rosters() -> pl.DataFrame:
    """Load current-season roster snapshots for player status."""
    return nfl.load_rosters(nfl.get_current_season())


def _render_player_leaderboard(
    player_values: pl.DataFrame,
    side: str,
    position_groups: tuple[str, ...],
    fixed_scope: str | None = None,
    key_prefix: str = "player",
) -> None:
    if side == "offense":
        metric_options = {
            "Yards per game": "offensive_yards",
            "TDs per game (QB: TD/INT ratio)": "offensive_touchdowns",
        }
    else:
        metric_options = {
            "Tackles per game": "tackles",
            "Sacks per game": "sacks",
            "Takeaways per game": "defensive_takeaways",
        }

    controls = st.columns(3)
    position_filter = controls[0].selectbox(
        "Position group",
        options=["All", *position_groups],
        key=f"{key_prefix}_{side}_position_group",
    )
    metric_label = controls[1].selectbox(
        "Rank by",
        options=list(metric_options),
        key=f"{key_prefix}_{side}_metric",
    )
    metric_column = metric_options[metric_label]
    value_label = metric_label
    minimum_games = controls[2].selectbox(
        "Minimum games",
        options=[0, 8, 16, 32, 64],
        index=2,
        key=f"{key_prefix}_{side}_minimum_games",
    )
    scope = fixed_scope or st.selectbox(
        "Player scope",
        options=[
            "Entire league",
            "Currently active players",
            "Free-agent candidates",
            "Steelers players only",
        ],
        key=f"{key_prefix}_{side}_scope",
    )
    is_free_agent_board = scope == "Free-agent candidates"

    ranked = rank_player_values(
        player_values,
        position_groups,
        metric_column,
        minimum_games,
        scope,
        position_filter,
    )

    if ranked.is_empty():
        if is_free_agent_board and (
            not player_values.get_column("roster_status_known").any()
            or not player_values.get_column("retirement_status_known").any()
        ):
            st.info(
                "Save a new run to capture current roster and retirement status "
                "before scouting free-agent candidates."
            )
        else:
            st.info("No players with matching production and current roster-status data for these filters.")
        return

    if is_free_agent_board:
        st.caption(
            f"Top five per group · {metric_label}, ranked within each position group. "
            "Candidates must have confirmed roster and retirement status, a known "
            "age of 35 or younger, and production in the latest completed season. "
            "Estimated cap hit uses the latest recorded annual cap hit and is "
            "not a market valuation."
        )
    else:
        st.caption(
            f"Top five per group · {metric_label}, ranked by per-game production / ln(cap hit in dollars), "
            "within each position group. "
            "Players over 35 with unconfirmed roster/retirement status or marked "
            "retired are excluded. "
            "Steelers-only scope includes players on the latest listed Steelers roster. Active-player "
            "scope uses players listed as active on the latest roster week."
        )
    chart_rows = ranked.filter(pl.col("Position rank") <= 5).with_columns(
        pl.concat_str(
            ["position_group", pl.lit(" · "), "player_name"]
        ).alias("Player")
    )
    st.bar_chart(
        chart_rows.select("Player", "Rank score"),
        x="Player",
        y="Rank score",
        width="stretch",
        x_label="Player",
        y_label=(
            value_label
            if is_free_agent_board
            else "Per-game production / ln(cap hit in $)"
        ),
    )
    display_columns = [
        "Position rank",
        "player_name",
        "age_years",
        "team",
        "position_group",
        "games",
        "seasons",
        "Rank production",
    ]
    display_names = {
        "player_name": "Player",
        "age_years": "Age",
        "team": "Team(s)",
        "position_group": "Position",
        "games": "Games",
        "seasons": "Seasons",
        "Rank production": value_label,
    }
    if is_free_agent_board:
        display_columns.extend(
            [
                "last_season",
                "Rank score",
                "candidate_status",
                "estimated_cap_hit_m",
            ]
        )
        display_names.update(
            {
                "last_season": "Last season",
                "Rank score": "Cap-efficiency score",
                "candidate_status": "Roster status",
                "estimated_cap_hit_m": "Estimated cap hit ($M)",
            }
        )
    else:
        display_columns.extend(["Rank score", "cap_hit_m", "is_steelers"])
        display_names.update(
            {
                "Rank score": "Rank score",
                "cap_hit_m": "Cap hit ($M)",
                "is_steelers": "Steelers player",
            }
        )
    display = ranked.with_columns(
        pl.when(
            pl.col("estimated_cap_hit_m").is_null()
            | (pl.col("estimated_cap_hit_m") <= 0)
        )
        .then(pl.lit("Not ranked (no estimate)"))
        .otherwise(pl.lit("Ranked"))
        .alias("Ranking status")
    ).select(
        [
            *display_columns,
            *(["Ranking status"] if is_free_agent_board else []),
        ]
    ).rename(display_names)
    column_config = {value_label: st.column_config.NumberColumn(format="%.2f")}
    if is_free_agent_board:
        column_config["Estimated cap hit ($M)"] = st.column_config.NumberColumn(
            format="$%.2f",
            help=(
                "Latest recorded annual cap hit in the historical contract data; "
                "a reference estimate, not a market valuation."
            ),
        )
        column_config["Cap-efficiency score"] = st.column_config.NumberColumn(
            format="%.4f",
            help="Per-game production divided by the natural log of estimated cap hit in dollars.",
        )
    else:
        column_config.update(
            {
                "Cap hit ($M)": st.column_config.NumberColumn(format="$%.2f"),
                "Rank score": st.column_config.NumberColumn(
                    format="%.4f",
                    help="Selected production per game divided by the natural log of cap hit in dollars.",
                ),
                "Steelers player": st.column_config.CheckboxColumn(),
            }
        )
    st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        column_config=column_config,
    )


def main() -> None:
    st.set_page_config(
        page_title="Steelers Analytics",
        page_icon="🏈",
        layout="wide",
    )
    st.markdown(
        """
        <style>
        :root { --steelers-gold: #ffb612; --steelers-black: #101010; }
        .stApp { background-color: #f5f5f3; }
        section[data-testid="stMain"] {
            background-color: #f5f5f3;
            color: #101010;
        }
        [data-testid="stHeader"] { background-color: rgba(245, 245, 243, 0.9); }
        section[data-testid="stMain"] h1,
        section[data-testid="stMain"] h2,
        section[data-testid="stMain"] h3,
        section[data-testid="stMain"] h4,
        section[data-testid="stMain"] p,
        section[data-testid="stMain"] label {
            color: var(--steelers-black) !important;
        }
        section[data-testid="stMain"] h2,
        section[data-testid="stMain"] h3 {
            border-left: 4px solid var(--steelers-gold);
            padding-left: .55rem;
        }
        section[data-testid="stMain"] table {
            width: 100%;
            border-collapse: collapse;
            background: #ffffff;
        }
        section[data-testid="stMain"] th {
            background: #ffb612;
            color: #101010 !important;
            text-align: left;
        }
        section[data-testid="stMain"] th,
        section[data-testid="stMain"] td {
            padding: .55rem .7rem;
            border-bottom: 1px solid #d8d8d8;
        }
        [data-testid="stSidebar"] { background-color: #101010; }
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] label {
            color: #ffffff;
        }
        [data-testid="stSidebar"] [data-baseweb="tag"] {
            background-color: #ffb612; color: #101010;
        }
        div[data-testid="stMetric"] {
            background: white; border-left: 4px solid var(--steelers-gold);
            padding: .8rem; border-radius: .35rem;
        }
        .stApp section[data-testid="stMain"] [data-testid="stMetric"] * {
            color: #101010 !important;
        }
        section[data-testid="stMain"] [data-testid="stVegaLiteChart"] {
            border-bottom: 4px solid var(--steelers-black);
            border-radius: .35rem;
            background: #ffffff;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        "<h1 style='color:#101010; border-bottom:4px solid #ffb612;"
        " padding-bottom:.35rem'>Steelers Analytics</h1>",
        unsafe_allow_html=True,
    )
    st.write(
        "Explore Pittsburgh's scoring, player production, turnover trends, and "
        "defensive takeaways across the selected seasons."
    )

    current_season = nfl.get_current_season()
    latest_completed_season = current_season - 1
    available_seasons = list(range(1999, current_season + 1))
    default_seasons = list(
        range(max(1999, latest_completed_season - 4), current_season + 1)
    )
    if (
        st.query_params.get("page") == "prospects"
        and not st.session_state.get("_prospect_page_route_loaded")
    ):
        st.session_state["dashboard_page"] = "Player Comparisons"
        st.session_state["_prospect_page_route_loaded"] = True
    with st.sidebar:
        st.header("Filters")
        selected_seasons = st.multiselect(
            "Season(s)",
            options=available_seasons,
            default=default_seasons,
            format_func=str,
            help=(
                "The default is the five most recently completed seasons plus "
                "the current season-to-date."
            ),
        )
        selected_down = st.selectbox(
            "Down",
            options=[None, 1, 2, 3, 4],
            format_func=lambda value: "All downs" if value is None else f"{value}st"
            if value == 1
            else f"{value}nd"
            if value == 2
            else f"{value}rd"
            if value == 3
            else f"{value}th",
        )
        page = st.radio(
            "Dashboard page",
            [
                "Overview",
                "Player Value",
                "Player Comparisons",
                "Turnover Margin",
                "Defense by Blitz",
            ],
            key="dashboard_page",
        )

    if page == "Player Comparisons":
        _render_college_comparisons()
        return

    if not selected_seasons:
        st.info("Choose at least one season in the sidebar to load play-by-play data.")
        return

    season_key = tuple(sorted(selected_seasons))
    with st.spinner(f"Loading nflverse play-by-play for {len(season_key)} season(s)…"):
        pbp = load_play_by_play(season_key)
    charting_seasons = tuple(season for season in season_key if season >= 2022)
    ftn = None
    if charting_seasons:
        with st.spinner("Loading FTN charting labels for screen passes…"):
            ftn = load_ftn_charting(charting_seasons)
    with st.spinner("Loading player stats, profiles, contract cap hits, and rosters…"):
        player_stats = load_player_stats(season_key)
        contracts = load_contracts()
        player_directory = load_player_directory()
        current_rosters = load_current_rosters()
    current_active_ids = current_active_player_ids(current_rosters)
    current_rostered_ids = current_rostered_player_ids(current_rosters)
    current_roster_ids = current_roster_status_ids(current_rosters)
    current_retired_ids = current_retired_player_ids(current_rosters)
    current_steelers_ids = current_steelers_roster_ids(current_rosters)
    player_values = summarize_player_value(
        player_stats,
        contracts,
        list(season_key),
        current_steelers_ids=current_steelers_ids,
        current_active_ids=current_active_ids,
        current_rostered_ids=current_rostered_ids,
        current_roster_status_ids=current_roster_ids,
        current_retired_ids=current_retired_ids,
        player_directory=player_directory,
        latest_completed_season=nfl.get_current_season() - 1,
    )
    summary = summarize_plays(
        pbp, list(season_key), down=selected_down, ftn=ftn
    )
    turnover_outcomes = summarize_turnover_margin_outcomes(
        pbp, list(season_key)
    )
    defensive_turnovers = summarize_defensive_turnovers_by_blitz(
        pbp, list(season_key), ftn=ftn
    )
    play_count = int(summary.get_column("Plays").sum())

    selected_down_label = "all downs" if selected_down is None else f"down {selected_down}"
    st.caption(
        f"Seasons: {', '.join(map(str, season_key))} · "
        f"Filter: {selected_down_label} · Loaded {date.today().isoformat()} · "
        f"Local source cache: `{DATA_DIR.relative_to(DATA_DIR.parent.parent)}`"
    )
    if page == "Overview":
        st.subheader("Your selected analysis")
        total_col, scope_col = st.columns(2)
        total_col.metric("Qualifying Steelers plays", f"{play_count:,}")
        scope_col.metric("Seasons selected", len(season_key))
        st.write(
            "Use the Dashboard page menu in the sidebar to explore player value, "
            "turnover margins, or defensive takeaways. Choose Free-agent candidates "
            "from the player-scope filter on the Player Value page."
        )
        st.caption(
            "Player rankings use per-game production divided by the natural log of cap hit "
            "in dollars. Quarterbacks use a smoothed passing TD/INT ratio."
        )
        st.subheader("Save dashboard summaries to TiDB")
        st.caption(
            "Saves the touchdown, turnover-margin, defensive blitz, and player "
            "summaries, including the latest roster snapshot used for free-agent "
            "candidates. Raw play-by-play is not stored."
        )
        if st.button("Save all summaries to TiDB", disabled=play_count == 0):
            try:
                with st.spinner("Saving dashboard summaries to TiDB…"):
                    run_id = save_analysis_summaries(
                        summary,
                        turnover_outcomes,
                        defensive_turnovers,
                        list(season_key),
                        selected_down,
                        player_values,
                    )
            except DatabaseConfigurationError as exc:
                st.error(str(exc))
            except mysql.connector.Error as exc:
                if exc.errno in {1045, 1105}:
                    st.error(
                        f"TiDB rejected the login (error {exc.errno}). Verify the "
                        "exact cluster-prefixed database username and password "
                        "shown by TiDB Cloud's Connect panel in your local `.env` file."
                    )
                else:
                    st.error(
                        "TiDB could not save the summary "
                        f"(MySQL error {exc.errno}). Check the connection settings, "
                        "TLS/network access, and database permissions."
                    )
            else:
                st.success(
                    f"All dashboard summaries saved to TiDB. Run ID: `{run_id}`"
                )
    elif page == "Player Value":
        st.subheader("Leaguewide player production and cap efficiency")
        st.caption(
            "Rank score is selected production per game divided by ln(cap hit in dollars). "
            "Quarterbacks use (passing TDs + 1) / (passing interceptions + 1); "
            "other players use role-based yards or touchdowns per game. Defensive "
            "rankings use tackles, sacks, and takeaways per game. Rankings are within "
            "position group. The Steelers-only filter uses the latest roster."
        )
        offense_tab, defense_tab = st.tabs(["Offense", "Defense"])
        with offense_tab:
            _render_player_leaderboard(
                player_values,
                "offense",
                OFFENSIVE_POSITION_GROUPS,
            )
        with defense_tab:
            _render_player_leaderboard(
                player_values,
                "defense",
                DEFENSIVE_POSITION_GROUPS,
            )
    elif page == "Turnover Margin":
        st.subheader("Win rate by turnover margin")
        st.caption(
            "Turnover margin is Steelers takeaways minus giveaways. Win rate is "
            "wins divided by games, with ties counted as non-wins. Each row is a "
            "historical season-game grouping for the selected seasons; this is a "
            "descriptive association, not proof turnovers caused a win."
        )
        st.dataframe(
            turnover_outcomes,
            hide_index=True,
            width="stretch",
            column_config={
                "Win rate (%)": st.column_config.NumberColumn(
                    "Win rate",
                    format="%.1f%%",
                )
            },
        )
    elif page == "Defense by Blitz":
        st.subheader("Steelers defensive takeaways by blitz count")
        st.caption(
            "Interceptions and sack-fumbles forced on opposing pass plays. Rates "
            "use pass plays in each group as the denominator. FTN charting does "
            "not identify coverage type, blitzer position, or rush direction. "
            "Only charted pass plays are included; unavailable labels are kept "
            "separate rather than inferred."
        )
        st.dataframe(
            defensive_turnovers,
            hide_index=True,
            width="stretch",
            column_config={
                "Interception rate (%)": st.column_config.NumberColumn(
                    "Interception rate",
                    format="%.1f%%",
                ),
                "Strip-sack rate (%)": st.column_config.NumberColumn(
                    "Strip-sack rate",
                    format="%.1f%%",
                ),
            },
        )



if __name__ == "__main__":
    main()
