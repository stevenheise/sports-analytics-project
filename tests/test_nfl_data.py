import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import polars as pl

from nfl_data import download_default_datasets, load_ftn_charting, load_play_by_play


class LocalNflDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.data_directory = Path(self.temporary_directory.name)
        self.pbp = pl.DataFrame({"season": [2024], "play_id": [1]})
        self.ftn = pl.DataFrame(
            {
                "season": [2024],
                "nflverse_game_id": ["game1"],
                "nflverse_play_id": [1],
                "is_screen_pass": [True],
            }
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_play_by_play_is_saved_and_reused(self) -> None:
        with (
            patch("nfl_data.DATA_DIR", self.data_directory),
            patch("nfl_data.nfl.load_pbp", return_value=self.pbp) as load_pbp,
        ):
            first = load_play_by_play((2024,))
            second = load_play_by_play((2024,))

        self.assertTrue(first.equals(self.pbp))
        self.assertTrue(second.equals(self.pbp))
        load_pbp.assert_called_once_with(2024)
        self.assertTrue((self.data_directory / "play_by_play_2024.parquet").exists())

    def test_ftn_charting_is_saved_and_reused(self) -> None:
        with (
            patch("nfl_data.DATA_DIR", self.data_directory),
            patch(
                "nfl_data.nfl.load_ftn_charting", return_value=self.ftn
            ) as load_charting,
        ):
            first = load_ftn_charting((2024,))
            second = load_ftn_charting((2024,))

        self.assertTrue(first.equals(self.ftn))
        self.assertTrue(second.equals(self.ftn))
        load_charting.assert_called_once_with(2024)
        self.assertTrue((self.data_directory / "ftn_charting_2024.parquet").exists())

    def test_ftn_rejects_seasons_before_source_coverage(self) -> None:
        with self.assertRaisesRegex(ValueError, "only available from 2022"):
            load_ftn_charting((2021,))

    def test_ftn_normalizes_timezone_names_before_concatenating(self) -> None:
        utc_charting = pl.DataFrame(
            {
                "season": [2025],
                "date_pulled": pl.Series(
                    [datetime(2025, 1, 1, tzinfo=timezone.utc)],
                    dtype=pl.Datetime("us", "UTC"),
                ),
            }
        )
        etc_utc_charting = utc_charting.with_columns(
            pl.col("date_pulled").dt.replace_time_zone("Etc/UTC").alias("date_pulled")
        )
        with (
            patch("nfl_data.DATA_DIR", self.data_directory),
            patch(
                "nfl_data.nfl.load_ftn_charting",
                side_effect=[utc_charting, etc_utc_charting],
            ),
        ):
            result = load_ftn_charting((2025, 2026))

        self.assertEqual(result.height, 2)
        self.assertEqual(result.schema["date_pulled"].time_zone, "UTC")

    def test_default_download_includes_current_season_to_date(self) -> None:
        with (
            patch("nfl_data.nfl.get_current_season", return_value=2026),
            patch("nfl_data.load_play_by_play", return_value=self.pbp) as load_pbp,
            patch("nfl_data.load_ftn_charting", return_value=self.ftn) as load_ftn,
        ):
            result = download_default_datasets()

        load_pbp.assert_called_once_with((2021, 2022, 2023, 2024, 2025, 2026))
        load_ftn.assert_called_once_with((2022, 2023, 2024, 2025, 2026))
        self.assertEqual(result["play_by_play_seasons"], 6)
        self.assertEqual(result["ftn_charting_seasons"], 5)


if __name__ == "__main__":
    unittest.main()
