"""Driver corner speed and braking comparisons.

The pipeline gives one corner record per official corner of the track
(``cornerNumber`` follows the circuit's turn numbers), so corners line up across
drivers by number. Only corners with real braking are compared: a flat-out kink
has no braking distance to speak of. Each driver is measured on their fastest
valid qualifying lap.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Ignore corners where the field loses less speed than this (km/h): lifts, not braking.
MIN_SPEED_DROP = 12.0
# A corner must be measured on at least this share of drivers' laps to be kept.
MIN_COVERAGE = 0.6
# Two laps further apart than this were driven in different conditions (a drying
# track, a lap cut short by a flag), so their corner speeds say nothing about the
# drivers. Measured on lap time: slower lap / faster lap.
MAX_LAP_GAP_MATE = 1.03
MAX_LAP_GAP_FIELD = 1.05

SPEED_CLASSES = [(0, 120, "slow"), (120, 200, "medium"), (200, 1000, "fast")]


def speed_class(min_speed: float) -> str:
    for lo, hi, name in SPEED_CLASSES:
        if lo <= min_speed < hi:
            return name
    return "fast"


def fastest_laps(laps: pd.DataFrame, corners: pd.DataFrame) -> pd.DataFrame:
    """Each driver's fastest valid lap that has corner telemetry."""
    with_data = corners.groupby(["driver", "lapNumber"]).size().rename("segments").reset_index()
    valid = laps[(laps["isValid"] == True) & laps["lapTimeSeconds"].notna()]  # noqa: E712
    valid = valid.merge(with_data, on=["driver", "lapNumber"])
    if valid.empty:
        return valid
    idx = valid.groupby("driver")["lapTimeSeconds"].idxmin()
    return valid.loc[idx, ["driver", "team", "lapNumber", "lapTimeSeconds"]].reset_index(drop=True)


def lap_corners(lap_corners: pd.DataFrame) -> pd.DataFrame:
    """One lap's corner records as zones: braking point to apex, keyed by corner number."""
    seg = lap_corners.dropna(subset=["cornerNumber", "entryDistance", "apexDistance"])
    seg = seg.sort_values("apexDistance").drop_duplicates("cornerNumber")
    out = pd.DataFrame({
        "zone": seg["cornerNumber"].astype(int),
        "start": seg["entryDistance"],
        "end": seg["apexDistance"],
        "entrySpeed": seg["entrySpeed"],
        "minSpeed": seg["minSpeed"],
        "exitSpeed": seg["exitSpeed"],
        "time": seg["cornerTime"].fillna(0.0) if "cornerTime" in seg else 0.0,
    })
    out["brakingDistance"] = out["end"] - out["start"]
    out["speedDrop"] = out["entrySpeed"] - out["minSpeed"]
    return out.reset_index(drop=True)


def matches_official_turns(corners: pd.DataFrame, turns: int | None) -> bool:
    """False when a session numbers more corners than the track has. Such data
    predates the matching to official turns, and one number means different places
    for different drivers."""
    if turns is None or corners.empty:
        return True
    return bool(corners["cornerNumber"].max() <= turns)


def session_zones(laps: pd.DataFrame, corners: pd.DataFrame) -> pd.DataFrame:
    """Per-driver metrics for every braking corner of a qualifying session."""
    best = fastest_laps(laps, corners)
    if best.empty:
        return pd.DataFrame()
    frames = []
    for row in best.itertuples():
        lap = corners[(corners["driver"] == row.driver) & (corners["lapNumber"] == row.lapNumber)]
        frames.append(lap_corners(lap).assign(driver=row.driver))
    zones = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if zones.empty:
        return zones
    n_drivers = len(best)
    stats = zones.groupby("zone").agg(coverage=("driver", "nunique"), fieldDrop=("speedDrop", "median"))
    keep = stats[(stats["coverage"] / n_drivers >= MIN_COVERAGE) & (stats["fieldDrop"] >= MIN_SPEED_DROP)].index
    zones = zones[zones["zone"].isin(keep)]
    if zones.empty:
        return zones.reset_index(drop=True)
    zones = zones.merge(best[["driver", "team", "lapTimeSeconds"]], on="driver", how="left")
    ref = zones.groupby("zone").agg(fieldMinSpeed=("minSpeed", "median"), fieldBraking=("brakingDistance", "median"),
                                    zoneDistance=("end", "median"))
    zones = zones.join(ref, on="zone")
    # A lap whose braking point was cut short (a lift before the real braking,
    # say) shows up as an implausible braking distance. Keep its speeds, drop
    # its braking distance.
    ratio = zones["brakingDistance"] / zones["fieldBraking"]
    zones.loc[(ratio < 0.5) | (ratio > 2.0), "brakingDistance"] = np.nan
    zones["speedClass"] = zones["fieldMinSpeed"].map(speed_class)
    zones["minSpeedDelta"] = zones["minSpeed"] - zones["fieldMinSpeed"]
    zones["brakingDelta"] = zones["brakingDistance"] - zones["fieldBraking"]
    off_pace = zones["lapTimeSeconds"] > MAX_LAP_GAP_FIELD * best["lapTimeSeconds"].median()
    zones.loc[off_pace, ["minSpeedDelta", "brakingDelta"]] = np.nan
    # Teammate deltas isolate the driver from the car.
    mate = zones[["zone", "team", "driver", "lapTimeSeconds", "minSpeed", "brakingDistance"]]
    pair = zones.merge(mate, on=["zone", "team"], suffixes=("", "_mate"))
    pair = pair[pair["driver"] != pair["driver_mate"]]
    gap = pair[["lapTimeSeconds", "lapTimeSeconds_mate"]]
    pair = pair[gap.max(axis=1) <= MAX_LAP_GAP_MATE * gap.min(axis=1)]
    pair = pair.groupby(["zone", "driver"]).agg(mateMinSpeed=("minSpeed_mate", "mean"), mateBraking=("brakingDistance_mate", "mean"))
    zones = zones.join(pair, on=["zone", "driver"])
    zones["minSpeedVsMate"] = zones["minSpeed"] - zones["mateMinSpeed"]
    zones["brakingVsMate"] = zones["brakingDistance"] - zones["mateBraking"]
    return zones.sort_values(["zone", "driver"]).reset_index(drop=True)


def driver_profiles(all_zones: pd.DataFrame) -> pd.DataFrame:
    """Season profile per driver: average deltas by corner speed class.

    Positive ``minSpeedVsMate`` means the driver carries more minimum speed than
    their teammate through that class of corner. Laps too far apart in time to
    compare carry no delta and do not count. Negative ``brakingVsMate``
    means they brake over a shorter distance (later and harder).
    """
    if all_zones.empty:
        return pd.DataFrame()
    grp = all_zones.groupby(["year", "driver", "speedClass"])
    prof = grp.agg(
        zones=("zone", "size"),
        minSpeedVsField=("minSpeedDelta", "mean"),
        brakingVsField=("brakingDelta", "mean"),
        minSpeedVsMate=("minSpeedVsMate", "mean"),
        brakingVsMate=("brakingVsMate", "mean"),
        minSpeedVsMateSe=("minSpeedVsMate", lambda s: s.std(ddof=1) / np.sqrt(s.count()) if s.count() > 1 else np.nan),
    ).reset_index()
    return prof
