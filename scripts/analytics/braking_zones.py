"""Driver corner speed and braking comparisons.

The pipeline's corner detector splits one braking zone into many short
contiguous segments, and the segment count varies from lap to lap, so its
``cornerNumber`` does not line up across drivers. Here the segments of one lap
are merged back into braking zones, and zones are matched across drivers by
where they sit on the lap. Each driver is measured on their fastest valid
qualifying lap.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Segments closer than this (metres) belong to the same braking zone.
MERGE_GAP_M = 24.0
# Zones from different drivers whose end points are within this distance are the same corner.
MATCH_GAP_M = 120.0
# A zone must be found on at least this share of drivers' laps to be kept.
MIN_COVERAGE = 0.6
# Ignore "zones" that lose less speed than this (km/h): lifts, not braking.
MIN_SPEED_DROP = 12.0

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


def merge_segments(lap_corners: pd.DataFrame) -> pd.DataFrame:
    """Merge one lap's contiguous corner segments into braking zones."""
    seg = lap_corners.dropna(subset=["entryDistance", "exitDistance"]).sort_values("entryDistance")
    zones = []
    current = None
    for row in seg.itertuples():
        if current is not None and row.entryDistance - current["end"] <= MERGE_GAP_M:
            current["end"] = row.exitDistance
            current["minSpeed"] = min(current["minSpeed"], row.minSpeed)
            current["time"] += row.cornerTime or 0.0
            current["exitSpeed"] = row.exitSpeed
            continue
        if current is not None:
            zones.append(current)
        current = {
            "start": row.entryDistance,
            "end": row.exitDistance,
            "entrySpeed": row.entrySpeed,
            "minSpeed": row.minSpeed,
            "exitSpeed": row.exitSpeed,
            "time": row.cornerTime or 0.0,
        }
    if current is not None:
        zones.append(current)
    out = pd.DataFrame(zones, columns=["start", "end", "entrySpeed", "minSpeed", "exitSpeed", "time"])
    out["brakingDistance"] = out["end"] - out["start"]
    out["speedDrop"] = out["entrySpeed"] - out["minSpeed"]
    return out[out["speedDrop"] >= MIN_SPEED_DROP].reset_index(drop=True)


def match_zones(driver_zones: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Give zones from different drivers a shared ``zone`` id by position on the lap."""
    rows = [z.assign(driver=d) for d, z in driver_zones.items() if not z.empty]
    if not rows:
        return pd.DataFrame()
    allz = pd.concat(rows, ignore_index=True).sort_values("end").reset_index(drop=True)
    cluster = (allz["end"].diff() > MATCH_GAP_M).cumsum()
    allz["cluster"] = cluster
    n_drivers = allz["driver"].nunique()
    coverage = allz.groupby("cluster")["driver"].nunique() / n_drivers
    keep = coverage[coverage >= MIN_COVERAGE].index
    allz = allz[allz["cluster"].isin(keep)]
    # If a driver has two zones in one cluster, keep the one with the lower minimum speed.
    allz = allz.sort_values("minSpeed").drop_duplicates(["cluster", "driver"]).sort_values(["cluster", "driver"])
    order = {c: i + 1 for i, c in enumerate(sorted(allz["cluster"].unique()))}
    allz["zone"] = allz["cluster"].map(order)
    return allz.drop(columns="cluster").reset_index(drop=True)


def session_zones(laps: pd.DataFrame, corners: pd.DataFrame) -> pd.DataFrame:
    """Per-driver metrics for every matched braking zone of a qualifying session."""
    best = fastest_laps(laps, corners)
    if best.empty:
        return pd.DataFrame()
    per_driver = {}
    for row in best.itertuples():
        lap = corners[(corners["driver"] == row.driver) & (corners["lapNumber"] == row.lapNumber)]
        per_driver[row.driver] = merge_segments(lap)
    zones = match_zones(per_driver)
    if zones.empty:
        return zones
    zones = zones.merge(best[["driver", "team", "lapTimeSeconds"]], on="driver", how="left")
    ref = zones.groupby("zone").agg(fieldMinSpeed=("minSpeed", "median"), fieldBraking=("brakingDistance", "median"),
                                    zoneDistance=("end", "median"))
    zones = zones.join(ref, on="zone")
    # A zone the merge split in two shows up as an implausibly short braking
    # distance. Keep its speeds, drop its braking distance.
    ratio = zones["brakingDistance"] / zones["fieldBraking"]
    zones.loc[(ratio < 0.5) | (ratio > 2.0), "brakingDistance"] = np.nan
    zones["speedClass"] = zones["fieldMinSpeed"].map(speed_class)
    zones["minSpeedDelta"] = zones["minSpeed"] - zones["fieldMinSpeed"]
    zones["brakingDelta"] = zones["brakingDistance"] - zones["fieldBraking"]
    # Teammate deltas isolate the driver from the car.
    mate = zones[["zone", "team", "driver", "minSpeed", "brakingDistance"]]
    pair = zones.merge(mate, on=["zone", "team"], suffixes=("", "_mate"))
    pair = pair[pair["driver"] != pair["driver_mate"]]
    pair = pair.groupby(["zone", "driver"]).agg(mateMinSpeed=("minSpeed_mate", "mean"), mateBraking=("brakingDistance_mate", "mean"))
    zones = zones.join(pair, on=["zone", "driver"])
    zones["minSpeedVsMate"] = zones["minSpeed"] - zones["mateMinSpeed"]
    zones["brakingVsMate"] = zones["brakingDistance"] - zones["mateBraking"]
    return zones


def driver_profiles(all_zones: pd.DataFrame) -> pd.DataFrame:
    """Season profile per driver: average deltas by corner speed class.

    Positive ``minSpeedVsMate`` means the driver carries more minimum speed than
    their teammate through that class of corner. Negative ``brakingVsMate``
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
