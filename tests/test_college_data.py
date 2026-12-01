import json
import unittest
from unittest.mock import patch

from college_data import (
    CollegeDataSourceError,
    fetch_player_seasons,
    fetch_season_player_pool,
    fetch_team_player_season,
    parse_sourced_season_csv,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class CollegeDataTests(unittest.TestCase):
    @patch("college_data.load_dotenv")
    @patch.dict("os.environ", {}, clear=True)
    def test_missing_api_key_is_reported_without_requesting_data(self, _load_dotenv):
        with self.assertRaisesRegex(CollegeDataSourceError, "CFBD_API_KEY"):
            fetch_team_player_season("Test Player", "Test U", 2025)

    @patch("college_data.urlopen")
    @patch("college_data.load_dotenv")
    @patch.dict("os.environ", {"CFBD_API_KEY": "test-key"}, clear=True)
    def test_fetch_parses_stats_and_keeps_source_url_per_field(
        self, _load_dotenv, urlopen
    ):
        urlopen.return_value = FakeResponse(
            [
                {
                    "player": "T.J. Test",
                    "category": "general",
                    "statType": "games",
                    "stat": "10",
                },
                {
                    "player": "TJ Test",
                    "category": "passing",
                    "statType": "passYards",
                    "stat": "2500",
                },
                {
                    "player": "TJ Test",
                    "category": "defensive",
                    "statType": "interceptions",
                    "stat": "2",
                },
                {
                    "player": "Other Player",
                    "category": "passing",
                    "statType": "passYards",
                    "stat": "9999",
                },
            ]
        )

        result = fetch_team_player_season("T.J. Test", "Test U", 2025)

        self.assertEqual(result["games"], 10)
        self.assertEqual(result["stats"]["passing_yards"], 2500)
        self.assertEqual(result["stats"]["defensive_interceptions"], 2)
        self.assertEqual(set(result["sources"]), {
            "passing_yards",
            "defensive_interceptions",
            "games",
        })
        self.assertTrue(result["source_url"].startswith(
            "https://api.collegefootballdata.com/stats/player/season?"
        ))
        self.assertEqual(
            urlopen.call_args.args[0].get_header("Authorization"),
            "Bearer test-key",
        )

    @patch("college_data.urlopen")
    @patch("college_data.load_dotenv")
    @patch.dict("os.environ", {"CFBD_API_KEY": "test-key"}, clear=True)
    def test_no_player_match_returns_none_not_fake_zeroes(
        self, _load_dotenv, urlopen
    ):
        urlopen.return_value = FakeResponse([])

        self.assertIsNone(fetch_team_player_season("Missing Player", "Test U", 2025))

    @patch("college_data.fetch_team_player_season", return_value=None)
    def test_player_season_refresh_records_missing_years_without_zeroes(
        self, fetch_season
    ):
        rows = fetch_player_seasons("Missing Player", "Test U", [2024, 2025])

        self.assertEqual(fetch_season.call_count, 2)
        self.assertEqual([row["season"] for row in rows], [2024, 2025])
        self.assertTrue(all(row["data_status"] == "unavailable" for row in rows))
        self.assertTrue(all(row["stats"] == {} for row in rows))
        self.assertTrue(all("lookup" in row["sources"] for row in rows))

    @patch("college_data.urlopen")
    @patch("college_data.load_dotenv")
    @patch.dict("os.environ", {"CFBD_API_KEY": "test-key"}, clear=True)
    def test_season_pool_groups_player_stats_by_identity_and_position(
        self, _load_dotenv, urlopen
    ):
        urlopen.return_value = FakeResponse(
            [
                {
                    "playerId": "123",
                    "player": "Test Quarterback",
                    "position": "QB",
                    "team": "Test University",
                    "category": "general",
                    "statType": "games",
                    "stat": "12",
                },
                {
                    "playerId": "123",
                    "player": "Test Quarterback",
                    "position": "QB",
                    "team": "Test University",
                    "category": "passing",
                    "statType": "passYards",
                    "stat": "3000",
                },
                {
                    "playerId": "456",
                    "player": "Ignored Lineman",
                    "position": "OL",
                    "team": "Test University",
                    "category": "general",
                    "statType": "games",
                    "stat": "12",
                },
            ]
        )

        profiles = fetch_season_player_pool(2025)

        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0]["player_key"], "college:2025:123")
        self.assertEqual(profiles[0]["player_type"], "college_player")
        self.assertEqual(profiles[0]["position_group"], "QB")
        self.assertEqual(profiles[0]["college"], "Test University")
        season = profiles[0]["season_stats"]
        self.assertEqual(season["games"], 12)
        self.assertEqual(season["stats"]["passing_yards"], 3000)
        self.assertEqual(season["data_status"], "available")
        self.assertIn("CollegeFootballData", season["source"])
        self.assertEqual(
            urlopen.call_args.args[0].full_url,
            "https://api.collegefootballdata.com/stats/player/season?year=2025",
        )
        self.assertTrue(
            urlopen.call_args.args[0]
            .get_header("Authorization")
            .startswith("Bearer ")
        )

    def test_sourced_historical_csv_groups_stats_and_preserves_citations(self):
        content = (
            "season,games,stat,value,source_url\n"
            "2000,11,passing_yards,2400,https://example.test/guide\n"
            "2000,11,passing_tds,20,https://example.test/guide\n"
            "2001,12,passing_yards,2600,https://example.test/2001\n"
        ).encode()

        rows = parse_sourced_season_csv(content)

        self.assertEqual([row["season"] for row in rows], [2000, 2001])
        self.assertEqual(rows[0]["games"], 11)
        self.assertEqual(rows[0]["stats"], {
            "passing_yards": 2400,
            "passing_tds": 20,
        })
        self.assertEqual(
            rows[0]["sources"]["passing_yards"],
            "https://example.test/guide",
        )
        self.assertEqual(
            rows[0]["sources"]["games"],
            "https://example.test/guide",
        )

    def test_sourced_historical_csv_rejects_missing_sources_and_duplicate_stats(self):
        missing_source = (
            "season,games,stat,value,source_url\n"
            "2000,11,passing_yards,2400,\n"
        ).encode()
        duplicate_stat = (
            "season,games,stat,value,source_url\n"
            "2000,11,passing_yards,2400,https://example.test/guide\n"
            "2000,11,passing_yards,2500,https://example.test/guide\n"
        ).encode()

        with self.assertRaisesRegex(ValueError, "source URL"):
            parse_sourced_season_csv(missing_source)
        with self.assertRaisesRegex(ValueError, "duplicates"):
            parse_sourced_season_csv(duplicate_stat)


if __name__ == "__main__":
    unittest.main()
