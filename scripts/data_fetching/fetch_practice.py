#!/usr/bin/env python3
"""Fetch practice pace (FP1 to FP3) from OpenF1 for the qualifying pace model.

Practice is stored as a small summary, one file per season, not as full
session files: each driver's best lap on each tyre in each practice session.

Rounds already in the file are kept, so a weekly run only fetches what is new.
Use --force to fetch everything again.

Usage (from the repo root):
    python scripts/data_fetching/fetch_practice.py --years 2024 2025 2026
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from fastf1_pipeline.openf1 import OpenF1Error, openf1  # noqa: E402

CACHE_DIR = ROOT / "cache" / "practice"
OUT_DIR = ROOT / "public" / "data" / "practice"
CALENDAR_DIR = ROOT / "public" / "data"
PRACTICE = {"Practice 1": "FP1", "Practice 2": "FP2", "Practice 3": "FP3"}


def last_day(year: int, text: str) -> date:
    """'06 - 08 Mar' or '30 May - 01 Jun' -> date of the final day."""
    return datetime.strptime(f"{text.split(' - ')[-1].strip()} {year}", "%d %b %Y").date()


def match_meetings(sessions: list[dict], rounds: list[dict], year: int) -> dict[int, dict]:
    """Map OpenF1 meeting_key to the calendar round whose race day it holds."""
    out = {}
    for s in sessions:
        if s.get("session_name") != "Race":
            continue
        race_day = datetime.fromisoformat(s["date_start"]).date()
        for rnd in rounds:
            if abs(race_day - last_day(year, rnd["date"])) <= timedelta(days=1):
                out[s["meeting_key"]] = rnd
    return out


def best_laps(laps: list[dict], stints: list[dict], drivers: list[dict]) -> list[dict]:
    """Each driver's fastest timed lap per tyre compound."""
    codes = {int(d["driver_number"]): d.get("name_acronym") for d in drivers}
    best: dict[tuple[str, str], dict] = {}
    for lap in laps:
        num, n, t = int(lap["driver_number"]), lap.get("lap_number"), lap.get("lap_duration")
        code = codes.get(num)
        if not code or not t or n is None or lap.get("is_pit_out_lap"):
            continue
        stint = next((s for s in stints if int(s["driver_number"]) == num
                      and (s.get("lap_start") or 0) <= n <= (s.get("lap_end") or 10_000)), {})
        compound = stint.get("compound") or "UNKNOWN"
        if (code, compound) not in best or t < best[code, compound]["best"]:
            best[code, compound] = {"driver": code, "compound": compound, "best": t}
    return sorted(best.values(), key=lambda r: r["best"])


def fetch_year(year: int, cache_dir: Path, have: list[dict]) -> list[dict]:
    """Practice sessions of one season: the ones in ``have``, plus any new ones."""
    rounds = json.loads((CALENDAR_DIR / f"calendar{year}.json").read_text())["rounds"]
    # The session list grows during a season, so it is cached for a day only.
    sessions = openf1("sessions", cache_dir / date.today().isoformat(), year=year)
    meetings = match_meetings(sessions, rounds, year)
    out = list(have)
    done = {(s["round"], s["session"]) for s in have}
    for s in sorted(sessions, key=lambda x: x["date_start"]):
        rnd, code = meetings.get(s["meeting_key"]), PRACTICE.get(s.get("session_name"))
        if not rnd or not code or s.get("is_cancelled"):
            continue
        if (rnd["id"], code) in done or datetime.fromisoformat(s["date_end"]) > datetime.now(timezone.utc):
            continue
        key = s["session_key"]
        rows = best_laps(*(openf1(t, cache_dir, session_key=key) for t in ("laps", "stints", "drivers")))
        print(f"{year} R{rnd['round']:>2} {rnd['id']} {code}: {len({r['driver'] for r in rows})} drivers", flush=True)
        if rows:
            out.append({"round": rnd["id"], "roundNumber": rnd["round"], "session": code, "laps": rows})
    return sorted(out, key=lambda s: (s["roundNumber"], s["session"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=int, nargs="+", required=True)
    ap.add_argument("--cache", type=Path, default=CACHE_DIR)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--force", action="store_true", help="Fetch rounds that are already in the file again")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for year in args.years:
        path = args.out / f"{year}.json"
        have = json.loads(path.read_text())["sessions"] if path.exists() and not args.force else []
        try:
            sessions = fetch_year(year, args.cache, have)
        except OpenF1Error as exc:
            print(f"{year}: {exc}", file=sys.stderr)
            return 1
        path.write_text(json.dumps({"year": year, "sessions": sessions}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
