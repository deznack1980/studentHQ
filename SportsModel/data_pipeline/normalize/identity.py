from __future__ import annotations

import hashlib

# NFL franchise relocations kept as distinct codes in nflverse's own data
# (confirmed directly: querying data/raw/nfl/schedules_results/*games.csv
# shows 35 distinct team codes across 1999-2026, not 32 -- the extra three
# are these relocations, each well-documented public sports history, not an
# inference). `dst` is the code used going forward; `src` is retired but
# still appears on historical rows and must resolve to the same team_id.
NFL_RELOCATIONS: tuple[tuple[str, str, int], ...] = (
    ("OAK", "LV", 2020),   # Oakland -> Las Vegas Raiders
    ("SD", "LAC", 2017),   # San Diego -> Los Angeles Chargers
    ("STL", "LA", 2016),   # St. Louis -> Los Angeles Rams
)


def canonical_nfl_team_code(raw_code: str) -> str:
    """Resolve a historical NFL team code to its current code.

    Only resolves the three confirmed relocations above -- any other code is
    returned unchanged (fails closed: an unrecognized code is left as-is
    rather than guessed at, so it surfaces as a distinct team_id instead of
    being silently merged with the wrong franchise).
    """
    code = raw_code.strip().upper()
    for src, dst, _year in NFL_RELOCATIONS:
        if code == src:
            return dst
    return code


def nfl_team_id(raw_code: str) -> str:
    return f"NFL-{canonical_nfl_team_code(raw_code)}"


def ncaaf_team_id(cfbd_team_id: int | str) -> str:
    """NCAAF teams are keyed by CFBD's own stable numeric team id (confirmed
    present as home_id/away_id in the ingested schedules) -- no invented
    alias table is needed the way NFL relocations require one.
    """
    return f"NCAAF-{int(cfbd_team_id)}"


def nfl_player_id(gsis_id: str) -> str:
    return f"NFL-{gsis_id.strip()}"


def ncaaf_player_id(athlete_id: int | str) -> str:
    return f"NCAAF-{int(athlete_id)}"


def build_canonical_game_id(
    league: str, season: int, week: object, home_team_id: str, away_team_id: str, commence_time: str,
) -> str:
    """Deterministic, league-qualified game id.

    The literal league prefix makes cross-league collision structurally
    impossible regardless of hash behavior; the hash makes it deterministic
    and collision-resistant within a league (24 hex chars = 96 bits).
    Source-native game ids (e.g. nflverse's "1999_01_MIN_ATL", CFBD's
    numeric game_id) are preserved separately in `source_native_game_id`,
    never overwritten by this id.
    """
    league_code = league.strip().upper()
    raw = "|".join(str(x) for x in (league_code, season, week, home_team_id, away_team_id, commence_time))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"{league_code}::{digest}"
