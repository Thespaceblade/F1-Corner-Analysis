"""backfill_seasons.py: slugs, calendar building and the "is this session
already good" check that keeps the weekly job idempotent."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from conftest import load_script

backfill = load_script("backfill_seasons", "scripts/data_fetching/backfill_seasons.py")

UTC = timezone.utc


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(backfill, "DATA_DIR", tmp_path)
    monkeypatch.setattr(backfill, "SESSIONS_DIR", tmp_path / "sessions")
    return tmp_path


def weekend(rnd=1, slug="bahrain", race_start=datetime(2024, 3, 2, 15, tzinfo=UTC), sprint=False, **kw):
    fields = dict(round=rnd, slug=slug, name="Bahrain Grand Prix", location="Sakhir", country="Bahrain",
                  official_name="FORMULA 1 GULF AIR BAHRAIN GRAND PRIX 2024",
                  first_day=race_start - timedelta(days=2) if race_start else None,
                  race_start=race_start, is_sprint=sprint)
    fields.update(kw)
    return backfill.Weekend(**fields)


@pytest.mark.parametrize(
    ("name", "location", "slug"),
    [("British Grand Prix", "Silverstone", "great-britain"),
     ("São Paulo Grand Prix", "São Paulo", "brazil"),
     ("Spanish Grand Prix", "Madrid", "madrid"),  # 2026 venue move wins over the name
     ("Spanish Grand Prix", "Barcelona", "spain"),
     ("Kyalami Grand Prix", "Johannesburg", "kyalami"),
     ("Grand Prix", "Some Town", "some-town")],
)
def test_slug_for_event(name, location, slug):
    assert backfill.slug_for_event(name, location) == slug


def test_slugify_strips_accents_and_symbols():
    assert backfill.slugify("  Émilia-Romagna  G.P. ") == "emilia-romagna-g-p"


def test_format_date_range():
    d = lambda m, day: datetime(2024, m, day, tzinfo=UTC)  # noqa: E731
    assert backfill.format_date_range(d(3, 1), d(3, 3)) == "01 - 03 Mar"
    assert backfill.format_date_range(d(3, 29), d(4, 1)) == "29 Mar - 01 Apr"
    assert backfill.format_date_range(None, d(3, 3)) == ""


def test_is_completed_waits_four_hours_after_the_start():
    w = weekend()
    assert not backfill.is_completed(w, w.race_start + timedelta(hours=3))
    assert backfill.is_completed(w, w.race_start + timedelta(hours=5))
    assert not backfill.is_completed(weekend(race_start=None), datetime(2030, 1, 1, tzinfo=UTC))


def test_expected_sessions_adds_sprint_codes_first():
    assert backfill.expected_sessions(weekend(), ["Q", "R"]) == ["Q", "R"]
    assert backfill.expected_sessions(weekend(sprint=True), ["Q", "R"]) == ["S", "SQ", "Q", "R"]
    assert backfill.expected_sessions(weekend(sprint=True), ["SQ", "Q", "R"]) == ["S", "SQ", "Q", "R"]


def test_json_safe_replaces_nan_and_infinity():
    value = {"a": math.nan, "b": [1.0, math.inf, {"c": -math.inf}], "d": "x", "e": (2, math.nan)}
    assert backfill._json_safe(value) == {"a": None, "b": [1.0, None, {"c": None}], "d": "x", "e": [2, None]}
    json.dumps(backfill._json_safe(value), allow_nan=False)


def test_ts_parses_naive_and_missing_values():
    assert backfill._ts("2024-03-02 15:00") == datetime(2024, 3, 2, 15, tzinfo=UTC)
    assert backfill._ts(None) is None
    assert backfill._ts(float("nan")) is None


# -------------------------------------------------------------------- calendar


def test_build_calendar_keeps_hand_added_fields(data_dir):
    (data_dir / "calendar2024.json").write_text(json.dumps({"rounds": [
        {"round": 1, "id": "bahrain", "status": "upcoming", "countryCode": "bh", "trackImage": "/img/bahrain.svg"},
    ]}))
    now = datetime(2024, 3, 5, tzinfo=UTC)
    later = datetime(2024, 3, 9, 17, tzinfo=UTC)
    cal = backfill.build_calendar(2024, [
        weekend(),
        weekend(rnd=2, slug="saudi-arabia", name="Saudi Arabian Grand Prix", location="Jeddah",
                country="Saudi Arabia", race_start=later, sprint=True),
    ], now)
    first, second = cal["rounds"]
    assert first["status"] == "completed"
    assert first["trackImage"] == "/img/bahrain.svg"
    assert first["date"] == "29 Feb - 02 Mar"
    assert second == {**second, "status": "upcoming", "countryCode": "sa", "sprint": True}


def test_write_calendar_reports_changes_and_honours_dry_run(data_dir):
    path = data_dir / "calendar2024.json"
    before = {"year": 2024, "rounds": [
        {"round": 1, "id": "bahrain", "name": "Bahrain Grand Prix", "status": "upcoming"},
        {"round": 5, "id": "old", "name": "Old GP", "status": "upcoming"},
    ]}
    path.write_text(json.dumps(before))
    after = {"year": 2024, "rounds": [
        {"round": 1, "id": "bahrain", "name": "Bahrain Grand Prix", "status": "completed"},
        {"round": 2, "id": "saudi-arabia", "name": "Saudi Arabian Grand Prix", "status": "upcoming"},
    ]}
    changes = backfill.write_calendar(2024, after, dry_run=True)
    assert changes == [
        "  ~ round 1: status: 'upcoming' -> 'completed'",
        "  + round 2: saudi-arabia (upcoming)",
        "  - round 5: old removed (not in official schedule)",
    ]
    assert json.loads(path.read_text()) == before
    backfill.write_calendar(2024, after, dry_run=False)
    assert json.loads(path.read_text()) == after
    assert backfill.write_calendar(2024, after, dry_run=False) == []


# ------------------------------------------------------------- session_is_good


def put(data_dir, code, payload):
    path = data_dir / "sessions" / "2024" / "bahrain" / code / "session.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload))


@pytest.mark.parametrize(
    ("code", "payload", "good"),
    [("R", {"meta": {"status": "ok"}, "raceResults": [{"driverCode": "VER"}]}, True),
     ("R", {"raceResults": []}, False),
     ("R", {"meta": {"status": "error"}, "raceResults": [{}]}, False),
     ("Q", {"qualifyingResults": [{}]}, True),
     ("SQ", {"laps": [{}]}, True),
     ("Q", {}, False),
     ("R", "{broken", False)],
)
def test_session_is_good(data_dir, code, payload, good):
    put(data_dir, code, payload)
    assert backfill.session_is_good(2024, "bahrain", code) is good


def test_session_is_good_missing_file(data_dir):
    assert backfill.session_is_good(2024, "bahrain", "R") is False


@pytest.mark.parametrize("empty", [True, False])
def test_unpublished_schedule(data_dir, monkeypatch, empty):
    """January: the new year has no schedule yet, which is not a failure."""

    def no_schedule(year):
        if empty:
            return []
        raise ValueError("Failed to load any schedule data.")

    monkeypatch.setattr(backfill, "load_schedule", no_schedule)
    summary = data_dir / "summary.json"
    assert backfill.main(["--years", "2027", "--summary-json", str(summary)]) == 0
    assert json.loads(summary.read_text()) == {"calendar_changes": [], "fetched": [], "failed": []}
    assert not (data_dir / "calendar2027.json").exists()

    # For a season we already have, it is one, and the calendar stays as it was.
    (data_dir / "calendar2026.json").write_text('{"rounds": []}')
    with pytest.raises(SystemExit, match="2026 schedule"):
        backfill.main(["--years", "2026"])
    assert (data_dir / "calendar2026.json").read_text() == '{"rounds": []}'
