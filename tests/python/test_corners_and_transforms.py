"""Corner detection and the small conversion helpers used when building
session.json payloads. Synthetic telemetry only."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fastf1_pipeline import (
    assign_track_corners,
    calculate_corner_metrics,
    detect_corners,
    match_corners_to_track,
    resample_to_common_distance,
)
from fastf1_pipeline import transforms
from fastf1_pipeline.corners import anchor_to_timing_lines, correct_dropout_distance, find_dropouts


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


def test_detect_corners_finds_both_dips():
    lap = lap_with_two_corners()
    corners = detect_corners(lap["Speed"], lap["Distance"])
    apexes = sorted(lap["Distance"].iloc[c["apex_idx"]] for c in corners)
    assert len(apexes) == 2
    assert apexes[0] == pytest.approx(1000.0, abs=10)
    assert apexes[1] == pytest.approx(2200.0, abs=10)
    for c in corners:
        assert c["start_idx"] < c["apex_idx"] < c["end_idx"]


def _lap(dips, length=3000.0, top=300.0):
    distance = np.arange(0.0, length, 2.0)
    speed = np.full_like(distance, top)
    for apex, low, width in dips:
        speed = np.minimum(speed, top - (top - low) * np.exp(-(((distance - apex) / width) ** 2)))
    return pd.DataFrame({"Distance": distance, "Speed": speed, "Time_s": np.cumsum(2.0 / (speed / 3.6))})


def test_detect_corners_keeps_a_chicane_as_one_braking_zone():
    # Two dips 30 m apart with only ~5 km/h of recovery between them.
    lap = _lap([(1000.0, 100.0, 150.0), (1030.0, 99.0, 15.0)])
    corners = detect_corners(lap["Speed"], lap["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    assert len(corners) == 1
    assert lap["Speed"].iloc[corners[0]["apex_idx"]] == pytest.approx(lap["Speed"].min())


def test_detect_corners_ignores_a_small_lift():
    lap = _lap([(800.0, 294.0, 60.0), (2000.0, 120.0, 120.0)])
    corners = detect_corners(lap["Speed"], lap["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    assert [round(lap["Distance"].iloc[c["apex_idx"]]) for c in corners] == [2000]


def test_detect_corners_entry_is_the_braking_point():
    lap = lap_with_two_corners()
    first = detect_corners(lap["Speed"], lap["Distance"])[0]
    assert lap["Speed"].iloc[first["start_idx"]] == pytest.approx(300.0, abs=0.5)
    # Exit is where half the lost speed is back: (300 + 90) / 2.
    assert lap["Speed"].iloc[first["end_idx"]] == pytest.approx(195.0, abs=3)


TRACK = [
    {"number": 1, "type": "slow", "expectedDistanceRange": {"min": 960.0, "max": 1040.0}},
    {"number": 2, "type": "fast", "expectedDistanceRange": {"min": 1500.0, "max": 1560.0}},
    {"number": 3, "type": "medium", "expectedDistanceRange": {"min": 2160.0, "max": 2240.0}},
]


def test_assign_track_corners_gives_one_record_per_official_corner():
    lap = _lap([(1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0), (2600.0, 280.0, 30.0)])
    zones = detect_corners(lap["Speed"], lap["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    assert len(zones) == 3  # includes a braking zone at 2600 m that is not an official corner
    out = assign_track_corners(lap, zones, TRACK, lap_number=4)
    assert [c["cornerNumber"] for c in out] == [1, 2, 3]
    assert [c["cornerType"] for c in out] == ["slow", "fast", "medium"]
    t1, t2, t3 = out
    assert t1["apexSpeed"] == pytest.approx(90.0, abs=1) and t1["apexDistance"] == pytest.approx(1000, abs=4)
    assert t1["entrySpeed"] == pytest.approx(300.0, abs=1)  # braking point, not the window edge
    # Turn 2 is flat out: measured across its window.
    assert t2["exitDistance"] == 1560.0 and t2["apexSpeed"] == pytest.approx(300.0)
    assert t3["apexSpeed"] == pytest.approx(150.0, abs=1)
    assert all(c["lapNumber"] == 4 for c in out)


def test_assign_track_corners_splits_a_shared_zone_between_corners():
    lap = _lap([(1000.0, 100.0, 150.0), (1030.0, 99.0, 15.0)])
    zones = detect_corners(lap["Speed"], lap["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    track = [
        {"number": 1, "expectedDistanceRange": {"min": 950.0, "max": 1012.0}},
        {"number": 2, "expectedDistanceRange": {"min": 1008.0, "max": 1070.0}},
    ]
    t1, t2 = assign_track_corners(lap, zones, track, lap_number=1)
    assert t1["apexDistance"] < t2["apexDistance"]
    assert t1["exitDistance"] == t2["entryDistance"]  # fastest point between the two apexes
    assert t1["entrySpeed"] == pytest.approx(300.0, abs=1)


def _raw_telemetry(lap, freeze=None, drop=None):
    """What the car sends for ``lap``: 4 samples a second, distance from speed.
    ``freeze`` repeats one reading for a (from, to) time range, ``drop`` skips it."""
    from fastf1_pipeline.openf1 import TelemetryFrame

    t = np.arange(0.0, float(lap["Time_s"].iloc[-1]), 0.25)
    speed = np.interp(t, lap["Time_s"], lap["Speed"])
    rpm = 10000.0 + np.arange(len(t))  # engine speed never holds still
    if freeze:
        held = (t >= freeze[0]) & (t < freeze[1])
        speed[held], rpm[held] = speed[held][0], rpm[held][0]
    tel = pd.DataFrame({"Time": pd.to_timedelta(t, unit="s"), "Speed": speed, "RPM": rpm})
    if drop:
        tel = tel[(t <= drop[0]) | (t >= drop[1])].reset_index(drop=True)
    return TelemetryFrame(tel).add_distance()


def test_find_dropouts_sees_frozen_and_missing_samples():
    lap = _lap([(1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0)])
    assert find_dropouts(_raw_telemetry(lap)) == []
    for broken in (_raw_telemetry(lap, freeze=(10.0, 14.0)), _raw_telemetry(lap, drop=(10.0, 14.0))):
        ((a, b),) = find_dropouts(broken)
        times = broken["Time"].dt.total_seconds()
        assert times[a] == pytest.approx(10.0, abs=0.25) and times[b] == pytest.approx(14.0, abs=0.25)


def test_frozen_feed_loses_its_corner_and_keeps_the_rest_in_place():
    lap = _lap([(1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0)])
    clean = _raw_telemetry(lap)
    start = float(np.interp(700.0, lap["Distance"], lap["Time_s"]))
    end = float(np.interp(1300.0, lap["Distance"], lap["Time_s"]))
    frozen = _raw_telemetry(lap, freeze=(start, end))
    length = float(clean["Distance"].max())
    assert frozen["Distance"].max() - length > 200  # the straight's speed held through the corner

    dropouts = find_dropouts(frozen)
    fixed = correct_dropout_distance(frozen, dropouts, length)
    assert fixed["Distance"].max() == pytest.approx(length)
    dist = fixed["Distance"].to_numpy()
    grid = resample_to_common_distance(fixed, step=2.0)
    zones = detect_corners(grid["Speed"], grid["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    out = assign_track_corners(grid, zones, TRACK, 1, [(dist[a], dist[b]) for a, b in dropouts])
    assert [c["cornerNumber"] for c in out] == [2, 3]  # turn 1 was never measured
    assert out[1]["apexSpeed"] == pytest.approx(150.0, abs=3)


def _line_times(lap, lines):
    return [float(np.interp(d, lap["Distance"], lap["Time_s"])) for d in lines]


def test_anchoring_removes_drift_between_timing_lines():
    lap = _lap([(1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0)])
    lines = [0.0, 900.0, 2000.0, 2990.0]
    tel = _raw_telemetry(lap)
    tel["Distance"] *= 1.03  # speed reads 3% high
    out = anchor_to_timing_lines(tel, [], _line_times(lap, lines), lines)
    true = np.interp(tel["Time"].dt.total_seconds(), lap["Time_s"], lap["Distance"])
    assert np.abs(out["Distance"] - true).max() < 10
    assert np.abs(tel["Distance"] - true).max() > 60


def test_anchoring_puts_lost_distance_in_the_dropout():
    lap = _lap([(1000.0, 90.0, 120.0), (2200.0, 150.0, 100.0)])
    lines = [0.0, 1500.0, 2000.0, 2990.0]
    start, end = _line_times(lap, [800.0, 1200.0])
    tel = _raw_telemetry(lap, freeze=(start, end))
    out = anchor_to_timing_lines(tel, find_dropouts(tel), _line_times(lap, lines), lines)
    t = out["Time"].dt.total_seconds()
    true = np.interp(t, lap["Time_s"], lap["Distance"])
    outside = (t < start) | (t > end + 0.5)
    assert np.abs(out["Distance"] - true)[outside].max() < 12


def test_anchoring_refuses_a_lap_that_does_not_fit():
    lap = _lap([(1000.0, 90.0, 120.0)])
    lines = [0.0, 900.0, 2000.0, 2990.0]
    times = _line_times(lap, lines)
    tel = _raw_telemetry(lap)
    assert anchor_to_timing_lines(tel, [], [0.0, float("nan"), *times[2:]], lines) is None
    assert anchor_to_timing_lines(tel, [], times, [0.0, 1200.0, 2000.0, 2990.0]) is None


def test_every_track_has_timing_lines_inside_the_lap():
    tracks = json.loads((Path(__file__).resolve().parents[2] / "public" / "data" / "tracks.json").read_text())["tracks"]
    for key, track in tracks.items():
        lines = track["timingLineMeters"]
        assert len(lines) == 4 and lines == sorted(lines), key
        assert lines[-1] == pytest.approx(track["lengthMeters"], abs=1), key


def test_flat_corner_is_not_measured_in_the_next_braking_zone():
    lap = _lap([(1000.0, 90.0, 60.0)])
    lap["Speed"] = np.minimum(lap["Speed"], 280 + lap["Distance"] / 50)  # still accelerating until it brakes
    zones = detect_corners(lap["Speed"], lap["Distance"], min_drop_kmh=10, min_recovery_kmh=8)
    track = [
        {"number": 1, "expectedDistanceRange": {"min": 700.0, "max": 940.0}},  # flat out, then braking starts
        {"number": 2, "expectedDistanceRange": {"min": 960.0, "max": 1040.0}},
    ]
    t1, t2 = assign_track_corners(lap, zones, track, lap_number=1)
    assert t1["apexSpeed"] > 290
    assert t2["apexSpeed"] == pytest.approx(90.0, abs=1)


def test_correct_dropout_distance_refuses_an_impossible_speed():
    lap = _lap([(1000.0, 90.0, 120.0)])
    frozen = _raw_telemetry(lap, freeze=(10.0, 12.0))
    out = correct_dropout_distance(frozen, find_dropouts(frozen), 9000.0)
    assert out["Distance"].tolist() == frozen["Distance"].tolist()


def test_assign_track_corners_without_track_data():
    lap = lap_with_two_corners()
    assert assign_track_corners(lap, [], [], 1) == []


RAW = Path(__file__).resolve().parents[2] / "reports" / "track-geometry"


@pytest.mark.parametrize(("track", "corners", "checks"), [
    # Madring turn 1 is taken at about 110 km/h (the old detector said ~205).
    ("madrid", 22, {1: (100, 125), 17: (95, 120), 20: (70, 95)}),
    ("sepang", 15, {1: (60, 85), 15: (65, 90)}),
])
def test_real_pole_lap_matches_official_corners(track, corners, checks):
    from fastf1_pipeline.openf1 import TelemetryFrame
    from fastf1_pipeline.transforms import scale_track_corners

    raw = json.loads((RAW / f"{track}.raw.json").read_text())
    car = pd.DataFrame(raw["car"])
    car["Date"] = pd.to_datetime(car["date"], utc=True, format="ISO8601")
    start = pd.Timestamp(raw["lap"]["date_start"])
    car = car[(car["Date"] >= start) & (car["Date"] <= start + pd.Timedelta(seconds=raw["lap"]["lap_duration"]))]
    tel = TelemetryFrame({"Time": car["Date"] - start, "Speed": car["speed"].astype(float)}).reset_index(drop=True)
    tel = tel.add_distance()
    grid = resample_to_common_distance(tel, step=2.0)
    info = json.loads((RAW.parents[1] / "public" / "data" / "tracks.json").read_text())["tracks"][track]
    official = scale_track_corners(info["corners"], info.get("lengthMeters"), float(tel["Distance"].max()))
    zones = detect_corners(grid["Speed"], grid["Distance"], min_drop_kmh=10.0, min_recovery_kmh=8.0)
    out = assign_track_corners(grid, zones, official, lap_number=1)
    assert [c["cornerNumber"] for c in out] == list(range(1, corners + 1))
    by_number = {c["cornerNumber"]: c for c in out}
    for number, (lo, hi) in checks.items():
        assert lo <= by_number[number]["apexSpeed"] <= hi, (number, by_number[number]["apexSpeed"])
    apexes = [c["apexDistance"] for c in out]
    assert apexes == sorted(apexes) and len(set(apexes)) == len(apexes)


def test_openf1_distance_starts_at_the_timing_line():
    from fastf1_pipeline.openf1 import TelemetryFrame

    tel = TelemetryFrame({"Time": pd.to_timedelta([0.5, 1.5, 2.5], unit="s"), "Speed": [360.0, 360.0, 360.0]})
    assert tel.add_distance()["Distance"].tolist() == pytest.approx([50.0, 150.0, 250.0])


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
