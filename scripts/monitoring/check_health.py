#!/usr/bin/env python3
"""Health checks for the live site and the weekly ingest job.

Run by .github/workflows/monitor.yml. Six checks:

  site    The home page loads, and a session request gets real rows back, which
          exercises the whole path (Container App, DuckDB, Blob storage).
  data    The last race that finished more than GRACE_DAYS ago is on the live
          site. The race calendar comes from Jolpica, so this also catches an
          ingest job that runs green but brings nothing in, a data PR nobody
          merged, and a new season the site has no calendar for.
  chatbot The assistant answers who won the latest race on the site, names the
          right driver, and looked the answer up. That covers the model, its
          Azure login and the data tools. Costs one short model answer per run.
  predictions  The last qualifying had a prediction in place before it started,
          and that prediction has been scored.
  ingest  The ingest workflow is enabled, its last finished run passed, and it
          has passed within INGEST_MAX_AGE_DAYS.
  idle    main has had a commit within IDLE_WARN_DAYS. GitHub turns off cron
          workflows in a public repo after 60 days without activity, this
          monitor included, so the warning has to come before that.

Problems go into one GitHub issue labelled "monitoring", assigned to the repo
owner so GitHub emails them. The issue gets a comment only when the set of
failing checks changes, and closes itself once everything passes.

A check that could not reach a verdict (Jolpica down, say) is "unknown": it
never opens an issue, and never closes one that is already open for it.

Usage: python scripts/monitoring/check_health.py [--dry-run]
  --dry-run prints the results and exits 1 on a problem, without touching issues.
Env: GITHUB_REPOSITORY, GH_TOKEN (or GITHUB_TOKEN), SITE_URL (optional).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DEFAULT_SITE_URL = "https://f1.jasonindata.com"
JOLPICA = "https://api.jolpi.ca/ergast/f1"
INGEST_WORKFLOW = "ingest-race-weekend.yml"
HOME_TEXT = "F1 Corner Analysis"

# Races end Sunday and the ingest runs Monday and Tuesday, then someone merges
# the data PR. Four days after the start is Thursday.
GRACE_DAYS = 4
# Scores land within a day or so of qualifying. After two weeks a missed round is
# old news and nothing can be done about it, so the alert stops.
PREDICTION_GRACE_DAYS = 2
PREDICTION_LOOKBACK_DAYS = 14
# The longest normal gap between ingest runs is Tuesday to Monday. The rest is
# slack, because GitHub can start scheduled runs many hours late.
INGEST_MAX_AGE_DAYS = 9
# GitHub does not say exactly what counts as repository activity. A commit on
# the default branch does, so count from the last one.
IDLE_LIMIT_DAYS = 60
IDLE_WARN_DAYS = 45

LABEL = "monitoring"
ISSUE_TITLE = "Monitoring: the site or its race data needs attention"
BOT_LOGIN = "github-actions[bot]"
MARKER = re.compile(r"<!-- failing: ([a-z,]*) -->")

OK, FAIL, UNKNOWN = "ok", "fail", "unknown"


@dataclass
class Result:
    name: str
    status: str
    detail: str


class FetchError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# HTTP


def error_message(exc: urllib.error.HTTPError) -> str:
    """The "message" of a JSON error reply, such as the chat API's, in brackets."""
    try:
        message = json.loads(exc.read())["message"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return f" ({message})" if isinstance(message, str) else ""


def fetch(url: str, attempts: int = 4, timeout: int = 90, wait: int = 15, payload: dict | None = None) -> str:
    """GET a URL, or POST a JSON payload. The defaults leave room for a cold start of the scaled-to-zero app."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": "site-monitor"}
    if data:
        headers["Content-Type"] = "application/json"
    error = FetchError(f"{url}: not tried")
    for attempt in range(attempts):
        if attempt:
            time.sleep(wait)
        try:
            request = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            error = FetchError(f"{url} returned HTTP {exc.code}{error_message(exc)}", exc.code)
            if exc.code == 404:
                break  # a retry will not change it
        except (OSError, ValueError) as exc:
            error = FetchError(f"{url} failed: {getattr(exc, 'reason', None) or exc}")
    raise error


def fetch_json(url: str, **kwargs):
    text = fetch(url, **kwargs)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise FetchError(f"{url} did not return JSON") from exc


def github(method: str, path: str, payload: dict | None = None):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "site-monitor"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    url = f"{base}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read() or b"null")
    except (OSError, ValueError) as exc:
        raise FetchError(f"GitHub API {method} {path} failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Checks


def newest_session(index: dict) -> tuple[str, str, str] | None:
    """(year, round id, session) of the newest race in the site's index."""
    years = index.get("years", {})
    for year in sorted(years, reverse=True):
        for entry in reversed(years[year].get("rounds", [])):
            if "R" in entry.get("sessions", []):
                return year, entry["id"], "R"
    return None


def check_site(site: str) -> tuple[Result, dict | None]:
    """The check result, plus the site's sessions index for the data check."""
    index = None
    try:
        if HOME_TEXT not in fetch(f"{site}/"):
            return Result("site", FAIL, f"{site}/ loaded but the page does not contain '{HOME_TEXT}'."), None
        index = fetch_json(f"{site}/api/sessions/index")
        session = newest_session(index)
        if session is None:
            return Result("site", FAIL, "The site's sessions index has no races in it."), index
        path = "/".join(session)
        payload = fetch_json(f"{site}/api/sessions/{path}?summary=1")
        if not payload.get("drivers"):
            return Result("site", FAIL, f"The site returned no drivers for {path}."), index
    except FetchError as exc:
        return Result("site", FAIL, f"{exc}."), index
    return Result("site", OK, f"Home page and session data ({path}) load."), index


def last_due_race(races: list[dict], now: datetime) -> dict | None:
    """The latest race that started more than GRACE_DAYS ago."""
    due = []
    for race in races:
        start = datetime.fromisoformat(f"{race['date']}T{race.get('time') or '23:59:00Z'}".replace("Z", "+00:00"))
        if start + timedelta(days=GRACE_DAYS) < now:
            due.append((start, race))
    return max(due, key=lambda item: item[0])[1] if due else None


def check_data(site: str, index: dict | None, now: datetime) -> Result:
    if index is None:
        return Result("data", UNKNOWN, "Not checked, because the site did not return its sessions index.")
    race = None
    try:
        # Early in a season nothing is due yet, so look at the previous one.
        for year in (now.year, now.year - 1):
            table = fetch_json(f"{JOLPICA}/{year}/races.json?limit=100", timeout=30)["MRData"]["RaceTable"]
            race = last_due_race(table["Races"], now)
            if race:
                break
    except FetchError as exc:
        return Result("data", UNKNOWN, f"Could not read the race calendar from Jolpica: {exc}.")
    except (KeyError, TypeError, ValueError) as exc:
        return Result("data", UNKNOWN, f"Jolpica's race calendar had an unexpected shape: {exc!r}.")
    if race is None:
        return Result("data", UNKNOWN, "Jolpica lists no finished races.")

    year, number = race["season"], int(race["round"])
    label = f"{year} round {number}, {race['raceName']} ({race['date']})"
    try:
        calendar = fetch_json(f"{site}/data/calendar{year}.json")
    except FetchError as exc:
        if exc.code == 404:
            return Result("data", FAIL, f"The site has no {year} calendar, so {label} is missing.")
        return Result("data", UNKNOWN, f"Could not read the site's {year} calendar: {exc}.")

    slug = next((r["id"] for r in calendar.get("rounds", []) if r.get("round") == number), None)
    rounds = index.get("years", {}).get(year, {}).get("rounds", [])
    sessions = next((r.get("sessions", []) for r in rounds if r.get("id") == slug), [])
    if "R" in sessions:
        return Result("data", OK, f"Up to date: {label} is on the site.")
    return Result(
        "data",
        FAIL,
        f"{label} is not on the site. Check for a data PR waiting to be merged, "
        "then the latest ingest run, then the latest deploy.",
    )


def check_chatbot(site: str, index: dict | None) -> Result:
    """Ask the assistant a question whose answer the site's own data gives."""
    session = newest_session(index) if index else None
    if session is None:
        return Result("chatbot", UNKNOWN, "Not checked, because the site did not return a race to ask about.")
    path = "/".join(session)
    try:
        race = fetch_json(f"{site}/api/sessions/{path}?summary=1")
    except FetchError as exc:
        return Result("chatbot", UNKNOWN, f"Not checked, because the race to ask about did not load: {exc}.")
    winner = next((row.get("driverCode") for row in race.get("raceResults") or [] if row.get("position") == 1), None)
    if not winner:
        return Result("chatbot", UNKNOWN, f"Not checked, because the site has no winner for {path}.")
    event = ((race.get("meta") or {}).get("event") or {}).get("name") or session[1].replace("-", " ").title()
    question = f"Who won the {session[0]} {event}? Include the driver's three letter code."

    problem = ""
    # The model words each answer afresh, so one odd reply is not an outage.
    for _ in range(2):
        try:
            # A minute between tries lets a rate limit clear.
            reply = fetch_json(f"{site}/api/chat", payload={"query": question}, attempts=3, timeout=120, wait=60)
        except FetchError as exc:
            return Result("chatbot", FAIL, f"The assistant did not answer: {exc}.")
        answer = str(reply.get("answer") or "").strip()
        if not answer:
            problem = "The assistant sent an empty answer."
        elif not reply.get("sources"):
            problem = "The assistant answered without looking anything up in the site's data."
        elif not re.search(rf"\b{re.escape(winner)}\b", answer):
            problem = f"Asked who won the {session[0]} {event} ({winner}), the assistant said: {' '.join(answer.split())[:200]}"
        else:
            return Result("chatbot", OK, f"Named the right winner of the {session[0]} {event}.")
    return Result("chatbot", FAIL, problem)


def check_predictions(site: str, now: datetime) -> Result:
    try:
        index = fetch_json(f"{site}/api/predictions")
        started = {(w["year"], w["round"]): datetime.fromisoformat(w["sessions"]["Q"]["start"]) for w in index["schedule"]}
        scored = {(r["year"], r["round"]): bool(r["score"]) for r in index["rounds"]}
    except FetchError as exc:
        return Result("predictions", UNKNOWN, f"Could not read the live predictions: {exc}.")
    except (KeyError, TypeError, ValueError) as exc:
        return Result("predictions", UNKNOWN, f"The live predictions had an unexpected shape: {exc!r}.")
    if not started:
        return Result("predictions", UNKNOWN, "The predictions job has not published a schedule yet.")
    window = (now - timedelta(days=PREDICTION_LOOKBACK_DAYS), now - timedelta(days=PREDICTION_GRACE_DAYS))
    due = [(start, key) for key, start in started.items() if window[0] < start < window[1]]
    if not due:
        return Result("predictions", OK, "No recent qualifying to check.")
    key = max(due)[1]
    label = f"{key[0]} {key[1]} qualifying"
    if key not in scored:
        return Result("predictions", FAIL, f"No prediction was stored before {label}. Check the runs of live-predictions.yml.")
    if not scored[key]:
        return Result("predictions", FAIL, f"The prediction for {label} has not been scored. Run live-predictions.yml from the Actions tab.")
    return Result("predictions", OK, f"{label} was predicted and scored.")


def check_ingest(now: datetime) -> Result:
    try:
        workflow = github("GET", f"actions/workflows/{INGEST_WORKFLOW}")
        runs = github("GET", f"actions/workflows/{INGEST_WORKFLOW}/runs?branch=main&status=completed&per_page=50")
    except FetchError as exc:
        return Result("ingest", UNKNOWN, f"{exc}.")
    if workflow["state"] != "active":
        return Result(
            "ingest",
            FAIL,
            f"The ingest workflow is off (state: {workflow['state']}). Turn it back on at {workflow['html_url']}.",
        )
    # A cancelled run was replaced or stopped on purpose, so it says nothing.
    finished = [r for r in runs["workflow_runs"] if r["conclusion"] not in ("cancelled", "skipped")]
    if finished and finished[0]["conclusion"] != "success":
        return Result("ingest", FAIL, f"The last ingest run ended with '{finished[0]['conclusion']}': {finished[0]['html_url']}")
    passed = next((r for r in finished if r["conclusion"] == "success"), None)
    if passed is None:
        return Result("ingest", FAIL, "The ingest workflow has no successful run on record.")
    age = now - datetime.fromisoformat(passed["created_at"].replace("Z", "+00:00"))
    if age > timedelta(days=INGEST_MAX_AGE_DAYS):
        return Result("ingest", FAIL, f"The ingest has not run for {age.days} days. Last run: {passed['html_url']}")
    return Result("ingest", OK, f"Last run passed on {passed['created_at'][:10]}.")


def check_idle(now: datetime) -> Result:
    try:
        commit = github("GET", "commits?per_page=1")[0]
    except FetchError as exc:
        return Result("idle", UNKNOWN, f"{exc}.")
    last = datetime.fromisoformat(commit["commit"]["committer"]["date"].replace("Z", "+00:00"))
    age = now - last
    cutoff = f"{last + timedelta(days=IDLE_LIMIT_DAYS):%Y-%m-%d}"
    if age < timedelta(days=IDLE_WARN_DAYS):
        return Result("idle", OK, f"Last commit on main was on {last:%Y-%m-%d}. Without another, GitHub turns the schedules off around {cutoff}.")
    return Result(
        "idle",
        FAIL,
        f"Nothing has been merged for {age.days} days. Around {cutoff} GitHub turns off the scheduled ingest and this "
        "monitor. Merge any PR into main before then to start the 60 days again.",
    )


# ---------------------------------------------------------------------------
# Reporting


def results_table(results: list[Result]) -> str:
    words = {OK: "OK", FAIL: "Problem", UNKNOWN: "Could not check"}
    lines = ["| Check | Status | Detail |", "|---|---|---|"]
    lines += [f"| {r.name} | {words[r.status]} | {r.detail.replace('|', '/')} |" for r in results]
    return "\n".join(lines)


def find_issue() -> dict | None:
    issues = github("GET", f"issues?state=open&labels={LABEL}&per_page=100")
    return next((i for i in issues if i["user"]["login"] == BOT_LOGIN and MARKER.search(i["body"] or "")), None)


def update_issue(results: list[Result], run_url: str) -> str:
    """Open, update or close the alert issue. Returns what was done."""
    issue = find_issue()
    before = set(filter(None, MARKER.search(issue["body"]).group(1).split(","))) if issue else set()
    failing = {r.name for r in results if r.status == FAIL}
    failing |= {r.name for r in results if r.status == UNKNOWN and r.name in before}

    table = results_table(results)
    if not failing:
        if not issue:
            return "Nothing to report."
        github("POST", f"issues/{issue['number']}/comments", {"body": f"Everything passes again, closing.\n\n{table}\n\n[Run]({run_url})"})
        github("PATCH", f"issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
        return f"Closed issue #{issue['number']}."

    body = (
        f"{table}\n\nLatest [monitor run]({run_url}). This text is refreshed on every run, and the issue "
        "closes itself once everything passes. See the Monitoring section of `infra/README.md`.\n\n"
        f"<!-- failing: {','.join(sorted(failing))} -->"
    )
    if not issue:
        owner = os.environ["GITHUB_REPOSITORY"].split("/")[0]
        created = github("POST", "issues", {"title": ISSUE_TITLE, "body": body, "labels": [LABEL], "assignees": [owner]})
        return f"Opened issue #{created['number']}."
    github("PATCH", f"issues/{issue['number']}", {"body": body})
    if failing != before:
        github("POST", f"issues/{issue['number']}/comments", {"body": f"The failing checks changed.\n\n{table}\n\n[Run]({run_url})"})
    return f"Updated issue #{issue['number']}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the live site and the weekly ingest.")
    parser.add_argument("--dry-run", action="store_true", help="print results only, exit 1 on a problem")
    args = parser.parse_args(argv)

    site = (os.environ.get("SITE_URL") or DEFAULT_SITE_URL).rstrip("/")
    now = datetime.now(timezone.utc)
    site_result, index = check_site(site)
    results = [site_result, check_data(site, index, now), check_chatbot(site, index), check_predictions(site, now),
               check_ingest(now), check_idle(now)]

    table = results_table(results)
    print(table)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"{table}\n")
    for r in results:
        if r.status == UNKNOWN:
            print(f"::warning::{r.name}: {r.detail}")

    if args.dry_run:
        return 1 if any(r.status == FAIL for r in results) else 0
    # The issue is the alert, so the run stays green once it is filed. If filing
    # fails, the exception fails the run and GitHub emails about that instead.
    run_url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    print(update_issue(results, run_url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
