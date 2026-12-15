"""Unit tests for scripts/analytics on small synthetic data (no session files needed)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from analytics import braking_zones as bz  # noqa: E402
from analytics import pace_model as pm  # noqa: E402
from analytics import tyre_deg as td  # noqa: E402
from analytics.data_access import JsonSessionStore, SessionKey  # noqa: E402


def _segments(start, speeds, step=10.0):
    """Contiguous corner segments, the way the pipeline's detector emits them."""
    rows = []
    for i in range(len(speeds) - 1):
        rows.append({"entryDistance": start + i * step, "exitDistance": start + (i + 1) * step,
                     "entrySpeed": speeds[i], "minSpeed": speeds[i + 1], "exitSpeed": speeds[i + 1],
                     "cornerTime": 0.2})
    return rows


def test_merge_segments_rebuilds_braking_zones():
    lap = pd.DataFrame(_segments(500, [300, 250, 200, 120]) + _segments(2000, [280, 230, 180]))
    zones = bz.merge_segments(lap)
    assert len(zones) == 2
    first = zones.iloc[0]
    assert first["start"] == 500 and first["end"] == 530
    assert first["entrySpeed"] == 300 and first["minSpeed"] == 120
    assert first["brakingDistance"] == 30


def test_merge_segments_drops_small_lifts():
    lap = pd.DataFrame(_segments(100, [300, 295]))
    assert bz.merge_segments(lap).empty


def test_match_zones_aligns_drivers_with_offset_distances():
    a = bz.merge_segments(pd.DataFrame(_segments(500, [300, 200, 100]) + _segments(3000, [280, 150])))
    b = bz.merge_segments(pd.DataFrame(_segments(540, [300, 210, 110]) + _segments(3030, [280, 160])))
    matched = bz.match_zones({"AAA": a, "BBB": b})
    assert sorted(matched["zone"].unique()) == [1, 2]
    assert matched.groupby("zone")["driver"].nunique().tolist() == [2, 2]


def test_session_zones_teammate_delta():
    laps = pd.DataFrame([
        {"driver": d, "team": t, "lapNumber": 1, "lapTimeSeconds": lt, "isValid": True}
        for d, t, lt in [("AAA", "X", 80.0), ("BBB", "X", 80.5), ("CCC", "Y", 81.0)]
    ])
    corners = pd.concat([
        pd.DataFrame(_segments(500, [300, 200, v])).assign(driver=d, lapNumber=1)
        for d, v in [("AAA", 110), ("BBB", 100), ("CCC", 105)]
    ])
    z = bz.session_zones(laps, corners).set_index("driver")
    assert z.loc["AAA", "minSpeedVsMate"] == pytest.approx(10)
    assert z.loc["BBB", "minSpeedVsMate"] == pytest.approx(-10)
    assert np.isnan(z.loc["CCC", "minSpeedVsMate"])


def _stint_laps(slope, n=15, total=50, driver="AAA", compound="MEDIUM", start_lap=10):
    rows = []
    for i in range(n):
        lap_no = start_lap + i
        fuel = td.FUEL_EFFECT_S_PER_LAP * (total - lap_no)
        rows.append({"driver": driver, "team": "X", "lapNumber": lap_no, "stint": 1, "compound": compound,
                     "tyreLife": i + 1, "lapTimeSeconds": 90 + slope * (i + 1) + fuel, "isValid": True,
                     "trackStatus": "1"})
    rows.append({**rows[-1], "lapNumber": total, "tyreLife": None, "lapTimeSeconds": None, "isValid": False})
    return rows


def test_stint_slope_recovers_degradation_after_fuel_correction():
    laps = pd.DataFrame(_stint_laps(0.08))
    slopes = td.stint_slopes(td.clean_race_laps(laps))
    assert len(slopes) == 1
    assert slopes.iloc[0]["slope"] == pytest.approx(0.08, abs=1e-6)


def test_clean_race_laps_drops_safety_car_and_slow_laps():
    rows = _stint_laps(0.05)
    rows[5] = {**rows[5], "trackStatus": "4"}
    rows[7] = {**rows[7], "lapTimeSeconds": rows[7]["lapTimeSeconds"] + 6}
    clean = td.clean_race_laps(pd.DataFrame(rows))
    assert rows[5]["lapNumber"] not in clean["lapNumber"].values
    assert rows[7]["lapNumber"] not in clean["lapNumber"].values


def _events(n_events=14):
    rng = np.random.default_rng(0)
    teams = {"AAA": ("X", 0.2), "BBB": ("X", 0.4), "CCC": ("Y", 1.0), "DDD": ("Y", 1.3), "EEE": ("Z", 2.0)}
    rows = []
    for e in range(n_events):
        year, rnd = (2025, e + 1) if e < 8 else (2026, e - 7)
        for d, (t, base) in teams.items():
            rows.append({"driver": d, "team": t, "best": 90 * (1 + base / 100), "year": year, "round": f"r{rnd}",
                         "roundNumber": rnd, "session": "Q", "event": f"Event {rnd}",
                         "gapPct": max(base + rng.normal(0, 0.05), 0)})
    return pd.DataFrame(rows)


def test_features_use_only_past_events():
    feats = pm.add_features(_events())
    first = feats[feats["order"] == feats["order"].min()]
    assert first["drvPrev"].isna().all() and first["teamEwm"].isna().all()
    # Changing a later result must not change features of earlier events.
    ev = _events()
    ev.loc[(ev["year"] == 2026) & (ev["roundNumber"] == 6), "gapPct"] = 6.5
    changed = pm.add_features(ev)

    def early(f):
        return f[f["order"] <= 202605].sort_values(["order", "driver"])[pm.FEATURES].reset_index(drop=True)

    pd.testing.assert_frame_equal(early(feats), early(changed))


def test_walk_forward_trains_only_on_earlier_events_and_ranks_well():
    res = pm.walk_forward(pm.add_features(_events()), first_test_order=202601, min_train_events=4)
    assert res.metrics["testEvents"] == 6
    assert res.metrics["model"]["spearman"] > 0.8
    assert set(res.importance["feature"]) == set(pm.FEATURES)


def test_rank_metrics_do_not_use_row_order_to_break_ties():
    g = pd.DataFrame({"driver": ["ZZZ", "AAA"], "gapPct": [0.0, 0.3], "pred": [1.0, 1.0]})
    assert pm._rank_metrics(g, "pred")["poleHit"] == 0.0


def test_json_store_reads_session_layout(tmp_path):
    sessions = tmp_path / "sessions" / "2026" / "monza" / "Q"
    sessions.mkdir(parents=True)
    (sessions / "session.json").write_text(json.dumps({
        "meta": {"event": {"name": "Italian GP"}},
        "drivers": {"AAA": {"team": "X"}},
        "laps": [{"driver": "AAA", "lapNumber": 1, "lapTimeSeconds": 80.0, "isValid": True}],
        "corners": {"AAA": [{"lapNumber": 1, "cornerNumber": 1, "minSpeed": 100.0}]},
        "qualifyingResults": [{"driverCode": "AAA", "teamName": "X", "q1Time": 80.0}],
    }))
    (tmp_path / "calendar2026.json").write_text(json.dumps(
        {"year": 2026, "rounds": [{"round": 16, "id": "monza", "name": "Italian Grand Prix"}]}))
    store = JsonSessionStore(tmp_path / "sessions", calendar_dir=tmp_path)
    [key] = store.list_sessions()
    assert key == SessionKey(2026, 16, "monza", "Q")
    assert store.event_name(key) == "Italian Grand Prix"
    assert store.laps(key)["team"].tolist() == ["X"]
    assert store.corners(key)["driver"].tolist() == ["AAA"]
    assert store.qualifying_results(key)["roundNumber"].tolist() == [16]


def test_parquet_store_matches_json_store(tmp_path):
    pytest.importorskip("pyarrow")
    from analytics.data_access import ParquetSessionStore

    part = tmp_path / "laps" / "year=2026" / "round=monza" / "session=Q"
    part.mkdir(parents=True)
    pd.DataFrame([{"driver": "AAA", "lapNumber": 1, "lapTimeSeconds": 80.0, "isValid": True}]).to_parquet(part / "data.parquet")
    dpart = tmp_path / "drivers" / "year=2026" / "round=monza" / "session=Q"
    dpart.mkdir(parents=True)
    pd.DataFrame([{"code": "AAA", "team": "X"}]).to_parquet(dpart / "data.parquet")
    (tmp_path / "cal").mkdir()
    (tmp_path / "cal" / "calendar2026.json").write_text(json.dumps(
        {"year": 2026, "rounds": [{"round": 16, "id": "monza", "name": "Italian Grand Prix"}]}))
    store = ParquetSessionStore(str(tmp_path), calendar_dir=tmp_path / "cal")
    [key] = store.list_sessions()
    assert key == SessionKey(2026, 16, "monza", "Q")
    laps = store.laps(key)
    assert laps["team"].tolist() == ["X"] and laps["lapTimeSeconds"].tolist() == [80.0]
