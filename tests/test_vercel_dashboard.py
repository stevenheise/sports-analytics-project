import unittest
from unittest.mock import patch

from fastapi import HTTPException

from vercel.main import (
    app,
    dashboard,
    get_run,
    list_college_comparisons,
    list_runs,
)


class VercelDashboardTests(unittest.TestCase):
    def test_fastapi_app_exposes_dashboard_and_api_routes(self) -> None:
        paths = {route.path for route in app.routes}

        self.assertIn("/", paths)
        self.assertIn("/api/runs", paths)
        self.assertIn("/api/runs/{run_id}", paths)
        self.assertIn("/api/college-comparisons", paths)

    def test_dashboard_returns_the_responsive_player_and_game_analysis_page(self) -> None:
        page = dashboard()

        self.assertIn("Win rate by turnover margin", page)
        self.assertIn("Defensive takeaways by blitz count", page)
        self.assertIn("Player value leaderboard", page)
        self.assertIn("Historical Steelers player matches", page)
        self.assertIn("10 closest same-position college players", page)
        self.assertIn('id="college-candidate-season"', page)
        self.assertIn("data-page-link=\"prospects\"", page)
        self.assertIn("ranked.slice(0, 10)", page)
        self.assertIn("/api/college-comparisons", page)
        self.assertIn("Free-agent candidates", page)
        self.assertIn("Yards per game", page)
        self.assertIn("not explicitly marked retired (RET)", page)
        self.assertIn("played in the latest completed season", page)
        self.assertIn("confirmed roster and retirement status", page)
        self.assertIn('"Roster status"', page)
        self.assertIn("historical cap hits", page)
        self.assertIn("Tackles per game", page)
        self.assertIn("Yards per game", page)
        self.assertIn("TDs per game (QB: TD/INT ratio)", page)
        self.assertIn("Sacks per game", page)
        self.assertIn("Takeaways per game", page)
        self.assertIn("Estimated cap hit ($M)", page)
        self.assertIn("descriptive, not proof of cause", page)
        self.assertIn("!Boolean(Number(record.is_rostered))", page)
        self.assertIn("!Boolean(Number(record.is_retired))", page)
        self.assertIn("total / Number(record.games)", page)
        self.assertIn("score: isFreeAgentBoard", page)
        self.assertIn('["tackles", "Tackles per game"]', page)
        self.assertIn('["sacks", "Sacks per game"]', page)
        self.assertIn('["defensive_takeaways", "Takeaways per game"]', page)
        self.assertIn('value="active">Currently active players', page)
        self.assertIn('data-page-link="players"', page)
        self.assertNotIn('data-page-link="free-agents"', page)
        self.assertNotIn('data-page-link="touchdowns"', page)
        self.assertNotIn('id="touchdowns-page"', page)
        self.assertIn('<option value="free-agents">Free-agent candidates</option>', page)
        self.assertIn("Number(record.age_years) <= 35", page)
        self.assertIn("Number(record.age_years) > 35", page)
        self.assertIn("Boolean(Number(record.roster_status_known))", page)
        self.assertIn("Boolean(Number(record.retirement_status_known))", page)
        self.assertIn("Saved run controls", page)
        self.assertIn("table-layout: fixed", page)
        self.assertIn("overflow-x: hidden", page)
        self.assertIn('id="turnovers-page"', page)
        self.assertIn('id="defense-page"', page)
        self.assertIn("Math.log(Number(record.cap_hit_m) * 1_000_000)", page)
        self.assertIn("candidates without status are labeled unconfirmed", page)
        self.assertIn("retirement filtering may miss unmarked retirees", page)
        self.assertIn("estimated_cap_hit_m) * 1_000_000", page)
        self.assertIn("Last season", page)
        self.assertIn("Age", page)
        self.assertNotIn("<canvas", page)

    @patch("vercel.main._query_rows")
    def test_college_comparisons_endpoint_decodes_profiles_and_season_sources(
        self, query_rows
    ) -> None:
        query_rows.side_effect = [
            [
                {
                    "player_key": "prospect:test-qb",
                    "player_type": "prospect",
                    "player_name": "Test QB",
                    "position_group": "QB",
                    "college": "Test University",
                    "draft_class": 2026,
                    "height_inches": None,
                    "weight_lb": None,
                    "accomplishments_json": None,
                    "combine_results_json": "{}",
                    "profile_sources_json": "{}",
                }
            ],
            [
                {
                    "player_key": "prospect:test-qb",
                    "season": 2025,
                    "games": 10,
                    "stats_json": "{\"passing_yards\": 2500}",
                    "sources_json": "{\"passing_yards\": \"https://example.test/stats\"}",
                    "data_status": "available",
                }
            ],
        ]

        result = list_college_comparisons("QB")

        self.assertEqual(result["profiles"][0]["player_name"], "Test QB")
        self.assertEqual(
            result["profiles"][0]["season_stats"][0]["stats"]["passing_yards"],
            2500,
        )
        self.assertEqual(
            result["profiles"][0]["season_stats"][0]["sources"]["passing_yards"],
            "https://example.test/stats",
        )
        self.assertEqual(query_rows.call_count, 2)
        self.assertEqual(query_rows.call_args_list[0].args[1], ("QB",))

    @patch("vercel.main.compare_profiles", return_value=[])
    @patch("vercel.main._query_rows")
    def test_historical_subject_uses_latest_college_player_season_pool(
        self, query_rows, compare
    ) -> None:
        query_rows.side_effect = [
            [
                {
                    "player_key": "historical:steelers-qb",
                    "player_type": "historical",
                    "player_name": "Steelers QB",
                    "position_group": "QB",
                    "college": "Legacy University",
                    "draft_class": None,
                    "height_inches": None,
                    "weight_lb": None,
                    "accomplishments_json": None,
                    "combine_results_json": "{}",
                    "profile_sources_json": "{}",
                },
                {
                    "player_key": "college:2025:quarterback",
                    "player_type": "college_player",
                    "player_name": "College QB",
                    "position_group": "QB",
                    "college": "Current University",
                    "draft_class": None,
                    "height_inches": None,
                    "weight_lb": None,
                    "accomplishments_json": None,
                    "combine_results_json": "{}",
                    "profile_sources_json": "{}",
                },
            ],
            [
                {
                    "player_key": "college:2025:quarterback",
                    "season": 2025,
                    "games": 12,
                    "stats_json": "{\"passing_yards\": 3000}",
                    "sources_json": "{\"passing_yards\": \"https://example.test/stats\"}",
                    "data_status": "available",
                }
            ],
        ]

        result = list_college_comparisons(
            "QB",
            "historical:steelers-qb",
            candidate_season=2025,
        )

        self.assertEqual(result["candidate_seasons"], [2025])
        self.assertEqual(result["candidate_season"], 2025)
        self.assertEqual(
            [profile["player_name"] for profile in compare.call_args.args[1]],
            ["College QB"],
        )

    @patch("vercel.main._query_rows")
    def test_college_comparisons_endpoint_rejects_invalid_position(
        self, query_rows
    ) -> None:
        with self.assertRaises(HTTPException) as error:
            list_college_comparisons("OL")

        self.assertEqual(error.exception.status_code, 400)
        query_rows.assert_not_called()

    @patch("vercel.main._query_rows")
    def test_list_runs_returns_saved_run_metadata(self, query_rows) -> None:
        runs = [{"run_id": "run-id", "seasons": "2024", "down_filter": None}]
        query_rows.return_value = runs

        result = list_runs()

        self.assertEqual(result, {"runs": runs})
        self.assertEqual(query_rows.call_count, 1)

    @patch("vercel.main._query_rows")
    def test_get_run_returns_all_summary_tables(self, query_rows) -> None:
        query_rows.side_effect = [
            [{"situation": "1-5", "play_category": "Inside run"}],
            [{"turnover_margin": "Even"}],
            [{"blitz_pressure": "No charted blitzers"}],
            [
                {"Field": "qb_td_int_ratio"},
                {"Field": "is_rostered"},
                {"Field": "roster_status_known"},
                {"Field": "is_retired"},
                {"Field": "retirement_status_known"},
                {"Field": "estimated_cap_hit_m"},
                {"Field": "age_years"},
                {"Field": "last_season"},
                {"Field": "played_latest_completed_season"},
            ],
            [{
                "player_name": "Steelers player",
                "position_group": "QB",
                "qb_td_int_ratio": 2.0,
                "is_active": 1,
                "is_steelers": 1,
                "is_rostered": 1,
                "roster_status_known": 1,
                "is_retired": 0,
                "retirement_status_known": 1,
                "estimated_cap_hit_m": 2.5,
                "age_years": 28,
                "last_season": 2025,
                "played_latest_completed_season": 1,
            }],
        ]
        run_id = "81bc7640-0000-4000-8000-000000000001"

        result = get_run(run_id.upper())

        self.assertEqual(result["run_id"], run_id)
        self.assertEqual(len(result["touchdown_summary"]), 1)
        self.assertEqual(len(result["turnover_outcomes"]), 1)
        self.assertEqual(len(result["defensive_turnovers"]), 1)
        self.assertEqual(len(result["player_values"]), 1)
        self.assertTrue(result["qb_td_int_ratio_available"])
        self.assertTrue(result["roster_status_available"])
        self.assertTrue(result["retirement_status_available"])
        self.assertEqual(
            result["player_values"][0]["estimated_cap_hit_m"],
            2.5,
        )
        self.assertEqual(result["player_values"][0]["age_years"], 28)
        self.assertTrue(result["player_values"][0]["played_latest_completed_season"])
        self.assertTrue(result["player_profile_available"])
        self.assertEqual(query_rows.call_count, 5)
        self.assertEqual(query_rows.call_args_list[0].args[1], (run_id,))
        self.assertIn("SHOW COLUMNS", query_rows.call_args_list[3].args[0])
        self.assertIn("qb_td_int_ratio", query_rows.call_args_list[4].args[0])
        self.assertIn("tackles, sacks", query_rows.call_args_list[4].args[0])
        self.assertIn("is_rostered, roster_status_known", query_rows.call_args_list[4].args[0])
        self.assertIn(
            "is_retired, retirement_status_known",
            query_rows.call_args_list[4].args[0],
        )
        self.assertIn(
            "cap_hit_m, estimated_cap_hit_m",
            query_rows.call_args_list[4].args[0],
        )

    @patch("vercel.main._query_rows")
    def test_get_run_supports_saved_runs_before_qb_ratio_migration(
        self, query_rows
    ) -> None:
        query_rows.side_effect = [
            [{"situation": "1-5"}],
            [],
            [],
            [{"Field": "offensive_touchdowns"}],
            [],
        ]

        result = get_run("81bc7640-0000-4000-8000-000000000001")

        self.assertFalse(result["qb_td_int_ratio_available"])
        self.assertIn(
            "0 AS qb_td_int_ratio",
            query_rows.call_args_list[4].args[0],
        )
        self.assertIn(
            "1 AS is_rostered, 0 AS roster_status_known",
            query_rows.call_args_list[4].args[0],
        )
        self.assertIn(
            "0 AS is_retired, 0 AS retirement_status_known",
            query_rows.call_args_list[4].args[0],
        )
        self.assertIn(
            "NULL AS estimated_cap_hit_m",
            query_rows.call_args_list[4].args[0],
        )
        self.assertIn("NULL AS age_years", query_rows.call_args_list[4].args[0])
        self.assertIn("NULL AS last_season", query_rows.call_args_list[4].args[0])
        self.assertIn(
            "0 AS played_latest_completed_season",
            query_rows.call_args_list[4].args[0],
        )
        self.assertFalse(result["player_profile_available"])
        self.assertIn("is_active, is_steelers", query_rows.call_args_list[4].args[0])

    @patch("vercel.main._query_rows")
    def test_get_run_flags_older_rows_after_qb_ratio_migration(
        self, query_rows
    ) -> None:
        query_rows.side_effect = [
            [{"situation": "1-5"}],
            [],
            [],
            [
                {"Field": "qb_td_int_ratio"},
                {"Field": "is_rostered"},
                {"Field": "roster_status_known"},
                {"Field": "is_retired"},
                {"Field": "retirement_status_known"},
            ],
            [{
                "position_group": "QB",
                "qb_td_int_ratio": 0,
                "roster_status_known": 0,
                "retirement_status_known": 0,
            }],
        ]

        result = get_run("81bc7640-0000-4000-8000-000000000001")

        self.assertFalse(result["qb_td_int_ratio_available"])

    @patch("vercel.main._query_rows")
    def test_get_run_rejects_invalid_id_without_querying_database(self, query_rows) -> None:
        with self.assertRaises(HTTPException) as raised:
            get_run("not-a-uuid")

        self.assertEqual(raised.exception.status_code, 400)
        query_rows.assert_not_called()

    @patch("vercel.main._query_rows")
    def test_get_run_returns_404_for_missing_run(self, query_rows) -> None:
        query_rows.return_value = []

        with self.assertRaises(HTTPException) as raised:
            get_run("81bc7640-0000-4000-8000-000000000001")

        self.assertEqual(raised.exception.status_code, 404)
        query_rows.assert_called_once()


if __name__ == "__main__":
    unittest.main()
