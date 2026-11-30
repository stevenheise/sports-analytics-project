import json
import unittest
from unittest.mock import patch

from college_data import (
    CollegeDataSourceError,
    fetch_player_seasons,
    fetch_team_player_season,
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


if __name__ == "__main__":
    unittest.main()
