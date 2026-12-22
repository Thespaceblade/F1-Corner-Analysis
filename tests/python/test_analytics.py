"""Unit tests for scripts/analytics on small synthetic data (no session files needed)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from analytics import build_analytics as ba  # noqa: E402
from analytics import braking_zones as bz  # noqa: E402
from analytics import pace_model as pm  # noqa: E402
from analytics import practice as pr  # noqa: E402
from analytics import tyre_deg as td  # noqa: E402
from analytics.data_access import JsonSessionStore, SessionKey  # noqa: E402


def _corner(number, entry_d, apex_d, entry_v, min_v, exit_v=None):
    """One official-corner record, the way the pipeline emits them."""
    return {"cornerNumber": number, "entryDistance": entry_d, "apexDistance": apex_d,
            "exitDistance": apex_d + 100, "entrySpeed": entry_v, "minSpeed": min_v, "apexSpeed": min_v,
            "exitSpeed": exit_v if exit_v is not None else min_v + 60, "cornerTime": 2.0}


def test_lap_corners_keys_zones_by_corner_number():
    lap = pd.DataFrame([_corner(1, 300, 470, 300, 110), _corner(2, 470, 480, 112, 108)])
    zones = bz.lap_corners(lap)
    assert zones["zone"].tolist() == [1, 2]
    first = zones.iloc[0]
    assert first["brakingDistance"] == 170
    assert first["speedDrop"] == 190


def test_session_zones_teammate_delta_and_drops_flat_corners():
    laps = pd.DataFrame([
        {"driver": d, "team": t, "lapNumber": 1, "lapTimeSeconds": lt, "isValid": True}
        for d, t, lt in [("AAA", "X", 80.0), ("BBB", "X", 80.5), ("CCC", "Y", 81.0)]
    ])
    corners = pd.concat([
        pd.DataFrame([_corner(1, 400, 500, 300, v), _corner(2, 1000, 1050, 290, 286)]).assign(driver=d, lapNumber=1)
        for d, v in [("AAA", 110), ("BBB", 100), ("CCC", 105)]
    ])
    z = bz.session_zones(laps, corners)
    assert z["zone"].unique().tolist() == [1]  # turn 2 is flat out: no braking to compare
    z = z.set_index("driver")
    assert z.loc["AAA", "minSpeedVsMate"] == pytest.approx(10)
    assert z.loc["BBB", "minSpeedVsMate"] == pytest.approx(-10)
    assert np.isnan(z.loc["CCC", "minSpeedVsMate"])
    assert z.loc["AAA", "fieldMinSpeed"] == 105


def test_session_zones_does_not_compare_laps_from_different_conditions():
    laps = pd.DataFrame([
        {"driver": d, "team": t, "lapNumber": 1, "lapTimeSeconds": lt, "isValid": True}
        for d, t, lt in [("AAA", "X", 80.0), ("BBB", "X", 92.0), ("CCC", "Y", 80.5), ("DDD", "Y", 81.0)]
    ])
    corners = pd.concat([
        pd.DataFrame([_corner(1, 400, 500, 300, v)]).assign(driver=d, lapNumber=1)
        for d, v in [("AAA", 110), ("BBB", 80), ("CCC", 105), ("DDD", 107)]
    ])
    z = bz.session_zones(laps, corners).set_index("driver")
    assert z.loc["BBB", "minSpeed"] == 80  # the reading itself stays
    assert np.isnan(z.loc["BBB", "minSpeedDelta"])
    assert np.isnan(z.loc["AAA", "minSpeedVsMate"]) and np.isnan(z.loc["BBB", "minSpeedVsMate"])
    assert z.loc["CCC", "minSpeedVsMate"] == pytest.approx(-2)


def test_sessions_with_more_corners_than_the_track_are_not_official():
    corners = pd.DataFrame({"cornerNumber": [1, 20]})
    assert bz.matches_official_turns(corners, 20)
    assert not bz.matches_official_turns(pd.DataFrame({"cornerNumber": [1, 35]}), 20)
    assert bz.matches_official_turns(corners, None)


def test_turn_count_follows_a_one_off_venue():
    tracks = ba.load_tracks()
    assert ba.turns_at(tracks, "azerbaijan", 2025) == 20
    assert ba.turns_at(tracks, "bahrain", 2026) == ba.turns_at(tracks, "sepang", 2026)
    assert ba.turns_at(tracks, "nowhere", 2026) is None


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


def test_practice_features_are_gaps_and_blank_without_laps():
    ev = _events(2)
    laps = [("FP1", "AAA", "SOFT", 100.0), ("FP1", "BBB", "SOFT", 101.0), ("FP2", "AAA", "HARD", 99.0),
            ("FP2", "BBB", "SOFT", 120.0)]
    practice = pd.DataFrame([{"year": 2025, "round": "r2", "session": s, "driver": d, "compound": c, "best": t}
                             for s, d, c, t in laps])
    f = pm.add_features(ev, practice).set_index(["roundNumber", "driver"])
    assert f.loc[(2, "BBB"), "pracFP1"] == pytest.approx(1.0)
    assert f.loc[(2, "BBB"), "pracBest"] == pytest.approx(100 * (101 / 99 - 1))
    assert f.loc[(2, "AAA"), "pracLast"] == 0
    assert np.isnan(f.loc[(2, "BBB"), "pracLast"])  # 21% off: no representative lap in the last session
    assert f.loc[1, pr.FEATURES].isna().all().all()  # practice of one round never reaches another


def test_walk_forward_trains_only_on_earlier_events_and_ranks_well():
    res = pm.walk_forward(pm.add_features(_events()), first_test_order=202601, min_train_events=4)
    assert res.metrics["testEvents"] == 6
    assert res.metrics["model"]["spearman"] > 0.8
    assert set(res.importance["feature"]) == set(pm.FEATURES)


def test_best_times_fall_back_to_laps_when_official_times_are_missing():
    key = SessionKey(2025, 6, "miami", "Q")

    class Store:
        times = {"AAA": 86.2, "BBB": None}

        def laps(self, _):
            return pd.DataFrame({"driver": ["AAA", "BBB", "BBB"], "team": ["X", "Y", "Y"],
                                 "lapTimeSeconds": [86.0, 87.0, 80.0], "isValid": [True, True, False]})

        def qualifying_results(self, _):
            t = list(self.times.values())
            return pd.DataFrame({"driverCode": list(self.times), "teamName": ["X", "Y"],
                                 "q1Time": t, "q2Time": [None, None], "q3Time": [None, None]})

    # One driver without a time: only that driver uses laps, and only valid ones.
    assert pm._best_times(Store(), key).set_index("driver")["best"].to_dict() == {"AAA": 86.2, "BBB": 87.0}
    # No times at all: the whole session comes from laps instead of dropping out.
    Store.times = {"AAA": None, "BBB": None}
    assert pm._best_times(Store(), key).set_index("driver")["best"].to_dict() == {"AAA": 86.0, "BBB": 87.0}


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
