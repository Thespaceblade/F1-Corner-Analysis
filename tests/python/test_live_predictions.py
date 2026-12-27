"""Live qualifying predictions: when each step is due, what counts, and how it is scored."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from conftest import ROOT

sys.path.insert(0, str(ROOT))

from scripts.analytics import live_predictions as lp  # noqa: E402
from scripts.analytics import pace_model as pm  # noqa: E402


def _utc(day, hour, minute=0):
    return datetime(2027, 3, day, hour, minute, tzinfo=timezone.utc)


def _session(code, day, hour, length=1.0):
    start = _utc(day, hour)
    return {"key": day * 100 + hour, "start": lp.iso(start), "end": lp.iso(start + timedelta(hours=length))}


def _weekend(sprint=False):
    if sprint:
        sessions = {"FP1": _session("FP1", 12, 11), "SQ": _session("SQ", 12, 15)}
    else:
        sessions = {"FP1": _session("FP1", 12, 11), "FP2": _session("FP2", 12, 15), "FP3": _session("FP3", 13, 12)}
    return lp.Weekend(2027, 1, "bahrain", "Bahrain Grand Prix",
                      {**sessions, "Q": _session("Q", 13, 16), "R": _session("R", 14, 15, 2)})


def _publish(root, weekend, stage, stored):
    lp._write(root / weekend.id / f"{stage}.json", {"year": 2027, "round": "bahrain", "roundNumber": 1, "stage": stage,
                                                    "event": weekend.event, "qualifyingStart": weekend.sessions["Q"]["start"],
                                                    "predictions": []})
    path = root / lp.STORED_FILE
    times = json.loads(path.read_text()) if path.exists() else {}
    lp._write(path, {**times, f"{weekend.id}/{stage}.json": lp.iso(stored)})


def _due(weekend, root, now):
    return lp.make_plan([weekend], lp.Published(root), now)


def test_weekends_are_numbered_without_testing_or_cancelled_rounds():
    def session(meeting, name, day, cancelled=False):
        return {"meeting_key": meeting, "session_key": meeting * 10, "session_name": name, "is_cancelled": cancelled,
                "date_start": f"2027-03-{day:02}T15:00:00+00:00", "date_end": f"2027-03-{day:02}T16:00:00+00:00"}

    sessions = [session(1, "Day 1", 1), session(3, "Race", 21), session(2, "Race", 14, cancelled=True),
                session(4, "Race", 28), session(4, "Qualifying", 27)]
    meetings = [{"meeting_key": 1, "meeting_name": "Pre-Season Testing"},
                {"meeting_key": 2, "meeting_name": "Bahrain Grand Prix", "location": "Sakhir"},
                {"meeting_key": 3, "meeting_name": "Australian Grand Prix", "location": "Melbourne"},
                {"meeting_key": 4, "meeting_name": "Spanish Grand Prix", "location": "Madrid"}]
    weekends = lp.weekends_from_openf1(sessions, meetings, 2027)
    assert [(w.round_number, w.round) for w in weekends] == [(1, "australia"), (2, "madrid")]


def test_early_then_final_then_score(tmp_path):
    w = _weekend()
    plan = _due(w, tmp_path, _utc(12, 12))
    assert not plan.due and plan.next_at == w.opens("early") == _utc(12, 16, 33)
    assert _due(w, tmp_path, _utc(12, 17)).publish == [(w, "early")]
    _publish(tmp_path, w, "early", _utc(12, 17))
    assert _due(w, tmp_path, _utc(12, 18)).next_at == w.opens("final") == _utc(13, 13, 33)
    assert _due(w, tmp_path, _utc(13, 14)).publish == [(w, "final")]
    _publish(tmp_path, w, "final", _utc(13, 14))
    plan = _due(w, tmp_path, _utc(13, 15))
    assert not plan.due and plan.next_at == w.score_from == _utc(13, 17, 33)
    assert _due(w, tmp_path, _utc(13, 18)).score == [w]


def test_a_late_run_goes_straight_to_the_final_prediction(tmp_path):
    w = _weekend()
    assert _due(w, tmp_path, _utc(13, 14)).publish == [(w, "final")]


def test_nothing_is_published_once_qualifying_is_about_to_start(tmp_path):
    w = _weekend()
    for now in (w.closes, w.start("Q"), _utc(14, 10)):
        assert not _due(w, tmp_path, now).due


def test_sprint_weekends_have_one_prediction_from_fp1_and_sprint_qualifying():
    assert _weekend(sprint=True).stages() == {"final": ["FP1", "SQ"]}


def test_a_cancelled_final_practice_leaves_the_early_prediction_standing(tmp_path):
    w = _weekend()
    del w.sessions["FP3"]
    _publish(tmp_path, w, "early", _utc(12, 17))
    assert not _due(w, tmp_path, _utc(13, 14)).due
    assert lp.Published(tmp_path).counted(w) == "early"


def test_predictions_stored_after_the_start_do_not_count(tmp_path):
    w = _weekend()
    _publish(tmp_path, w, "early", _utc(12, 17))
    _publish(tmp_path, w, "final", w.start("Q"))
    assert lp.Published(tmp_path).counted(w) == "early"
    index = lp.build_index([w], lp.Published(tmp_path), _utc(13, 18))
    assert [r["stage"] for r in index["rounds"]] == ["early"]

    # Without a storage time there is no proof of when it was made.
    (tmp_path / lp.STORED_FILE).unlink()
    assert lp.Published(tmp_path).counted(w) is None
    assert lp.build_index([w], lp.Published(tmp_path), _utc(13, 18))["rounds"] == []


def test_publish_refuses_after_the_start(tmp_path, monkeypatch):
    w = _weekend()
    monkeypatch.setattr(lp, "before", lambda *a: None)
    monkeypatch.setattr(lp, "predict", lambda *a: (None, None))
    with pytest.raises(RuntimeError, match="has started"):
        lp.publish(w, "final", [w], None, tmp_path, tmp_path, lambda: w.start("Q"))
    assert not (tmp_path / w.id).exists()


def test_plan_falls_back_to_the_saved_schedule_while_openf1_is_closed(tmp_path, monkeypatch):
    w = _weekend()
    lp._write(tmp_path / "index.json", lp.build_index([w], lp.Published(tmp_path), _utc(1, 0)))

    def closed(*args, **kwargs):
        raise lp.OpenF1Error("HTTP 401")

    monkeypatch.setattr(lp, "openf1", closed)
    weekends, changed = lp.current_schedule(tmp_path, _utc(13, 12, 30), tmp_path)
    assert (weekends, changed) == ([w], False)


def test_score_compares_with_the_classification():
    pred = {"year": 2027, "round": "bahrain", "stage": "final", "predictions": [
        {"position": i, "driver": d, "team": "T", "gapPct": g, "teamForm": 1.0, "lastEvent": 1.0}
        for i, (d, g) in enumerate([("AAA", 0.0), ("BBB", 0.5), ("CCC", 1.0), ("DNS", 1.2), ("SLO", 1.5)], start=1)]}
    times = pd.DataFrame([("BBB", 1, 0.0), ("AAA", 2, 0.2), ("CCC", 3, 1.0), ("SLO", 4, 30.0)],
                         columns=["driver", "position", "gapPct"])
    score = lp.score_payload(pred, times, _utc(13, 18))
    assert score["pole"] == "BBB" and score["model"]["poleHit"] is False
    assert score["driversScored"] == 3  # no time for DNS, and SLO is too far off to count
    assert score["model"]["maePct"] == pytest.approx((0.2 + 0.5 + 0.0) / 3, abs=1e-3)
    assert score["model"]["top10"] == 4
    json.dumps(score, allow_nan=False)
    with pytest.raises(lp.NoDataYet):
        lp.score_payload(pred, times.iloc[0:0], _utc(13, 18))


def test_features_for_an_unrun_qualifying_match_the_ones_built_afterwards():
    rows = []
    for n in range(1, 13):
        for i in range(20):
            rows.append({"driver": f"D{i:02}", "team": f"T{i // 2}", "best": 80 + i / 10, "gapPct": i / 10 + (n * i % 7) / 20,
                         "year": 2026, "round": f"r{n}", "roundNumber": n, "session": "Q", "event": f"E{n}"})
    events = pd.DataFrame(rows)
    blank = events.assign(gapPct=events["gapPct"].where(events["roundNumber"] < 12))
    order = 2026 * 100 + 12
    keys = ["driver", *pm.FEATURES]
    done, ahead = (f[f["order"] == order][keys].sort_values("driver").reset_index(drop=True)
                   for f in (pm.add_features(events), pm.add_features(blank, predict_order=order)))
    assert len(ahead) == 20
    pd.testing.assert_frame_equal(done, ahead, check_dtype=False)
