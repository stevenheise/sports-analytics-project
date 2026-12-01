"""Shared position-aware college profiles and similarity scoring."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from statistics import median

HISTORICAL_STEELERS_PLAYERS = (
    ("terry-bradshaw", "Terry Bradshaw", "QB"),
    ("ben-roethlisberger", "Ben Roethlisberger", "QB"),
    ("franco-harris", "Franco Harris", "RB"),
    ("jerome-bettis", "Jerome Bettis", "RB"),
    ("leveon-bell", "Le’Veon Bell", "RB"),
    ("lynn-swann", "Lynn Swann", "WR"),
    ("john-stallworth", "John Stallworth", "WR"),
    ("hines-ward", "Hines Ward", "WR"),
    ("antonio-brown", "Antonio Brown", "WR"),
    ("jack-lambert", "Jack Lambert", "LB"),
    ("jack-ham", "Jack Ham", "LB"),
    ("james-harrison", "James Harrison", "LB"),
    ("tj-watt", "T.J. Watt", "LB"),
    ("mel-blount", "Mel Blount", "DB"),
    ("troy-polamalu", "Troy Polamalu", "DB"),
    ("joe-greene", "Joe Greene", "DL"),
    ("cameron-heyward", "Cameron Heyward", "DL"),
)

POSITION_GROUPS = ("QB", "RB", "WR", "LB", "DB", "DL")

_COLLEGE_POSITION_GROUPS = {
    "QB": "QB",
    "RB": "RB",
    "HB": "RB",
    "FB": "RB",
    "WR": "WR",
    "LB": "LB",
    "ILB": "LB",
    "OLB": "LB",
    "MLB": "LB",
    "DB": "DB",
    "CB": "DB",
    "S": "DB",
    "FS": "DB",
    "SS": "DB",
    "SAF": "DB",
    "DL": "DL",
    "DE": "DL",
    "DT": "DL",
    "NT": "DL",
    "EDGE": "DL",
}

POSITION_METRICS: dict[str, tuple[str, ...]] = {
    "QB": (
        "completion_pct",
        "passing_yards_per_game",
        "yards_per_attempt",
        "passing_tds_per_game",
        "interceptions_per_game",
        "td_int_ratio",
        "rushing_yards_per_game",
        "sack_rate",
    ),
    "RB": (
        "rushing_yards_per_game",
        "yards_per_carry",
        "rushing_tds_per_game",
        "receiving_yards_per_game",
        "receptions_per_game",
        "yards_per_reception",
        "yards_after_contact_per_game",
        "missed_tackles_forced_per_game",
    ),
    "WR": (
        "receiving_yards_per_game",
        "yards_per_reception",
        "receptions_per_game",
        "receiving_tds_per_game",
        "catch_pct",
        "yards_per_target",
        "yards_after_catch_per_game",
    ),
    "LB": (
        "tackles_per_game",
        "tackles_for_loss_per_game",
        "sacks_per_game",
        "interceptions_per_game",
        "passes_defended_per_game",
        "forced_fumbles_per_game",
    ),
    "DB": (
        "interceptions_per_game",
        "passes_defended_per_game",
        "tackles_per_game",
        "forced_fumbles_per_game",
    ),
    "DL": (
        "sacks_per_game",
        "tackles_for_loss_per_game",
        "tackles_per_game",
        "forced_fumbles_per_game",
    ),
}


def position_group_for_college_position(position: object) -> str | None:
    """Map a CFBD roster/stat position to a supported comparison group."""
    normalized = str(position or "").strip().upper()
    return _COLLEGE_POSITION_GROUPS.get(normalized)


_RATE_METRICS = {
    "passing_yards_per_game": "passing_yards",
    "passing_tds_per_game": "passing_tds",
    "rushing_yards_per_game": "rushing_yards",
    "rushing_tds_per_game": "rushing_tds",
    "receiving_yards_per_game": "receiving_yards",
    "receptions_per_game": "receptions",
    "receiving_tds_per_game": "receiving_tds",
    "yards_after_contact_per_game": "yards_after_contact",
    "missed_tackles_forced_per_game": "missed_tackles_forced",
    "yards_after_catch_per_game": "yards_after_catch",
    "tackles_per_game": "tackles",
    "tackles_for_loss_per_game": "tackles_for_loss",
    "sacks_per_game": "sacks",
    "passes_defended_per_game": "passes_defended",
    "forced_fumbles_per_game": "forced_fumbles",
}


def historical_player_seeds() -> list[dict[str, str]]:
    """Return user-supplied legend identities without inventing bio/stat data."""
    return [
        {
            "player_key": f"historical:{slug}",
            "player_type": "historical",
            "player_name": name,
            "position_group": position,
        }
        for slug, name, position in HISTORICAL_STEELERS_PLAYERS
    ]


def derive_college_metrics(
    position_group: str,
    seasons: Sequence[Mapping[str, object]],
) -> dict[str, float]:
    """Derive comparable rates from sourced season totals and games played."""
    totals: dict[str, float] = {}
    games = 0.0
    for season in seasons:
        games += _as_number(season.get("games")) or 0
        stats = season.get("stats")
        if not isinstance(stats, Mapping):
            continue
        for name, value in stats.items():
            number = _as_number(value)
            if number is not None:
                totals[str(name)] = totals.get(str(name), 0.0) + number

    metrics: dict[str, float] = {}
    if games > 0:
        for metric, stat_name in _RATE_METRICS.items():
            if stat_name in totals:
                metrics[metric] = totals[stat_name] / games
        interception_stat = (
            "defensive_interceptions"
            if position_group in {"LB", "DB"}
            else "interceptions"
        )
        if interception_stat in totals:
            metrics["interceptions_per_game"] = totals[interception_stat] / games

    _add_ratio(metrics, totals, "completion_pct", "pass_completions", "pass_attempts", 100)
    _add_ratio(metrics, totals, "yards_per_attempt", "passing_yards", "pass_attempts")
    _add_ratio(metrics, totals, "td_int_ratio", "passing_tds", "interceptions")
    _add_ratio(
        metrics,
        totals,
        "sack_rate",
        "sacks_taken",
        "pass_attempts",
        100,
        include_numerator=True,
    )
    _add_ratio(metrics, totals, "yards_per_carry", "rushing_yards", "rush_attempts")
    _add_ratio(metrics, totals, "yards_per_reception", "receiving_yards", "receptions")
    _add_ratio(metrics, totals, "catch_pct", "receptions", "targets", 100)
    _add_ratio(metrics, totals, "yards_per_target", "receiving_yards", "targets")

    allowed = set(POSITION_METRICS.get(position_group, ()))
    return {name: value for name, value in metrics.items() if name in allowed}


def compare_profiles(
    subject: Mapping[str, object],
    candidates: Sequence[Mapping[str, object]],
    weights: Mapping[str, float] | None = None,
    include_measurements: bool = False,
) -> list[dict[str, object]]:
    """Rank same-position profiles by shared, era-normalized metric percentiles.

    The score is a descriptive profile similarity, not a forecast of NFL success.
    A score is withheld when the source data cannot provide enough same-position
    peers for an era-aware percentile.
    """
    position = str(subject.get("position_group", ""))
    peers = [
        profile
        for profile in candidates
        if profile.get("position_group") == position
    ]
    results = []
    for candidate in peers:
        if candidate.get("player_key") == subject.get("player_key"):
            continue
        statistical_contributions = _metric_contributions(
            subject,
            candidate,
            peers,
            weights,
            include_measurements=False,
        )
        physical_contributions = _metric_contributions(
            subject,
            candidate,
            peers,
            weights,
            include_measurements=True,
            measurements_only=True,
        )
        statistical_similarity = _weighted_similarity(statistical_contributions)
        physical_similarity = _weighted_similarity(physical_contributions)
        combined_contributions = (
            statistical_contributions + physical_contributions
            if include_measurements
            else statistical_contributions
        )
        similarity = (
            _weighted_similarity(combined_contributions)
            if include_measurements
            else statistical_similarity
        )
        results.append(
            {
                "player_key": candidate.get("player_key"),
                "player_name": candidate.get("player_name"),
                "position_group": position,
                "similarity_score": similarity,
                "statistical_similarity_score": statistical_similarity,
                "physical_similarity_score": physical_similarity,
                "metrics_used": len(combined_contributions),
                "contributions": combined_contributions,
                "statistical_contributions": statistical_contributions,
                "physical_contributions": physical_contributions,
                "data_complete": bool(similarity is not None),
            }
        )
    return sorted(
        results,
        key=lambda result: (
            result["similarity_score"] is None,
            -(result["similarity_score"] or 0),
            str(result["player_name"] or ""),
        ),
    )


def _metric_contributions(
    subject: Mapping[str, object],
    candidate: Mapping[str, object],
    peers: Sequence[Mapping[str, object]],
    weights: Mapping[str, float] | None,
    include_measurements: bool,
    measurements_only: bool = False,
) -> list[dict[str, object]]:
    position = str(subject.get("position_group", ""))
    statistical_metric_names = list(POSITION_METRICS.get(position, ()))
    measurement_metric_names = ("height_inches", "weight_lb")
    metric_names = (
        list(measurement_metric_names)
        if measurements_only
        else statistical_metric_names
    )
    if include_measurements and not measurements_only:
        metric_names.extend(measurement_metric_names)
    subject_metrics = _profile_metrics(subject)
    candidate_metrics = _profile_metrics(candidate)
    contributions = []

    for metric in metric_names:
        weight = float((weights or {}).get(metric, 1.0))
        if weight <= 0:
            continue
        subject_value = subject_metrics.get(metric)
        candidate_value = candidate_metrics.get(metric)
        if subject_value is None or candidate_value is None:
            continue
        percentiles = _percentiles_for_pair(
            subject,
            candidate,
            metric,
            peers,
            subject_value,
            candidate_value,
        )
        if percentiles is None:
            continue
        subject_percentile, candidate_percentile, benchmark_count, normalization = (
            percentiles
        )
        contributions.append(
            {
                "metric": metric,
                "subject_value": subject_value,
                "candidate_value": candidate_value,
                "subject_percentile": round(subject_percentile * 100, 1),
                "candidate_percentile": round(candidate_percentile * 100, 1),
                "similarity": round(
                    max(0.0, 100.0 - abs(subject_percentile - candidate_percentile) * 100),
                    1,
                ),
                "weight": weight,
                "benchmark_count": benchmark_count,
                "era_normalization": normalization,
            }
        )
    return contributions


def _percentiles_for_pair(
    subject: Mapping[str, object],
    candidate: Mapping[str, object],
    metric: str,
    peers: Sequence[Mapping[str, object]],
    subject_value: float,
    candidate_value: float,
) -> tuple[float, float, int, str] | None:
    subject_years = _profile_years(subject)
    candidate_years = _profile_years(candidate)
    subject_era = median(subject_years) if subject_years else None
    candidate_era = median(candidate_years) if candidate_years else None
    all_values = []
    era_values = []
    all_profiles = list(peers)
    for profile in (subject, candidate):
        profile_key = profile.get("player_key")
        if not any(peer.get("player_key") == profile_key for peer in all_profiles):
            all_profiles.append(profile)
    for peer in all_profiles:
        peer_metric = _profile_metrics(peer).get(metric)
        if peer_metric is None:
            continue
        all_values.append(peer_metric)
        peer_years = _profile_years(peer)
        if subject_era is not None and candidate_era is not None and peer_years:
            peer_era = median(peer_years)
            if (
                abs(subject_era - candidate_era) <= 10
                and abs(peer_era - subject_era) <= 5
                and abs(peer_era - candidate_era) <= 5
            ):
                era_values.append(peer_metric)

    if len(era_values) >= 5:
        reference = era_values
        normalization = "same-era"
    elif len(all_values) >= 5:
        reference = all_values
        normalization = "position-wide fallback"
    else:
        return None

    def percentile(value: float) -> float:
        rank = sum(1 for peer_value in reference if peer_value < value)
        ties = sum(1 for peer_value in reference if peer_value == value)
        return (rank + (ties / 2)) / len(reference)

    return (
        percentile(subject_value),
        percentile(candidate_value),
        len(reference),
        normalization,
    )


def _profile_metrics(profile: Mapping[str, object]) -> dict[str, float]:
    result: dict[str, float] = {}
    metrics = profile.get("metrics")
    if isinstance(metrics, Mapping):
        result.update({
            str(name): number
            for name, value in metrics.items()
            if (number := _as_number(value)) is not None
        })
    else:
        season_stats = profile.get("season_stats")
        if isinstance(season_stats, Sequence) and not isinstance(season_stats, (str, bytes)):
            result.update(
                derive_college_metrics(
                    str(profile.get("position_group", "")),
                    [row for row in season_stats if isinstance(row, Mapping)],
                )
            )
    for measurement in ("height_inches", "weight_lb"):
        value = _as_number(profile.get(measurement))
        if value is not None:
            result[measurement] = value
    return result


def _weighted_similarity(
    contributions: Sequence[Mapping[str, object]],
) -> float | None:
    total_weight = sum(float(item["weight"]) for item in contributions)
    if not contributions or total_weight <= 0:
        return None
    return round(
        sum(
            float(item["similarity"]) * float(item["weight"])
            for item in contributions
        )
        / total_weight,
        1,
    )


def _profile_years(profile: Mapping[str, object]) -> list[int]:
    season_stats = profile.get("season_stats")
    if not isinstance(season_stats, Sequence) or isinstance(season_stats, (str, bytes)):
        return []
    return [
        int(year)
        for row in season_stats
        if isinstance(row, Mapping)
        if (year := _as_number(row.get("season"))) is not None
    ]


def _add_ratio(
    metrics: dict[str, float],
    totals: Mapping[str, float],
    metric: str,
    numerator: str,
    denominator: str,
    multiplier: float = 1.0,
    include_numerator: bool = False,
) -> None:
    top = totals.get(numerator)
    bottom = totals.get(denominator)
    if include_numerator:
        bottom = (bottom or 0.0) + (top or 0.0)
    if top is not None and bottom:
        metrics[metric] = top / bottom * multiplier


def _as_number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
