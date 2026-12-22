"""Practice pace features for the qualifying model.

Reads the summaries written by ``scripts/data_fetching/fetch_practice.py``
(each driver's best lap per tyre in FP1 to FP3). Every practice session runs
before grand prix qualifying, so nothing here leaks the result. Sprint weekends
only have FP1.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .data_access import REPO_ROOT

PRACTICE_DIR = REPO_ROOT / "public" / "data" / "practice"
KEYS = ["year", "round"]
COLUMNS = [*KEYS, "session", "driver", "compound", "best"]
SESSIONS = ("FP1", "FP2", "FP3")
FEATURE_LABELS = {
    "pracBest": "Practice gap, best lap",
    "pracSoft": "Practice gap on softs",
    "pracLast": "Gap in last practice",
    "pracTeam": "Team practice gap",
    "pracVsField": "Practice gap vs midfield",
    "pracField": "Field spread in practice",
    "pracFP1": "FP1 gap",
    "pracFP2": "FP2 gap",
    "pracFP3": "FP3 gap",
}
FEATURES = list(FEATURE_LABELS)


def load_practice(practice_dir: Path = PRACTICE_DIR) -> pd.DataFrame:
    """One row per driver, compound and practice session."""
    rows = []
    for path in sorted(Path(practice_dir).glob("*.json")):
        data = json.loads(path.read_text())
        for s in data["sessions"]:
            rows += [{"year": data["year"], "round": s["round"], "session": s["session"], **lap} for lap in s["laps"]]
    return pd.DataFrame(rows, columns=COLUMNS)


def _gaps(laps: pd.DataFrame, extra: list[str], max_gap: float) -> pd.DataFrame:
    """Each driver's gap (%) to the fastest lap of the weekend, or of each session."""
    by = KEYS + extra
    best = laps.groupby([*by, "driver"], as_index=False)["best"].min()
    best["gap"] = 100.0 * (best["best"] / best.groupby(by)["best"].transform("min") - 1.0)
    return best[best["gap"] <= max_gap].drop(columns="best")


def add_practice_features(q: pd.DataFrame, practice: pd.DataFrame, max_gap: float) -> pd.DataFrame:
    """Add the practice columns to qualifying rows (NaN where a driver has no laps)."""
    per_session = _gaps(practice, ["session"], max_gap)
    # The driver's own last session, before the gap limit: a slow final session
    # must leave a blank, not fall back to an earlier one.
    last = practice.groupby([*KEYS, "driver"], as_index=False)["session"].max()
    vs_field = per_session.assign(
        gap=per_session["gap"] - per_session.groupby([*KEYS, "session"])["gap"].transform("median")
    ).groupby([*KEYS, "driver"], as_index=False)["gap"].mean()
    columns = {
        "pracBest": _gaps(practice, [], max_gap),
        "pracSoft": _gaps(practice[practice["compound"] == "SOFT"], [], max_gap),
        "pracLast": per_session.merge(last, on=[*KEYS, "driver", "session"]),
        "pracVsField": vs_field,
        **{f"prac{s}": per_session[per_session["session"] == s] for s in SESSIONS},
    }
    for name, frame in columns.items():
        frame = frame[[*KEYS, "driver", "gap"]].rename(columns={"gap": name})
        q = q.merge(frame, on=[*KEYS, "driver"], how="left")
    q["pracTeam"] = q.groupby(["year", "round", "team"])["pracBest"].transform("mean")
    q["pracField"] = q.groupby(KEYS)["pracBest"].transform("median")
    return q
