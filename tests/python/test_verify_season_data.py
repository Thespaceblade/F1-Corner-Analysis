"""verify_season_data.py: the checks that compare local session files with
Jolpica's official results. Runs against a temporary data folder."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from conftest import load_script

verify = load_script("verify_season_data", "scripts/validation/verify_season_data.py")

NOW = datetime(2024, 3, 20, tzinfo=timezone.utc)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(verify, "DATA_DIR", tmp_path)
    monkeypatch.setattr(verify, "SESSIONS_DIR", tmp_path / "sessions")
    return tmp_path


def write_session(data_dir, year, slug, code, payload):
    path = data_dir / "sessions" / str(year) / slug / code / "session.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload))


def official(code, position, points, grid=1, laps=57, status="Finished", constructor="red_bull"):
    return {"Driver": {"code": code, "familyName": code.title()}, "Constructor": {"constructorId": constructor},
            "position": str(position), "points": str(points), "grid": str(grid), "laps": str(laps), "status": status}


def local(code, position, points, grid=1, laps=57, status="Finished", team="red-bull"):
    return {"driverCode": code, "position": position, "points": points, "gridPosition": grid,
            "lapsCompleted": laps, "status": status, "teamName": team}


def schedule_race(rnd, name, locality, country, date):
    return {"round": str(rnd), "raceName": name, "date": date, "time": "15:00:00Z",
            "Circuit": {"Location": {"locality": locality, "country": country}}}


# ---------------------------------------------------------------- small helpers


def test_team_id_maps_renamed_teams_per_season():
    assert verify.team_id(2024, "rb") == "visa-rb"
    assert verify.team_id(2026, "rb") == "racing-bulls"
    assert verify.team_id(2026, "sauber") == "audi"
    assert verify.team_id(2024, "aston_martin") == "aston-martin"
    assert verify.team_id(1999, "red_bull") == "red-bull"


@pytest.mark.parametrize(
    ("status", "cls"),
    [("Finished", "classified"), ("+1 Lap", "classified"), ("Lapped", "classified"),
     ("Disqualified", "dsq"), ("Did not start", "dns"), ("Withdrew", "dns"),
     ("Not classified", "dnf"), ("Engine", "dnf"), (None, "dnf")],
)
def test_status_class(status, cls):
    assert verify.status_class(status) == cls


def test_num():
    assert verify.num("25") == 25.0
    assert verify.num(None) is None
    assert verify.num("x") is None


def test_report_counts_by_year_and_severity():
    report = verify.Report()
    report.add(2024, "c", "error", "w", "d")
    report.add(2024, "c", "warning", "w", "d")
    report.add(2025, "c", "error", "w", "d")
    assert report.count() == 2
    assert report.count(2024) == 1
    assert report.count(2024, "warning") == 1


# ------------------------------------------------------------- compare_results


def test_compare_results_matching_rows_are_clean():
    report = verify.Report()
    points = verify.compare_results(2024, "R1", [local("VER", 1, 25)], [official("VER", 1, 25)], report, "results")
    assert points == {"VER": 25.0}
    assert report.items == []


def test_compare_results_flags_every_kind_of_mismatch():
    report = verify.Report()
    mine = [local("VER", 2, 18, grid=3, laps=56, status="Engine"), local("XXX", 20, 0)]
    remote = [official("VER", 1, 25), official("HAM", 2, 18)]
    verify.compare_results(2024, "R1", mine, remote, report, "results")
    by_where = {i["where"]: i["detail"] for i in report.items}
    detail = by_where["R1 VER"]
    for part in ("position 2 vs 1", "points 18 vs 25", "grid 3 vs 1", "laps 56 vs 57", "status 'Engine' vs 'Finished'"):
        assert part in detail
    assert by_where["R1"] == "HAM missing from local results"
    assert "not in the official classification" in by_where["R1 XXX"]
    assert report.count() == 3


def test_pit_lane_start_listed_as_last_place_is_only_a_warning():
    def severities(stored, listed):
        report = verify.Report()
        mine = [local("VER", 1, 25), local("OCO", 2, 18, grid=stored)]
        remote = [official("VER", 1, 25), official("OCO", 2, 18, grid=listed)]
        verify.compare_results(2024, "R20", mine, remote, report, "results")
        return [i["severity"] for i in report.items]

    assert severities(0, 2) == ["warning"]
    assert severities(0, 1) == ["error"]
    assert severities(None, 2) == ["error"]


def test_later_corrections_only_warn_for_sessions_this_run_did_not_fetch():
    def items(fetched, **mine):
        report = verify.Report()
        remote = [official("VER", 1, 25), official("BOR", 2, 18, grid=1)]
        rows = [local("VER", 1, 25), {**local("BOR", 2, 18), **mine}]
        verify.compare_results(2026, "R6", rows, remote, report, "results", fetched)
        return [(i["severity"], i["detail"].split(" ")[0]) for i in report.items]

    correction = {"gridPosition": 16, "status": "Retired"}
    assert items(True, **correction) == [("error", "grid")]
    assert items(False, **correction) == [("warning", "grid")]
    # Points and order are never waved through.
    assert items(False, points=15) == [("error", "points")]
    assert items(False, position=3, **correction) == [("warning", "grid"), ("error", "position")]


def test_load_fetched(tmp_path):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps({"fetched": [{"year": 2026, "round": 13, "session": "R", "slug": "italy"}]}))
    assert verify.load_fetched(path) == {(2026, 13, "R")}


def test_compare_results_falls_back_to_family_name_when_code_missing():
    report = verify.Report()
    remote = [{**official("VER", 1, 25), "Driver": {"familyName": "Verstappen"}}]
    points = verify.compare_results(2024, "R1", [local("VER", 1, 25)], remote, report, "results")
    assert points == {"VER": 25.0}
    assert report.items == []


# ---------------------------------------------------------------- check_calendar


def test_check_calendar(data_dir):
    (data_dir / "calendar2024.json").write_text(json.dumps({"rounds": [
        {"round": 1, "id": "bahrain", "name": "Bahrain Grand Prix", "location": "Sakhir", "status": "completed"},
        {"round": 2, "id": "saudi-arabia", "name": "Saudi GP", "location": "Jeddah", "status": "upcoming"},
        {"round": 9, "id": "ghost", "name": "Ghost Grand Prix", "status": "upcoming"},
    ]}))
    ref = {"schedule": [
        schedule_race(1, "Bahrain Grand Prix", "Sakhir", "Bahrain", "2024-03-02"),
        schedule_race(2, "Saudi Arabian Grand Prix", "Jeddah", "Saudi Arabia", "2024-03-09"),
        schedule_race(3, "Australian Grand Prix", "Melbourne", "Australia", "2024-03-24"),
    ]}
    report = verify.Report()
    rounds = verify.check_calendar(2024, ref, report, NOW)
    assert len(rounds) == 3
    found = {(i["severity"], i["where"], i["detail"]) for i in report.items}
    # Same venue, different name: only a warning.
    assert ("warning", "round 2", "name 'Saudi GP', Jolpica calls it 'Saudi Arabian Grand Prix'") in found
    assert ("error", "round 2 saudi-arabia", "status 'upcoming', expected 'completed'") in found
    assert ("error", "round 3", "Australian Grand Prix missing from calendar") in found
    assert ("error", "round 9 ghost", "in calendar but not in the official schedule") in found
    assert report.count() == 3


def test_check_calendar_missing_file(data_dir):
    report = verify.Report()
    assert verify.check_calendar(2030, {"schedule": []}, report, NOW) == []
    assert report.items[0]["detail"] == "file missing"


# ---------------------------------------------------------------- check_sessions


def test_check_sessions_and_standings(data_dir):
    calendar = [
        {"round": 1, "id": "bahrain", "name": "Bahrain Grand Prix", "status": "completed"},
        {"round": 2, "id": "saudi-arabia", "name": "Saudi Arabian Grand Prix", "status": "completed"},
        {"round": 3, "id": "australia", "name": "Australian Grand Prix", "status": "upcoming"},
    ]
    ref = {
        "results": {1: {"Results": [official("VER", 1, 25), official("NOR", 2, 18, constructor="mclaren")]},
                    2: {"Results": [official("VER", 1, 25)]}},
        "sprint": {},
        "qualifying": {1: {"QualifyingResults": [official("VER", 1, 0), official("NOR", 2, 0)]}},
        "driverStandings": [{"Driver": {"code": "VER"}, "points": "50", "position": "1"},
                            {"Driver": {"code": "NOR"}, "points": "18", "position": "2"}],
        "constructorStandings": [{"Constructor": {"constructorId": "red_bull"}, "points": "50", "position": "1"},
                                 {"Constructor": {"constructorId": "mclaren"}, "points": "20", "position": "2"}],
        "standingsRound": 2,
    }
    ok_meta = {"status": "ok", "event": {"name": "Bahrain Grand Prix"}}
    write_session(data_dir, 2024, "bahrain", "R", {"meta": ok_meta, "laps": [1],
                                                    "raceResults": [local("VER", 1, 25), local("NOR", 2, 18, team="mclaren")]})
    write_session(data_dir, 2024, "bahrain", "Q", {"meta": ok_meta, "laps": [1],
                                                    "qualifyingResults": [{"driverCode": "VER", "position": 2},
                                                                          {"driverCode": "NOR", "position": 1}]})
    # Round 2 race file is for the wrong event, and its qualifying file is broken.
    write_session(data_dir, 2024, "saudi-arabia", "R", {"meta": {"event": {"name": "Bahrain Grand Prix"}},
                                                         "raceResults": [local("VER", 1, 25)]})
    write_session(data_dir, 2024, "saudi-arabia", "Q", "{not json")

    report = verify.Report()
    rebuilt = verify.check_sessions(2024, calendar, ref, report)
    assert rebuilt["completed"] == 2
    assert rebuilt["drivers"] == {"VER": 50.0, "NOR": 18.0}
    assert rebuilt["teams"] == {"red-bull": 50.0, "mclaren": 18.0}

    errors = {(i["where"], i["detail"]) for i in report.items if i["severity"] == "error"}
    assert ("R1 bahrain Q VER", "position 2 vs 1") in errors
    assert ("R2 saudi-arabia R", "file is for 'Bahrain Grand Prix', calendar says 'Saudi Arabian Grand Prix'") in errors
    assert ("R2 saudi-arabia Q", "session file is not valid JSON") in errors
    warnings = {(i["where"], i["detail"]) for i in report.items if i["severity"] == "warning"}
    assert ("R2 saudi-arabia R", "no lap data") in warnings
    assert ("R1 bahrain Q", "no qualifying times for any driver") in warnings

    standings = verify.Report()
    verify.check_standings(2024, ref, rebuilt, standings)
    assert [(i["where"], i["detail"]) for i in standings.items] == [
        ("team mclaren", "rebuilt 18 pts vs official 20 (P2)"),
    ]


def test_check_sessions_missing_file_and_unpublished_results(data_dir):
    calendar = [{"round": 1, "id": "bahrain", "name": "Bahrain Grand Prix", "status": "completed", "sprint": True},
                {"round": 2, "id": "saudi-arabia", "name": "Saudi Arabian Grand Prix", "status": "completed"}]
    ref = {"results": {1: {"Results": []}}, "sprint": {}, "qualifying": {}}
    report = verify.Report()
    verify.check_sessions(2024, calendar, ref, report)
    missing = sorted(i["where"] for i in report.items if i["detail"] == "session file missing")
    assert missing == ["R1 bahrain Q", "R1 bahrain R", "R1 bahrain S", "R1 bahrain SQ"]
    assert ("warning", "R2 saudi-arabia", "no official results published yet") in {
        (i["severity"], i["where"], i["detail"]) for i in report.items
    }


def test_render_markdown_summarises_by_year():
    report = verify.Report()
    report.add(2024, "results", "error", "R1 VER", "points 18 vs 25")
    report.add(2025, "calendar", "warning", "round 2", "name differs")
    text = verify.render_markdown(report, [2024, 2025], NOW)
    assert "| 2024 | 1 | 0 |" in text
    assert "| 2025 | 0 | 1 |" in text
    assert "| error | R1 VER | points 18 vs 25 |" in text


def test_season_cache_starts_leave_out_drivers_who_did_not_start(data_dir):
    ref = {
        "schedule": [{}, {}],
        "results": {1: {"Results": [official("VER", 1, 25), official("NOR", 2, 18, constructor="mclaren")]},
                    2: {"Results": [official("VER", 1, 25), official("NOR", 20, 0, status="Did not start", constructor="mclaren")]}},
        "qualifying": {},
        "driverStandings": [{"Driver": {"code": "VER"}, "points": "50", "position": "1"},
                            {"Driver": {"code": "NOR"}, "points": "18", "position": "2"}],
        "constructorStandings": [{"Constructor": {"constructorId": "red_bull"}, "points": "50", "position": "1"}],
    }
    cache = {"completedRaces": 2, "totalRaces": 2, "isSeasonComplete": True,
             "champion": {"driver": "VER", "constructor": "red-bull"},
             "drivers": {"VER": {"totalPoints": 50, "raceWins": 2, "podiums": 2, "polePositions": 0, "raceStarts": 2},
                         "NOR": {"totalPoints": 18, "raceWins": 0, "podiums": 1, "polePositions": 0, "raceStarts": 1}},
             "teams": {"red-bull": {"totalPoints": 50}}}
    (data_dir / "season-cache").mkdir()
    (data_dir / "season-cache" / "2024.json").write_text(json.dumps(cache))
    report = verify.Report()
    verify.check_season_cache(2024, ref, report, NOW)
    assert report.items == []
