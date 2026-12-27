"""Qualifying pace prediction.

Target: each driver's gap to pole in qualifying, as a percentage of the pole
time. Every feature is built only from events that happened before the
weekend being predicted, plus that weekend's practice and sprint qualifying,
which run before the grand prix qualifying. The model is checked with walk-forward
validation: for each test weekend it is trained on every earlier weekend
only, so no future data leaks into a prediction.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, VotingRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import HuberRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import practice as pr
from .data_access import SessionKey, SessionStore

MAX_GAP_PCT = 7.0  # beyond this the driver did not set a representative time
EWM_HALFLIFE = 3.0

# Rebrands keep one identity so form carries across seasons.
TEAM_ALIASES = {
    "RB": "Racing Bulls",
    "Visa Cash App RB": "Racing Bulls",
    "Kick Sauber": "Sauber / Audi",
    "Sauber": "Sauber / Audi",
    "Audi": "Sauber / Audi",
}

FEATURES = [
    "drvPrev", "drvEwm", "teamPrev", "teamEwm", "teamSeasonEwm", "mateDeltaEwm",
    "teamTrackLastYear", "sqGap", "roundNumber", "newRegs", "eventsInSeason",
    *pr.FEATURES,
]
FEATURE_LABELS = {
    "drvPrev": "Driver gap at last event",
    "drvEwm": "Driver recent form",
    "teamPrev": "Team gap at last event",
    "teamEwm": "Team recent form",
    "teamSeasonEwm": "Team form this season",
    "mateDeltaEwm": "Driver vs teammate form",
    "teamTrackLastYear": "Team gap here last year",
    "sqGap": "Sprint qualifying gap (same weekend)",
    "roundNumber": "Round of season",
    "newRegs": "New regulations year",
    "eventsInSeason": "Events run this season",
    **pr.FEATURE_LABELS,
}


def _best_times(store: SessionStore, key: SessionKey) -> pd.DataFrame:
    """Each driver's best time: official if there is one, otherwise from their valid laps.

    The official results sometimes list a driver, or a whole session, without
    any times. Falling back to the laps keeps those weekends in the model.
    """
    laps = store.laps(key)
    laps = laps[(laps["isValid"] == True) & laps["lapTimeSeconds"].notna()]  # noqa: E712
    lap_best = laps.groupby("driver").agg(team=("team", "first"), best=("lapTimeSeconds", "min")).reset_index()
    res = store.qualifying_results(key)
    if not res.empty and {"q1Time", "q2Time", "q3Time"} <= set(res.columns):
        best = res[["q1Time", "q2Time", "q3Time"]].astype(float).min(axis=1)
        best = best.fillna(res["driverCode"].map(lap_best.set_index("driver")["best"]))
        out = pd.DataFrame({"driver": res["driverCode"], "team": res["teamName"], "best": best})
    else:
        out = lap_best
    out = out.dropna(subset=["best"])
    if out.empty:
        return out
    out["gapPct"] = 100.0 * (out["best"] / out["best"].min() - 1.0)
    return out


def build_event_table(store: SessionStore, years=None) -> pd.DataFrame:
    """One row per driver per qualifying session (Q and SQ), with gap to pole."""
    rows = []
    for key in store.list_sessions(years=years, sessions=["Q", "SQ"]):
        best = _best_times(store, key)
        if best.empty:
            continue
        rows.append(best.assign(year=key.year, round=key.round, roundNumber=key.round_number,
                                session=key.session, event=store.event_name(key)))
    df = pd.concat(rows, ignore_index=True)
    df["team"] = df["team"].replace(TEAM_ALIASES)
    return df


def add_features(
    events: pd.DataFrame, practice: pd.DataFrame | None = None, predict_order: int | None = None
) -> pd.DataFrame:
    """Build leak-free features for every grand prix qualifying row.

    ``practice`` comes from ``practice.load_practice``. Without it the practice
    columns are empty and the model runs on form alone.

    ``predict_order`` (year * 100 + round) keeps the rows of a qualifying that
    has not been run yet, whose gaps are blank.
    """
    q = events[events["session"] == "Q"].copy()
    q["order"] = q["year"] * 100 + q["roundNumber"]
    q = q[(q["gapPct"] <= MAX_GAP_PCT) | (q["order"] == predict_order)]
    q = q.sort_values(["order", "gapPct"]).reset_index(drop=True)

    def lagged_ewm(s: pd.Series) -> pd.Series:
        return s.shift(1).ewm(halflife=EWM_HALFLIFE, ignore_na=True).mean()

    q["drvPrev"] = q.groupby("driver")["gapPct"].shift(1)
    q["drvEwm"] = q.groupby("driver")["gapPct"].transform(lagged_ewm)

    team_ev = q.groupby(["team", "order", "year"], as_index=False)["gapPct"].mean().sort_values("order")
    team_ev["teamPrev"] = team_ev.groupby("team")["gapPct"].shift(1)
    team_ev["teamEwm"] = team_ev.groupby("team")["gapPct"].transform(lagged_ewm)
    team_ev["teamSeasonEwm"] = team_ev.groupby(["team", "year"])["gapPct"].transform(lagged_ewm)
    q = q.merge(team_ev.drop(columns="gapPct"), on=["team", "order", "year"], how="left")

    q["mateDelta"] = q["gapPct"] - q.groupby(["team", "order"])["gapPct"].transform("mean")
    q["mateDeltaEwm"] = q.groupby("driver")["mateDelta"].transform(lagged_ewm)

    last_year = team_ev.merge(q[["order", "round"]].drop_duplicates(), on="order")
    last_year = last_year.assign(year=last_year["year"] + 1)[["team", "year", "round", "gapPct"]]
    last_year = last_year.rename(columns={"gapPct": "teamTrackLastYear"})
    q = q.merge(last_year, on=["team", "year", "round"], how="left")

    sq = events[events["session"] == "SQ"][["driver", "year", "round", "gapPct"]].rename(columns={"gapPct": "sqGap"})
    sq = sq[sq["sqGap"] <= MAX_GAP_PCT]
    q = q.merge(sq, on=["driver", "year", "round"], how="left")

    if practice is None:
        practice = pd.DataFrame(columns=pr.COLUMNS).astype({"year": int, "best": float})
    q = pr.add_practice_features(q, practice, MAX_GAP_PCT)

    q["newRegs"] = (q["year"] == 2026).astype(int)
    q["eventsInSeason"] = q.groupby("year")["order"].rank(method="dense") - 1
    return q.drop(columns=["mateDelta"]).sort_values(["order", "gapPct"]).reset_index(drop=True)


def make_model() -> VotingRegressor:
    """Average of boosted trees and a robust linear model.

    The trees pick up interactions, the linear model extrapolates steadily when
    form moves outside what the trees have seen. Both down-weight the odd
    chaotic session, and their errors differ enough that the average beats either.
    """
    trees = HistGradientBoostingRegressor(
        loss="absolute_error", learning_rate=0.05, max_iter=300, max_depth=3,
        min_samples_leaf=20, l2_regularization=1.0, random_state=0,
    )
    linear = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(),
        HuberRegressor(epsilon=1.1, alpha=10.0, max_iter=1000),
    )
    return VotingRegressor([("trees", trees), ("linear", linear)])


@dataclass
class EvalResult:
    predictions: pd.DataFrame
    metrics: dict
    per_event: pd.DataFrame
    importance: pd.DataFrame


def _rank_metrics(g: pd.DataFrame, col: str) -> dict:
    # Rows arrive sorted by the true result, so break prediction ties by driver
    # code, never by row order, or tied predictions would borrow the answer.
    g = g.sort_values("driver")
    pred_rank = g[col].rank(method="first")
    true_rank = g["gapPct"].rank(method="first")
    top10_pred = set(g.loc[pred_rank <= 10, "driver"])
    top10_true = set(g.loc[true_rank <= 10, "driver"])
    return {
        "spearman": float(g[col].rank().corr(g["gapPct"].rank())),
        "poleHit": float(g.loc[pred_rank.idxmin(), "driver"] == g.loc[true_rank.idxmin(), "driver"]),
        "top10Overlap": len(top10_pred & top10_true) / 10.0,
    }


def add_baselines(pred: pd.DataFrame, fallback: float) -> pd.DataFrame:
    """Baselines: last event's gap (falling back to team form), and team recent form."""
    pred["predLastEvent"] = pred["drvPrev"].fillna(pred["teamEwm"]).fillna(fallback)
    pred["predTeamForm"] = pred["teamEwm"].fillna(pred["drvPrev"]).fillna(fallback)
    return pred


def walk_forward(features: pd.DataFrame, first_test_order: int, min_train_events: int = 8) -> EvalResult:
    """Train on every event before each test event, predict it, repeat."""
    orders = sorted(features["order"].unique())
    preds = []
    for o in orders:
        if o < first_test_order:
            continue
        train = features[features["order"] < o]
        if train["order"].nunique() < min_train_events:
            continue
        test = features[features["order"] == o].copy()
        model = make_model().fit(train[FEATURES], train["gapPct"])
        test["predModel"] = model.predict(test[FEATURES])
        preds.append(test)
    pred = pd.concat(preds, ignore_index=True)
    pred = add_baselines(pred, pred["gapPct"].median())

    methods = {"model": "predModel", "lastEvent": "predLastEvent", "teamForm": "predTeamForm"}
    per_event_rows = []
    for (o, year, rnd, event), g in pred.groupby(["order", "year", "roundNumber", "event"]):
        row = {"order": int(o), "year": int(year), "roundNumber": int(rnd), "event": event}
        for name, col in methods.items():
            row[f"{name}Mae"] = float((g[col] - g["gapPct"]).abs().mean())
            for k, v in _rank_metrics(g, col).items():
                row[f"{name}{k[0].upper()}{k[1:]}"] = v
        per_event_rows.append(row)
    per_event = pd.DataFrame(per_event_rows)

    metrics = {"testEvents": int(per_event.shape[0]), "testRows": int(pred.shape[0])}
    for name, col in methods.items():
        err = pred[col] - pred["gapPct"]
        metrics[name] = {
            "maePct": float(err.abs().mean()),
            "rmsePct": float(np.sqrt((err ** 2).mean())),
            "maeSeconds": float((err.abs() / 100.0 * pred["best"] / (1 + pred["gapPct"] / 100.0)).mean()),
            "spearman": float(per_event[f"{name}Spearman"].mean()),
            "poleHitRate": float(per_event[f"{name}PoleHit"].mean()),
            "top10Overlap": float(per_event[f"{name}Top10Overlap"].mean()),
        }

    # Permutation importance: train before the last season in the test window, score on it.
    last_year = int(pred["year"].max())
    train = features[features["year"] < last_year]
    hold = features[features["year"] == last_year]
    model = make_model().fit(train[FEATURES], train["gapPct"])
    imp = permutation_importance(model, hold[FEATURES], hold["gapPct"], n_repeats=10, random_state=0,
                                 scoring="neg_mean_absolute_error")
    importance = pd.DataFrame({
        "feature": FEATURES,
        "label": [FEATURE_LABELS[f] for f in FEATURES],
        "importance": imp.importances_mean,
        "std": imp.importances_std,
    }).sort_values("importance", ascending=False)
    return EvalResult(pred, metrics, per_event, importance)
