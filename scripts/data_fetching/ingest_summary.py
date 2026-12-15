#!/usr/bin/env python3
"""
Turn one scheduled ingest run into a pull request title and body.

Reads the --summary-json file written by backfill_seasons.py and the
verification report written by verify_season_data.py, and prints the PR body
as Markdown. The title goes to --title-out when given.

  python scripts/data_fetching/ingest_summary.py \
      --summary cache/ingest/summary.json \
      --verification reports/data-verification.json \
      --verify-exit 0 --body-out cache/ingest/pr-body.md --title-out cache/ingest/pr-title.txt
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SESSION_LABELS = {"R": "Race", "Q": "Qualifying", "S": "Sprint", "SQ": "Sprint qualifying"}
SESSION_ORDER = {"SQ": 0, "S": 1, "Q": 2, "R": 3}


def _load(path: Path | None, default):
    if path is None or not path.exists():
        return default
    return json.loads(path.read_text())


def fetched_weekends(summary: dict) -> list[tuple[int, int, str, list[str]]]:
    """Group fetched sessions into (year, round, name, [session codes])."""
    grouped: dict[tuple[int, int, str], list[str]] = defaultdict(list)
    for item in summary.get("fetched", []):
        grouped[(item["year"], item["round"], item.get("name") or item["slug"])].append(item["session"])
    return [
        (year, rnd, name, sorted(codes, key=lambda c: SESSION_ORDER.get(c, 9)))
        for (year, rnd, name), codes in sorted(grouped.items())
    ]


def missing_calendar_imports(calendar_ts: Path, data_dir: Path) -> list[int]:
    """Seasons that have a calendar file the app does not import yet."""
    if not calendar_ts.exists():
        return []
    imported = set(int(y) for y in re.findall(r"calendar(\d{4})\.json", calendar_ts.read_text()))
    on_disk = sorted(int(m.group(1)) for p in data_dir.glob("calendar*.json") if (m := re.match(r"calendar(\d{4})\.json$", p.name)))
    return [y for y in on_disk if y not in imported]


def build_title(summary: dict, verify_exit: int, today: str) -> str:
    weekends = fetched_weekends(summary)
    if len(weekends) == 1:
        year, _, name, _ = weekends[0]
        what = f"{year} {name}"
    elif weekends:
        what = f"{len(weekends)} race weekends"
    else:
        what = "calendar update"
    prefix = "[checks failed] " if verify_exit else ""
    return f"{prefix}Data: {what} ({today})"


def build_body(summary: dict, verification: list[dict], verify_exit: int, backfill_exit: int,
               unimported: list[int], run_url: str | None) -> str:
    lines: list[str] = []
    errors = [i for i in verification if i.get("severity") == "error"]
    warnings = [i for i in verification if i.get("severity") == "warning"]

    if verify_exit or errors:
        lines += [f"**Checks failed: {len(errors)} error(s).** Look at the table below before merging.", ""]
    else:
        lines += [f"Checks passed against Jolpica with {len(warnings)} warning(s). Merging deploys the new data.", ""]

    lines += ["This PR was opened by the scheduled ingest job. It pulls new sessions from OpenF1 "
              "(laps, telemetry) and Jolpica (classification), rebuilds the caches and re-runs the data checks.", ""]

    weekends = fetched_weekends(summary)
    lines += ["## New sessions", ""]
    if weekends:
        lines += ["| Season | Round | Event | Sessions |", "|---|---|---|---|"]
        for year, rnd, name, codes in weekends:
            lines.append(f"| {year} | {rnd} | {name} | {', '.join(SESSION_LABELS.get(c, c) for c in codes)} |")
    else:
        lines.append("None this run.")
    lines.append("")

    failed = summary.get("failed", [])
    if failed or backfill_exit:
        lines += ["## Sessions that could not be fetched", "",
                  "These usually show up a day later once OpenF1 and Jolpica publish them. "
                  "The next run tries again and updates this PR.", ""]
        for item in failed:
            error = str(item.get("error", "")).replace("\n", " ")[:200]
            lines.append(f"- {item['year']} round {item['round']} {item['slug']} {item['session']}: {error}")
        if not failed:
            lines.append(f"- The fetch step exited with code {backfill_exit}; see the run log.")
        lines.append("")

    changes = summary.get("calendar_changes", [])
    if changes:
        lines += ["## Calendar changes", ""]
        for item in changes:
            lines.append(f"- {item['year']}: `{item['change']}`")
        lines.append("")

    if unimported:
        seasons = ", ".join(str(y) for y in unimported)
        lines += ["## New season needs wiring up", "",
                  f"`public/data/calendar{{year}}.json` now exists for {seasons}, but `lib/calendarData.ts` "
                  "does not import it yet, so the site will not list that season until it does.", ""]

    lines += ["## Data checks", ""]
    if errors or warnings:
        lines += ["| Severity | Season | Check | Where | Detail |", "|---|---|---|---|---|"]
        for item in errors + warnings:
            detail = str(item.get("detail", "")).replace("|", "\\|")
            lines.append(f"| {item['severity']} | {item['year']} | {item['check']} | {item['where']} | {detail} |")
    else:
        lines.append("No errors or warnings.")
    lines += ["", "Full report: `reports/data-verification.md`."]
    if run_url:
        lines += ["", f"Run log: {run_url}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--verification", type=Path, default=ROOT / "reports" / "data-verification.json")
    parser.add_argument("--verify-exit", type=int, default=0)
    parser.add_argument("--backfill-exit", type=int, default=0)
    parser.add_argument("--run-url")
    parser.add_argument("--body-out", type=Path)
    parser.add_argument("--title-out", type=Path)
    args = parser.parse_args(argv)

    summary = _load(args.summary, {})
    verification = _load(args.verification, [])
    unimported = missing_calendar_imports(ROOT / "lib" / "calendarData.ts", ROOT / "public" / "data")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    title = build_title(summary, args.verify_exit, today)
    body = build_body(summary, verification, args.verify_exit, args.backfill_exit, unimported, args.run_url)
    if args.title_out:
        args.title_out.write_text(title + "\n")
    if args.body_out:
        args.body_out.write_text(body)
    else:
        sys.stdout.write(f"{title}\n\n{body}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
