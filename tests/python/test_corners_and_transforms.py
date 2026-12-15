"""Corner detection and the small conversion helpers used when building
session.json payloads. Synthetic telemetry only."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from fastf1_pipeline import calculate_corner_metrics, detect_corners, match_corners_to_track, resample_to_common_distance
from fastf1_pipeline import transforms


def lap_with_two_corners() -> pd.DataFrame:
    """A 3 km lap at 300 km/h with slow corners at 1000 m and 2200 m."""
    distance = np.arange(0.0, 3000.0, 2.0)
    speed = np.full_like(distance, 300.0)
    for apex, low, width in ((1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0)):
        dip = (300.0 - low) * np.exp(-(((distance - apex) / width) ** 2))
        speed = speed - dip
    return pd.DataFrame({"Distance": distance, "Speed": speed, "Time_s": np.cumsum(2.0 / (speed / 3.6))})


def test_resample_to_common_distance_builds_uniform_grid():
    tel = pd.DataFrame({
        "Distance": [0.0, 5.0, 5.0, 10.0, np.nan],
        "Speed": [100.0, 200.0, 999.0, 300.0, 1.0],
        "Time": pd.to_timedelta([0.0, 1.0, 1.0, 2.0, 3.0], unit="s"),
        "Driver": ["VER"] * 5,
    })
    out = resample_to_common_distance(tel, step=2.5)
    assert out["Distance"].tolist() == [0.0, 2.5, 5.0, 7.5]
    assert out["Speed"].tolist() == pytest.approx([100.0, 150.0, 200.0, 250.0])
    assert out["Time_s"].tolist() == pytest.approx([0.0, 0.5, 1.0, 1.5])
    assert "Driver" not in out.columns


def test_resample_handles_empty_input():
    empty = pd.DataFrame({"Distance": [], "Speed": []})
    assert resample_to_common_distance(empty).empty


@pytest.mark.xfail(
    strict=True,
    reason="Known bug: detect_corners stops the braking search as soon as the drop passes "
    "min_drop_kmh and calls that point the apex, so one long braking zone is split into "
    "several corners. Remove this mark once the apex search runs to the real speed minimum.",
)
def test_detect_corners_finds_both_dips():
    lap = lap_with_two_corners()
    corners = detect_corners(lap["Speed"], lap["Distance"])
    apexes = sorted(lap["Distance"].iloc[c["apex_idx"]] for c in corners)
    assert len(apexes) == 2
    assert apexes[0] == pytest.approx(1000.0, abs=10)
    assert apexes[1] == pytest.approx(2200.0, abs=10)
    for c in corners:
        assert c["start_idx"] < c["apex_idx"] < c["end_idx"]


def test_detect_corners_ignores_a_straight():
    distance = pd.Series(np.arange(0.0, 2000.0, 2.0))
    speed = pd.Series(np.full(len(distance), 310.0))
    assert detect_corners(speed, distance) == []


def test_detect_corners_returns_ordered_index_triples():
    lap = lap_with_two_corners()
    corners = detect_corners(lap["Speed"], lap["Distance"])
    assert corners
    assert [c["apex_idx"] for c in corners] == sorted(c["apex_idx"] for c in corners)
    for c in corners:
        assert 0 <= c["start_idx"] < c["apex_idx"] < c["end_idx"] < len(lap)


def test_calculate_corner_metrics():
    lap = lap_with_two_corners()
    # Corner 1: 800 m to 1200 m with the apex at 1000 m (index = distance / 2).
    corners = [{"start_idx": 400, "apex_idx": 500, "end_idx": 600}, {"start_idx": 1050, "apex_idx": 1100, "end_idx": 1150}]
    metrics = calculate_corner_metrics(lap, corners, lap_number=7)
    assert [m["detectedCornerIndex"] for m in metrics] == [1, 2]
    first = metrics[0]
    assert (first["entryDistance"], first["apexDistance"], first["exitDistance"]) == (800.0, 1000.0, 1200.0)
    assert first["lapNumber"] == 7
    assert first["minSpeed"] == pytest.approx(90.0, abs=1)
    assert first["entrySpeed"] > first["apexSpeed"] < first["exitSpeed"]
    assert first["brakingDistance"] == 200.0
    assert first["accelerationDistance"] == 200.0
    assert first["cornerTime"] > 0


def test_calculate_corner_metrics_skips_out_of_range_indices():
    lap = lap_with_two_corners()
    assert calculate_corner_metrics(lap, [{"start_idx": 0, "apex_idx": 5, "end_idx": 10**6}], 1) == []
    assert calculate_corner_metrics(lap, [], 1) == []


def test_match_corners_to_track_assigns_track_numbers():
    detected = [{"apexDistance": 2195.0, "apexSpeed": 150.0}, {"apexDistance": 1005.0, "apexSpeed": 90.0}]
    track = [{"number": 4, "distance": 1000.0}, {"number": 11, "distance": 2200.0}]
    matched = match_corners_to_track(detected, track)
    assert sorted((m["apexDistance"], m["cornerNumber"]) for m in matched) == [(1005.0, 4), (2195.0, 11)]
    assert match_corners_to_track([], track) == []


# ---------------------------------------------------------------- transforms


def test_timedelta_to_seconds():
    assert transforms._timedelta_to_seconds(pd.Timedelta(seconds=90.5)) == 90.5
    assert transforms._timedelta_to_seconds(pd.NaT) is None
    assert transforms._timedelta_to_seconds(None) is None
    assert transforms._timedelta_to_seconds("1:30") is None


def test_safe_int():
    assert transforms._safe_int(3.0) == 3
    assert transforms._safe_int("7") == 7
    assert transforms._safe_int(math.nan) is None
    assert transforms._safe_int("P1") is None


@pytest.mark.parametrize(
    ("row", "sprint", "points"),
    [({"Points": 26.0, "Position": 1}, False, 26.0),        # official points win (fastest lap bonus)
     ({"Points": math.nan, "Position": 1}, False, 25.0),     # missing points: use the table
     ({"Points": None, "Position": 3}, True, 6.0),
     ({"Points": math.nan, "Position": 11}, False, 0.0),
     ({"Points": math.nan, "Position": math.nan}, False, 0.0)],
)
def test_classification_points(row, sprint, points):
    assert transforms._classification_points(pd.Series(row), sprint=sprint) == points


def test_track_status_helpers():
    assert transforms._stringify_track_status(12.0) == "12"
    assert transforms._stringify_track_status(math.nan) is None
    assert transforms._extract_status_codes("1264") == {"1", "2", "6", "4"}
    assert transforms._extract_status_codes(None) == set()
