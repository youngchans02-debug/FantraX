#!/usr/bin/env python3
"""PBTT Records Hub. Auto-fill every slot that current data can support.

python3 records_hub.py  → web/records.json web/hof.json
"""

from __future__ import print_function

import sys
from pathlib import Path

from analytics import (
    ROOT,
    build_team_directory,
    completed_periods,
    ensure_epl_fixtures,
    display_name,
    extract_sides,
    load_config,
    load_json,
    load_period_payloads,
    load_players_json,
    normalize_player_id,
    parse_float,
    scoring_period_window,
)
from data_layout import (
    current_path,
    first_existing,
    matchup_players_lookup_paths,
    players_stats_lookup_paths,
    roster_lookup_paths,
    utc_now_iso,
    write_json,
)


SEASON_ID = "2026-27"
WEB_DIR = ROOT / "web"
RECORDS_PATH = WEB_DIR / "records.json"
HOF_PATH = WEB_DIR / "hof.json"
TOP_N = 5
FP90_MIN_MINUTES = 180
FPG_MIN_GP_FRACTION = 0.5

RECORD_CATALOG = (
    (1, "단일 GW 최고 득점", "team", "highest_gw_score"),
    (2, "단일 GW 최저 득점", "team", "lowest_gw_score"),
    (3, "최장 연승", "team", "longest_win_streak"),
    (4, "최장 연패", "team", "longest_loss_streak"),
    (5, "최대 승리 마진", "team", "largest_margin_win"),
    (6, "최소 승리 마진", "team", "smallest_margin_win"),
    (7, "패배 중 최고 득점", "team", "highest_score_loss"),
    (8, "승리 중 최저 득점", "team", "lowest_score_win"),
    (9, "합산 최고", "team", "highest_combined"),
    (10, "합산 최저", "team", "lowest_combined"),
    (11, "시즌 FP 1위", "player", "season_highest_player_fp"),
    (12, "시즌 FP/G 1위", "player", "season_highest_fpg"),
    (13, "시즌 FP/90 1위", "player", "season_highest_fp90"),
    (14, "단일 GW FP 1위", "player", "highest_gw_player"),
    (15, "단일 GW FP (GK)", "player", "highest_gw_gk"),
    (16, "단일 GW FP (DEF)", "player", "highest_gw_def"),
    (17, "단일 GW FP (MID)", "player", "highest_gw_mid"),
    (18, "단일 GW FP (FWD)", "player", "highest_gw_fwd"),
    (19, "최고 웨이버 픽업", "transaction", "best_waiver_pickup"),
    (20, "최악 웨이버 지출", "transaction", "worst_waiver_spend"),
    (21, "최다 영입·방출", "transaction", "most_moved"),
)

HOF_CATALOG = (
    (24, "최다 우승", "automatic"),
    (25, "최다 준우승", "automatic"),
    (26, "최다 플레이오프", "automatic"),
    (27, "최다 정규시즌 1위", "automatic"),
    (28, "최다 승", "automatic"),
    (29, "최고 승률", "automatic"),
    (30, "최다 커리어 FP", "automatic"),
    (31, "최고 시즌 성적", "automatic"),
    (32, "시즌 최다 FP", "automatic"),
    (33, "최고의 드래프트", "voted"),
    (34, "최고의 웨이버 픽업", "voted"),
    (35, "최고의 트레이드", "voted"),
    (36, "최악의 트레이드", "voted"),
    (37, "최고의 FA 픽업", "voted"),
    (38, "최고의 역전 우승", "voted"),
    (39, "최고의 언더독", "voted"),
    (40, "최고의 라이벌리", "voted"),
    (41, "최강 팀", "voted"),
    (42, "PBTT 최고의 선수", "voted"),
)

EMPTY_REASONS = {
    "deferred": "아직 데이터가 없습니다.",
    "transactions": "아직 데이터가 없습니다.",
    "season_end": "시즌 또는 플레이오프가 끝나야 채워집니다.",
    "voted": "리그 투표 후 채워집니다.",
}

RECORD_META = {
    1: ("FP", "완료 GW 단일 매치업"),
    2: ("FP", "완료 GW 단일 매치업 · 0점 제외"),
    3: ("연승", "완료 GW 연속 승"),
    4: ("연패", "완료 GW 연속 패"),
    5: ("FP", "완료 GW · 상대 0점 제외"),
    6: ("FP", "완료 GW 승리 마진"),
    7: ("FP", "완료 GW 패배"),
    8: ("FP", "완료 GW 승리"),
    9: ("FP", "완료 GW 양 팀 합산"),
    10: ("FP", "완료 GW 합산 · 한쪽 0점 제외"),
    11: ("FP", "시즌 누적 · 완료 GW 기준"),
    12: ("FP/G", "진행 경기 50% 이상"),
    13: ("FP/90", "180분 이상"),
    14: ("FP", "완료 GW 매치업 슬롯 · ACTIVE만"),
    15: ("FP", "완료 GW 매치업 슬롯 · GK"),
    16: ("FP", "완료 GW 매치업 슬롯 · DEF"),
    17: ("FP", "완료 GW 매치업 슬롯 · MID"),
    18: ("FP", "완료 GW 매치업 슬롯 · FWD"),
    19: ("FP", "WW만 · 픽업 후 완료 GW"),
    20: ("$", "WW 입찰 > 0 · 완료 GW 클레임만"),
    21: ("회", "영입+방출 횟수"),
}

HOF_META = {
    28: ("승", "2026/27 잠정 · 완료 GW"),
    29: ("승률", "2026/27 잠정 · 완료 GW"),
    30: ("FP", "2026/27 잠정 · 1년차는 시즌 FP와 같음"),
    31: ("", "2026/27 잠정 · 완료 GW 승-무-패"),
    32: ("FP", "2026/27 잠정 · 완료 GW"),
}


def round2(value):
    return round(parse_float(value), 2)


def _period_date(league_info, period):
    start, end = scoring_period_window(league_info, period)
    if end is None:
        return None
    return end.date().isoformat()


def _result(score, opp):
    if score > opp:
        return "W"
    if score < opp:
        return "L"
    return "D"


def _team_games(payloads, completed, teams, league_info):
    games = []
    for period in completed:
        payload = payloads.get(period)
        if not payload:
            continue
        date = _period_date(league_info, period)
        for row in extract_sides(payload):
            home = row["home"]
            away = row["away"]
            games.append(
                {
                    "season": SEASON_ID,
                    "period": period,
                    "date": date,
                    "teamId": home["teamId"],
                    "teamName": display_name(teams, home["teamId"], home.get("teamName")),
                    "score": parse_float(home.get("score")),
                    "opponentId": away["teamId"],
                    "opponentName": display_name(teams, away["teamId"], away.get("teamName")),
                    "opponentScore": parse_float(away.get("score")),
                    "result": _result(parse_float(home.get("score")), parse_float(away.get("score"))),
                }
            )
            games.append(
                {
                    "season": SEASON_ID,
                    "period": period,
                    "date": date,
                    "teamId": away["teamId"],
                    "teamName": display_name(teams, away["teamId"], away.get("teamName")),
                    "score": parse_float(away.get("score")),
                    "opponentId": home["teamId"],
                    "opponentName": display_name(teams, home["teamId"], home.get("teamName")),
                    "opponentScore": parse_float(home.get("score")),
                    "result": _result(parse_float(away.get("score")), parse_float(home.get("score"))),
                }
            )
    return games


def _match_pairs(payloads, completed, teams, league_info):
    pairs = []
    seen = set()
    for period in completed:
        payload = payloads.get(period)
        if not payload:
            continue
        date = _period_date(league_info, period)
        for row in extract_sides(payload):
            home = row["home"]
            away = row["away"]
            key = (period, tuple(sorted([home["teamId"], away["teamId"]])))
            if key in seen:
                continue
            seen.add(key)
            hs = parse_float(home.get("score"))
            aws = parse_float(away.get("score"))
            pairs.append(
                {
                    "season": SEASON_ID,
                    "period": period,
                    "date": date,
                    "homeId": home["teamId"],
                    "homeName": display_name(teams, home["teamId"], home.get("teamName")),
                    "awayId": away["teamId"],
                    "awayName": display_name(teams, away["teamId"], away.get("teamName")),
                    "homeScore": hs,
                    "awayScore": aws,
                    "combined": round2(hs + aws),
                    "margin": round2(abs(hs - aws)),
                }
            )
    return pairs


def _entry_base(game, **extra):
    row = {
        "season": game.get("season") or SEASON_ID,
        "period": game.get("period"),
        "date": game.get("date"),
        "teamId": game.get("teamId"),
        "teamName": game.get("teamName"),
        "opponentId": game.get("opponentId"),
        "opponentName": game.get("opponentName"),
        "score": round2(game.get("score")) if game.get("score") is not None else None,
        "opponentScore": round2(game.get("opponentScore"))
        if game.get("opponentScore") is not None
        else None,
        "result": game.get("result"),
        "imageUrl": None,
    }
    row.update(extra)
    return row


def _rank(entries, key_fn, reverse=True, tie_key=None):
    ordered = sorted(entries, key=key_fn, reverse=reverse)
    ranked = []
    prev_tie = None
    prev_rank = 0
    for idx, row in enumerate(ordered[:TOP_N], start=1):
        item = dict(row)
        if tie_key is not None:
            current = tie_key(item)
            if prev_tie is not None and current == prev_tie:
                item["rank"] = prev_rank
            else:
                item["rank"] = idx
                prev_rank = idx
                prev_tie = current
        else:
            item["rank"] = idx
        ranked.append(item)
    counts = {}
    for item in ranked:
        counts[item["rank"]] = counts.get(item["rank"], 0) + 1
    for item in ranked:
        item["tied"] = counts[item["rank"]] > 1
    return ranked


def compute_highest_gw(games):
    return _rank(
        [_entry_base(g) for g in games],
        lambda r: (parse_float(r["score"]), r.get("period") or 0, r.get("teamName") or ""),
        reverse=True,
    )


def compute_lowest_gw(games):
    scored = [g for g in games if parse_float(g.get("score")) > 0]
    return _rank(
        [_entry_base(g) for g in scored],
        lambda r: (parse_float(r["score"]), r.get("period") or 0, r.get("teamName") or ""),
        reverse=False,
    )


def _streaks(games, result_code):
    by_team = {}
    for game in sorted(games, key=lambda g: (g["teamId"], g["period"])):
        by_team.setdefault(game["teamId"], []).append(game)
    found = []
    for team_id, rows in by_team.items():
        start = None
        length = 0
        last = None
        opponents = []
        for game in rows:
            if game["result"] == result_code:
                if length == 0:
                    start = game
                    opponents = []
                length += 1
                last = game
                if game.get("opponentName"):
                    opponents.append(game.get("opponentName"))
            else:
                if length > 0 and start and last:
                    found.append(_streak_entry(start, last, length, opponents))
                start = None
                length = 0
                last = None
                opponents = []
        if length > 0 and start and last:
            found.append(_streak_entry(start, last, length, opponents))
    return _rank(
        found,
        lambda r: (r["length"], r.get("periodTo") or 0, r.get("teamName") or ""),
        reverse=True,
        tie_key=lambda r: r["length"],
    )


def _streak_entry(start, last, length, opponents=None):
    opponents = [name for name in (opponents or []) if name]
    return {
        "season": SEASON_ID,
        "teamId": last["teamId"],
        "teamName": last["teamName"],
        "periodFrom": start["period"],
        "periodTo": last["period"],
        "period": last["period"],
        "date": last.get("date"),
        "length": length,
        "score": None,
        "opponentName": opponents[-1] if opponents else None,
        "opponents": opponents,
        "opponentSummary": ", ".join(opponents) if opponents else None,
        "imageUrl": None,
    }


def compute_largest_margin(games):
    wins = [
        g
        for g in games
        if g["result"] == "W" and parse_float(g.get("opponentScore")) > 0
    ]
    rows = [
        _entry_base(g, margin=round2(g["score"] - g["opponentScore"]))
        for g in wins
    ]
    return _rank(
        rows,
        lambda r: (parse_float(r.get("margin")), r.get("period") or 0, r.get("teamName") or ""),
        reverse=True,
    )


def compute_smallest_margin(games):
    wins = [g for g in games if g["result"] == "W" and (g["score"] - g["opponentScore"]) > 0]
    rows = [
        _entry_base(g, margin=round2(g["score"] - g["opponentScore"]))
        for g in wins
    ]
    return _rank(
        rows,
        lambda r: (parse_float(r.get("margin")), r.get("period") or 0, r.get("teamName") or ""),
        reverse=False,
    )


def compute_highest_score_loss(games):
    losses = [g for g in games if g["result"] == "L"]
    return _rank(
        [_entry_base(g) for g in losses],
        lambda r: (parse_float(r["score"]), r.get("period") or 0, r.get("teamName") or ""),
        reverse=True,
    )


def compute_lowest_score_win(games):
    wins = [g for g in games if g["result"] == "W"]
    return _rank(
        [_entry_base(g) for g in wins],
        lambda r: (parse_float(r["score"]), r.get("period") or 0, r.get("teamName") or ""),
        reverse=False,
    )


def _combined_rows(pairs):
    rows = []
    for pair in pairs:
        if pair["homeScore"] >= pair["awayScore"]:
            winner_id, winner_name, wscore = pair["homeId"], pair["homeName"], pair["homeScore"]
            loser_id, loser_name, lscore = pair["awayId"], pair["awayName"], pair["awayScore"]
        else:
            winner_id, winner_name, wscore = pair["awayId"], pair["awayName"], pair["awayScore"]
            loser_id, loser_name, lscore = pair["homeId"], pair["homeName"], pair["homeScore"]
        rows.append(
            {
                "season": SEASON_ID,
                "period": pair["period"],
                "date": pair.get("date"),
                "teamId": winner_id,
                "teamName": winner_name,
                "score": round2(wscore),
                "opponentId": loser_id,
                "opponentName": loser_name,
                "opponentScore": round2(lscore),
                "combined": pair["combined"],
                "margin": pair["margin"],
                "imageUrl": None,
            }
        )
    return rows


def compute_highest_combined(pairs):
    return _rank(
        _combined_rows(pairs),
        lambda r: (parse_float(r.get("combined")), r.get("period") or 0),
        reverse=True,
    )


def compute_lowest_combined(pairs):
    live = [
        pair
        for pair in pairs
        if parse_float(pair.get("homeScore")) > 0 and parse_float(pair.get("awayScore")) > 0
    ]
    return _rank(
        _combined_rows(live),
        lambda r: (parse_float(r.get("combined")), r.get("period") or 0),
        reverse=False,
    )


def _team_season_totals(games):
    by_team = {}
    for game in games:
        row = by_team.setdefault(
            game["teamId"],
            {
                "season": SEASON_ID,
                "teamId": game["teamId"],
                "teamName": game["teamName"],
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "fp": 0.0,
                "games": 0,
            },
        )
        row["games"] += 1
        row["fp"] += parse_float(game.get("score"))
        if game["result"] == "W":
            row["wins"] += 1
        elif game["result"] == "L":
            row["losses"] += 1
        else:
            row["draws"] += 1
    totals = []
    for row in by_team.values():
        item = dict(row)
        item["fp"] = round2(item["fp"])
        item["score"] = item["fp"]
        item["winPct"] = round(item["wins"] / float(item["games"]), 3) if item["games"] else 0.0
        item["record"] = "{0}-{1}-{2}".format(item["wins"], item["draws"], item["losses"])
        totals.append(item)
    return totals


def compute_season_team_fp(games, reverse=True):
    rows = []
    for row in _team_season_totals(games):
        rows.append(
            {
                "season": SEASON_ID,
                "teamId": row["teamId"],
                "teamName": row["teamName"],
                "score": row["fp"],
                "games": row["games"],
                "record": row["record"],
                "period": None,
                "date": None,
                "imageUrl": None,
            }
        )
    return _rank(
        rows,
        lambda r: (parse_float(r["score"]), r.get("teamName") or ""),
        reverse=reverse,
    )


def _current_owner_index(rosters, teams):
    owned = {}
    for team_id, team in ((rosters or {}).get("rosters") or {}).items():
        team_name = display_name(teams, team_id, team.get("teamName"))
        for item in team.get("rosterItems") or []:
            player_id = normalize_player_id(item.get("id"))
            if player_id:
                owned[player_id] = {"teamId": team_id, "teamName": team_name}
    for team in (rosters or {}).get("teams") or []:
        team_id = team.get("teamId")
        team_name = display_name(teams, team_id, team.get("teamName"))
        for item in team.get("players") or []:
            player_id = normalize_player_id(item.get("playerId") or item.get("id"))
            if player_id:
                owned[player_id] = {"teamId": team_id, "teamName": team_name}
    return owned


def _resolve_player_owner(player, owner_by_id=None, roster_index=None):
    named = player.get("teamName") or player.get("ownerTeamName")
    if named:
        return {
            "teamId": player.get("teamId") or player.get("ownerTeamId"),
            "teamName": named,
        }
    player_id = normalize_player_id(player.get("id") or player.get("playerId"))
    period = player.get("period")
    looked = False
    if roster_index is not None and player_id and period is not None:
        looked = True
        owner = roster_index.get((period, player_id))
        if owner and owner.get("teamName"):
            return owner
    if owner_by_id is not None and player_id:
        looked = True
        owner = owner_by_id.get(player_id)
        if owner and owner.get("teamName"):
            return owner
    if looked:
        return {"teamId": None, "teamName": "FA"}
    return {
        "teamId": player.get("teamId") or player.get("ownerTeamId"),
        "teamName": None,
    }


def _player_entry(player, score, extra=None, owner_by_id=None, roster_index=None):
    owner = _resolve_player_owner(player, owner_by_id=owner_by_id, roster_index=roster_index)
    row = {
        "season": SEASON_ID,
        "playerId": player.get("id") or player.get("playerId"),
        "playerName": player.get("player") or player.get("playerName"),
        "position": player.get("position"),
        "eplTeam": player.get("epl_team") or player.get("eplTeam"),
        "score": round2(score),
        "teamId": owner.get("teamId"),
        "teamName": owner.get("teamName"),
        "period": player.get("period"),
        "date": player.get("date"),
        "imageUrl": None,
    }
    if extra:
        row.update(extra)
    return row


def compute_season_player_fp(players, owner_by_id=None):
    rows = [
        _player_entry(
            player,
            player.get("fpts"),
            extra={"fpG": round2(player.get("fp_g"))},
            owner_by_id=owner_by_id,
        )
        for player in players
    ]
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("playerName") or ""),
        reverse=True,
    )


def fpg_min_games(completed):
    """Appearances required: at least half of completed Fantrax rounds."""
    return len(completed or []) * FPG_MIN_GP_FRACTION


def fpg_eligibility_blurb(completed):
    n = len(completed or [])
    min_gp = fpg_min_games(completed)
    if n <= 0:
        return "진행 경기 50% 이상"
    if min_gp == int(min_gp):
        min_s = str(int(min_gp))
    else:
        min_s = "{0:g}".format(min_gp)
    return "진행 {0}경기 중 {1}경기 이상".format(n, min_s)


def compute_season_fpg(players, owner_by_id=None, completed=None):
    rows = []
    min_gp = fpg_min_games(completed)
    for player in players:
        raw = player.get("raw") or {}
        gp = parse_float(raw.get("gp") if raw.get("gp") is not None else player.get("gp"))
        if gp < min_gp:
            continue
        rows.append(
            _player_entry(
                player,
                player.get("fp_g"),
                extra={"fpG": round2(player.get("fp_g")), "fpts": round2(player.get("fpts")), "gp": gp},
                owner_by_id=owner_by_id,
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("playerName") or ""),
        reverse=True,
    )


def compute_season_fp90(fp90_rows, owner_by_id=None):
    rows = []
    for raw in fp90_rows or []:
        minutes = parse_float(raw.get("minutes"))
        fp90 = raw.get("fp90")
        if minutes < FP90_MIN_MINUTES or fp90 is None:
            continue
        rows.append(
            _player_entry(
                raw,
                fp90,
                extra={
                    "fp90": round2(fp90),
                    "fpts": round2(raw.get("fpts")),
                    "minutes": minutes,
                },
                owner_by_id=owner_by_id,
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("playerName") or ""),
        reverse=True,
    )


def _load_gw_players(data_dir, completed):
    rows = []
    for period in completed:
        path = first_existing(*players_stats_lookup_paths(data_dir, period))
        if not path:
            continue
        for player in load_players_json(path):
            rec = dict(player)
            rec["period"] = period
            rows.append(rec)
    return rows


def _load_matchup_gw_players(data_dir, completed):
    """Single-GW records use matchup slot FPts, not Players-page FPts."""
    from slot_scoring import allowed_matchup_players

    rows = []
    for period in completed:
        path = first_existing(*matchup_players_lookup_paths(data_dir, period))
        payload = load_json(path) if path else None
        if not payload:
            continue
        for player in allowed_matchup_players(payload):
            rec = dict(player)
            rec["id"] = player.get("playerId") or player.get("id")
            rec["player"] = player.get("playerName") or player.get("player")
            rec["position"] = (player.get("slotPosition") or player.get("position") or "")[:1].upper()
            rec["epl_team"] = player.get("eplTeam") or player.get("epl_team")
            rec["period"] = period
            rows.append(rec)
    return rows


def compute_gw_player(gw_players, position=None, roster_index=None):
    rows = []
    for player in gw_players:
        pos = (player.get("position") or "").upper()[:1]
        if position and pos != position:
            continue
        fpts = parse_float(player.get("fpts"))
        if fpts <= 0:
            continue
        rows.append(
            _player_entry(
                player,
                fpts,
                extra={"position": pos},
                roster_index=roster_index,
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("period") or 0, r.get("playerName") or ""),
        reverse=True,
    )


def _tx_cell(row, key):
    for cell in row.get("cells") or []:
        if cell.get("key") == key:
            return cell
    return {}


def _parse_saved_claim(row):
    if row.get("playerId") or row.get("code"):
        return {
            "txSetId": row.get("txSetId"),
            "code": row.get("code") or row.get("transactionCode"),
            "claimType": row.get("claimType") or None,
            "playerId": normalize_player_id(row.get("playerId") or row.get("scorerId")),
            "playerName": row.get("playerName"),
            "position": row.get("position"),
            "eplTeam": row.get("eplTeam"),
            "teamId": row.get("teamId"),
            "teamName": row.get("teamName"),
            "bid": None if row.get("bid") in (None, "") else parse_float(row.get("bid")),
            "period": row.get("period"),
            "date": row.get("date"),
            "executed": row.get("executed", True),
        }
    scorer = row.get("scorer") or {}
    team = _tx_cell(row, "team")
    bid_raw = _tx_cell(row, "bid").get("content")
    week = _tx_cell(row, "week").get("content")
    return {
        "txSetId": row.get("txSetId"),
        "code": row.get("transactionCode"),
        "claimType": row.get("claimType") or None,
        "playerId": normalize_player_id(scorer.get("scorerId")),
        "playerName": scorer.get("name"),
        "position": scorer.get("posShortNames"),
        "eplTeam": scorer.get("teamShortName"),
        "teamId": team.get("teamId"),
        "teamName": team.get("content"),
        "bid": None if bid_raw in (None, "") else parse_float(bid_raw),
        "period": int(week) if week not in (None, "") else None,
        "date": _tx_cell(row, "date").get("content"),
        "executed": bool(row.get("executed")),
    }


def load_transactions(path):
    data = load_json(path) or {}
    if data.get("claims") is not None or data.get("drops") is not None:
        return {
            "claims": [_parse_saved_claim(row) for row in data.get("claims") or []],
            "drops": [_parse_saved_claim(row) for row in data.get("drops") or []],
            "trades": data.get("trades") or [],
        }
    raw_rows = []
    payload = data.get("payload") or {}
    raw_rows.extend(((payload.get("table") or {}).get("rows") or []))
    views = data.get("views") or {}
    claim_view = views.get("CLAIM_DROP") or {}
    if isinstance(claim_view, dict):
        raw_rows.extend(((claim_view.get("table") or {}).get("rows") or []))
    claims = []
    drops = []
    seen = set()
    for row in raw_rows:
        parsed = _parse_saved_claim(row)
        key = (parsed.get("txSetId"), parsed.get("playerId"), parsed.get("code"))
        if key in seen or not parsed.get("executed"):
            continue
        seen.add(key)
        if parsed.get("code") == "CLAIM":
            claims.append(parsed)
        elif parsed.get("code") == "DROP":
            drops.append(parsed)
    return {"claims": claims, "drops": drops, "trades": []}


def _load_roster_index(data_dir, completed):
    index = {}
    for period in completed:
        path = first_existing(*roster_lookup_paths(data_dir, period))
        if not path:
            continue
        payload = load_json(path) or {}
        teams = payload.get("teams")
        if teams is None and isinstance(payload.get("rosters"), dict):
            teams = []
            for team_id, team in (payload.get("rosters") or {}).items():
                row = dict(team or {})
                row["teamId"] = row.get("teamId") or team_id
                teams.append(row)
        for team in teams or []:
            team_id = team.get("teamId")
            team_name = team.get("teamName")
            for player in team.get("players") or []:
                player_id = normalize_player_id(player.get("playerId") or player.get("id"))
                if not player_id:
                    continue
                index[(period, player_id)] = {
                    "teamId": team_id,
                    "teamName": team_name,
                    "status": player.get("fantasyStatus") or player.get("status"),
                }
    return index


def _gw_fp_index(gw_players):
    index = {}
    for player in gw_players:
        player_id = normalize_player_id(player.get("id") or player.get("playerId"))
        period = player.get("period")
        if not player_id or period is None:
            continue
        index[(period, player_id)] = parse_float(player.get("fpts"))
    return index


def _fp_after_claim(claim, completed, roster_index, gw_fp):
    player_id = normalize_player_id(claim.get("playerId"))
    team_id = claim.get("teamId")
    start = claim.get("period")
    if not player_id or not team_id or start is None:
        return 0.0, 0
    total = 0.0
    games = 0
    for period in completed:
        if period < start:
            continue
        owner = roster_index.get((period, player_id))
        if not owner or owner.get("teamId") != team_id:
            continue
        total += gw_fp.get((period, player_id), 0.0)
        games += 1
    return round2(total), games


def compute_best_waiver_pickup(claims, completed, roster_index, gw_fp):
    rows = []
    for claim in claims:
        if (claim.get("claimType") or "").upper() != "WW":
            continue
        fp, games = _fp_after_claim(claim, completed, roster_index, gw_fp)
        if games < 1:
            continue
        rows.append(
            _player_entry(
                claim,
                fp,
                extra={
                    "teamId": claim.get("teamId"),
                    "teamName": claim.get("teamName"),
                    "bid": claim.get("bid"),
                    "claimType": "WW",
                    "games": games,
                    "period": claim.get("period"),
                    "date": claim.get("date"),
                },
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("games") or 0, r.get("playerName") or ""),
        reverse=True,
    )


def compute_worst_waiver_spend(claims, completed, roster_index, gw_fp):
    rows = []
    for claim in claims:
        if (claim.get("claimType") or "").upper() != "WW":
            continue
        bid = claim.get("bid")
        if bid is None or parse_float(bid) <= 0:
            continue
        period = claim.get("period")
        if period is None or period not in (completed or []):
            continue
        fp, games = _fp_after_claim(claim, completed, roster_index, gw_fp)
        rows.append(
            _player_entry(
                claim,
                bid,
                extra={
                    "teamId": claim.get("teamId"),
                    "teamName": claim.get("teamName"),
                    "bid": parse_float(bid),
                    "claimType": "WW",
                    "fpts": fp,
                    "games": games,
                    "period": claim.get("period"),
                    "date": claim.get("date"),
                },
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), -(r.get("fpts") or 0), r.get("playerName") or ""),
        reverse=True,
    )


def compute_most_moved(claims, drops):
    by_player = {}
    for row in list(claims or []) + list(drops or []):
        player_id = normalize_player_id(row.get("playerId"))
        if not player_id:
            continue
        item = by_player.setdefault(
            player_id,
            {
                "playerId": player_id,
                "playerName": row.get("playerName"),
                "position": row.get("position"),
                "eplTeam": row.get("eplTeam"),
                "claims": 0,
                "drops": 0,
            },
        )
        if row.get("playerName"):
            item["playerName"] = row.get("playerName")
        if row.get("code") == "DROP":
            item["drops"] += 1
        else:
            item["claims"] += 1
    rows = []
    for item in by_player.values():
        moves = item["claims"] + item["drops"]
        if moves < 1:
            continue
        rows.append(
            _player_entry(
                item,
                moves,
                extra={"claims": item["claims"], "drops": item["drops"], "games": moves},
            )
        )
    return _rank(
        rows,
        lambda r: (parse_float(r.get("score")), r.get("claims") or 0, r.get("playerName") or ""),
        reverse=True,
    )


def _hof_team_entries(totals):
    rows = []
    for row in totals:
        rows.append(
            {
                "season": SEASON_ID,
                "teamId": row["teamId"],
                "teamName": row["teamName"],
                "wins": row["wins"],
                "draws": row["draws"],
                "losses": row["losses"],
                "record": row["record"],
                "winPct": row["winPct"],
                "score": row["fp"],
                "games": row["games"],
                "imageUrl": None,
            }
        )
    return rows


def compute_hof_wins(totals):
    return _rank(
        _hof_team_entries(totals),
        lambda r: (r["wins"], parse_float(r.get("score")), r.get("teamName") or ""),
        reverse=True,
    )


def compute_hof_win_pct(totals):
    return _rank(
        _hof_team_entries(totals),
        lambda r: (r["winPct"], r["wins"], parse_float(r.get("score"))),
        reverse=True,
    )


def compute_hof_fp(totals):
    return _rank(
        _hof_team_entries(totals),
        lambda r: (parse_float(r.get("score")), r.get("teamName") or ""),
        reverse=True,
    )


def compute_hof_record(totals):
    return _rank(
        _hof_team_entries(totals),
        lambda r: (r["wins"], -r["losses"], parse_float(r.get("score"))),
        reverse=True,
    )


def _load_fp90_rows():
    data = load_json(WEB_DIR / "fp90.json") or {}
    rows = data.get("rows") if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


COMPUTE = {
    "highest_gw_score": lambda ctx: compute_highest_gw(ctx["games"]),
    "lowest_gw_score": lambda ctx: compute_lowest_gw(ctx["games"]),
    "longest_win_streak": lambda ctx: _streaks(ctx["games"], "W"),
    "longest_loss_streak": lambda ctx: _streaks(ctx["games"], "L"),
    "largest_margin_win": lambda ctx: compute_largest_margin(ctx["games"]),
    "smallest_margin_win": lambda ctx: compute_smallest_margin(ctx["games"]),
    "highest_score_loss": lambda ctx: compute_highest_score_loss(ctx["games"]),
    "lowest_score_win": lambda ctx: compute_lowest_score_win(ctx["games"]),
    "highest_combined": lambda ctx: compute_highest_combined(ctx["pairs"]),
    "lowest_combined": lambda ctx: compute_lowest_combined(ctx["pairs"]),
    "season_highest_player_fp": lambda ctx: compute_season_player_fp(
        ctx["players"], ctx.get("owner_by_id")
    ),
    "season_highest_fpg": lambda ctx: compute_season_fpg(
        ctx["players"], ctx.get("owner_by_id"), ctx.get("completed")
    ),
    "season_highest_fp90": lambda ctx: compute_season_fp90(ctx["fp90"], ctx.get("owner_by_id")),
    "highest_gw_player": lambda ctx: compute_gw_player(
        ctx["gw_players"], roster_index=ctx.get("roster_index")
    ),
    "highest_gw_gk": lambda ctx: compute_gw_player(
        ctx["gw_players"], "G", roster_index=ctx.get("roster_index")
    ),
    "highest_gw_def": lambda ctx: compute_gw_player(
        ctx["gw_players"], "D", roster_index=ctx.get("roster_index")
    ),
    "highest_gw_mid": lambda ctx: compute_gw_player(
        ctx["gw_players"], "M", roster_index=ctx.get("roster_index")
    ),
    "highest_gw_fwd": lambda ctx: compute_gw_player(
        ctx["gw_players"], "F", roster_index=ctx.get("roster_index")
    ),
    "best_waiver_pickup": lambda ctx: compute_best_waiver_pickup(
        ctx["transactions"].get("claims") or [],
        ctx["completed"],
        ctx["roster_index"],
        ctx["gw_fp"],
    ),
    "worst_waiver_spend": lambda ctx: compute_worst_waiver_spend(
        ctx["transactions"].get("claims") or [],
        ctx["completed"],
        ctx["roster_index"],
        ctx["gw_fp"],
    ),
    "most_moved": lambda ctx: compute_most_moved(
        ctx["transactions"].get("claims") or [],
        ctx["transactions"].get("drops") or [],
    ),
}

HOF_COMPUTE = {
    28: lambda ctx: compute_hof_wins(ctx["totals"]),
    29: lambda ctx: compute_hof_win_pct(ctx["totals"]),
    30: lambda ctx: compute_hof_fp(ctx["totals"]),
    31: lambda ctx: compute_hof_record(ctx["totals"]),
    32: lambda ctx: compute_hof_fp(ctx["totals"]),
}


def _empty_reason(record_id, category):
    if category == "transaction" or record_id in (19, 20, 21, 34, 35, 36, 37):
        return EMPTY_REASONS["transactions"]
    if record_id in (24, 25, 26, 27, 38, 39, 40, 41):
        return EMPTY_REASONS["season_end"]
    if record_id >= 33:
        return EMPTY_REASONS["voted"]
    return EMPTY_REASONS["deferred"]


def _meta_fields(record_id, table):
    unit, blurb = table.get(record_id) or ("", None)
    return {"unit": unit or None, "blurb": blurb}


def _slot(record_id, title, category, compute_key, ctx):
    extra = _meta_fields(record_id, RECORD_META)
    if record_id == 12:
        extra["blurb"] = fpg_eligibility_blurb(ctx.get("completed"))
    if compute_key and compute_key in COMPUTE:
        entries = COMPUTE[compute_key](ctx)
        row = {
            "id": record_id,
            "title": title,
            "category": category,
            "status": "ready" if entries else "empty",
            "reason": None if entries else "데이터 없음",
            "entries": entries,
            "imageUrl": None,
        }
        row.update(extra)
        return row
    row = {
        "id": record_id,
        "title": title,
        "category": category,
        "status": "empty",
        "reason": _empty_reason(record_id, category),
        "entries": [],
        "imageUrl": None,
    }
    row.update(extra)
    return row


def _load_context(config=None, now=None):
    config = config or load_config()
    paths = config.get("paths") or {}
    data_dir = Path(paths.get("data_dir") or "fantrax_data")
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir

    league_info = load_json(current_path(data_dir, "league_info.json")) or {}
    standings = load_json(current_path(data_dir, "standings.json")) or []
    rosters = load_json(current_path(data_dir, "team_rosters.json")) or {}
    teams = build_team_directory(league_info, standings, rosters)
    payloads = load_period_payloads(data_dir)
    fixtures = ensure_epl_fixtures(data_dir)
    completed = [
        p for p in completed_periods(league_info, now=now, fixtures=fixtures) if p in payloads
    ]
    games = _team_games(payloads, completed, teams, league_info)
    pairs = _match_pairs(payloads, completed, teams, league_info)
    players = load_players_json(current_path(data_dir, "players_season.json"))
    try:
        from fantrax_report_fetcher import ensure_matchup_players

        ensure_matchup_players(
            completed,
            config=config,
            out_dir=data_dir,
            league_info=league_info,
            now=now,
            fixtures=fixtures,
        )
    except Exception as exc:
        print("WARN matchup players backfill: {0}".format(exc))
    official_gw_players = _load_gw_players(data_dir, completed)
    gw_players = _load_matchup_gw_players(data_dir, completed)
    transactions = load_transactions(current_path(data_dir, "transactions.json"))
    roster_index = _load_roster_index(data_dir, completed)
    return {
        "games": games,
        "pairs": pairs,
        "players": players,
        "gw_players": gw_players,
        "fp90": _load_fp90_rows(),
        "totals": _team_season_totals(games),
        "completed": completed,
        "transactions": transactions,
        "roster_index": roster_index,
        "owner_by_id": _current_owner_index(rosters, teams),
        "gw_fp": _gw_fp_index(official_gw_players),
    }


def build_records_payload(config=None, now=None, ctx=None):
    ctx = ctx or _load_context(config=config, now=now)
    completed = ctx.get("completed") or []
    records = [
        _slot(rid, title, category, key, ctx)
        for rid, title, category, key in RECORD_CATALOG
    ]
    return {
        "ok": True,
        "generatedAt": utc_now_iso(),
        "season": SEASON_ID,
        "seasons": [SEASON_ID],
        "completedThrough": max(completed) if completed else None,
        "gameCount": len(ctx.get("pairs") or []),
        "records": records,
    }


def build_hof_payload(config=None, now=None, ctx=None):
    ctx = ctx or _load_context(config=config, now=now)
    slots = []
    for hof_id, title, kind in HOF_CATALOG:
        extra = _meta_fields(hof_id, HOF_META)
        extra["provisional"] = hof_id in HOF_META
        compute = HOF_COMPUTE.get(hof_id)
        if compute:
            entries = compute(ctx)
            slot = {
                "id": hof_id,
                "title": title,
                "kind": kind,
                "status": "ready" if entries else "empty",
                "reason": None if entries else "데이터 없음",
                "entries": entries,
                "imageUrl": None,
            }
            slot.update(extra)
            slots.append(slot)
            continue
        slot = {
            "id": hof_id,
            "title": title,
            "kind": kind,
            "status": "empty",
            "reason": EMPTY_REASONS["voted"] if kind == "voted" else EMPTY_REASONS["season_end"],
            "entries": [],
            "imageUrl": None,
        }
        slot.update(extra)
        slots.append(slot)
    return {
        "ok": True,
        "generatedAt": utc_now_iso(),
        "season": SEASON_ID,
        "completedThrough": max(ctx.get("completed") or [0]) if ctx.get("completed") else None,
        "hof": slots,
    }


def write_records_snapshots(config=None, now=None):
    ctx = _load_context(config=config, now=now)
    records = build_records_payload(config=config, now=now, ctx=ctx)
    hof = build_hof_payload(config=config, now=now, ctx=ctx)
    write_json(RECORDS_PATH, records)
    write_json(HOF_PATH, hof)
    return records, hof


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    records, hof = write_records_snapshots()
    ready = [r for r in records.get("records") or [] if r.get("status") == "ready"]
    hof_ready = [r for r in hof.get("hof") or [] if r.get("status") == "ready"]
    print(
        "Wrote {0} ({1} ready / {2} slots, completedThrough={3})".format(
            RECORDS_PATH,
            len(ready),
            len(records.get("records") or []),
            records.get("completedThrough"),
        )
    )
    print("Wrote {0} ({1} ready / {2} HOF slots)".format(HOF_PATH, len(hof_ready), len(hof.get("hof") or [])))
    for row in (records.get("records") or []) + (hof.get("hof") or []):
        if row.get("status") != "ready":
            continue
        top = (row.get("entries") or [None])[0]
        if not top:
            continue
        label = top.get("playerName") or top.get("teamName") or "?"
        value = top.get("score")
        extra = ""
        if row["id"] in (3, 4):
            value = top.get("length")
            extra = " GW{0}-GW{1}".format(top.get("periodFrom"), top.get("periodTo"))
            if top.get("opponentSummary"):
                extra += " vs {0}".format(top.get("opponentSummary"))
        elif row["id"] in (9, 10):
            value = top.get("combined")
        elif row["id"] in (5, 6):
            extra = " by {0}".format(top.get("margin"))
        elif row["id"] == 20:
            value = top.get("bid")
        elif row["id"] == 21:
            value = top.get("score")
        elif row["id"] == 28:
            value = top.get("wins")
        elif row["id"] == 29:
            value = top.get("winPct")
        elif row["id"] == 31:
            value = top.get("record")
        if top.get("period") and row["id"] not in (3, 4):
            extra = (" GW{0}".format(top.get("period")) + extra).rstrip()
        print("  {0}. {1}: {2} {3}{4}".format(row["id"], row["title"], label, value, extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
