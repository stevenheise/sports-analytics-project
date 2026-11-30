import unittest

from vercel.college_comparisons import (
    compare_profiles,
    derive_college_metrics,
    historical_player_seeds,
)


class CollegeComparisonTests(unittest.TestCase):
    def test_historical_seed_contains_requested_identities_without_fabricated_data(self):
        players = historical_player_seeds()

        self.assertEqual(len(players), 17)
        self.assertTrue(all(set(player) == {
            "player_key",
            "player_type",
            "player_name",
            "position_group",
        } for player in players))
        self.assertIn("Cameron Heyward", {player["player_name"] for player in players})

    def test_derives_position_specific_rates_only_from_present_source_stats(self):
        metrics = derive_college_metrics(
            "QB",
            [
                {
                    "games": 10,
                    "stats": {
                        "pass_completions": 200,
                        "pass_attempts": 300,
                        "passing_yards": 2400,
                        "passing_tds": 20,
                        "interceptions": 5,
                        "rushing_yards": 100,
                        "sacks_taken": 10,
                    },
                }
            ],
        )

        self.assertEqual(metrics["completion_pct"], 200 / 300 * 100)
        self.assertEqual(metrics["passing_yards_per_game"], 240)
        self.assertEqual(metrics["yards_per_attempt"], 8)
        self.assertEqual(metrics["td_int_ratio"], 4)
        self.assertEqual(metrics["sack_rate"], 10 / 310 * 100)
        self.assertNotIn("catch_pct", metrics)

    def test_defensive_interceptions_are_not_mixed_with_passing_interceptions(self):
        metrics = derive_college_metrics(
            "DB",
            [{"games": 8, "stats": {"interceptions": 3, "defensive_interceptions": 4}}],
        )

        self.assertEqual(metrics["interceptions_per_game"], 0.5)

    def test_similarity_requires_same_position_and_sufficient_peer_data(self):
        subject = {
            "player_key": "prospect:subject",
            "player_name": "Subject",
            "position_group": "QB",
            "metrics": {"passing_yards_per_game": 200},
        }
        candidates = [
            {
                "player_key": f"historical:{index}",
                "player_name": f"Peer {index}",
                "position_group": "QB",
                "metrics": {"passing_yards_per_game": 190 + index},
            }
            for index in range(5)
        ]
        candidates.append(
            {
                "player_key": "historical:wrong-position",
                "player_name": "Wrong Position",
                "position_group": "RB",
                "metrics": {"rushing_yards_per_game": 90},
            }
        )

        results = compare_profiles(subject, candidates)

        self.assertEqual(len(results), 5)
        self.assertTrue(all(result["similarity_score"] is not None for result in results))
        self.assertTrue(all(result["position_group"] == "QB" for result in results))
        self.assertEqual(results[0]["player_name"], "Peer 4")

    def test_statistical_and_physical_similarity_are_separate_by_default(self):
        subject = {
            "player_key": "subject",
            "player_name": "Subject",
            "position_group": "QB",
            "metrics": {"passing_yards_per_game": 200},
            "height_inches": 72,
            "weight_lb": 210,
        }
        peers = [
            {
                "player_key": f"peer-{index}",
                "player_name": f"Peer {index}",
                "position_group": "QB",
                "metrics": {"passing_yards_per_game": 180 + index * 10},
                "height_inches": 68 + index,
                "weight_lb": 190 + index * 10,
            }
            for index in range(5)
        ]

        separate = compare_profiles(subject, peers)[0]
        combined = compare_profiles(subject, peers, include_measurements=True)[0]

        self.assertIsNotNone(separate["statistical_similarity_score"])
        self.assertIsNotNone(separate["physical_similarity_score"])
        self.assertEqual(separate["similarity_score"], separate["statistical_similarity_score"])
        self.assertEqual(
            combined["similarity_score"],
            round(
                (
                    sum(item["similarity"] for item in combined["contributions"])
                    / len(combined["contributions"])
                ),
                1,
            ),
        )


if __name__ == "__main__":
    unittest.main()
