"""check_data_files.py: the fast JSON sanity check CI runs over public/data."""

from __future__ import annotations

import json

from conftest import load_script

check = load_script("check_data_files", "scripts/validation/check_data_files.py")


def write(base, rel, content):
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))


def calendar(*rounds):
    return {"year": 2024, "rounds": [{"round": n, "id": i, "status": s} for n, i, s in rounds]}


def test_clean_tree_passes(tmp_path):
    write(tmp_path, "calendar2024.json", calendar((1, "bahrain", "completed"), (2, "saudi-arabia", "upcoming")))
    write(tmp_path, "sessions/2024/bahrain/R/session.json", {"meta": {"year": 2024}, "laps": []})
    write(tmp_path, "tracks.json", [{"id": "bahrain"}])
    assert check.check_tree(tmp_path) == []
    assert check.main([str(tmp_path)]) == 0


def test_nan_and_broken_json_are_errors(tmp_path):
    write(tmp_path, "sessions/2024/bahrain/R/session.json", '{"meta": {"year": 2024}, "gap": NaN}')
    write(tmp_path, "season-cache/2024.json", '{"oops": ')
    errors = check.check_tree(tmp_path)
    assert len(errors) == 2
    assert any("NaN" in e for e in errors)
    assert check.main([str(tmp_path)]) == 1


def test_session_meta_must_match_folder(tmp_path):
    write(tmp_path, "sessions/2025/bahrain/Q/session.json", {"meta": {"year": 2024}})
    write(tmp_path, "sessions/2025/bahrain/R/session.json", {"laps": []})
    errors = check.check_tree(tmp_path)
    assert "sessions/2025/bahrain/Q/session.json: meta year 2024 does not match folder 2025" in errors
    assert "sessions/2025/bahrain/R/session.json: session file has no meta block" in errors


def test_calendar_rules(tmp_path):
    write(tmp_path, "calendar2026.json", calendar((1, "bahrain", "completed"), (3, "bahrain", "cancelled")))
    errors = check.check_tree(tmp_path)
    assert any("not numbered 1..2" in e for e in errors)
    assert any("duplicate round ids: ['bahrain']" in e for e in errors)
    assert any("status 'cancelled'" in e for e in errors)
