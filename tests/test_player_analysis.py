import unittest
from datetime import date
from math import log

import polars as pl

from player_analysis import (
    current_active_player_ids,
    current_retired_player_ids,
    current_rostered_player_ids,
    current_roster_status_ids,
    current_steelers_roster_ids,
    player_age_years,
    rank_player_values,
    summarize_player_value,
)


class SummarizePlayerValueTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stats = pl.DataFrame(
            {
                "player_id": ["qb1", "wr1", "db1", "rb1"],
                "player_display_name": ["Quarterback", "Receiver", "Defender", "Unpriced"],
                "position_group": ["QB", "WR", "DB", "RB"],
                "season": [2024, 2024, 2024, 2024],
                "recent_team": ["CIN", "2TM", "PIT", "PIT"],
                "games": [12, 10, 15, 1],
                "passing_yards": [2000, 0, 0, 0],
                "rushing_yards": [100, 0, 0, 0],
                "receiving_yards": [0, 500, 0, 25],
                "passing_tds": [18, 0, 0, 0],
                "passing_interceptions": [0, 0, 0, 0],
                "rushing_tds": [2, 0, 0, 0],
                "receiving_tds": [0, 5, 0, 0],
                "def_interceptions": [0, 0, 2, 0],
                "def_fumbles_forced": [0, 0, 1, 0],
                "fumble_recovery_opp": [0, 0, 1, 0],
                "def_tackles_solo": [0, 0, 10, 0],
                "def_tackle_assists": [0, 0, 5, 0],
                "def_sacks": [0, 0, 3, 0],
            }
        )
        self.player_directory = pl.DataFrame(
            {
                "gsis_id": ["qb1", "wr1", "db1", "rb1"],
                "birth_date": ["1990-01-01", "1995-06-15", "1992-12-01", None],
                "last_season": [2025, 2025, 2025, 2025],
            }
        )
        history_type = pl.List(
            pl.Struct(
                {
                    "year": pl.String,
                    "team": pl.String,
                    "cap_number": pl.Float64,
                }
            )
        )
        self.contracts = pl.DataFrame(
            {
                "gsis_id": ["qb1", "qb1", "wr1", "db1"],
                "season_history": pl.Series(
                    "season_history",
                    [
                        [
                            {"year": "2024", "team": "Bengals", "cap_number": 10.0},
                            {"year": "2025", "team": "Bengals", "cap_number": 12.0},
                        ],
                        [
                            {"year": "2024", "team": "Bengals", "cap_number": 10.0},
                            {"year": "2025", "team": "Bengals", "cap_number": 12.0},
                        ],
                        [{"year": "2024", "team": "Steelers", "cap_number": 5.0}],
                        [{"year": "2024", "team": "Steelers", "cap_number": 4.0}],
                    ],
                    dtype=history_type,
                ),
            }
        )

    def test_summarizes_role_stats_and_deduplicates_cap_history(self) -> None:
        result = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_steelers_ids={"db1"},
            current_active_ids={"qb1", "db1"},
            player_directory=self.player_directory,
            latest_completed_season=2025,
            as_of_date=date(2026, 11, 27),
        )
        by_player = {row["player_id"]: row for row in result.to_dicts()}

        self.assertEqual(set(by_player), {"qb1", "wr1", "db1", "rb1"})
        self.assertEqual(by_player["qb1"]["cap_hit_m"], 10.0)
        self.assertEqual(by_player["qb1"]["estimated_cap_hit_m"], 12.0)
        self.assertEqual(by_player["qb1"]["offensive_yards"], 2100.0)
        self.assertEqual(by_player["qb1"]["offensive_touchdowns"], 20.0)
        self.assertEqual(by_player["qb1"]["qb_td_int_ratio"], 19.0)
        self.assertEqual(by_player["wr1"]["offensive_yards"], 500.0)
        self.assertFalse(by_player["wr1"]["is_steelers"])
        self.assertEqual(by_player["db1"]["defensive_takeaways"], 3.0)
        self.assertEqual(by_player["db1"]["forced_fumbles"], 1.0)
        self.assertEqual(by_player["db1"]["tackles"], 15.0)
        self.assertEqual(by_player["db1"]["sacks"], 3.0)
        self.assertEqual(by_player["rb1"]["cap_hit_m"], 0.0)
        self.assertTrue(by_player["db1"]["is_steelers"])
        self.assertTrue(by_player["qb1"]["is_active"])
        self.assertFalse(by_player["wr1"]["is_active"])
        self.assertEqual(by_player["qb1"]["age_years"], 36)
        self.assertIsNone(by_player["rb1"]["age_years"])
        self.assertEqual(by_player["qb1"]["last_season"], 2025)

    def test_current_steelers_roster_uses_latest_week_and_roster_statuses(self) -> None:
        rosters = pl.DataFrame(
            {
                "week": [10, 11, 11, 11, 11, 11],
                "team": ["PIT", "PIT", "PIT", "PIT", "CIN", "CIN"],
                "status": ["ACT", "ACT", "RES", "CUT", "ACT", None],
                "gsis_id": ["past", "current", "reserve", "cut", "other", "unknown"],
            }
        )

        self.assertEqual(
            current_steelers_roster_ids(rosters),
            {"current", "reserve"},
        )
        self.assertEqual(
            current_active_player_ids(rosters),
            {"current", "other"},
        )
        self.assertEqual(
            current_rostered_player_ids(rosters),
            {"current", "reserve", "other"},
        )
        self.assertEqual(
            current_roster_status_ids(rosters),
            {"current", "reserve", "cut", "other"},
        )

    def test_retired_players_use_latest_roster_week(self) -> None:
        rosters = pl.DataFrame(
            {
                "week": [10, 11, 11],
                "status": ["RET", "RET", "ACT"],
                "gsis_id": ["past-retired", "retired", "active"],
            }
        )

        self.assertEqual(current_retired_player_ids(rosters), {"retired"})

    def test_free_agent_candidates_use_estimated_cap_hit_for_score(self) -> None:
        player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "rb1")
            .then(pl.lit("1998-01-01"))
            .otherwise(pl.col("birth_date"))
            .alias("birth_date")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_rostered_ids={"qb1", "db1"},
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            player_directory=player_directory,
            latest_completed_season=2025,
        )

        ranked = rank_player_values(
            players,
            ("WR", "RB"),
            "offensive_yards",
            0,
            "Free-agent candidates",
        )
        by_player = {row["player_id"]: row for row in ranked.to_dicts()}

        self.assertEqual(set(by_player), {"wr1", "rb1"})
        self.assertEqual(by_player["rb1"]["cap_hit_m"], 0.0)
        self.assertIsNone(by_player["rb1"]["Rank score"])
        self.assertIsNone(by_player["rb1"]["Position rank"])
        self.assertEqual(by_player["wr1"]["Rank production"], 50.0)
        self.assertAlmostEqual(
            by_player["wr1"]["Rank score"],
            50.0 / log(5_000_000),
        )
        self.assertTrue(by_player["rb1"]["roster_status_known"])
        self.assertTrue(by_player["rb1"]["retirement_status_known"])

    def test_free_agent_candidates_require_recent_season_activity(self) -> None:
        old_player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "qb1")
            .then(2022)
            .otherwise(pl.col("last_season"))
            .alias("last_season")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            player_directory=old_player_directory,
            latest_completed_season=2025,
        )

        ranked = rank_player_values(
            players,
            ("QB",),
            "offensive_yards",
            0,
            "Free-agent candidates",
        )

        self.assertTrue(ranked.is_empty())

    def test_player_age_calculates_birthday_boundary(self) -> None:
        self.assertEqual(player_age_years("2000-11-27", date(2026, 11, 27)), 26)
        self.assertEqual(player_age_years("2000-11-28", date(2026, 11, 27)), 25)
        self.assertIsNone(player_age_years(None, date(2026, 11, 27)))

    def test_free_agent_candidates_exclude_retired_players(self) -> None:
        player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "rb1")
            .then(pl.lit("1998-01-01"))
            .otherwise(pl.col("birth_date"))
            .alias("birth_date")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_rostered_ids={"qb1", "db1"},
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            current_retired_ids={"wr1"},
            player_directory=player_directory,
            latest_completed_season=2025,
        )

        ranked = rank_player_values(
            players,
            ("WR", "RB"),
            "offensive_yards",
            0,
            "Free-agent candidates",
        )

        self.assertEqual(ranked.get_column("player_id").to_list(), ["rb1"])

    def test_free_agent_candidates_exclude_players_over_35(self) -> None:
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            player_directory=self.player_directory,
            latest_completed_season=2025,
            as_of_date=date(2026, 11, 27),
        )

        ranked = rank_player_values(
            players,
            ("QB", "WR", "RB"),
            "offensive_yards",
            0,
            "Free-agent candidates",
        )

        self.assertNotIn("qb1", ranked.get_column("player_id").to_list())
        self.assertIn("wr1", ranked.get_column("player_id").to_list())
        self.assertNotIn("rb1", ranked.get_column("player_id").to_list())

    def test_player_value_excludes_over_35_with_unconfirmed_status(self) -> None:
        player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "wr1")
            .then(pl.lit("1988-06-15"))
            .otherwise(pl.col("birth_date"))
            .alias("birth_date")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_roster_status_ids={"wr1", "db1", "rb1"},
            player_directory=player_directory,
            latest_completed_season=2025,
            as_of_date=date(2026, 11, 27),
        )

        ranked = rank_player_values(
            players,
            ("QB", "WR"),
            "offensive_yards",
            0,
            "Entire league",
        )

        player_ids = set(ranked.get_column("player_id").to_list())
        self.assertNotIn("qb1", player_ids)
        self.assertIn("wr1", player_ids)

    def test_player_value_excludes_over_35_marked_retired(self) -> None:
        player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "wr1")
            .then(pl.lit("1988-06-15"))
            .otherwise(pl.col("birth_date"))
            .alias("birth_date")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            current_retired_ids={"wr1"},
            player_directory=player_directory,
            latest_completed_season=2025,
            as_of_date=date(2026, 11, 27),
        )

        ranked = rank_player_values(
            players,
            ("WR",),
            "offensive_yards",
            0,
            "Entire league",
        )

        self.assertNotIn("wr1", ranked.get_column("player_id").to_list())

    def test_free_agent_candidates_exclude_unknown_status_and_age(self) -> None:
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            player_directory=self.player_directory,
            latest_completed_season=2025,
        )

        ranked = rank_player_values(
            players,
            ("WR", "RB"),
            "offensive_yards",
            0,
            "Free-agent candidates",
        )

        self.assertTrue(ranked.is_empty())

    def test_free_agent_defensive_tackles_are_ranked_per_game(self) -> None:
        player_directory = self.player_directory.with_columns(
            pl.when(pl.col("gsis_id") == "db1")
            .then(pl.lit("1998-01-01"))
            .otherwise(pl.col("birth_date"))
            .alias("birth_date")
        )
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_rostered_ids={"qb1"},
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            player_directory=player_directory,
            latest_completed_season=2025,
        )

        ranked = rank_player_values(
            players,
            ("DB",),
            "tackles",
            0,
            "Free-agent candidates",
        )

        self.assertEqual(ranked.item(0, "Rank production"), 1.0)

    def test_defensive_tackles_are_ranked_per_game_in_other_scopes(self) -> None:
        players = summarize_player_value(self.stats, self.contracts, [2024])

        ranked = rank_player_values(
            players,
            ("DB",),
            "tackles",
            0,
            "Entire league",
        )

        self.assertEqual(ranked.item(0, "Rank production"), 1.0)

    def test_free_agent_candidates_are_available_without_contract_history(self) -> None:
        players = summarize_player_value(
            self.stats,
            self.contracts.clear(),
            [2024],
            current_rostered_ids=set(),
            current_roster_status_ids={"qb1", "wr1", "db1", "rb1"},
            player_directory=self.player_directory,
            latest_completed_season=2025,
        )

        self.assertEqual(players.height, self.stats.height)
        self.assertTrue((players.get_column("cap_hit_m") == 0).all())
        self.assertTrue(players.get_column("roster_status_known").all())
        self.assertTrue(players.get_column("retirement_status_known").all())

    def test_ranks_qbs_by_smoothed_td_int_and_logarithmic_cap_hit(self) -> None:
        players = summarize_player_value(
            self.stats,
            self.contracts,
            [2024],
            current_active_ids={"qb1", "db1"},
        )

        ranked = rank_player_values(
            players,
            ("QB", "WR"),
            "offensive_touchdowns",
            0,
            "Entire league",
        )
        by_player = {row["player_id"]: row for row in ranked.to_dicts()}

        self.assertEqual(by_player["qb1"]["Rank production"], 19.0)
        self.assertAlmostEqual(
            by_player["qb1"]["Rank score"],
            19.0 / log(10_000_000),
        )
        self.assertEqual(by_player["wr1"]["Rank production"], 0.5)
        self.assertAlmostEqual(
            by_player["wr1"]["Rank score"],
            0.5 / log(5_000_000),
        )

    def test_player_value_metrics_use_per_game_production_in_every_scope(self) -> None:
        players = summarize_player_value(self.stats, self.contracts, [2024])

        expectations = {
            "offensive_yards": ("qb1", 2100 / 12),
            "offensive_touchdowns": ("wr1", 5 / 10),
            "tackles": ("db1", 15 / 15),
            "sacks": ("db1", 3 / 15),
            "defensive_takeaways": ("db1", 3 / 15),
        }
        for metric, (player_id, per_game) in expectations.items():
            with self.subTest(metric=metric):
                ranked = rank_player_values(
                    players,
                    ("QB", "WR", "DB"),
                    metric,
                    0,
                    "Entire league",
                )
                by_player = {row["player_id"]: row for row in ranked.to_dicts()}
                self.assertAlmostEqual(
                    by_player[player_id]["Rank production"],
                    per_game,
                )

        qb_ranked = rank_player_values(
            players,
            ("QB",),
            "offensive_touchdowns",
            0,
            "Entire league",
        )
        self.assertEqual(qb_ranked.item(0, "Rank production"), 19.0)

    def test_empty_seasons_returns_typed_empty_frame(self) -> None:
        result = summarize_player_value(self.stats, self.contracts, [])

        self.assertEqual(result.height, 0)
        self.assertIn("cap_hit_m", result.columns)


if __name__ == "__main__":
    unittest.main()