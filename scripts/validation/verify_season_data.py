#!/usr/bin/env python3
"""
Cross-check the site's data against an independent source (the Jolpica F1 API,
the maintained successor of Ergast).

Checks, per season:
  calendar   round list, names and completed/upcoming status
  coverage   every completed weekend has Q and R (plus SQ and S on sprint weekends)
  results    race and sprint finishing order, grid, points, laps, status per driver
  quali      qualifying order per driver, and that the session has lap times
  standings  driver and constructor totals rebuilt from the session files
  stats      the deployed season cache (points, wins, podiums, poles, positions,
             champion) plus sanity checks for impossible values

Writes reports/data-verification.md and reports/data-verification.json and exits
non-zero when anything is wrong.

Jolpica keeps correcting grid slots and statuses of old races. With --fetched (the
backfill's --summary-json file) such a difference is a warning for a session that
this run did not fetch, so it cannot block new data. Finishing order, points, laps
and standings are errors for every session.

  python scripts/validation/verify_season_data.py --years 2024 2025 2026
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "public" / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
CACHE_DIR = ROOT / "cache" / "jolpica"
API = "https://api.jolpi.ca/ergast/f1"

# Jolpica constructorId -> the site's team id, per season.
TEAM_IDS: dict[int, dict[str, str]] = {
    2024: {"rb": "visa-rb", "sauber": "stake"},
    2025: {"rb": "visa-rb", "sauber": "stake"},
    2026: {"rb": "racing-bulls", "sauber": "audi", "audi": "audi"},
}


def team_id(year: int, constructor_id: str) -> str:
    return TEAM_IDS.get(year, {}).get(constructor_id, constructor_id.replace("_", "-"))


# --------------------------------------------------------------------------- API


def _get(url: str, fresh: bool) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = CACHE_DIR / (url.replace(API + "/", "").replace("/", "_").replace("?", "_").replace("&", "_") + ".json")
    if key.exists() and not fresh:
        return json.loads(key.read_text())
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-corner-analysis-verifier"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read())
            key.write_text(json.dumps(data))
            time.sleep(0.3)  # stay well under the 4 req/s burst limit
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            raise
        except urllib.error.URLError:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Could not fetch {url}")


def _paged_races(year: int, kind: str, fresh: bool) -> dict[int, dict]:
    """Return {round: race} with every Results/SprintResults/QualifyingResults row."""
    list_key = {"results": "Results", "sprint": "SprintResults", "qualifying": "QualifyingResults"}[kind]
    races: dict[int, dict] = {}
    offset, limit = 0, 100
    while True:
        data = _get(f"{API}/{year}/{kind}.json?limit={limit}&offset={offset}", fresh)["MRData"]
        for race in data["RaceTable"]["Races"]:
            rnd = int(race["round"])
            if rnd in races:
                races[rnd][list_key].extend(race.get(list_key, []))
            else:
                races[rnd] = race
        offset += limit
        if offset >= int(data["total"]):
            break
    return races


def load_reference(year: int, fresh: bool) -> dict:
    schedule = _get(f"{API}/{year}/races.json?limit=100", fresh)["MRData"]["RaceTable"]["Races"]
    drivers = _get(f"{API}/{year}/driverstandings.json", fresh)["MRData"]["StandingsTable"]["StandingsLists"]
    constructors = _get(f"{API}/{year}/constructorstandings.json", fresh)["MRData"]["StandingsTable"]["StandingsLists"]
    return {
        "schedule": schedule,
        "results": _paged_races(year, "results", fresh),
        "sprint": _paged_races(year, "sprint", fresh),
        "qualifying": _paged_races(year, "qualifying", fresh),
        "driverStandings": drivers[0]["DriverStandings"] if drivers else [],
        "constructorStandings": constructors[0]["ConstructorStandings"] if constructors else [],
        "standingsRound": int(drivers[0]["round"]) if drivers else 0,
    }


# ------------------------------------------------------------------- local data


def load_session(year: int, slug: str, code: str) -> dict | None:
    path = SESSIONS_DIR / str(year) / slug / code / "session.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"_corrupt": True}


def status_class(status: str | None) -> str:
    s = (status or "").lower()
    if "disqualified" in s:
        return "dsq"
    if s.startswith("finished") or s.startswith("+") or "lap" in s:
        return "classified"
    if "not classified" in s:
        return "dnf"
    if "did not start" in s or "withdrew" in s or s in ("dns", "did not qualify"):
        return "dns"
    return "dnf"


def num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------------ checks


class Report:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, year: int, check: str, severity: str, where: str, detail: str) -> None:
        self.items.append({"year": year, "check": check, "severity": severity, "where": where, "detail": detail})

    def count(self, year: int | None = None, severity: str = "error") -> int:
        return sum(1 for i in self.items if i["severity"] == severity and (year is None or i["year"] == year))


def check_calendar(year: int, ref: dict, report: Report, now: datetime) -> list[dict]:
    path = DATA_DIR / f"calendar{year}.json"
    if not path.exists():
        report.add(year, "calendar", "error", f"calendar{year}.json", "file missing")
        return []
    local = json.loads(path.read_text()).get("rounds", [])
    by_round = {r["round"]: r for r in local}
    for race in ref["schedule"]:
        rnd = int(race["round"])
        entry = by_round.pop(rnd, None)
        if entry is None:
            report.add(year, "calendar", "error", f"round {rnd}", f"{race['raceName']} missing from calendar")
            continue
        if entry.get("name") != race["raceName"]:
            # FastF1 and Jolpica sometimes name the same event differently
            # ("São Paulo" vs "Brazilian"). Only an error if the venue differs too.
            locality = race["Circuit"]["Location"]["locality"].lower()
            country = race["Circuit"]["Location"]["country"].lower()
            here = f"{entry.get('location', '')} {entry.get('country', '')}".lower()
            same_venue = any(tok and tok in here for tok in (locality, country)) or any(
                tok and tok in f"{locality} {country}" for tok in here.split()
            )
            report.add(year, "calendar", "warning" if same_venue else "error", f"round {rnd}",
                       f"name {entry.get('name')!r}, Jolpica calls it {race['raceName']!r}")
        race_day = datetime.fromisoformat(race["date"] + "T" + race.get("time", "23:59:59Z").replace("Z", "+00:00"))
        expected_status = "completed" if race_day < now else "upcoming"
        if entry.get("status") != expected_status:
            report.add(year, "calendar", "error", f"round {rnd} {entry.get('id')}", f"status {entry.get('status')!r}, expected {expected_status!r}")
        locality = race["Circuit"]["Location"]["locality"]
        if entry.get("location") and locality.lower() not in entry["location"].lower() and entry["location"].lower() not in locality.lower():
            report.add(year, "calendar", "warning", f"round {rnd} {entry.get('id')}", f"location {entry.get('location')!r}, Jolpica says {locality!r}")
    for rnd, entry in by_round.items():
        report.add(year, "calendar", "error", f"round {rnd} {entry.get('id')}", "in calendar but not in the official schedule")
    return local


def compare_results(year: int, label: str, local: list[dict], remote: list[dict], report: Report, check: str,
                    fetched: bool = True) -> dict[str, float]:
    local_by_code = {r.get("driverCode"): r for r in local}
    points: dict[str, float] = {}
    for row in remote:
        code = row["Driver"].get("code") or row["Driver"]["familyName"][:3].upper()
        exp_points = float(row["points"])
        points[code] = exp_points
        mine = local_by_code.pop(code, None)
        if mine is None:
            report.add(year, check, "error", label, f"{code} missing from local results")
            continue
        problems = []
        corrections = []  # details Jolpica revises long after a race
        if int(row["position"]) != (mine.get("position") or 0):
            problems.append(f"position {mine.get('position')} vs {row['position']}")
        if num(mine.get("points")) != exp_points:
            problems.append(f"points {mine.get('points')} vs {row['points']}")
        if row.get("grid") is not None and int(row["grid"]) != int(mine.get("gridPosition") or 0):
            grid = f"grid {mine.get('gridPosition')} vs {row['grid']}"
            # 0 is a pit lane start. Jolpica sometimes rewrites it later as last
            # place (Ocon, Mexico 2024), which says the same thing.
            if mine.get("gridPosition") == 0 and int(row["grid"]) >= len(remote):
                report.add(year, check, "warning", f"{label} {code}", f"{grid} (pit lane start)")
            else:
                corrections.append(grid)
        if row.get("laps") is not None and mine.get("lapsCompleted") is not None and int(row["laps"]) != int(mine["lapsCompleted"]):
            problems.append(f"laps {mine.get('lapsCompleted')} vs {row['laps']}")
        if status_class(mine.get("status")) != status_class(row.get("status")):
            corrections.append(f"status {mine.get('status')!r} vs {row.get('status')!r}")
        if fetched:
            problems += corrections
        elif corrections:
            report.add(year, check, "warning", f"{label} {code}", "; ".join(corrections) + " (changed by Jolpica since our fetch)")
        if problems:
            report.add(year, check, "error", f"{label} {code}", "; ".join(problems))
    for code in local_by_code:
        report.add(year, check, "error", f"{label} {code}", "in local results but not in the official classification")
    return points


def load_fetched(path: Path) -> set[tuple[int, int, str]]:
    """(year, round, session) of every session in a backfill --summary-json file."""
    return {(i["year"], i["round"], i["session"]) for i in json.loads(path.read_text()).get("fetched", [])}


def check_sessions(year: int, calendar: list[dict], ref: dict, report: Report,
                   fetched: set[tuple[int, int, str]] | None = None) -> dict:
    """``fetched`` limits strict grid and status checks to those sessions; None means all."""
    driver_points: dict[str, float] = defaultdict(float)
    team_points: dict[str, float] = defaultdict(float)
    completed = 0
    for entry in calendar:
        rnd, slug = entry["round"], entry["id"]
        if entry.get("status") != "completed":
            continue
        race_ref = ref["results"].get(rnd)
        sprint_ref = ref["sprint"].get(rnd)
        quali_ref = ref["qualifying"].get(rnd)
        if race_ref is None:
            report.add(year, "coverage", "warning", f"R{rnd} {slug}", "no official results published yet")
            continue
        completed += 1
        wanted = ["Q", "R"] + (["SQ", "S"] if sprint_ref or entry.get("sprint") else [])
        for code in wanted:
            payload = load_session(year, slug, code)
            where = f"R{rnd} {slug} {code}"
            if payload is None:
                report.add(year, "coverage", "error", where, "session file missing")
                continue
            if payload.get("_corrupt"):
                report.add(year, "coverage", "error", where, "session file is not valid JSON")
                continue
            meta = payload.get("meta") or {}
            if meta.get("status") not in (None, "ok"):
                report.add(year, "coverage", "error", where, f"meta.status = {meta.get('status')!r}")
            ev_name = ((meta.get("event") or {}).get("name") or "")
            if ev_name and ev_name != entry.get("name"):
                # The app refuses sessions whose event doesn't match the calendar round.
                report.add(year, "coverage", "error", where, f"file is for {ev_name!r}, calendar says {entry.get('name')!r}")
            if not payload.get("laps"):
                report.add(year, "coverage", "warning", where, "no lap data")

            is_fetched = fetched is None or (year, rnd, code) in fetched
            if code == "R":
                compare_results(year, f"R{rnd} {slug} race", payload.get("raceResults") or [], race_ref["Results"], report, "results", is_fetched)
            elif code == "S" and sprint_ref:
                compare_results(year, f"R{rnd} {slug} sprint", payload.get("raceResults") or [], sprint_ref["SprintResults"], report, "results", is_fetched)
            elif code == "Q" and quali_ref:
                rows = payload.get("qualifyingResults") or []
                mine = {r.get("driverCode"): r.get("position") for r in rows}
                if not mine:
                    report.add(year, "quali", "warning", where, "no qualifyingResults in file")
                elif not any(r.get(q) for r in rows for q in ("q1Time", "q2Time", "q3Time")):
                    report.add(year, "quali", "warning", where, "no qualifying times for any driver")
                for row in quali_ref["QualifyingResults"]:
                    code3 = row["Driver"].get("code")
                    if code3 in mine and mine[code3] != int(row["position"]):
                        report.add(year, "quali", "error", f"{where} {code3}", f"position {mine[code3]} vs {row['position']}")
                    elif mine and code3 not in mine:
                        report.add(year, "quali", "error", f"{where} {code3}", "missing from local qualifying")

        # Standings rebuilt from local files.
        for code in ("R", "S"):
            payload = load_session(year, slug, code) or {}
            ref_rows = (race_ref["Results"] if code == "R" else (sprint_ref or {}).get("SprintResults", []))
            team_by_code = {r["Driver"].get("code"): team_id(year, r["Constructor"]["constructorId"]) for r in ref_rows}
            for row in payload.get("raceResults") or []:
                pts = num(row.get("points")) or 0.0
                driver_points[row.get("driverCode")] += pts
                team_points[team_by_code.get(row.get("driverCode"), row.get("teamName") or "?")] += pts
    return {"drivers": driver_points, "teams": team_points, "completed": completed}


def check_standings(year: int, ref: dict, rebuilt: dict, report: Report) -> None:
    if rebuilt["completed"] < ref["standingsRound"]:
        report.add(year, "standings", "warning", "season", f"only {rebuilt['completed']} of {ref['standingsRound']} rounds on disk, standings compared anyway")
    for row in ref["driverStandings"]:
        code = row["Driver"].get("code")
        exp = float(row["points"])
        got = rebuilt["drivers"].get(code, 0.0)
        if abs(got - exp) > 0.01:
            report.add(year, "standings", "error", f"driver {code}", f"rebuilt {got:g} pts vs official {exp:g} (P{row['position']})")
    for row in ref["constructorStandings"]:
        tid = team_id(year, row["Constructor"]["constructorId"])
        exp = float(row["points"])
        got = rebuilt["teams"].get(tid, 0.0)
        if abs(got - exp) > 0.01:
            report.add(year, "standings", "error", f"team {tid}", f"rebuilt {got:g} pts vs official {exp:g} (P{row['position']})")


def check_season_cache(year: int, ref: dict, report: Report, now: datetime) -> None:
    path = DATA_DIR / "season-cache" / f"{year}.json"
    if not path.exists():
        report.add(year, "stats", "error", f"season-cache/{year}.json", "file missing (run npm run build:data-caches with the app running)")
        return
    cache = json.loads(path.read_text())
    races = ref["results"]
    wins: dict[str, int] = defaultdict(int)
    podiums: dict[str, int] = defaultdict(int)
    poles: dict[str, int] = defaultdict(int)
    starts: dict[str, int] = defaultdict(int)
    for race in races.values():
        for row in race["Results"]:
            code = row["Driver"].get("code")
            pos = int(row["position"])
            if pos == 1:
                wins[code] += 1
            if pos <= 3:
                podiums[code] += 1
            # A driver who did not start is not a start (same rule as lib/raceStatus.ts).
            if status_class(row.get("status")) != "dns":
                starts[code] += 1
    for race in ref["qualifying"].values():
        for row in race["QualifyingResults"]:
            if int(row["position"]) == 1:
                poles[row["Driver"].get("code")] += 1

    if cache.get("completedRaces") != len(races):
        report.add(year, "stats", "error", "season", f"completedRaces {cache.get('completedRaces')} vs {len(races)} official")
    if cache.get("totalRaces") != len(ref["schedule"]):
        report.add(year, "stats", "error", "season", f"totalRaces {cache.get('totalRaces')} vs {len(ref['schedule'])} official")

    season_over = len(races) == len(ref["schedule"]) and len(races) > 0
    if bool(cache.get("isSeasonComplete")) != season_over:
        report.add(year, "stats", "error", "season", f"isSeasonComplete {cache.get('isSeasonComplete')} vs {season_over}")
    if season_over and ref["driverStandings"]:
        exp_driver = ref["driverStandings"][0]["Driver"].get("code")
        got = (cache.get("champion") or {}).get("driver")
        if got != exp_driver:
            report.add(year, "stats", "error", "champion", f"driver champion {got!r} vs {exp_driver!r}")
        exp_team = team_id(year, ref["constructorStandings"][0]["Constructor"]["constructorId"])
        got_team = (cache.get("champion") or {}).get("constructor")
        if got_team != exp_team:
            report.add(year, "stats", "error", "champion", f"constructor champion {got_team!r} vs {exp_team!r}")

    cache_drivers = cache.get("drivers") or {}
    for row in ref["driverStandings"]:
        code = row["Driver"].get("code")
        mine = cache_drivers.get(code)
        if mine is None:
            report.add(year, "stats", "error", f"driver {code}", "missing from season cache")
            continue
        problems = []
        if abs(float(mine.get("totalPoints", 0)) - float(row["points"])) > 0.01:
            problems.append(f"points {mine.get('totalPoints')} vs {row['points']}")
        for field, expected in (("raceWins", wins[code]), ("podiums", podiums[code]), ("polePositions", poles[code]), ("raceStarts", starts[code])):
            if field in mine and mine[field] != expected:
                problems.append(f"{field} {mine[field]} vs {expected}")
        if "championshipPosition" in mine and mine["championshipPosition"] != int(row["position"]):
            problems.append(f"championshipPosition {mine['championshipPosition']} vs {row['position']}")
        if problems:
            report.add(year, "stats", "error", f"driver {code}", "; ".join(problems))
        for field in ("averageQualifyingPosition", "averageFinishPosition", "bestQualifyingPosition",
                      "worstQualifyingPosition", "bestFinish", "worstFinish"):
            value = mine.get(field)
            if isinstance(value, (int, float)) and (value > 30 or value < 0):
                report.add(year, "stats", "error", f"driver {code}", f"{field} = {value} is impossible (placeholder value leaking into stats)")

    cache_teams = cache.get("teams") or {}
    for row in ref["constructorStandings"]:
        tid = team_id(year, row["Constructor"]["constructorId"])
        mine = cache_teams.get(tid)
        if mine is None:
            report.add(year, "stats", "error", f"team {tid}", "missing from season cache")
            continue
        problems = []
        if abs(float(mine.get("totalPoints", 0)) - float(row["points"])) > 0.01:
            problems.append(f"points {mine.get('totalPoints')} vs {row['points']}")
        if "constructorPosition" in mine and mine["constructorPosition"] != int(row["position"]):
            problems.append(f"constructorPosition {mine['constructorPosition']} vs {row['position']}")
        if problems:
            report.add(year, "stats", "error", f"team {tid}", "; ".join(problems))


# -------------------------------------------------------------------------- main


def render_markdown(report: Report, years: list[int], now: datetime) -> str:
    lines = ["# Data verification", "", f"Run at {now:%Y-%m-%d %H:%M} UTC against the Jolpica F1 API.", ""]
    lines += ["| Season | Errors | Warnings |", "|---|---|---|"]
    for y in years:
        lines.append(f"| {y} | {report.count(y)} | {report.count(y, 'warning')} |")
    for y in years:
        rows = [i for i in report.items if i["year"] == y]
        lines += ["", f"## {y}", ""]
        if not rows:
            lines.append("Everything matches.")
            continue
        for check in ("calendar", "coverage", "results", "quali", "standings", "stats"):
            subset = [i for i in rows if i["check"] == check]
            if not subset:
                continue
            lines += [f"### {check}", "", "| Severity | Where | Detail |", "|---|---|---|"]
            for i in subset:
                lines.append(f"| {i['severity']} | {i['where']} | {i['detail']} |")
            lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--years", type=int, nargs="+", default=[2024, 2025, 2026])
    parser.add_argument("--fresh", action="store_true", help="Ignore the local Jolpica cache.")
    parser.add_argument("--out", type=Path, default=ROOT / "reports")
    parser.add_argument("--skip-cache-check", action="store_true", help="Skip the season-cache stats check.")
    parser.add_argument("--fetched", type=Path, help="The backfill's --summary-json file; see above.")
    args = parser.parse_args(argv)
    fetched = load_fetched(args.fetched) if args.fetched else None

    now = datetime.now(timezone.utc)
    report = Report()
    for year in args.years:
        print(f"Checking {year}...", flush=True)
        ref = load_reference(year, args.fresh)
        calendar = check_calendar(year, ref, report, now)
        rebuilt = check_sessions(year, calendar, ref, report, fetched)
        check_standings(year, ref, rebuilt, report)
        if not args.skip_cache_check:
            check_season_cache(year, ref, report, now)
        print(f"  {report.count(year)} errors, {report.count(year, 'warning')} warnings")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "data-verification.md").write_text(render_markdown(report, args.years, now))
    (args.out / "data-verification.json").write_text(json.dumps(report.items, indent=2))
    print(f"Report: {args.out / 'data-verification.md'}")
    return 1 if report.count() else 0


if __name__ == "__main__":
    raise SystemExit(main())
