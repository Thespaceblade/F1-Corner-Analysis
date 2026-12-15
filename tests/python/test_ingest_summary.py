import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ingest_summary", ROOT / "scripts" / "data_fetching" / "ingest_summary.py")
ingest_summary = importlib.util.module_from_spec(spec)
sys.modules["ingest_summary"] = ingest_summary
spec.loader.exec_module(ingest_summary)

SUMMARY = {
    "calendar_changes": [{"year": 2027, "change": "~ round 1: status: 'upcoming' -> 'completed'"}],
    "fetched": [
        {"year": 2027, "round": 1, "slug": "australia", "name": "Australian Grand Prix", "session": "R"},
        {"year": 2027, "round": 1, "slug": "australia", "name": "Australian Grand Prix", "session": "Q"},
    ],
    "failed": [],
}


def test_groups_sessions_by_weekend_in_running_order():
    assert ingest_summary.fetched_weekends(SUMMARY) == [(2027, 1, "Australian Grand Prix", ["Q", "R"])]


def test_title_names_single_weekend_and_flags_failed_checks():
    assert ingest_summary.build_title(SUMMARY, 0, "2027-03-08") == "Data: 2027 Australian Grand Prix (2027-03-08)"
    assert ingest_summary.build_title(SUMMARY, 1, "2027-03-08").startswith("[checks failed] ")
    assert "calendar update" in ingest_summary.build_title({"fetched": []}, 0, "2027-03-08")


def test_body_lists_sessions_errors_and_failures():
    verification = [{"year": 2027, "check": "results", "severity": "error", "where": "round 1 R", "detail": "P1 a|b"}]
    summary = {**SUMMARY, "failed": [{"year": 2027, "round": 2, "slug": "china", "session": "S", "error": "no data"}]}
    body = ingest_summary.build_body(summary, verification, 1, 1, [2027], "https://example.test/run")
    assert "Checks failed: 1 error(s)" in body
    assert "| 2027 | 1 | Australian Grand Prix | Qualifying, Race |" in body
    assert "2027 round 2 china S: no data" in body
    assert "P1 a\\|b" in body
    assert "lib/calendarData.ts" in body
    assert "https://example.test/run" in body


def test_body_when_all_clear():
    body = ingest_summary.build_body(SUMMARY, [], 0, 0, [], None)
    assert body.startswith("Checks passed against Jolpica with 0 warning(s).")
    assert "could not be fetched" not in body


def test_detects_calendar_files_the_app_does_not_import(tmp_path):
    (tmp_path / "calendar2026.json").write_text("{}")
    (tmp_path / "calendar2027.json").write_text("{}")
    ts = tmp_path / "calendarData.ts"
    ts.write_text("import calendar2026 from '../public/data/calendar2026.json'\n")
    assert ingest_summary.missing_calendar_imports(ts, tmp_path) == [2027]
