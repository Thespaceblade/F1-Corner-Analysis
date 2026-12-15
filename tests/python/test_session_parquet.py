import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("session_parquet", ROOT / "scripts" / "etl" / "session_parquet.py")
sp = importlib.util.module_from_spec(spec)
sys.modules["session_parquet"] = sp
spec.loader.exec_module(sp)

KEY = sp.SessionKey(2026, "abu-dhabi", "R")


def lap(driver, n, time=None):
    return {
        "driver": driver, "lapNumber": n, "stint": 1, "compound": "SOFT", "tyreLife": n,
        "lapTimeSeconds": time, "sessionTimeSeconds": None if time is None else 100.0 + n,
        "sectorTimesSeconds": [None, 30.1, 29.9], "isPersonalBest": False, "trackStatus": "1",
        "hasData": time is not None, "flags": [] if time else ["out-lap"], "isValid": time is not None,
    }


def corner(n, with_meta=True):
    row = {
        "detectedCornerIndex": n, "lapNumber": 2, "entrySpeed": 275.7, "apexSpeed": 264.8,
        "exitSpeed": 263.8, "cornerTime": 0.355, "brakingDistance": 24.0, "accelerationDistance": 2.0,
        "entryDistance": 258.0, "apexDistance": 282.0, "exitDistance": 284.0, "minSpeed": 263.8,
    }
    if with_meta:
        row.update({"cornerNumber": n, "cornerType": "fast"})
    return row


def payload():
    return {
        "meta": {
            "year": 2026, "round": "abu-dhabi", "session": "R", "generatedAt": "2026-12-14T20:30:59+00:00",
            "requestedDrivers": None, "status": "ok", "totalLapCount": 3, "validLapCount": 2, "outlierLapCount": 1,
            "event": {"name": "Abu Dhabi Grand Prix", "country": "United Arab Emirates", "officialName": "FORMULA 1 ABU DHABI GRAND PRIX 2026"},
            "availableDrivers": ["NOR", "VER"],
        },
        "drivers": {
            "VER": {"code": "VER", "team": "Red Bull Racing", "number": 3, "defaultCompound": None},
            "NOR": {"code": "NOR", "team": "McLaren", "number": 1, "defaultCompound": "SOFT"},
        },
        "laps": [lap("NOR", 1), lap("NOR", 2, 85.303), lap("VER", 2, 85.9)],
        # corners keyed in a different order from drivers, one row missing optional keys
        "corners": {"NOR": [corner(1), corner(2, with_meta=False)], "VER": [corner(1)]},
        "notes": ["OK (via OpenF1 + Jolpica)"],
        "raceResults": [
            {"position": 1, "driverCode": "NOR", "driverNumber": 1, "teamName": "McLaren", "gridPosition": 2,
             "status": "Finished", "points": 25.0, "classifiedPosition": "1", "time": 5400.1, "lapsCompleted": 58},
            {"position": 2, "driverCode": "VER", "driverNumber": 3, "teamName": "Red Bull Racing", "gridPosition": 1,
             "status": "Lapped", "points": 18.0, "classifiedPosition": "2", "time": None, "lapsCompleted": 57},
        ],
    }


def roundtrip(p, tmp_path, key=KEY):
    sp.write_session(tmp_path, key, p)
    return sp.tables_to_session(sp.read_session_tables(tmp_path, key), key)


def test_round_trip_is_lossless(tmp_path):
    original = payload()
    rebuilt = roundtrip(original, tmp_path)
    assert rebuilt == original
    # key order matters for diffs of exported JSON
    assert list(rebuilt) == list(original)
    assert list(rebuilt["drivers"]) == ["VER", "NOR"]
    assert list(rebuilt["corners"]) == ["NOR", "VER"]
    assert "cornerNumber" not in rebuilt["corners"]["NOR"][1]


def test_missing_key_and_empty_list_stay_different(tmp_path):
    with_empty = payload()
    with_empty["qualifyingResults"] = []
    with_empty["qualifyingBoundaries"] = {"q1Start": 0.0, "q1End": 1080.0, "q2Start": None, "q2End": None, "q3Start": None, "q3End": None}
    rebuilt = roundtrip(with_empty, tmp_path)
    assert rebuilt == with_empty

    other = sp.SessionKey(2026, "abu-dhabi", "Q")
    without = payload()
    without["meta"]["session"] = "Q"
    del without["raceResults"]
    rebuilt = roundtrip(without, tmp_path, other)
    assert "raceResults" not in rebuilt and "qualifyingResults" not in rebuilt


def test_unknown_keys_fail_loudly(tmp_path):
    p = payload()
    p["laps"][0]["newField"] = 1
    with pytest.raises(sp.SchemaError, match="newField"):
        sp.write_session(tmp_path, KEY, p)
    p = payload()
    p["telemetry"] = {}
    with pytest.raises(sp.SchemaError, match="telemetry"):
        sp.write_session(tmp_path, KEY, p)


def test_meta_must_match_folder(tmp_path):
    with pytest.raises(sp.SchemaError, match="does not match"):
        sp.write_session(tmp_path, sp.SessionKey(2025, "abu-dhabi", "R"), payload())


def test_rewrite_is_byte_stable_and_reports_changes(tmp_path):
    first = sp.write_session(tmp_path, KEY, payload())
    assert len(first) == len(sp.TABLES)
    assert sp.write_session(tmp_path, KEY, payload()) == []
    changed = copy.deepcopy(payload())
    changed["laps"][1]["lapTimeSeconds"] = 85.0
    assert sp.write_session(tmp_path, KEY, changed) == [f"laps/{KEY.partition()}/data.parquet"]


def test_build_export_cli(tmp_path):
    src = tmp_path / "sessions" / "2026" / "abu-dhabi" / "R"
    src.mkdir(parents=True)
    (src / "session.json").write_text(json.dumps(payload(), indent=2))
    out = tmp_path / "parquet"
    changed = tmp_path / "changed.txt"
    assert sp.main(["build", "--sessions", str(tmp_path / "sessions"), "--out", str(out), "--changed-list", str(changed)]) == 0
    assert "manifest.json" in changed.read_text().split()
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["sessions"][0]["year"] == 2026 and set(manifest["sessions"][0]["files"]) == set(sp.TABLES)

    assert sp.main(["export", "--parquet", str(out), "--out", str(tmp_path / "exported")]) == 0
    exported = json.loads((tmp_path / "exported" / "2026" / "abu-dhabi" / "R" / "session.json").read_text())
    assert exported == payload()
    assert sp.main(["check", "--sessions", str(tmp_path / "sessions"), "--parquet", str(out)]) == 0


def test_duckdb_reads_hive_partitions(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    sp.write_session(tmp_path, KEY, payload())
    rows = duckdb.sql(
        f"select year, round, session, driver, count(*) from read_parquet('{tmp_path}/corners/*/*/*/data.parquet', hive_partitioning=true) group by all order by driver"
    ).fetchall()
    assert rows == [(2026, "abu-dhabi", "R", "NOR", 2), (2026, "abu-dhabi", "R", "VER", 1)]
