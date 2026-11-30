#!/usr/bin/env python3
"""Record ranking helpers."""

import unittest

from records_hub import (
    RECORD_CATALOG,
    HOF_CATALOG,
    compute_highest_gw,
    compute_largest_margin,
    compute_lowest_gw,
    compute_smallest_margin,
    compute_lowest_combined,
    compute_season_team_fp,
    compute_season_player_fp,
    compute_season_fpg,
    compute_season_fp90,
    fpg_min_games,
    compute_gw_player,
    compute_hof_wins,
    compute_hof_win_pct,
    compute_best_waiver_pickup,
    compute_worst_waiver_spend,
    compute_most_moved,
    _streaks,
    _team_season_totals,
)


def G(team, period, score, opp, result, name=None, opponent=None):
    return {
        "season": "2026-27",
        "period": period,
        "date": "2026-09-01",
        "teamId": team,
        "teamName": name or team,
        "score": score,
        "opponentId": "opp",
        "opponentName": opponent or "Opp",
        "opponentScore": opp,
        "result": result,
    }


class CatalogTests(unittest.TestCase):
    def test_catalog_ids(self):
        self.assertEqual(len(RECORD_CATALOG), 21)
        self.assertEqual(len(HOF_CATALOG), 19)
        ids = [row[0] for row in RECORD_CATALOG] + [row[0] for row in HOF_CATALOG]
        self.assertEqual(ids, list(range(1, 22)) + list(range(24, 43)))
        empty_keys = [row[3] for row in RECORD_CATALOG if row[3] is None]
        self.assertEqual(empty_keys, [])


class RankingTests(unittest.TestCase):
    def test_highest_and_margin(self):
        games = [
            G("a", 1, 200, 100, "W", "Alpha"),
            G("b", 1, 100, 200, "L", "Beta"),
            G("a", 2, 101, 100, "W", "Alpha"),
            G("b", 2, 100, 101, "L", "Beta"),
        ]
        high = compute_highest_gw(games)
        self.assertEqual(high[0]["teamName"], "Alpha")
        self.assertEqual(high[0]["score"], 200)
        big = compute_largest_margin(games)
        self.assertEqual(big[0]["margin"], 100)
        small = compute_smallest_margin(games)
        self.assertEqual(small[0]["margin"], 1)

    def test_zero_scores_excluded(self):
        games = [
            G("a", 1, 0, 180, "L", "Zero"),
            G("b", 1, 180, 0, "W", "Blowout"),
            G("c", 2, 75.35, 100, "L", "Low"),
            G("d", 2, 160, 80, "W", "Normal"),
        ]
        low = compute_lowest_gw(games)
        self.assertEqual(low[0]["teamName"], "Low")
        self.assertEqual(low[0]["score"], 75.35)
        big = compute_largest_margin(games)
        self.assertEqual(big[0]["teamName"], "Normal")
        self.assertEqual(big[0]["margin"], 80)

    def test_win_streak_keeps_opponents(self):
        games = [
            G("a", 1, 10, 1, "W", "Alpha", "One"),
            G("a", 2, 10, 1, "W", "Alpha", "Two"),
            G("a", 3, 5, 5, "D", "Alpha", "Draw"),
            G("a", 4, 10, 1, "W", "Alpha", "Three"),
            G("b", 1, 8, 1, "W", "Beta", "X"),
            G("b", 2, 8, 1, "W", "Beta", "Y"),
            G("b", 3, 8, 1, "W", "Beta", "Z"),
        ]
        streaks = _streaks(games, "W")
        self.assertEqual(streaks[0]["teamName"], "Beta")
        self.assertEqual(streaks[0]["length"], 3)
        self.assertEqual(streaks[0]["periodFrom"], 1)
        self.assertEqual(streaks[0]["periodTo"], 3)
        self.assertEqual(streaks[0]["opponents"], ["X", "Y", "Z"])
        self.assertEqual(streaks[0]["opponentSummary"], "X, Y, Z")

    def test_equal_streaks_share_rank(self):
        games = []
        for team, name, start in (
            ("a", "Alpha", 1),
            ("b", "Beta", 2),
            ("c", "Gamma", 3),
            ("d", "Delta", 4),
        ):
            for offset in range(4):
                games.append(
                    G(team, start + offset, 10, 1, "W", name, name + str(offset))
                )
        games.extend(
            [
                G("e", 5, 10, 1, "W", "Echo", "P"),
                G("e", 6, 10, 1, "W", "Echo", "Q"),
                G("e", 7, 10, 1, "W", "Echo", "R"),
            ]
        )
        streaks = _streaks(games, "W")
        self.assertEqual([row["length"] for row in streaks], [4, 4, 4, 4, 3])
        self.assertEqual([row["rank"] for row in streaks], [1, 1, 1, 1, 5])
        self.assertTrue(all(row["tied"] for row in streaks[:4]))
        self.assertFalse(streaks[4]["tied"])

    def test_season_team_fp(self):
        games = [
            G("a", 1, 100, 80, "W", "Alpha"),
            G("a", 2, 50, 80, "L", "Alpha"),
            G("b", 1, 10, 80, "L", "Beta"),
            G("b", 2, 11, 80, "L", "Beta"),
        ]
        high = compute_season_team_fp(games, reverse=True)
        low = compute_season_team_fp(games, reverse=False)
        self.assertEqual(high[0]["teamName"], "Alpha")
        self.assertEqual(high[0]["score"], 150)
        self.assertEqual(low[0]["teamName"], "Beta")
        self.assertEqual(low[0]["score"], 21)

    def test_lowest_combined_excludes_zero(self):
        pairs = [
            {
                "period": 1,
                "date": "2026-09-01",
                "homeId": "a",
                "homeName": "Zeroed",
                "awayId": "b",
                "awayName": "Blowout",
                "homeScore": 0,
                "awayScore": 180,
                "combined": 180,
                "margin": 180,
            },
            {
                "period": 2,
                "date": "2026-09-08",
                "homeId": "c",
                "homeName": "Low",
                "awayId": "d",
                "awayName": "AlsoLow",
                "homeScore": 80,
                "awayScore": 75,
                "combined": 155,
                "margin": 5,
            },
        ]
        low = compute_lowest_combined(pairs)
        self.assertEqual(low[0]["combined"], 155)
        self.assertEqual(low[0]["teamName"], "Low")

    def test_fpg_requires_half_of_completed_games(self):
        completed = list(range(1, 13))
        self.assertEqual(fpg_min_games(completed), 6.0)
        players = [
            {"id": "1", "player": "Hot", "position": "F", "fp_g": 40, "fpts": 200, "raw": {"gp": 5}},
            {"id": "2", "player": "Steady", "position": "M", "fp_g": 22, "fpts": 132, "raw": {"gp": 6}},
        ]
        rows = compute_season_fpg(players, completed=completed)
        self.assertEqual(rows[0]["playerName"], "Steady")
        self.assertEqual(len(rows), 1)
        self.assertEqual(fpg_min_games(list(range(1, 12))), 5.5)

    def test_fp90_requires_180_minutes(self):
        rows = compute_season_fp90(
            [
                {"id": "1", "player": "Tiny", "position": "M", "fp90": 90, "minutes": 90, "fpts": 90},
                {"id": "2", "player": "Starter", "position": "F", "fp90": 12.5, "minutes": 720, "fpts": 100},
            ]
        )
        self.assertEqual(rows[0]["playerName"], "Starter")
        self.assertEqual(len(rows), 1)

    def test_season_player_uses_current_owner(self):
        players = [
            {"id": "1", "player": "Owned", "position": "M", "epl_team": "ARS", "fpts": 20, "fp_g": 5},
            {"id": "2", "player": "Free", "position": "F", "epl_team": "CHE", "fpts": 10, "fp_g": 2},
        ]
        owners = {"1": {"teamId": "t1", "teamName": "Alpha"}}
        rows = compute_season_player_fp(players, owner_by_id=owners)
        self.assertEqual(rows[0]["teamName"], "Alpha")
        self.assertEqual(rows[1]["teamName"], "FA")

    def test_gw_player_uses_period_owner(self):
        players = [
            {"id": "1", "player": "Striker", "position": "F", "fpts": 30, "period": 5},
        ]
        roster_index = {(5, "1"): {"teamId": "t1", "teamName": "Beta"}}
        rows = compute_gw_player(players, roster_index=roster_index)
        self.assertEqual(rows[0]["teamName"], "Beta")

    def test_gw_player_filters_position(self):
        players = [
            {"id": "1", "player": "Keeper", "position": "G", "fpts": 8, "period": 1},
            {"id": "2", "player": "Striker", "position": "F", "fpts": 30, "period": 2},
            {"id": "3", "player": "Zero", "position": "F", "fpts": 0, "period": 2},
        ]
        overall = compute_gw_player(players)
        fwds = compute_gw_player(players, "F")
        self.assertEqual(overall[0]["playerName"], "Striker")
        self.assertEqual(fwds[0]["playerName"], "Striker")
        self.assertEqual(len(fwds), 1)

    def test_waiver_pickup_uses_rostered_completed_gw(self):
        claims = [
            {
                "code": "CLAIM",
                "claimType": "WW",
                "playerId": "p1",
                "playerName": "Wire Star",
                "position": "M",
                "teamId": "t1",
                "teamName": "Alpha",
                "bid": 5,
                "period": 3,
            },
            {
                "code": "CLAIM",
                "claimType": "FA",
                "playerId": "p2",
                "playerName": "Free Agent",
                "position": "F",
                "teamId": "t1",
                "teamName": "Alpha",
                "bid": None,
                "period": 3,
            },
        ]
        roster_index = {
            (3, "p1"): {"teamId": "t1"},
            (4, "p1"): {"teamId": "t1"},
            (5, "p1"): {"teamId": "t2"},
            (3, "p2"): {"teamId": "t1"},
            (4, "p2"): {"teamId": "t1"},
        }
        gw_fp = {(3, "p1"): 10, (4, "p1"): 20, (5, "p1"): 50, (3, "p2"): 80, (4, "p2"): 80}
        rows = compute_best_waiver_pickup(claims, [3, 4, 5], roster_index, gw_fp)
        self.assertEqual(rows[0]["playerName"], "Wire Star")
        self.assertEqual(rows[0]["score"], 30)
        self.assertEqual(rows[0]["games"], 2)
        self.assertEqual(len(rows), 1)

    def test_worst_spend_skips_zero_and_missing_bid(self):
        claims = [
            {"claimType": "WW", "playerId": "a", "playerName": "Zero", "teamId": "t", "bid": 0, "period": 2},
            {"claimType": "WW", "playerId": "b", "playerName": "NoBid", "teamId": "t", "bid": None, "period": 2},
            {"claimType": "WW", "playerId": "c", "playerName": "Spendy", "teamId": "t", "bid": 55, "period": 2},
            {"claimType": "FA", "playerId": "d", "playerName": "Free", "teamId": "t", "bid": 10, "period": 2},
        ]
        rows = compute_worst_waiver_spend(claims, [2], {}, {})
        self.assertEqual(rows[0]["playerName"], "Spendy")
        self.assertEqual(rows[0]["bid"], 55)
        self.assertEqual(len(rows), 1)

    def test_worst_spend_skips_in_progress_gw(self):
        claims = [
            {"claimType": "WW", "playerId": "c", "playerName": "Done", "teamId": "t", "bid": 20, "period": 7},
            {"claimType": "WW", "playerId": "d", "playerName": "Live", "teamId": "t", "bid": 55, "period": 8},
        ]
        rows = compute_worst_waiver_spend(claims, [7], {}, {})
        self.assertEqual(rows[0]["playerName"], "Done")
        self.assertEqual(len(rows), 1)

    def test_most_moved_counts_claims_and_drops(self):
        claims = [
            {"code": "CLAIM", "playerId": "p1", "playerName": "Hot Potato"},
            {"code": "CLAIM", "playerId": "p1", "playerName": "Hot Potato"},
            {"code": "CLAIM", "playerId": "p2", "playerName": "Once"},
        ]
        drops = [
            {"code": "DROP", "playerId": "p1", "playerName": "Hot Potato"},
            {"code": "DROP", "playerId": "p1", "playerName": "Hot Potato"},
        ]
        rows = compute_most_moved(claims, drops)
        self.assertEqual(rows[0]["playerName"], "Hot Potato")
        self.assertEqual(rows[0]["score"], 4)
        self.assertEqual(rows[0]["claims"], 2)
        self.assertEqual(rows[0]["drops"], 2)

    def test_hof_wins_and_win_pct(self):
        games = [
            G("a", 1, 10, 1, "W", "Alpha"),
            G("a", 2, 10, 1, "W", "Alpha"),
            G("b", 1, 1, 10, "L", "Beta"),
            G("b", 2, 10, 1, "W", "Beta"),
        ]
        totals = _team_season_totals(games)
        wins = compute_hof_wins(totals)
        pct = compute_hof_win_pct(totals)
        self.assertEqual(wins[0]["teamName"], "Alpha")
        self.assertEqual(wins[0]["wins"], 2)
        self.assertEqual(pct[0]["winPct"], 1.0)


if __name__ == "__main__":
    unittest.main()
