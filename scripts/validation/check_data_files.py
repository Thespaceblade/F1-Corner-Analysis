#!/usr/bin/env python3
"""Fast structural check of everything under public/data, run in CI.

Fails when a JSON file does not parse, contains NaN or Infinity (Python's
json module writes those, browsers refuse them), or when a session file is
not where its own metadata says it belongs. The slower comparison against
official results lives in verify_season_data.py.

Usage: python scripts/validation/check_data_files.py [data_dir]
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SESSION_CODES = {"FP1", "FP2", "FP3", "Q", "SQ", "S", "R"}
CALENDAR_NAME = re.compile(r"^calendar(\d{4})\.json$")


def _reject_constant(name: str):
    raise ValueError(f"invalid JSON constant {name}")


def load_strict(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def check_session(path: Path, payload, sessions_dir: Path) -> list[str]:
    rel = path.relative_to(sessions_dir).parts
    if len(rel) != 4 or not rel[0].isdigit() or rel[2] not in SESSION_CODES:
        return []  # not a sessions/{year}/{slug}/{code}/session.json file
    if not isinstance(payload, dict):
        return ["session file is not a JSON object"]
    meta = payload.get("meta")
    if not isinstance(meta, dict):
        return ["session file has no meta block"]
    problems = []
    year = meta.get("year")
    if year is not None and str(year) != rel[0]:
        problems.append(f"meta year {year} does not match folder {rel[0]}")
    return problems


def check_calendar(path: Path, payload) -> list[str]:
    rounds = payload.get("rounds") if isinstance(payload, dict) else None
    if not isinstance(rounds, list):
        return ["calendar has no rounds list"]
    problems = []
    numbers = [r.get("round") for r in rounds]
    if numbers != list(range(1, len(rounds) + 1)):
        problems.append(f"rounds are not numbered 1..{len(rounds)} in order: {numbers}")
    ids = [r.get("id") for r in rounds]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        problems.append(f"duplicate round ids: {dupes}")
    for r in rounds:
        if r.get("status") not in ("completed", "upcoming"):
            problems.append(f"round {r.get('round')} has status {r.get('status')!r}")
    return problems


def check_tree(data_dir: Path) -> list[str]:
    sessions_dir = data_dir / "sessions"
    errors: list[str] = []
    for path in sorted(data_dir.rglob("*.json")):
        rel = path.relative_to(data_dir)
        try:
            payload = load_strict(path)
        except (ValueError, UnicodeDecodeError) as exc:
            errors.append(f"{rel}: {exc}")
            continue
        problems: list[str] = []
        if path.name == "session.json" and sessions_dir in path.parents:
            problems = check_session(path, payload, sessions_dir)
        elif path.parent == data_dir and CALENDAR_NAME.match(path.name):
            problems = check_calendar(path, payload)
        errors.extend(f"{rel}: {p}" for p in problems)
    return errors


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    data_dir = Path(args[0]) if args else ROOT / "public" / "data"
    errors = check_tree(data_dir)
    count = sum(1 for _ in data_dir.rglob("*.json"))
    for line in errors:
        print(f"::error::{line}" if os.environ.get("GITHUB_ACTIONS") else line)
    print(f"Checked {count} JSON files under {data_dir}: {len(errors)} problem(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
