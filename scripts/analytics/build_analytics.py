"""Build the analytics JSON the site reads from public/data/analytics/.

Usage (from the repo root):
    python -m scripts.analytics.build_analytics            # all seasons
    python -m scripts.analytics.build_analytics --years 2026
    F1_DATA_BACKEND=parquet F1_PARQUET_ROOT=data/silver python -m scripts.analytics.build_analytics

Outputs:
    corners-{year}.json   braking zone comparisons per qualifying session + driver profiles
    tyres.json            tyre wear curves and team degradation
    pace-model.json       qualifying pace model: walk-forward accuracy, predictions, feature importance
    manifest.json         when and from what it was built
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone

import pandas as pd

from . import braking_zones as bz
from . import pace_model as pm
from . import practice as pr
from . import tyre_deg as td
from .data_access import REPO_ROOT, get_store

OUT_DIR = REPO_ROOT / "public" / "data" / "analytics"


def _clean(obj):
    """Make values JSON safe: NaN to null, numpy scalars to Python, floats rounded."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):
        obj = obj.item()
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else round(obj, 4)
    return obj


def _write(name: str, payload) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(_clean(payload), separators=(",", ":")))
    print(f"  wrote {name} ({(OUT_DIR / name).stat().st_size / 1024:.0f} KB)")


def _records(df: pd.DataFrame, cols: list[str]) -> list[dict]:
    return df[cols].to_dict(orient="records") if not df.empty else []


def load_tracks() -> dict:
    """tracks.json, for the number of official turns at each venue."""
    return json.loads((REPO_ROOT / "public" / "data" / "tracks.json").read_text())


def turns_at(tracks: dict, round_id: str, year: int) -> int | None:
    """Official turns at the venue a round used that year (see venueByYear)."""
    venue = tracks.get("venueByYear", {}).get(round_id, {}).get(str(year), round_id)
    corners = tracks.get("tracks", {}).get(venue, {}).get("corners")
    return max(c["number"] for c in corners) if corners else None


def build_corners(store, years) -> dict[int, int]:
    counts = {}
    tracks = load_tracks()
    for year in years:
        sessions, frames = [], []
        for key in store.list_sessions(years=[year], sessions=["Q"]):
            corners = store.corners(key)
            if not bz.matches_official_turns(corners, turns_at(tracks, key.round, key.year)):
                print(f"  skipping {key.year} {key.round}: corners are not matched to official turns")
                continue
            zones = bz.session_zones(store.laps(key), corners)
            if zones.empty:
                continue
            zones = zones.assign(year=key.year, round=key.round)
            frames.append(zones)
            zone_meta = zones.groupby("zone").agg(
                distance=("zoneDistance", "first"), speedClass=("speedClass", "first"),
                fieldMinSpeed=("fieldMinSpeed", "first"), fieldBraking=("fieldBraking", "first"),
            ).reset_index()
            drivers = []
            for (driver, team, lap), g in zones.groupby(["driver", "team", "lapTimeSeconds"]):
                drivers.append({
                    "driver": driver, "team": team, "lapTime": lap,
                    # zone -> [entry speed, min speed, braking distance, min speed vs teammate]
                    "zones": {int(r.zone): [r.entrySpeed, r.minSpeed, r.brakingDistance, r.minSpeedVsMate]
                              for r in g.itertuples()},
                })
            sessions.append({
                "round": key.round, "roundNumber": key.round_number, "event": store.event_name(key),
                "zones": _records(zone_meta, ["zone", "distance", "speedClass", "fieldMinSpeed", "fieldBraking"]),
                "drivers": sorted(drivers, key=lambda d: d["lapTime"]),
            })
        all_zones = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        profiles = bz.driver_profiles(all_zones)
        teams = all_zones.groupby("driver")["team"].agg(lambda s: s.mode().iloc[0]) if frames else {}
        if not profiles.empty:
            profiles["team"] = profiles["driver"].map(teams)
        _write(f"corners-{year}.json", {
            "year": year,
            "zoneFields": ["entrySpeed", "minSpeed", "brakingDistance", "minSpeedVsMate"],
            "sessions": sessions,
            "profiles": _records(profiles, ["driver", "team", "speedClass", "zones", "minSpeedVsField",
                                            "brakingVsField", "minSpeedVsMate", "brakingVsMate", "minSpeedVsMateSe"]),
        })
        counts[year] = len(sessions)
    return counts


def build_tyres(store, years) -> int:
    slope_frames, curve_frames = [], []
    for key in store.list_sessions(years=years, sessions=["R"]):
        clean = td.clean_race_laps(store.laps(key))
        if clean.empty:
            continue
        slopes = td.stint_slopes(clean)
        if not slopes.empty:
            slope_frames.append(slopes.assign(year=key.year, round=key.round, roundNumber=key.round_number,
                                              event=store.event_name(key)))
        curve_frames.append(td.stint_curves(clean))
    slopes = pd.concat(slope_frames, ignore_index=True)
    slopes["team"] = slopes["team"].replace(pm.TEAM_ALIASES)
    curves = td.summarise_curves(pd.concat(curve_frames, ignore_index=True))
    by_race = slopes.groupby(["year", "roundNumber", "event", "compound"]).agg(
        slope=("slope", "median"), stints=("slope", "size")).reset_index()
    by_compound = slopes.groupby(["year", "compound"]).agg(
        slope=("slope", "median"), stints=("slope", "size")).reset_index()
    teams = td.team_degradation(slopes)
    _write("tyres.json", {
        "fuelEffectSPerLap": td.FUEL_EFFECT_S_PER_LAP,
        "curves": _records(curves, ["year", "compound", "tyreLife", "median", "p25", "p75", "n"]),
        "byCompound": _records(by_compound, ["year", "compound", "slope", "stints"]),
        "byRace": _records(by_race, ["year", "roundNumber", "event", "compound", "slope", "stints"]),
        "teams": _records(teams, ["year", "team", "stints", "slope", "relSlope"]),
    })
    return int(len(slopes))


def build_pace(store, years, first_test_year: int) -> dict:
    events = pm.build_event_table(store, years=years)
    feats = pm.add_features(events, pr.load_practice())
    result = pm.walk_forward(feats, first_test_order=first_test_year * 100)
    pred = result.predictions
    _write("pace-model.json", {
        "target": "Qualifying gap to pole, % of pole time",
        "model": "Average of gradient boosted trees and a robust (Huber) linear model, built with scikit-learn",
        "validation": f"Walk-forward from {first_test_year}: each weekend is predicted by a model trained only on earlier weekends",
        "baselines": {
            "lastEvent": "Driver's gap at the previous event",
            "teamForm": "Team's recent form (exponentially weighted gap, half-life 3 events)",
        },
        "metrics": result.metrics,
        "perEvent": result.per_event.to_dict(orient="records"),
        "importance": result.importance.to_dict(orient="records"),
        "predictions": _records(pred, ["year", "roundNumber", "event", "driver", "team", "gapPct",
                                       "predModel", "predLastEvent", "predTeamForm"]),
    })
    return result.metrics


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=int, nargs="*", help="Seasons to include (default: all available)")
    ap.add_argument("--first-test-year", type=int, default=2025)
    ap.add_argument("--only", choices=["corners", "tyres", "pace"], nargs="*")
    args = ap.parse_args(argv)

    store = get_store()
    years = args.years or sorted({k.year for k in store.list_sessions()})
    only = set(args.only or ["corners", "tyres", "pace"])
    manifest_path = OUT_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest.update({"generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "backend": type(store).__name__, "years": years})
    t0 = time.time()
    if "corners" in only:
        print("Corner comparisons...")
        manifest["cornerSessions"] = build_corners(store, years)
    if "tyres" in only:
        print("Tyre wear...")
        manifest["tyreStints"] = build_tyres(store, years)
    if "pace" in only:
        print("Pace model...")
        m = build_pace(store, years, args.first_test_year)
        manifest["paceModelMaePct"] = m["model"]["maePct"]
    _write("manifest.json", manifest)
    print(f"Done in {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
