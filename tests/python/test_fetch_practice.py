"""Unit tests for scripts/data_fetching/fetch_practice.py (no network)."""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from data_fetching import fetch_practice as fp  # noqa: E402


@pytest.mark.parametrize("text, expected", [("06 - 08 Mar", date(2026, 3, 8)), ("30 Oct - 01 Nov", date(2026, 11, 1))])
def test_last_day(text, expected):
    assert fp.last_day(2026, text) == expected


def test_best_laps_per_compound_skips_out_laps():
    laps = [{"driver_number": 1, "lap_number": n, "lap_duration": t, "is_pit_out_lap": out}
            for n, t, out in [(1, 70.0, True), (2, 90.0, False), (3, None, False), (4, 88.0, False)]]
    stints = [{"driver_number": 1, "lap_start": 1, "lap_end": 3, "compound": "HARD"},
              {"driver_number": 1, "lap_start": 4, "lap_end": 5, "compound": "SOFT"}]
    rows = fp.best_laps(laps, stints, [{"driver_number": 1, "name_acronym": "AAA"}])
    assert rows == [{"driver": "AAA", "compound": "SOFT", "best": 88.0}, {"driver": "AAA", "compound": "HARD", "best": 90.0}]


def _session(meeting, key, name, day):
    return {"meeting_key": meeting, "session_key": key, "session_name": name,
            "date_start": f"{day}T12:00:00+00:00", "date_end": f"{day}T13:00:00+00:00"}


def test_fetch_year_skips_testing_and_known_rounds(tmp_path, monkeypatch):
    sessions = [
        _session(1, 10, "Practice 1", "2024-02-21"),  # pre-season testing: no race in the meeting
        _session(2, 20, "Practice 1", "2024-02-29"), _session(2, 21, "Practice 2", "2024-02-29"),
        _session(2, 22, "Race", "2024-03-02"),
    ]
    asked = []

    def fake(path, cache_dir, **params):
        if path == "sessions":
            return sessions
        asked.append((path, params["session_key"]))
        return {"laps": [{"driver_number": 1, "lap_number": 2, "lap_duration": 90.0}], "stints": [],
                "drivers": [{"driver_number": 1, "name_acronym": "AAA"}]}[path]

    monkeypatch.setattr(fp, "openf1", fake)
    have = [{"round": "bahrain", "roundNumber": 1, "session": "FP1", "laps": []}]
    out = fp.fetch_year(2024, tmp_path, have)
    assert [(s["round"], s["session"]) for s in out] == [("bahrain", "FP1"), ("bahrain", "FP2")]
    assert {key for _, key in asked} == {21}
