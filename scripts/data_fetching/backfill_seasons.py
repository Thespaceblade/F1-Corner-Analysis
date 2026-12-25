#!/usr/bin/env python3
"""
Pull every race weekend for one or more seasons and keep the calendars in sync.

For each year it:
  1. Reads the official schedule from FastF1 and writes/updates
     public/data/calendar{year}.json (round order, names, dates, sprint format,
     completed/upcoming status).
  2. Works out which sessions each completed weekend should have
     (Q and R, plus SQ and S on sprint weekends).
  3. Fetches only the sessions that are missing or broken on disk, unless
     --force is given.

Runs are idempotent, so the same command works for a first backfill and for a
scheduled job after every race weekend.

Examples:
  python scripts/data_fetching/backfill_seasons.py --years 2024 2025 2026
  python scripts/data_fetching/backfill_seasons.py --years 2026 --calendar-only
  python scripts/data_fetching/backfill_seasons.py --years 2024 --dry-run
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastf1_pipeline import PipelineConfig, SessionIdentifier, build_session_payload, fetch_session  # noqa: E402
from fastf1_pipeline.openf1 import fetch_session_openf1  # noqa: E402

try:
    import fastf1  # type: ignore
except ImportError:  # pragma: no cover
    fastf1 = None  # type: ignore

for name in ("fastf1", "fastf1.core", "fastf1.req", "fastf1.api", "fastf1.ergast"):
    logging.getLogger(name).setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "public" / "data"
SESSIONS_DIR = DATA_DIR / "sessions"

# Slugs the app already uses. Keyed on lower-cased EventName.
EVENT_NAME_SLUGS: dict[str, str] = {
    "australian grand prix": "australia",
    "chinese grand prix": "china",
    "japanese grand prix": "japan",
    "bahrain grand prix": "bahrain",
    "saudi arabian grand prix": "saudi-arabia",
    "miami grand prix": "miami",
    "emilia romagna grand prix": "emilia-romagna",
    "monaco grand prix": "monaco",
    "spanish grand prix": "spain",
    "barcelona grand prix": "barcelona-catalunya",
    "canadian grand prix": "canada",
    "austrian grand prix": "austria",
    "british grand prix": "great-britain",
    "belgian grand prix": "belgium",
    "hungarian grand prix": "hungary",
    "dutch grand prix": "netherlands",
    "italian grand prix": "italy",
    "azerbaijan grand prix": "azerbaijan",
    "singapore grand prix": "singapore",
    "united states grand prix": "united-states",
    "mexico city grand prix": "mexico",
    "são paulo grand prix": "brazil",
    "sao paulo grand prix": "brazil",
    "las vegas grand prix": "las-vegas",
    "qatar grand prix": "qatar",
    "abu dhabi grand prix": "abu-dhabi",
}

# A location overrides the name when one GP name moves venue (Spain 2026).
LOCATION_SLUGS: dict[str, str] = {"madrid": "madrid"}

COUNTRY_CODES: dict[str, str] = {
    "australia": "au", "china": "cn", "japan": "jp", "bahrain": "bh",
    "saudi arabia": "sa", "united states": "us", "usa": "us", "italy": "it",
    "monaco": "mc", "spain": "es", "canada": "ca", "austria": "at",
    "united kingdom": "gb", "great britain": "gb", "uk": "gb", "belgium": "be",
    "hungary": "hu", "netherlands": "nl", "azerbaijan": "az",
    "singapore": "sg", "mexico": "mx", "brazil": "br", "qatar": "qa",
    "united arab emirates": "ae", "uae": "ae", "abu dhabi": "ae",
}

SPRINT_FORMATS = {"sprint", "sprint_shootout", "sprint_qualifying"}


@dataclass(slots=True)
class Weekend:
    round: int
    slug: str
    name: str
    location: str
    country: str
    official_name: str
    first_day: datetime | None
    race_start: datetime | None
    is_sprint: bool


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _ts(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        import pandas as pd  # type: ignore

        if pd.isna(value):
            return None
        stamp = pd.Timestamp(value)
        if stamp.tzinfo is None:
            stamp = stamp.tz_localize("UTC")
        return stamp.to_pydatetime()
    except Exception:
        return None


def slug_for_event(name: str, location: str) -> str:
    loc = location.strip().lower()
    if loc in LOCATION_SLUGS:
        return LOCATION_SLUGS[loc]
    key = name.strip().lower()
    if key in EVENT_NAME_SLUGS:
        return EVENT_NAME_SLUGS[key]
    return slugify(key.replace("grand prix", "")) or slugify(location)


def load_schedule(year: int) -> list[Weekend]:
    if fastf1 is None:
        raise SystemExit("fastf1 is not installed. Run: pip install fastf1")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        schedule = fastf1.get_event_schedule(year, include_testing=False)

    weekends: list[Weekend] = []
    for _, ev in schedule.iterrows():
        round_number = int(ev["RoundNumber"])
        if round_number <= 0:
            continue
        name = str(ev.get("EventName") or "")
        location = str(ev.get("Location") or "")
        session_dates = [_ts(ev.get(f"Session{i}DateUtc")) for i in range(1, 6)]
        session_names = [str(ev.get(f"Session{i}") or "") for i in range(1, 6)]
        race_start = None
        for label, when in zip(session_names, session_dates):
            if label.lower() == "race":
                race_start = when
        first_day = next((d for d in session_dates if d is not None), None)
        weekends.append(
            Weekend(
                round=round_number,
                slug=slug_for_event(name, location),
                name=name,
                location=location,
                country=str(ev.get("Country") or ""),
                official_name=str(ev.get("OfficialEventName") or ""),
                first_day=first_day,
                race_start=race_start or _ts(ev.get("EventDate")),
                is_sprint=str(ev.get("EventFormat") or "").lower() in SPRINT_FORMATS,
            )
        )
    weekends.sort(key=lambda w: w.round)
    return weekends


def format_date_range(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return ""
    if start.month == end.month:
        return f"{start:%d} - {end:%d %b}"
    return f"{start:%d %b} - {end:%d %b}"


def is_completed(weekend: Weekend, now: datetime) -> bool:
    if weekend.race_start is None:
        return False
    # Give the timing feed a few hours after the flag before we call it done.
    return weekend.race_start + timedelta(hours=4) < now


def build_calendar(year: int, weekends: list[Weekend], now: datetime) -> dict:
    path = DATA_DIR / f"calendar{year}.json"
    existing: dict[str, dict] = {}
    if path.exists():
        for entry in json.loads(path.read_text()).get("rounds", []):
            existing[entry.get("id")] = entry

    rounds = []
    for w in weekends:
        prev = existing.get(w.slug, {})
        country_code = prev.get("countryCode") or COUNTRY_CODES.get(w.country.lower(), "")
        entry = {
            "round": w.round,
            "id": w.slug,
            "name": w.name,
            "location": w.location,
            "date": format_date_range(w.first_day, w.race_start) or prev.get("date", ""),
            "officialName": w.official_name or prev.get("officialName", ""),
            "country": w.country or prev.get("country", ""),
            "countryCode": country_code,
            "status": "completed" if is_completed(w, now) else "upcoming",
        }
        if w.is_sprint:
            entry["sprint"] = True
        # Keep any extra fields someone added by hand.
        for key, value in prev.items():
            entry.setdefault(key, value)
        rounds.append(entry)
    return {"year": year, "rounds": rounds}


def write_calendar(year: int, calendar: dict, dry_run: bool) -> list[str]:
    path = DATA_DIR / f"calendar{year}.json"
    before = json.loads(path.read_text()) if path.exists() else {"rounds": []}
    changes: list[str] = []
    old = {r["round"]: r for r in before.get("rounds", [])}
    new = {r["round"]: r for r in calendar["rounds"]}
    for rnd in sorted(set(old) | set(new)):
        a, b = old.get(rnd), new.get(rnd)
        if a is None:
            changes.append(f"  + round {rnd}: {b['id']} ({b['status']})")
        elif b is None:
            changes.append(f"  - round {rnd}: {a['id']} removed (not in official schedule)")
        else:
            diffs = [
                f"{k}: {a.get(k)!r} -> {b.get(k)!r}"
                for k in ("id", "name", "location", "date", "status", "sprint")
                if a.get(k) != b.get(k)
            ]
            if diffs:
                changes.append(f"  ~ round {rnd}: " + "; ".join(diffs))
    if changes and not dry_run:
        path.write_text(json.dumps(calendar, indent=2, ensure_ascii=False) + "\n")
    return changes


def expected_sessions(weekend: Weekend, base: Iterable[str]) -> list[str]:
    codes = list(base)
    if weekend.is_sprint:
        for code in ("SQ", "S"):
            if code not in codes:
                codes.insert(0, code)
    return codes


def _json_safe(value: Any) -> Any:
    """Replace NaN/Infinity (which json.dumps writes as invalid JSON) with None."""
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def session_is_good(year: int, slug: str, code: str) -> bool:
    path = SESSIONS_DIR / str(year) / slug / code / "session.json"
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text())
    except Exception:
        return False
    meta = payload.get("meta") or {}
    if meta.get("status") not in (None, "ok"):
        return False
    if code in ("R", "S") and not payload.get("raceResults"):
        return False
    if code in ("Q", "SQ") and not (payload.get("qualifyingResults") or payload.get("laps")):
        return False
    return True


# Once FastF1 is refused by F1's timing server, stop trying it for the rest of the run.
_fastf1_blocked = False

AUTH_HINTS = ("401", "403", "unauthor", "forbidden", "datanotloaded", "f1auth")


def _fetch(identifier: SessionIdentifier, weekend: Weekend, source: str):
    global _fastf1_blocked
    if source == "fastf1" or (source == "auto" and not _fastf1_blocked):
        result = fetch_session(identifier, ROOT / "cache" / "fastf1", round_number=weekend.round)
        if result.status == "ok" or source == "fastf1":
            return result
        if any(h in (result.message or "").lower() for h in AUTH_HINTS):
            _fastf1_blocked = True
    return fetch_session_openf1(identifier, ROOT / "cache", round_number=weekend.round)


def fetch_one(year: int, weekend: Weekend, code: str, config: PipelineConfig, retries: int, source: str = "auto") -> tuple[str, str]:
    identifier = SessionIdentifier(year=year, round_slug=weekend.slug, session_code=code)
    last_message = ""
    for attempt in range(1, retries + 1):
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            result = _fetch(identifier, weekend, source)
            payload = build_session_payload(result) if result.status == "ok" else None
        if result.status == "ok" and payload is not None:
            out_dir = config.resolve_output(year, weekend.slug, code)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "session.json").write_text(json.dumps(_json_safe(payload), indent=2, allow_nan=False))
            return "ok", result.message or ""
        last_message = result.message or "unknown error"
        if "ratelimit" in last_message.lower().replace(" ", "") or "429" in last_message:
            wait = 60 * attempt
            print(f"      rate limited, waiting {wait}s", flush=True)
            time.sleep(wait)
        elif attempt < retries:
            time.sleep(5 * attempt)
    return "error", last_message


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--years", type=int, nargs="+", default=[2024, 2025, 2026])
    parser.add_argument("--sessions", nargs="+", default=["Q", "R"], help="Base sessions per weekend (sprint sessions are added automatically).")
    parser.add_argument("--rounds", type=int, nargs="*", help="Only these round numbers.")
    parser.add_argument("--force", action="store_true", help="Re-fetch sessions that already look fine.")
    parser.add_argument("--calendar-only", action="store_true", help="Only refresh calendar files.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would change without writing anything.")
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--source", choices=("auto", "fastf1", "openf1"), default="auto",
                        help="auto tries FastF1 first and switches to OpenF1 + Jolpica if F1's timing server refuses it.")
    parser.add_argument("--no-telemetry", action="store_true", help="Skip car telemetry (results and laps only, much faster).")
    parser.add_argument("--summary-json", type=Path,
                        help="Write what changed (calendar edits, fetched and failed sessions) to this file. Used by the scheduled ingest job.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.no_telemetry:
        import os

        os.environ["FASTF1_LOAD_TELEMETRY"] = "0"

    now = datetime.now(timezone.utc)
    config = PipelineConfig()
    failures: list[str] = []
    fetched = skipped = 0
    summary: dict[str, list] = {"calendar_changes": [], "fetched": [], "failed": []}

    for year in args.years:
        print(f"\n=== {year} ===", flush=True)
        try:
            weekends = load_schedule(year)
        except ValueError:  # FastF1 found no schedule in any of its sources
            weekends = []
        if not weekends:
            # An empty schedule would wipe the calendar of a season we have.
            if (DATA_DIR / f"calendar{year}.json").exists():
                raise SystemExit(f"Could not load the {year} schedule.")
            # January: the job already asks for the new year, but its schedule
            # may not be out. The monitor's data check catches it if this is
            # still the case once the season has started.
            print(f"No {year} schedule published yet, nothing to fetch.")
            continue
        calendar = build_calendar(year, weekends, now)
        changes = write_calendar(year, calendar, args.dry_run)
        print(f"calendar{year}.json: {len(weekends)} rounds, {len(changes)} change(s)")
        for line in changes:
            print(line)
            summary["calendar_changes"].append({"year": year, "change": line.strip()})
        if args.calendar_only:
            continue

        for w in weekends:
            if args.rounds and w.round not in args.rounds:
                continue
            if not is_completed(w, now):
                continue
            for code in expected_sessions(w, args.sessions):
                label = f"  {year} R{w.round:02d} {w.slug:<20} {code:<2}"
                if not args.force and session_is_good(year, w.slug, code):
                    skipped += 1
                    continue
                if args.dry_run:
                    print(f"{label} would fetch")
                    continue
                print(f"{label} fetching...", end="", flush=True)
                started = time.time()
                status, message = fetch_one(year, w, code, config, args.retries, args.source)
                print(f" {status} ({time.time() - started:.0f}s)", flush=True)
                entry = {"year": year, "round": w.round, "slug": w.slug, "name": w.name, "session": code}
                if status == "ok":
                    fetched += 1
                    summary["fetched"].append(entry)
                else:
                    failures.append(f"{year} {w.slug} {code}: {message}")
                    summary["failed"].append({**entry, "error": message})

    print(f"\nDone. fetched={fetched} already-present={skipped} failed={len(failures)}")
    for line in failures:
        print(f"  FAILED {line}")
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
