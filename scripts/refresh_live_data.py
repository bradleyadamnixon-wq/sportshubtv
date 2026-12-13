#!/usr/bin/env python3
"""Refresh public dashboard data from football-data.org using a private Actions secret."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "live.json"
BASE_URL = "https://api.football-data.org/v4"
UK = ZoneInfo("Europe/London")
COMPETITIONS = [
    ("champions", "CL", "Champions League", True),
    ("premier", "PL", "Premier League", False),
    ("championship", "ELC", "Championship", False),
    ("portugal", "PPL", "Primeira Liga", False),
    ("netherlands", "DED", "Eredivisie", False),
    ("germany", "BL1", "Bundesliga", False),
    ("france", "FL1", "Ligue 1", False),
    ("italy", "SA", "Serie A", False),
    ("spain", "PD", "La Liga", False),
]
MIN_GAP_SECONDS = 6.2
_last_call = 0.0


def api_get(path: str, token: str, params: dict | None = None) -> dict:
    global _last_call
    wait = MIN_GAP_SECONDS - (time.monotonic() - _last_call)
    if _last_call and wait > 0:
        time.sleep(wait)
    url = BASE_URL + path
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={
        "X-Auth-Token": token,
        "User-Agent": "SportsHubTV/1.0 (personal football dashboard)",
        "Accept": "application/json",
    })
    try:
        with urlopen(request, timeout=25) as response:
            payload = json.load(response)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"football-data.org returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach football-data.org: {exc.reason}") from exc
    _last_call = time.monotonic()
    return payload


def short_code(team: dict) -> str:
    return (team.get("tla") or team.get("shortName") or team.get("name") or "???")[:3].upper()


def match_status(match: dict) -> str:
    status = match.get("status", "SCHEDULED")
    if status in {"IN_PLAY", "PAUSED"}:
        minute = match.get("minute")
        return f"LIVE {minute}′" if minute is not None else "LIVE"
    if status == "FINISHED":
        return "FT"
    if status in {"POSTPONED", "CANCELLED", "SUSPENDED", "AWARDED"}:
        return status.replace("_", " ")
    kickoff = match.get("utcDate")
    if kickoff:
        try:
            local_kickoff = datetime.fromisoformat(kickoff.replace("Z", "+00:00")).astimezone(UK)
            if local_kickoff.date() != datetime.now(UK).date():
                return local_kickoff.strftime("%a %d · KO %H:%M")
            return local_kickoff.strftime("KO %H:%M")
        except ValueError:
            pass
    return status.replace("_", " ")


def match_row(match: dict) -> list:
    home = match.get("homeTeam") or {}
    away = match.get("awayTeam") or {}
    score = match.get("score") or {}
    full_time = score.get("fullTime") or {}
    return [
        short_code(home), home.get("shortName") or home.get("name") or "Home",
        full_time.get("home"),
        short_code(away), away.get("shortName") or away.get("name") or "Away",
        full_time.get("away"),
        match_status(match),
        "FOOTBALL-DATA.ORG · DELAYED",
        home.get("crest") or "",
        away.get("crest") or "",
    ]


def recent_form_by_team(payload: dict) -> dict:
    results: dict[int, list[tuple[str, str]]] = {}
    for match in payload.get("matches", []):
        if match.get("status") != "FINISHED":
            continue
        competition = (match.get("competition") or {}).get("code")
        if competition not in {code for _, code, _, is_cup in COMPETITIONS if not is_cup}:
            continue
        home = match.get("homeTeam") or {}
        away = match.get("awayTeam") or {}
        home_id, away_id = home.get("id"), away.get("id")
        score = ((match.get("score") or {}).get("fullTime") or {})
        home_goals, away_goals = score.get("home"), score.get("away")
        if home_id is None or away_id is None or home_goals is None or away_goals is None:
            continue
        if home_goals > away_goals:
            home_result, away_result = "W", "L"
        elif home_goals < away_goals:
            home_result, away_result = "L", "W"
        else:
            home_result = away_result = "D"
        played = match.get("utcDate") or ""
        results.setdefault(home_id, []).append((played, home_result))
        results.setdefault(away_id, []).append((played, away_result))
    return {
        team_id: [result for _, result in sorted(matches)[-5:]]
        for team_id, matches in results.items()
    }


def table_rows(payload: dict, recent_forms: dict) -> list:
    standings = payload.get("standings") or []
    total = next((item for item in standings if item.get("type") == "TOTAL"), None)
    if total is None and standings:
        total = standings[0]
    if total is None:
        return []
    rows = []
    for item in total.get("table") or []:
        team = item.get("team") or {}
        form = (recent_forms.get(team.get("id")) or [])[-5:]
        form = [""] * (5 - len(form)) + form
        rows.append([
            team.get("shortName") or team.get("name") or "Club",
            item.get("playedGames", 0),
            item.get("points", 0),
            *form,
            team.get("crest") or "",
        ])
    return rows


def main() -> int:
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        print("FOOTBALL_DATA_TOKEN is not set; leaving the demo data file unchanged.")
        return 0

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        previous = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        previous = {"news": [], "leagues": {}}

    now = datetime.now(UK)
    day = now.date().isoformat()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    # Yesterday’s finished scores support the news panel when a league has no fresh headlines.
    # Keep the total inclusive request window at ten days for football-data.org.
    window_end = (now + timedelta(days=8)).date().isoformat()
    matches_payload = api_get("/matches", token, {"dateFrom": yesterday, "dateTo": window_end})
    competitions_payload = api_get("/competitions", token)
    competition_meta = {item.get("code"): item for item in competitions_payload.get("competitions", [])}
    matches_by_code: dict[str, list[tuple[object, dict]]] = {code: [] for _, code, _, _ in COMPETITIONS}
    for match in matches_payload.get("matches", []):
        code = (match.get("competition") or {}).get("code")
        kickoff = match.get("utcDate")
        if code not in matches_by_code or not kickoff:
            continue
        try:
            match_day = datetime.fromisoformat(kickoff.replace("Z", "+00:00")).astimezone(UK).date()
        except ValueError:
            continue
        matches_by_code[code].append((match_day, match))

    previous_day = now.date() - timedelta(days=1)
    recent_by_code: dict[str, list] = {code: [] for _, code, _, _ in COMPETITIONS}
    for code, matches in matches_by_code.items():
        yesterday_finished = [match for match_day, match in matches
                              if match_day == previous_day and match.get("status") == "FINISHED"]
        yesterday_finished.sort(key=lambda match: match.get("utcDate", ""), reverse=True)
        recent_by_code[code] = [match_row(match) for match in yesterday_finished]

    # Keep one matchday per competition so a full Championship round fits on TV.
    by_code: dict[str, list] = {code: [] for _, code, _, _ in COMPETITIONS}
    for code, matches in matches_by_code.items():
        today_matches = [match for match_day, match in matches if match_day == now.date()]
        if today_matches:
            selected_matches = today_matches
        else:
            future_days = sorted({match_day for match_day, _ in matches if match_day > now.date()})
            selected_matches = [match for match_day, match in matches if future_days and match_day == future_days[0]]
        by_code[code] = [match_row(match) for match in selected_matches]

    old_leagues = previous.get("leagues") or {}
    leagues: dict[str, dict] = {}
    for key, code, name, is_cup in COMPETITIONS:
        old = old_leagues.get(key) or {}
        competition = competition_meta.get(code) or {}
        entry = {
            "name": name,
            "emblem": competition.get("emblem") or old.get("emblem") or "",
            "scores": by_code.get(code, []),
            "recentResults": recent_by_code.get(code, []),
        }
        if is_cup:
            entry["table"] = []
        leagues[key] = entry

    # Refresh standings every three hours; fixture data refreshes on every run.
    last_table = previous.get("tablesUpdatedAt")
    try:
        last_table_dt = datetime.fromisoformat(last_table.replace("Z", "+00:00")) if last_table else None
    except (ValueError, AttributeError):
        last_table_dt = None
    refresh_tables = (not last_table_dt or datetime.now(timezone.utc) - last_table_dt >= timedelta(hours=3) or previous.get("formsSchemaVersion") != 2)
    if refresh_tables:
        # football-data.org limits each matches request to ten days; collect 45 days in safe chunks.
        form_start = now.date() - timedelta(days=44)
        form_matches: list[dict] = []
        while form_start <= now.date():
            form_end = min(form_start + timedelta(days=9), now.date())
            chunk = api_get("/matches", token, {
                "dateFrom": form_start.isoformat(),
                "dateTo": form_end.isoformat(),
            })
            form_matches.extend(chunk.get("matches", []))
            form_start = form_end + timedelta(days=1)
        recent_forms = recent_form_by_team({"matches": form_matches})
        for key, code, name, is_cup in COMPETITIONS:
            if is_cup:
                continue
            standings_payload = api_get(f"/competitions/{code}/standings", token)
            leagues[key]["table"] = table_rows(standings_payload, recent_forms)
        tables_updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    else:
        for key, code, name, is_cup in COMPETITIONS:
            if is_cup:
                continue
            leagues[key]["table"] = (old_leagues.get(key) or {}).get("table", [])
        tables_updated_at = last_table

    result = {
        "status": "live",
        "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "tablesUpdatedAt": tables_updated_at,
        "formsSchemaVersion": 2,
        "scoreSource": "football-data.org",
        "scoreDelay": "delayed",
        "logosEnabled": True,
        "logosSource": "Football-Data.org team and competition crests",
        "newsSource": previous.get("newsSource"),
        "news": previous.get("news", []),
        "leagues": leagues,
    }
    DATA_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total_fixtures = sum(len(rows) for rows in by_code.values())
    print(f"API returned {len(matches_payload.get('matches', []))} matches; {total_fixtures} matched the {len(COMPETITIONS)} dashboard competitions. Tables refreshed: {refresh_tables}.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"Live data refresh failed: {exc}", file=sys.stderr)
        sys.exit(1)
