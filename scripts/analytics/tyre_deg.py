"""Tyre wear curves from race laps.

For every race stint, green-flag laps are fuel corrected and a line is fitted
to lap time against tyre age. The slope is the degradation rate in seconds per
lap. Curves show the median time loss, relative to the start of the stint, at
each tyre age, per compound and season.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# A car burns roughly 1.5-1.8 kg of fuel a lap, and each kg costs about
# 0.03-0.035 s, so later laps are about this much quicker from fuel alone.
FUEL_EFFECT_S_PER_LAP = 0.055
MIN_STINT_LAPS = 6
MAX_TYRE_AGE = 40
COMPOUNDS = ("SOFT", "MEDIUM", "HARD")


def clean_race_laps(laps: pd.DataFrame) -> pd.DataFrame:
    """Green-flag, valid, non pit laps with a known compound and tyre age."""
    df = laps[
        (laps["isValid"] == True)  # noqa: E712
        & (laps["trackStatus"].astype(str) == "1")
        & laps["lapTimeSeconds"].notna()
        & laps["tyreLife"].notna()
        & laps["compound"].isin(COMPOUNDS)
    ].copy()
    if df.empty:
        return df
    total_laps = laps["lapNumber"].max()
    df["fuelCorrected"] = df["lapTimeSeconds"] - FUEL_EFFECT_S_PER_LAP * (total_laps - df["lapNumber"])
    # Drop laps far off the driver's stint pace (traffic, mistakes, slow pit entry).
    med = df.groupby(["driver", "stint"])["fuelCorrected"].transform("median")
    mad = df.groupby(["driver", "stint"])["fuelCorrected"].transform(lambda s: (s - s.median()).abs().median())
    df = df[(df["fuelCorrected"] - med).abs() <= np.maximum(3 * 1.4826 * mad, 0.6)]
    # Lap-1-of-stint is an out lap; skip it.
    df = df[df["tyreLife"] >= 2]
    return df


def stint_slopes(clean: pd.DataFrame) -> pd.DataFrame:
    """Degradation slope (s/lap) for each driver stint with enough laps."""
    rows = []
    for (driver, stint), g in clean.groupby(["driver", "stint"]):
        if len(g) < MIN_STINT_LAPS or g["tyreLife"].nunique() < MIN_STINT_LAPS:
            continue
        x, y = g["tyreLife"].to_numpy(float), g["fuelCorrected"].to_numpy(float)
        slope, intercept = np.polyfit(x, y, 1)
        resid = y - (slope * x + intercept)
        rows.append({
            "driver": driver,
            "team": g["team"].iloc[0],
            "stint": int(stint),
            "compound": g["compound"].iloc[0],
            "laps": int(len(g)),
            "startAge": int(x.min()),
            "endAge": int(x.max()),
            "slope": float(slope),
            "basePace": float(intercept + slope * x.min()),
            "rmse": float(np.sqrt(np.mean(resid ** 2))),
        })
    return pd.DataFrame(rows)


def stint_curves(clean: pd.DataFrame) -> pd.DataFrame:
    """Per-lap time loss vs the first two laps of each stint (for curve plots)."""
    if clean.empty:
        return clean
    g = clean.sort_values("tyreLife").groupby(["driver", "stint"])
    base = g["fuelCorrected"].transform(lambda s: s.iloc[:2].mean())
    out = clean.assign(delta=clean["fuelCorrected"] - base)
    counts = out.groupby(["driver", "stint"])["delta"].transform("size")
    return out[counts >= MIN_STINT_LAPS]


def summarise_curves(curves: pd.DataFrame, min_samples: int = 40) -> pd.DataFrame:
    """Median delta (and IQR) by year, compound and tyre age."""
    c = curves[curves["tyreLife"] <= MAX_TYRE_AGE]
    agg = c.groupby(["year", "compound", "tyreLife"])["delta"].agg(
        median="median", p25=lambda s: s.quantile(0.25), p75=lambda s: s.quantile(0.75), n="size"
    ).reset_index()
    # Only a few stints run very long, and they come from low-wear tracks, so the
    # tail of a raw median curve bends down (survivor bias). Stop each curve once
    # fewer than a quarter of its stints are still running.
    peak = agg.groupby(["year", "compound"])["n"].transform("max")
    return agg[(agg["n"] >= min_samples) & (agg["n"] >= 0.25 * peak)]


def team_degradation(slopes: pd.DataFrame) -> pd.DataFrame:
    """Team degradation per season, relative to the field in the same race and compound.

    Comparing within a race and compound removes the effect of the track,
    weather and tyre allocation, leaving how hard the car is on its tyres.
    """
    if slopes.empty:
        return slopes
    s = slopes.copy()
    s["fieldSlope"] = s.groupby(["year", "round", "compound"])["slope"].transform("median")
    s["relSlope"] = s["slope"] - s["fieldSlope"]
    return s.groupby(["year", "team"]).agg(
        stints=("slope", "size"), slope=("slope", "median"), relSlope=("relSlope", "median")
    ).reset_index()
