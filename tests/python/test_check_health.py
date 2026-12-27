"""check_health.py: site, data freshness and ingest checks, and the alert issue."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import load_script

health = load_script("check_health", "scripts/monitoring/check_health.py")

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
SITE = "https://site.test"
INDEX = {"years": {"2026": {"rounds": [{"id": "qatar", "sessions": ["Q", "R"]}, {"id": "abu-dhabi", "sessions": ["Q", "R"]}]}}}
CALENDAR = {"rounds": [{"round": 22, "id": "qatar"}, {"round": 23, "id": "abu-dhabi"}]}


def race(number, date, season="2026"):
    return {"season": season, "round": str(number), "raceName": f"Race {number}", "date": date, "time": "13:00:00Z"}


def schedule(*races):
    return {"MRData": {"RaceTable": {"Races": list(races)}}}


@pytest.fixture
def pages(monkeypatch):
    """URL to JSON payload. An exception as the value is raised, a missing URL is a 404."""
    table = {
        f"{SITE}/api/sessions/index": INDEX,
        f"{SITE}/api/sessions/2026/abu-dhabi/R?summary=1": {
            "meta": {"event": {"name": "Abu Dhabi Grand Prix"}},
            "drivers": {"VER": {}},
            "raceResults": [{"position": 2, "driverCode": "NOR"}, {"position": 1, "driverCode": "VER"}],
        },
        f"{SITE}/api/chat": {"answer": "Max Verstappen (VER) won.", "sources": ["Race results"]},
        f"{SITE}/data/calendar2026.json": CALENDAR,
        f"{health.JOLPICA}/2026/races.json?limit=100": schedule(race(22, "2026-11-29"), race(23, "2026-12-06")),
    }

    def fake(url, **kwargs):
        value = table.get(url, health.FetchError(f"{url} returned HTTP 404", 404))
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(health, "fetch_json", fake)
    monkeypatch.setattr(health, "fetch", lambda url, **kwargs: "<h1>F1 Corner Analysis</h1>")
    return table


def test_healthy_site_and_data(pages):
    result, index = health.check_site(SITE)
    assert result.status == "ok"
    assert health.check_data(SITE, index, NOW).status == "ok"


def test_storage_failure_is_a_site_problem_but_data_is_still_checked(pages):
    pages[f"{SITE}/api/sessions/2026/abu-dhabi/R?summary=1"] = health.FetchError("HTTP 500", 500)
    result, index = health.check_site(SITE)
    assert result.status == "fail"
    assert health.check_data(SITE, index, NOW).status == "ok"


def test_site_down_leaves_data_unknown(pages, monkeypatch):
    def down(url, **kwargs):
        raise health.FetchError("timed out")

    monkeypatch.setattr(health, "fetch", down)
    result, index = health.check_site(SITE)
    assert result.status == "fail"
    assert health.check_data(SITE, index, NOW).status == "unknown"


def test_missing_race_is_stale_only_after_the_grace_period(pages):
    old = {"years": {"2026": {"rounds": [{"id": "qatar", "sessions": ["Q", "R"]}, {"id": "abu-dhabi", "sessions": ["Q"]}]}}}
    monday = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    friday = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    assert health.check_data(SITE, old, monday).status == "ok"
    late = health.check_data(SITE, old, friday)
    assert late.status == "fail" and "Race 23" in late.detail


def test_new_season(pages):
    pages[f"{health.JOLPICA}/2027/races.json?limit=100"] = schedule(race(1, "2027-03-07", "2027"))
    january = datetime(2027, 1, 15, tzinfo=timezone.utc)
    assert health.check_data(SITE, INDEX, january).status == "ok"  # falls back to 2026
    march = datetime(2027, 3, 20, tzinfo=timezone.utc)
    result = health.check_data(SITE, INDEX, march)
    assert result.status == "fail" and "no 2027 calendar" in result.detail


def test_jolpica_down_is_unknown(pages):
    pages[f"{health.JOLPICA}/2026/races.json?limit=100"] = health.FetchError("HTTP 503", 503)
    assert health.check_data(SITE, INDEX, NOW).status == "unknown"


@pytest.mark.parametrize(
    ("state", "runs", "expected"),
    [
        ("active", [("success", "2026-12-21")], "ok"),
        ("active", [("cancelled", "2026-12-21"), ("success", "2026-12-20")], "ok"),
        ("active", [("failure", "2026-12-21"), ("success", "2026-12-20")], "fail"),
        ("active", [("success", "2026-12-08")], "fail"),
        ("active", [], "fail"),
        ("disabled_inactivity", [("success", "2026-12-21")], "fail"),
    ],
)
def test_ingest(monkeypatch, state, runs, expected):
    listed = [{"conclusion": c, "created_at": f"{d}T06:00:00Z", "html_url": "run"} for c, d in runs]
    monkeypatch.setattr(
        health, "github", lambda method, path: {"workflow_runs": listed} if "/runs" in path else {"state": state, "html_url": "wf"}
    )
    assert health.check_ingest(NOW).status == expected


def test_chatbot_names_the_winner(pages):
    assert health.check_chatbot(SITE, INDEX).status == "ok"


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        ({"answer": "Lando Norris (NOR) won.", "sources": ["Race results"]}, "NOR"),
        ({"answer": "Max Verstappen (VER) won.", "sources": []}, "without looking"),
        ({"answer": "", "sources": []}, "empty"),
        (health.FetchError("HTTP 503 (The assistant is not set up on this server.)", 503), "not set up"),
    ],
)
def test_broken_chatbot(pages, reply, detail):
    pages[f"{SITE}/api/chat"] = reply
    result = health.check_chatbot(SITE, INDEX)
    assert result.status == "fail" and detail in result.detail


def test_one_odd_chatbot_answer_is_not_a_problem(pages, monkeypatch):
    replies = [{"answer": "Not sure.", "sources": ["x"]}, {"answer": "VER won.", "sources": ["x"]}]
    monkeypatch.setattr(health, "fetch_json", lambda url, **kw: replies.pop(0) if url.endswith("/chat") else pages[url])
    assert health.check_chatbot(SITE, INDEX).status == "ok"


def test_chatbot_is_not_blamed_for_a_site_problem(pages):
    assert health.check_chatbot(SITE, None).status == "unknown"
    pages[f"{SITE}/api/sessions/2026/abu-dhabi/R?summary=1"] = health.FetchError("HTTP 500", 500)
    assert health.check_chatbot(SITE, INDEX).status == "unknown"


def test_fetch_posts_json_and_reports_the_error_message():
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["type"] = self.headers["Content-Type"]
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b'{"error": "Not configured", "message": "Not set up."}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    with pytest.raises(health.FetchError, match=r"HTTP 503 \(Not set up\.\)") as caught:
        health.fetch(f"http://127.0.0.1:{server.server_port}/api/chat", attempts=1, payload={"query": "hi"})
    server.server_close()
    assert caught.value.code == 503
    assert seen == {"type": "application/json", "body": {"query": "hi"}}


@pytest.mark.parametrize(("last", "expected"), [("2026-12-20", "ok"), ("2026-11-07", "ok"), ("2026-11-05", "fail")])
def test_idle_repo(monkeypatch, last, expected):
    commit = {"commit": {"committer": {"date": f"{last}T12:00:00Z"}}}
    monkeypatch.setattr(health, "github", lambda method, path: [commit])
    result = health.check_idle(NOW)
    assert result.status == expected
    if expected == "fail":
        assert "2027-01-04" in result.detail


class FakeIssues:
    """Just enough of the issues API to follow one issue through its life."""

    def __init__(self):
        self.issue, self.comments = None, 0

    def __call__(self, method, path, payload=None):
        if method == "GET":
            return [self.issue] if self.issue and self.issue["state"] == "open" else []
        if path == "issues":
            assert payload["assignees"] == ["owner"]
            self.issue = {"number": 1, "state": "open", "user": {"login": health.BOT_LOGIN}, **payload}
        elif path.endswith("/comments"):
            self.comments += 1
        else:
            self.issue.update(payload)
        return self.issue


def results(site="ok", data="ok"):
    return [health.Result("site", site, "x"), health.Result("data", data, "y")]


def test_issue_life_cycle(monkeypatch):
    api = FakeIssues()
    monkeypatch.setattr(health, "github", api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    health.update_issue(results(data="unknown"), "url")
    assert api.issue is None  # unknown alone never alerts

    health.update_issue(results(data="fail"), "url")
    assert api.issue["state"] == "open"
    health.update_issue(results(data="fail"), "url")
    assert api.comments == 0  # same problem, no extra email

    health.update_issue(results(site="fail", data="unknown"), "url")
    assert api.comments == 1
    health.update_issue(results(data="unknown"), "url")
    assert api.issue["state"] == "open"  # the data problem has not been cleared yet

    health.update_issue(results(), "url")
    assert api.issue["state"] == "closed"


# ---------------------------------------------------------------------------
# Live predictions


def predictions_result(monkeypatch, days_ago, rounds):
    index = {
        "schedule": [{"year": 2026, "round": "miami", "sessions": {"Q": {"start": (NOW - timedelta(days=days_ago)).isoformat()}}}],
        "rounds": rounds,
    }
    monkeypatch.setattr(health, "fetch_json", lambda url, **kwargs: index)
    return health.check_predictions("https://site", NOW).status


def test_predictions_need_a_stored_and_scored_round(monkeypatch):
    done = {"year": 2026, "round": "miami", "score": {"pole": "ANT"}}
    assert predictions_result(monkeypatch, 3, [done]) == health.OK
    assert predictions_result(monkeypatch, 3, [{**done, "score": None}]) == health.FAIL
    assert predictions_result(monkeypatch, 3, []) == health.FAIL


def test_predictions_only_look_at_recent_rounds(monkeypatch):
    assert predictions_result(monkeypatch, 1, []) == health.OK
    assert predictions_result(monkeypatch, 30, []) == health.OK
