from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LeagueDefinition:
    code: str
    sport: str
    odds_api_key: str
    sportsdataio_code: str
    active: bool = True


_LEAGUES = {
    league.code: league
    for league in (
        LeagueDefinition("MLB", "baseball", "baseball_mlb", "MLB"),
        LeagueDefinition("WNBA", "basketball", "basketball_wnba", "WNBA"),
        LeagueDefinition("NBA", "basketball", "basketball_nba", "NBA"),
        LeagueDefinition("NFL", "football", "americanfootball_nfl", "NFL"),
        LeagueDefinition("NCAAF", "football", "americanfootball_ncaaf", "CFB"),
        LeagueDefinition("NCAAMB", "basketball", "basketball_ncaab", "CBB"),
        LeagueDefinition("NHL", "ice_hockey", "icehockey_nhl", "NHL"),
    )
}


def get_league(code: str) -> LeagueDefinition:
    normalized = code.strip().upper()
    try:
        return _LEAGUES[normalized]
    except KeyError as exc:
        raise ValueError(f"Unsupported league: {code}") from exc


def list_leagues(*, active_only: bool = True) -> tuple[LeagueDefinition, ...]:
    leagues = _LEAGUES.values()
    if active_only:
        leagues = (league for league in leagues if league.active)
    return tuple(leagues)
