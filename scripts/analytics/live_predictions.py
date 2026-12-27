"""Publish a qualifying prediction before each grand prix qualifying, then score it.

Run by .github/workflows/live-predictions.yml. Files live in the ``predictions``
layer of the data lake, one folder per round:

    predictions/{year}/{round}/early.json   after FP2, normal weekends only
    predictions/{year}/{round}/final.json   after FP3, or after sprint qualifying
    predictions/{year}/{round}/score.json   the comparison with the result
    predictions/index.json                  everything above in one file, for the site

Prediction files are written once and never replaced. The last one stored
before qualifying starts is the one that counts, and "stored" is the creation
time Azure gives the blob, not a time this script writes down.

OpenF1's free tier serves a session from 30 minutes after it ends and closes 30
minutes before the next one starts, which sets when each step can run.

Usage (from the repo root):
    python -m scripts.analytics.live_predictions plan    what is due, and how long to wait for it
    python -m scripts.analytics.live_predictions run     write the predictions and scores that are due
    python -m scripts.analytics.live_predictions index   rebuild index.json
    python -m scripts.analytics.live_predictions replay --year 2026 --rounds japan china
        run past weekends as if live, into data/predictions-replay
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import pace_model as pm
from . import practice as pr
from .data_access import REPO_ROOT, get_store

if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from data_fetching.backfill_seasons import slug_for_event  # noqa: E402
from data_fetching.fetch_practice import PRACTICE, best_laps  # noqa: E402
from fastf1_pipeline.openf1 import OpenF1Error, openf1  # noqa: E402

DEFAULT_DIR = REPO_ROOT / "data" / "predictions"
REPLAY_DIR = REPO_ROOT / "data" / "predictions-replay"
STORED_FILE = "_stored.json"  # blob name -> creation time, written by pull-predictions.sh

SESSION_CODES = {**PRACTICE, "Sprint Qualifying": "SQ", "Sprint Shootout": "SQ", "Qualifying": "Q", "Race": "R"}
LIVE_MARGIN = timedelta(minutes=30)  # OpenF1's free tier is closed this long around a session
SETTLE = timedelta(minutes=3)
MAX_WAIT = timedelta(hours=5)  # a GitHub job may run for 6 hours
SCORE_WINDOW = timedelta(days=14)
STAGES = ("early", "final")


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Schedule


@dataclass
class Weekend:
    year: int
    round_number: int
    round: str
    event: str
    sessions: dict[str, dict]  # code -> {key, start, end}

    def start(self, code: str) -> datetime:
        return parse_time(self.sessions[code]["start"])

    def end(self, code: str) -> datetime:
        return parse_time(self.sessions[code]["end"])

    @property
    def id(self) -> str:
        return f"{self.year}/{self.round}"

    @property
    def order(self) -> int:
        return self.year * 100 + self.round_number

    def stages(self) -> dict[str, list[str]]:
        """Stage -> the sessions it uses. A cancelled session removes its stage."""
        have = self.sessions
        if "SQ" in have:
            return {"final": [c for c in ("FP1", "SQ") if c in have]}
        out = {}
        if "FP2" in have:
            out["early"] = [c for c in ("FP1", "FP2") if c in have]
        if "FP3" in have:
            out["final"] = [c for c in ("FP1", "FP2", "FP3") if c in have]
        return out

    def opens(self, stage: str) -> datetime:
        return max(self.end(c) for c in self.stages()[stage]) + LIVE_MARGIN + SETTLE

    @property
    def closes(self) -> datetime:
        return self.start("Q") - LIVE_MARGIN

    @property
    def score_from(self) -> datetime:
        return self.end("Q") + LIVE_MARGIN + SETTLE

    def to_json(self) -> dict:
        return {"year": self.year, "roundNumber": self.round_number, "round": self.round, "event": self.event,
                "sessions": self.sessions}

    @classmethod
    def from_json(cls, d: dict) -> "Weekend":
        return cls(d["year"], d["roundNumber"], d["round"], d["event"], d["sessions"])


def weekends_from_openf1(sessions: list[dict], meetings: list[dict], year: int) -> list[Weekend]:
    """Race weekends in date order, numbered as in the championship. Testing and cancelled rounds are left out."""
    info = {m["meeting_key"]: m for m in meetings}
    by_meeting: dict[int, dict[str, dict]] = {}
    for s in sessions:
        code = SESSION_CODES.get(s.get("session_name"))
        if code and not s.get("is_cancelled"):
            by_meeting.setdefault(s["meeting_key"], {})[code] = {
                "key": s["session_key"], "start": iso(parse_time(s["date_start"])), "end": iso(parse_time(s["date_end"]))}
    races = sorted(((k, v) for k, v in by_meeting.items() if "R" in v), key=lambda kv: kv[1]["R"]["start"])
    out = []
    for number, (key, codes) in enumerate(races, start=1):
        name, location = info[key]["meeting_name"], info[key].get("location") or ""
        out.append(Weekend(year, number, slug_for_event(name, location), name, codes))
    return out


def fetch_schedule(now: datetime, cache: Path) -> list[Weekend]:
    """This year's weekends, or next year's once this season has no qualifying left to run."""
    out: list[Weekend] = []
    for year in (now.year, now.year + 1):
        sessions = openf1("sessions", cache, year=year)
        if sessions:
            out += weekends_from_openf1(sessions, openf1("meetings", cache, year=year), year)
        if any("Q" in w.sessions and w.start("Q") > now for w in out):
            break
    return out


# ---------------------------------------------------------------------------
# What is published, and what is due


def _read(path: Path):
    return json.loads(path.read_text())


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False))


class Published:
    """The prediction files on disk, as pulled from Blob storage."""

    def __init__(self, root: Path):
        self.root = root
        stored = root / STORED_FILE
        self.stored = _read(stored) if stored.exists() else {}

    def path(self, weekend: Weekend, name: str) -> Path:
        return self.root / weekend.id / f"{name}.json"

    def has(self, weekend: Weekend, name: str) -> bool:
        return self.path(weekend, name).exists()

    def stored_at(self, weekend: Weekend, name: str) -> datetime | None:
        text = self.stored.get(f"{weekend.id}/{name}.json")
        return parse_time(text) if text else None

    def counted(self, weekend: Weekend) -> str | None:
        """The latest stage stored before qualifying started. Late or untimed files never count."""
        for name in reversed(STAGES):
            stored = self.stored_at(weekend, name)
            if self.has(weekend, name) and stored and stored < weekend.start("Q"):
                return name
        return None


@dataclass
class Plan:
    publish: list[tuple[Weekend, str]] = field(default_factory=list)
    score: list[Weekend] = field(default_factory=list)
    next_at: datetime | None = None
    next_label: str = ""

    @property
    def due(self) -> bool:
        return bool(self.publish or self.score)


def make_plan(weekends: list[Weekend], published: Published, now: datetime) -> Plan:
    plan = Plan()
    upcoming: list[tuple[datetime, str]] = []
    for w in weekends:
        if "Q" not in w.sessions:
            continue
        open_stage = None
        for stage in w.stages():
            if w.opens(stage) >= w.closes or published.has(w, stage):
                continue
            if w.opens(stage) > now:
                upcoming.append((w.opens(stage), f"{w.id} {stage} prediction"))
            elif now < w.closes:
                open_stage = stage  # stages come in order, so the last one wins
        if open_stage and not (open_stage == "early" and published.has(w, "final")):
            plan.publish.append((w, open_stage))
        if published.counted(w) and not published.has(w, "score"):
            if w.score_from > now:
                upcoming.append((w.score_from, f"{w.id} score"))
            elif now - w.score_from < SCORE_WINDOW:
                plan.score.append(w)
    if upcoming:
        plan.next_at, plan.next_label = min(upcoming)
    return plan


# ---------------------------------------------------------------------------
# OpenF1 data for one session


def driver_teams(session_key: int, cache: Path) -> dict[int, tuple[str, str]]:
    rows = openf1("drivers", cache, session_key=session_key)
    return {int(r["driver_number"]): (r["name_acronym"], r.get("team_name")) for r in rows if r.get("name_acronym")}


def session_times(session_key: int, cache: Path) -> pd.DataFrame:
    """Each driver's best time and position in a qualifying session, from the classification."""
    drivers = driver_teams(session_key, cache)
    rows = []
    for r in openf1("session_result", cache, session_key=session_key):
        code, team = drivers.get(int(r["driver_number"]), (None, None))
        parts = r.get("duration") if isinstance(r.get("duration"), list) else [r.get("duration")]
        times = [t for t in parts if t]
        if code and times:
            rows.append({"driver": code, "team": team, "best": min(times), "position": r.get("position")})
    out = pd.DataFrame(rows, columns=["driver", "team", "best", "position"])
    out["gapPct"] = 100.0 * (out["best"] / out["best"].min() - 1.0)
    out["team"] = out["team"].replace(pm.TEAM_ALIASES)
    return out


def practice_rows(weekend: Weekend, code: str, cache: Path) -> list[dict]:
    key = weekend.sessions[code]["key"]
    laps = best_laps(*(openf1(t, cache, session_key=key) for t in ("laps", "stints", "drivers")))
    return [{"year": weekend.year, "round": weekend.round, "session": code, **lap} for lap in laps]


def event_rows(times: pd.DataFrame, weekend: Weekend, session: str) -> pd.DataFrame:
    return times.drop(columns="position").assign(
        year=weekend.year, round=weekend.round, roundNumber=weekend.round_number, session=session, event=weekend.event)


# ---------------------------------------------------------------------------
# Predicting


class NoDataYet(RuntimeError):
    """OpenF1 has not published a session the prediction needs."""


@dataclass
class History:
    """Everything the model may learn from, before the current weekend is added."""
    events: pd.DataFrame
    practice: pd.DataFrame


def load_history(weekends: list[Weekend]) -> History:
    store = get_store()
    # A season's calendar file reaches main with its first ingest PR. Until then
    # the store cannot number the rounds, so take the numbers from the schedule.
    for w in weekends:
        store.rounds.setdefault((w.year, w.round), (w.round_number, w.event))
    return History(pm.build_event_table(store), pr.load_practice())


def before(history: History, weekend: Weekend, weekends: list[Weekend], cache: Path) -> History:
    """History up to the weekend, with rounds the weekly ingest has not delivered filled from OpenF1."""
    ev, prac = history.events, history.practice
    ev = ev[ev["year"] * 100 + ev["roundNumber"] < weekend.order]
    prac = prac[~((prac["year"] == weekend.year) & (prac["round"] == weekend.round))]
    new_ev, new_prac = [], []
    for w in weekends:
        if w.order >= weekend.order:
            continue
        seen = ev[(ev["year"] == w.year) & (ev["round"] == w.round)]["session"]
        for code in ("Q", "SQ"):
            if code in w.sessions and code not in set(seen):
                print(f"  {w.id} {code} is not in the dataset, reading it from OpenF1")
                new_ev.append(event_rows(session_times(w.sessions[code]["key"], cache), w, code))
        if prac[(prac["year"] == w.year) & (prac["round"] == w.round)].empty:
            for code in pr.SESSIONS:
                if code in w.sessions:
                    new_prac += practice_rows(w, code, cache)
    if new_ev:
        ev = pd.concat([ev, *new_ev], ignore_index=True)
    if new_prac:
        prac = pd.concat([prac, pd.DataFrame(new_prac)], ignore_index=True)
    return History(ev, prac)


def predict(weekend: Weekend, stage: str, history: History, cache: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Predicted gaps for everyone entered, and the rows the model was trained on."""
    codes = weekend.stages()[stage]
    ev, prac = history.events, history.practice
    for code in codes:
        if code == "SQ":
            times = session_times(weekend.sessions["SQ"]["key"], cache)
            if times.empty:
                raise NoDataYet(f"{weekend.id}: no sprint qualifying times yet")
            ev = pd.concat([ev, event_rows(times, weekend, "SQ")], ignore_index=True)
        else:
            rows = practice_rows(weekend, code, cache)
            if not rows and code == codes[-1]:
                raise NoDataYet(f"{weekend.id}: no {code} laps yet")
            if rows:
                prac = pd.concat([prac, pd.DataFrame(rows)], ignore_index=True)
    if stage == "early":
        # Train on what past weekends looked like at the same point.
        prac = prac[prac["session"] != "FP3"]

    # The last session has the race drivers. FP1 can have rookies standing in.
    entry = pd.DataFrame(driver_teams(weekend.sessions[codes[-1]]["key"], cache).values(), columns=["driver", "team"])
    if entry.empty:
        raise NoDataYet(f"{weekend.id}: no {codes[-1]} entry list yet")
    entry["teamName"] = entry["team"]  # what the site shows; the model joins on the alias
    entry["team"] = entry["team"].replace(pm.TEAM_ALIASES)
    entry = event_rows(entry.assign(best=None, position=None, gapPct=float("nan")), weekend, "Q")

    feats = pm.add_features(pd.concat([ev, entry], ignore_index=True), prac, predict_order=weekend.order)
    train, test = feats[feats["order"] < weekend.order], feats[feats["order"] == weekend.order].copy()
    test["predModel"] = pm.make_model().fit(train[pm.FEATURES], train["gapPct"]).predict(test[pm.FEATURES])
    test = pm.add_baselines(test, float(train["gapPct"].median()))
    return test.sort_values(["predModel", "driver"]).reset_index(drop=True), train


def prediction_payload(weekend: Weekend, stage: str, test: pd.DataFrame, train: pd.DataFrame, published_at: datetime) -> dict:
    last = train.sort_values("order").iloc[-1]
    return {
        "year": weekend.year, "round": weekend.round, "roundNumber": weekend.round_number, "event": weekend.event,
        "stage": stage, "inputs": weekend.stages()[stage], "publishedAt": iso(published_at),
        "qualifyingStart": weekend.sessions["Q"]["start"], "runUrl": run_url(), "commit": os.environ.get("GITHUB_SHA"),
        "trainedOn": {"events": int(train["order"].nunique()), "rows": len(train),
                      "lastEvent": f"{int(last['year'])} {last['event']}"},
        "predictions": [
            {"position": i, "driver": r.driver, "team": r.teamName, "gapPct": round(float(r.predModel), 3),
             "teamForm": round(float(r.predTeamForm), 3), "lastEvent": round(float(r.predLastEvent), 3)}
            for i, r in enumerate(test.itertuples(), start=1)
        ],
    }


def run_url() -> str | None:
    env = os.environ
    if not env.get("GITHUB_RUN_ID"):
        return None
    return f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"


# ---------------------------------------------------------------------------
# Scoring


def score_payload(prediction: dict, times: pd.DataFrame, scored_at: datetime) -> dict:
    """Compare a prediction with the result.

    Gaps are scored like the backtest: drivers without a time, or more than
    MAX_GAP_PCT off pole, are left out of the error. Pole and the top 10 use
    the classification.
    """
    pred = pd.DataFrame(prediction["predictions"]).rename(columns={"position": "predictedPosition", "gapPct": "predictedGap"})
    both = pred.merge(times[["driver", "position", "gapPct"]], on="driver", how="left")
    timed = both[both["gapPct"] <= pm.MAX_GAP_PCT]
    if timed.empty:
        raise NoDataYet(f"{prediction['year']}/{prediction['round']}: none of the predicted drivers has a time yet")
    pole = times.loc[times["position"] == 1, "driver"]
    if pole.empty:
        raise NoDataYet(f"{prediction['year']}/{prediction['round']}: the classification has no pole position yet")

    def method(col: str) -> dict:
        spearman = float(timed[col].rank().corr(timed["gapPct"].rank()))
        order = both.sort_values([col, "driver"])["driver"].tolist()
        return {
            "maePct": round(float((timed[col] - timed["gapPct"]).abs().mean()), 4),
            "spearman": 0.0 if math.isnan(spearman) else round(spearman, 4),  # blank when every value ties
            "poleHit": order[0] == pole.iloc[0],
            "top10": len(set(order[:10]) & set(times.loc[times["position"] <= 10, "driver"])),
        }

    return {
        "year": prediction["year"], "round": prediction["round"], "stage": prediction["stage"],
        "scoredAt": iso(scored_at), "pole": pole.iloc[0], "driversScored": len(timed),
        "model": method("predictedGap"), "teamForm": method("teamForm"), "lastEvent": method("lastEvent"),
        "actual": [
            {"driver": r.driver, "position": None if pd.isna(r.position) else int(r.position), "gapPct": round(float(r.gapPct), 3)}
            for r in times.sort_values("gapPct").itertuples()
        ],
    }


def season_summary(scores: list[dict]) -> dict | None:
    if not scores:
        return None
    n = len(scores)
    out: dict = {"events": n}
    for name in ("model", "teamForm", "lastEvent"):
        rows = [s[name] for s in scores]
        out[name] = {
            "maePct": round(sum(r["maePct"] for r in rows) / n, 4),
            "spearman": round(sum(r["spearman"] for r in rows) / n, 4),
            "poleHits": sum(r["poleHit"] for r in rows),
            "top10": round(sum(r["top10"] for r in rows) / n, 2),
        }
    return out


def build_index(weekends: list[Weekend], published: Published, now: datetime) -> dict:
    """The one file the site reads: the schedule, and every round with a prediction that counts."""
    rounds = []
    for folder in sorted(p for p in published.root.glob("*/*") if p.is_dir()):
        files = {name: _read(folder / f"{name}.json") for name in (*STAGES, "score") if (folder / f"{name}.json").exists()}
        pred = next((files[s] for s in reversed(STAGES) if s in files), None)
        if pred is None:
            continue
        # Rounds from past seasons are no longer in the schedule; their own file has the start time.
        w = next((w for w in weekends if (w.year, w.round) == (pred["year"], pred["round"])), None) or Weekend(
            pred["year"], pred["roundNumber"], pred["round"], pred["event"], {"Q": {"start": pred["qualifyingStart"]}})
        stage = published.counted(w)
        if stage is None:
            print(f"  {w.id}: no prediction was stored before qualifying, leaving it out")
            continue
        rounds.append({**files[stage], "qualifyingStart": w.sessions["Q"]["start"],
                       "storedAt": iso(published.stored_at(w, stage)), "score": files.get("score")})
    rounds.sort(key=lambda r: (r["year"], r["roundNumber"]))
    scores: dict[int, list[dict]] = {}
    for r in rounds:
        if r["score"]:
            scores.setdefault(r["year"], []).append(r["score"])
    return {"updatedAt": iso(now), "schedule": [w.to_json() for w in weekends if "Q" in w.sessions],
            "seasons": {str(y): season_summary(s) for y, s in scores.items()}, "rounds": rounds}


# ---------------------------------------------------------------------------
# Commands


def set_output(**values) -> None:
    for k, v in values.items():
        print(f"{k}={v}")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as handle:
            handle.writelines(f"{k}={v}\n" for k, v in values.items())


def summarise(payload: dict) -> str:
    """A table for the public job summary, so the prediction is also on record at GitHub."""
    lines = [f"### {payload['year']} {payload['event']}, {payload['stage']} prediction", "",
             f"Made {payload['publishedAt']}, qualifying starts {payload['qualifyingStart']}. "
             f"Uses {', '.join(payload['inputs'])}.", "", "| | Driver | Team | Gap to pole |", "|---|---|---|---|"]
    lines += [f"| {p['position']} | {p['driver']} | {p['team']} | {p['gapPct']:.2f}% |" for p in payload["predictions"]]
    return "\n".join(lines) + "\n"


def saved_schedule(root: Path) -> list[Weekend] | None:
    path = root / "index.json"
    return [Weekend.from_json(d) for d in _read(path)["schedule"]] if path.exists() else None


def current_schedule(root: Path, now: datetime, cache: Path) -> tuple[list[Weekend], bool]:
    """The schedule, and whether it differs from the published one."""
    saved = saved_schedule(root)
    try:
        weekends = fetch_schedule(now, cache)
    except OpenF1Error as exc:
        if saved is None:
            raise
        # OpenF1 refuses free requests while a session is running.
        print(f"OpenF1 is not answering ({exc}). Using the saved schedule.")
        return saved, False
    if not weekends and saved:
        return saved, False
    return weekends, [w.to_json() for w in weekends if "Q" in w.sessions] != [w.to_json() for w in saved or []]


def cmd_plan(root: Path, now: datetime, cache: Path) -> int:
    weekends, changed = current_schedule(root, now, cache)
    plan = make_plan(weekends, Published(root), now)
    wait = 0
    act = plan.due or changed or not (root / "index.json").exists()
    if not plan.due and plan.next_at:
        print(f"Next: {plan.next_label} at {iso(plan.next_at)}")
        if plan.next_at - now <= MAX_WAIT:
            act, wait = True, int((plan.next_at - now).total_seconds()) + 1
    set_output(act=str(act).lower(), wait=wait, history=str(bool(plan.publish or wait)).lower())
    return 0


def publish(w: Weekend, stage: str, weekends: list[Weekend], history: History, root: Path, cache: Path, clock) -> dict:
    test, train = predict(w, stage, before(history, w, weekends, cache), cache)
    now = clock()
    if now >= w.start("Q"):
        raise RuntimeError(f"{w.id}: qualifying has started, so this prediction is not published")
    payload = prediction_payload(w, stage, test, train, now)
    _write(root / w.id / f"{stage}.json", payload)
    return payload


def cmd_run(root: Path, now: datetime, cache: Path, attempts: int = 5, pause: int = 180) -> int:
    weekends, _ = current_schedule(root, now, cache)
    plan = make_plan(weekends, Published(root), now)
    failures = 0
    history = load_history(weekends) if plan.publish else None
    jobs = [(w, stage) for w, stage in plan.publish] + [(w, "score") for w in plan.score]
    for w, name in jobs:
        for attempt in range(1, attempts + 1):
            try:
                if name == "score":
                    pred = _read(root / w.id / f"{Published(root).counted(w)}.json")
                    result = score_payload(pred, session_times(w.sessions["Q"]["key"], cache), now)
                    _write(root / w.id / "score.json", result)
                    text = f"### {w.year} {w.event}, score\n\nAverage error {result['model']['maePct']:.2f}%, pole {result['pole']}.\n"
                else:
                    text = summarise(publish(w, name, weekends, history, root, cache, lambda: datetime.now(timezone.utc)))
                print(text)
                if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                    with open(summary, "a", encoding="utf-8") as handle:
                        handle.write(text + "\n")
                break
            except (NoDataYet, OpenF1Error) as exc:
                print(f"{w.id} {name}, attempt {attempt}: {exc}", flush=True)
                late = name != "score" and datetime.now(timezone.utc) + timedelta(seconds=pause) >= w.closes
                if attempt == attempts or late:
                    print(f"::error::{w.id}: could not write the {name} file. {exc}")
                    failures += 1
                    break
                time.sleep(pause)
                cache = Path(tempfile.mkdtemp())  # an incomplete answer may be cached
    return 1 if failures else 0


def cmd_index(root: Path, now: datetime, cache: Path) -> int:
    weekends, _ = current_schedule(root, now, cache)
    index = build_index(weekends, Published(root), now)
    _write(root / "index.json", index)
    print(f"index.json: {len(index['schedule'])} weekends scheduled, {len(index['rounds'])} predicted")
    return 0


def cmd_replay(year: int, rounds: list[str], out: Path, cache: Path) -> int:
    """Walk past weekends through the same plan, predict, store and score steps."""
    weekends = weekends_from_openf1(openf1("sessions", cache, year=year), openf1("meetings", cache, year=year), year)
    unknown = set(rounds) - {w.round for w in weekends}
    if unknown:
        raise SystemExit(f"No such rounds in {year}: {', '.join(sorted(unknown))}")
    history = load_history(weekends)
    stored: dict[str, str] = {}
    now = None
    for w in weekends:
        if (rounds and w.round not in rounds) or "Q" not in w.sessions:
            continue
        for stage in w.stages():
            now = w.opens(stage)
            due = make_plan([w], Published(out), now).publish
            if due != [(w, stage)]:
                print(f"{w.id}: {stage} was not due, skipping")
                continue
            try:
                publish(w, stage, weekends, history, out, cache, lambda: now)  # noqa: B023
            except NoDataYet as exc:
                print(exc)
                continue
            stored[f"{w.id}/{stage}.json"] = iso(now)
            _write(out / STORED_FILE, stored)
        now = w.score_from
        published = Published(out)
        if make_plan([w], published, now).score != [w]:
            print(f"{w.id}: nothing to score")
            continue
        pred = _read(published.path(w, published.counted(w)))
        result = score_payload(pred, session_times(w.sessions["Q"]["key"], cache), now)
        _write(published.path(w, "score"), result)
        print(f"{w.id} {pred['stage']}: error {result['model']['maePct']:.3f}% (team form {result['teamForm']['maePct']:.3f}%), "
              f"predicted pole {pred['predictions'][0]['driver']}, actual {result['pole']}", flush=True)
    if now:
        _write(out / "index.json", build_index(weekends, Published(out), now))
        print(json.dumps(_read(out / "index.json")["seasons"], indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "run", "index", "replay"])
    ap.add_argument("--dir", type=Path, help="Predictions folder (default data/predictions, or data/predictions-replay)")
    ap.add_argument("--cache", type=Path, help="Keep API answers here (default: a new temporary folder)")
    ap.add_argument("--year", type=int, default=2026, help="replay: season")
    ap.add_argument("--rounds", nargs="*", default=[], help="replay: round ids (default: all)")
    args = ap.parse_args(argv)
    cache = args.cache or Path(tempfile.mkdtemp())
    if args.command == "replay":
        return cmd_replay(args.year, args.rounds, args.dir or REPLAY_DIR, cache)
    command = {"plan": cmd_plan, "run": cmd_run, "index": cmd_index}[args.command]
    return command(args.dir or DEFAULT_DIR, datetime.now(timezone.utc), cache)


if __name__ == "__main__":
    sys.exit(main())
