"""OpenF1/Jolpica fallback source: parsing helpers, HTTP cache and retries,
race control parsing and results mapping. No network access."""

from __future__ import annotations

import io
import json
import urllib.error

import numpy as np
import pandas as pd
import pytest

from fastf1_pipeline import openf1 as of1


# ------------------------------------------------------------ parsing helpers


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("1:29.708", 89.708), ("89.708", 89.708), ("+5.123", 5.123), ("1:02:03.5", 3723.5)],
)
def test_laptime_parses_minutes_and_gaps(text, seconds):
    assert of1._laptime(text).total_seconds() == pytest.approx(seconds)


@pytest.mark.parametrize("text", [None, "", "DNF", "1:xx.1"])
def test_laptime_bad_input_is_nat(text):
    assert pd.isna(of1._laptime(text))


def test_td_handles_numbers_none_and_nan():
    assert of1._td(1.5) == pd.Timedelta(seconds=1.5)
    assert of1._td("2") == pd.Timedelta(seconds=2)
    assert pd.isna(of1._td(None))
    assert pd.isna(of1._td(float("nan")))
    assert pd.isna(of1._td("fast"))


def test_dt_always_returns_utc():
    assert of1._dt("2024-03-02T15:00:00+03:00") == pd.Timestamp("2024-03-02T12:00:00Z")
    assert of1._dt("2024-03-02T12:00:00") == pd.Timestamp("2024-03-02T12:00:00Z")
    assert of1._dt(None) is None
    assert of1._dt("not a date") is None


def test_add_distance_integrates_speed_over_time():
    frame = of1.TelemetryFrame({
        "Time": pd.to_timedelta([0.0, 1.0, 2.0, 3.0], unit="s"),
        "Speed": [360.0, 360.0, 180.0, 180.0],  # 100 m/s then 50 m/s
    })
    out = frame.add_distance()
    assert isinstance(out, of1.TelemetryFrame)
    assert out["Distance"].tolist() == pytest.approx([0.0, 100.0, 150.0, 200.0])
    assert "Distance" not in frame.columns  # original untouched


def test_add_distance_on_empty_frame():
    frame = of1.TelemetryFrame({"Time": pd.to_timedelta([], unit="s"), "Speed": []})
    assert frame.add_distance()["Distance"].tolist() == []


# ------------------------------------------------------------------ HTTP layer


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(of1.time, "sleep", lambda s: None)
    of1._last_call.clear()


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "err", {}, None)


def test_get_json_caches_to_disk(tmp_path, monkeypatch, no_sleep):
    calls = []

    def fake_urlopen(req, timeout):
        calls.append(req.full_url)
        return FakeResponse(json.dumps([{"lap_number": 1}]).encode())

    monkeypatch.setattr(of1.urllib.request, "urlopen", fake_urlopen)
    first = of1.openf1("laps", tmp_path, session_key=9472, driver_number=1)
    second = of1.openf1("laps", tmp_path, session_key=9472, driver_number=1)
    assert first == second == [{"lap_number": 1}]
    assert calls == ["https://api.openf1.org/v1/laps?session_key=9472&driver_number=1"]
    assert list((tmp_path / "openf1").iterdir())


def test_get_json_404_means_empty(tmp_path, monkeypatch, no_sleep):
    def fake_urlopen(req, timeout):
        raise _http_error(404)

    monkeypatch.setattr(of1.urllib.request, "urlopen", fake_urlopen)
    assert of1.openf1("laps", tmp_path, session_key=1) == []


def test_get_json_retries_rate_limits_and_server_errors(tmp_path, monkeypatch, no_sleep):
    answers = [_http_error(429), _http_error(502), FakeResponse(b'{"MRData": {"total": "0"}}')]

    def fake_urlopen(req, timeout):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(of1.urllib.request, "urlopen", fake_urlopen)
    assert of1.jolpica("2024/1/results.json", tmp_path) == {"total": "0"}
    assert answers == []


def test_get_json_gives_up_on_other_http_errors(tmp_path, monkeypatch, no_sleep):
    def fake_urlopen(req, timeout):
        raise _http_error(401)

    monkeypatch.setattr(of1.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(of1.OpenF1Error, match="HTTP 401"):
        of1.openf1("laps", tmp_path, session_key=1)


def test_get_json_gives_up_after_network_failures(tmp_path, monkeypatch, no_sleep):
    def fake_urlopen(req, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(of1.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(of1.OpenF1Error, match="connection refused"):
        of1.openf1("laps", tmp_path, session_key=1)


def test_openf1_error_payload_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(of1, "_get_json", lambda *a, **k: {"detail": "rate limited"})
    with pytest.raises(of1.OpenF1Error, match="rate limited"):
        of1.openf1("laps", tmp_path)


# ------------------------------------------------------------- session logic


def make_session(monkeypatch, code="R", openf1_data=None, jolpica_data=None):
    """An OpenF1Session with its HTTP helpers replaced by canned answers."""
    openf1_data = openf1_data or {}
    jolpica_data = jolpica_data or {}
    monkeypatch.setattr(of1, "openf1", lambda path, cache_dir, **params: openf1_data.get(path, []))
    monkeypatch.setattr(of1, "jolpica", lambda path, cache_dir: jolpica_data[path])
    session = of1.OpenF1Session(2024, 1, code, cache_dir=None)
    session.session_key = 9472
    session.t0 = pd.Timestamp("2024-03-02T15:00:00Z")
    session.info = {"date_end": "2024-03-02T17:00:00+00:00"}
    session.drivers = {1: {"code": "VER", "team": "Red Bull Racing"}, 44: {"code": "HAM", "team": "Mercedes"}}
    return session


def rc(minute: int, **fields) -> dict:
    return {"date": f"2024-03-02T15:{minute:02d}:00+00:00", **fields}


def test_track_status_intervals_from_race_control(monkeypatch):
    messages = [
        rc(30, message="CHEQUERED FLAG"),  # ignored
        rc(10, message="SAFETY CAR DEPLOYED"),
        rc(15, flag="CLEAR", scope="Track", message="TRACK CLEAR"),
        rc(20, flag="YELLOW", scope="Sector", sector=4, message="YELLOW IN TRACK SECTOR 4"),
        rc(21, flag="CLEAR", scope="Sector", sector=4, message="CLEAR IN TRACK SECTOR 4"),
        rc(40, message="VIRTUAL SAFETY CAR DEPLOYED"),
        rc(42, message="VIRTUAL SAFETY CAR ENDING"),
        rc(50, flag="RED", scope="Track", message="RED FLAG"),
    ]
    session = make_session(monkeypatch, openf1_data={"race_control": messages})
    got = [(a.minute if a.hour == 15 else None, b.hour * 60 + b.minute - 900, kind) for a, b, kind in session._track_status_intervals()]
    assert (10, 15, of1.SC) in got
    assert (20, 21, of1.YELLOW) in got
    assert (40, 42, of1.VSC) in got
    # Red flag never cleared: runs to the end of the session (17:00).
    assert (50, 120, of1.RED) in got
    assert len(got) == 4


def test_deleted_laps_skips_reinstated(monkeypatch):
    messages = [
        rc(1, message="CAR 44 (HAM) TIME 1:31.000 DELETED - TRACK LIMITS AT TURN 4 LAP 12 15:01:00"),
        rc(2, message="CAR 1 (VER) LAP 7 TIME DELETED"),
        rc(3, message="CAR 16 (LEC) LAP 3 TIME 1:30.0 REINSTATED"),
        rc(4, message="BLUE FLAG FOR CAR 2"),
    ]
    session = make_session(monkeypatch, openf1_data={"race_control": messages})
    assert session._deleted_laps() == {(44, 12), (1, 7)}


def _jolpica_race(key: str, rows: list[dict]) -> dict:
    return {"RaceTable": {"Races": [{key: rows}]}}


def test_race_results_come_from_jolpica(monkeypatch):
    rows = [
        {"number": "1", "position": "1", "positionText": "1", "grid": "1", "status": "Finished", "points": "26",
         "laps": "57", "Time": {"millis": "5504742", "time": "1:31:44.742"},
         "Driver": {"code": "VER"}, "Constructor": {"name": "Red Bull"}},
        {"number": "44", "position": "2", "positionText": "2", "grid": "9", "status": "Finished", "points": "18",
         "laps": "57", "Time": {"time": "+22.457"}, "Driver": {"code": "HAM"}, "Constructor": {"name": "Mercedes"}},
        {"number": "99", "position": "3", "positionText": "R", "grid": "0", "status": "Engine", "points": "0",
         "laps": "10", "Driver": {}, "Constructor": {"name": "Other"}},
    ]
    session = make_session(monkeypatch, jolpica_data={"2024/1/results.json": _jolpica_race("Results", rows)})
    session._load_results()
    res = session.results
    assert res["Abbreviation"].tolist()[:2] == ["VER", "HAM"]
    assert pd.isna(res.loc[2, "Abbreviation"])
    assert res["TeamName"].tolist() == ["Red Bull Racing", "Mercedes", "Other"]
    assert res.loc[0, "Time"] == pd.Timedelta(milliseconds=5504742)
    assert res.loc[1, "Time"] == pd.Timedelta(seconds=22.457)
    assert pd.isna(res.loc[2, "Time"])
    assert res["Points"].tolist() == [26.0, 18.0, 0.0]
    assert res.loc[2, "ClassifiedPosition"] == "R"


def test_qualifying_results_parse_each_part(monkeypatch):
    rows = [{"number": "1", "position": "1", "Q1": "1:30.031", "Q2": "1:29.374", "Q3": "1:29.179",
             "Driver": {"code": "VER"}, "Constructor": {"name": "Red Bull"}}]
    session = make_session(monkeypatch, code="Q", jolpica_data={"2024/1/qualifying.json": _jolpica_race("QualifyingResults", rows)})
    session._load_results()
    row = session.results.iloc[0]
    assert row["Q3"].total_seconds() == pytest.approx(89.179)
    assert row["Q1"].total_seconds() == pytest.approx(90.031)


def test_blank_qualifying_times_are_filled_from_openf1(monkeypatch):
    def official(number, position, code, *times):
        return {"number": number, "position": position, "Driver": {"code": code}, "Constructor": {"name": "Team"},
                **dict(zip(("Q1", "Q2", "Q3"), times))}

    # Miami 2025: Jolpica had every driver, with "" for every time.
    rows = [official("1", "1", "VER", "", "", ""), official("44", "2", "HAM", "1:30.500", "", ""), official("6", "3", "HAD")]
    openf1_rows = [
        {"driver_number": 1, "position": 2, "duration": [86.87, 86.643, 86.204]},
        {"driver_number": 44, "position": 1, "duration": [80.0, 80.0, 80.0]},
        {"driver_number": 6, "position": None, "duration": [None, 88.941, 88.789]},
    ]
    session = make_session(monkeypatch, code="Q", openf1_data={"session_result": openf1_rows},
                           jolpica_data={"2024/1/qualifying.json": _jolpica_race("QualifyingResults", rows)})
    session._load_results()
    res = session.results
    seconds = [[None if pd.isna(t) else t.total_seconds() for t in row] for row in res[["Q1", "Q2", "Q3"]].to_numpy().tolist()]
    assert seconds == [[86.87, 86.643, 86.204], [90.5, None, None], [None, 88.941, 88.789]]
    assert res["Position"].tolist() == [1.0, 2.0, 3.0]


def test_sprint_qualifying_falls_back_to_openf1_session_result(monkeypatch):
    rows = [
        {"driver_number": 1, "position": 1, "duration": [90.1, 89.5, 89.0]},
        {"driver_number": 44, "position": None, "dns": True, "duration": None},
    ]
    session = make_session(monkeypatch, code="SQ", openf1_data={"session_result": rows})
    session._load_results()
    res = session.results
    assert res["Status"].tolist() == ["Finished", "Did not start"]
    assert res.loc[0, "Q3"] == pd.Timedelta(seconds=89.0)
    assert np.isnan(res.loc[1, "Position"])
