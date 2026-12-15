#!/usr/bin/env python3
"""Write a small synthetic silver dataset so CI can run the dbt project.

CI has no access to Blob storage, so `dbt build` runs over this instead: two
2024 rounds (qualifying and race), four drivers in two teams, a two-stop race
with tyre wear, and a few corners. It goes through session_parquet.py, so the
files have exactly the production schema.

Usage: python tests/dbt/make_silver_fixture.py data/silver-fixture
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("session_parquet", ROOT / "scripts" / "etl" / "session_parquet.py")
sp = importlib.util.module_from_spec(spec)
sys.modules["session_parquet"] = sp
spec.loader.exec_module(sp)

DRIVERS = [("VER", "Red Bull Racing", 1), ("PER", "Red Bull Racing", 11), ("NOR", "McLaren", 4), ("PIA", "McLaren", 81)]
ROUNDS = [("bahrain", "Bahrain Grand Prix", "Bahrain"), ("saudi-arabia", "Saudi Arabian Grand Prix", "Saudi Arabia")]
RACE_POINTS = [25, 18, 15, 12]
RACE_LAPS = 20


def lap(driver, n, t, stint=1, compound="SOFT", life=None, flags=(), status="1"):
    return {
        "driver": driver, "lapNumber": n, "stint": stint, "compound": compound,
        "tyreLife": n if life is None else life, "lapTimeSeconds": t,
        "sessionTimeSeconds": None if t is None else 3600.0 + 90 * n,
        "sectorTimesSeconds": None if t is None else [t * 0.3, t * 0.4, t * 0.3],
        "isPersonalBest": False, "trackStatus": status, "hasData": t is not None,
        "flags": list(flags), "isValid": t is not None and not flags,
    }


def corners(rank):
    rows = []
    for lap_number in (2, 3):
        for c in (1, 2, 3):
            apex = 120.0 + 30 * c - 2 * rank
            rows.append({
                "detectedCornerIndex": c, "lapNumber": lap_number, "entrySpeed": apex + 80, "apexSpeed": apex,
                "exitSpeed": apex + 20, "cornerTime": 2.0 + 0.05 * rank, "brakingDistance": 90.0 - c,
                "accelerationDistance": 40.0, "entryDistance": 300.0 * c, "apexDistance": 300.0 * c + 40,
                "exitDistance": 300.0 * c + 80, "minSpeed": apex - 1, "cornerNumber": c, "cornerType": "medium",
            })
    return rows


def session(year, round_id, name, country, code, order):
    drivers = {d: {"code": d, "team": team, "number": num, "defaultCompound": "SOFT"} for d, team, num in DRIVERS}
    laps = []
    if code == "Q":
        for rank, d in enumerate(order):
            laps += [lap(d, 1, None, flags=["out-lap"]), lap(d, 2, 90.0 + 0.2 * rank), lap(d, 3, 90.1 + 0.2 * rank)]
    else:
        for rank, d in enumerate(order):
            for n in range(1, RACE_LAPS + 1):
                stint = 1 if n <= 10 else 2
                life = n if stint == 1 else n - 10
                compound = "MEDIUM" if stint == 1 else "HARD"
                t = 95.0 + 0.3 * rank + 0.08 * life - 0.055 * n
                flags = ["in-lap"] if n == 10 else ["out-lap"] if n == 11 else []
                laps.append(lap(d, n, round(t, 3), stint, compound, life, flags))
    payload = {
        "meta": {
            "year": year, "round": round_id, "session": code, "generatedAt": "2024-03-02T18:00:00+00:00",
            "requestedDrivers": None, "status": "ok", "totalLapCount": len(laps),
            "validLapCount": sum(1 for x in laps if x["isValid"]), "outlierLapCount": 0,
            "event": {"name": name, "country": country, "officialName": name.upper()},
            "availableDrivers": sorted(drivers),
        },
        "drivers": drivers,
        "laps": laps,
        "corners": {d: corners(rank) for rank, d in enumerate(order)},
        "notes": [],
    }
    numbers = {d: num for d, _, num in DRIVERS}
    teams = {d: team for d, team, _ in DRIVERS}
    if code == "Q":
        payload["qualifyingResults"] = [
            {"position": i + 1, "driverCode": d, "driverNumber": numbers[d], "teamName": teams[d],
             "q1Time": 91.0 + 0.2 * i, "q2Time": 90.5 + 0.2 * i, "q3Time": 90.0 + 0.2 * i}
            for i, d in enumerate(order)
        ]
    else:
        payload["raceResults"] = [
            {"position": i + 1, "driverCode": d, "driverNumber": numbers[d], "teamName": teams[d], "gridPosition": i + 1,
             "status": "Finished", "points": float(RACE_POINTS[i]), "classifiedPosition": str(i + 1),
             "time": 1900.0 + i, "lapsCompleted": RACE_LAPS}
            for i, d in enumerate(order)
        ]
    return payload


def main(out: Path) -> int:
    orders = [["VER", "NOR", "PER", "PIA"], ["NOR", "VER", "PIA", "PER"]]
    for (round_id, name, country), order in zip(ROUNDS, orders):
        for code in ("Q", "R"):
            sp.write_session(out, sp.SessionKey(2024, round_id, code), session(2024, round_id, name, country, code, order))
    sp.write_manifest(out)
    print(f"Wrote fixture silver dataset to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "data/silver-fixture")))
