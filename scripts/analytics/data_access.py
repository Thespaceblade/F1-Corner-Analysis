"""Storage-agnostic access to session data.

Analysis code only talks to a :class:`SessionStore`. Two backends exist:

* ``JsonSessionStore`` reads ``public/data/sessions/{year}/{round}/{session}/session.json``
  (what the repo ships today).
* ``ParquetSessionStore`` reads one Hive-partitioned Parquet dataset per table
  (``laps``, ``corners``, ``qualifying_results``, ``race_results``, ``drivers``,
  ``sessions``), laid out as ``{root}/{table}/year=YYYY/round={id}/session={code}/``. The root can be a local folder or any
  fsspec/pyarrow URL (for example Azure Blob ``abfs://``).

Pick one with :func:`get_store`, which honours ``F1_DATA_BACKEND`` (``json`` or
``parquet``) and ``F1_PARQUET_ROOT``. Every table comes back as a pandas
DataFrame with the session.json field names (camelCase) plus ``year``,
``round`` and ``session`` columns, whatever the backend.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Protocol

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SESSIONS_DIR = REPO_ROOT / "public" / "data" / "sessions"
DEFAULT_CALENDAR_DIR = REPO_ROOT / "public" / "data"

TABLES = ("laps", "corners", "qualifying_results", "race_results")

LAP_COLUMNS = [
    "driver", "team", "lapNumber", "stint", "compound", "tyreLife", "lapTimeSeconds",
    "sessionTimeSeconds", "isPersonalBest", "trackStatus", "hasData", "isValid",
]
CORNER_COLUMNS = [
    "driver", "lapNumber", "cornerNumber", "detectedCornerIndex", "entrySpeed", "apexSpeed",
    "exitSpeed", "minSpeed", "brakingDistance", "entryDistance", "apexDistance",
    "exitDistance", "cornerTime",
]


@dataclass(frozen=True, order=True)
class SessionKey:
    """Identifies one session. ``round_number`` orders rounds within a season."""

    year: int
    round_number: int
    round: str
    session: str

    @property
    def event(self) -> tuple[int, str]:
        return (self.year, self.round)


class SessionStore(Protocol):
    def list_sessions(
        self, years: Iterable[int] | None = None, sessions: Iterable[str] | None = None
    ) -> list[SessionKey]: ...

    def laps(self, key: SessionKey) -> pd.DataFrame: ...

    def corners(self, key: SessionKey) -> pd.DataFrame: ...

    def qualifying_results(self, key: SessionKey) -> pd.DataFrame: ...

    def race_results(self, key: SessionKey) -> pd.DataFrame: ...

    def event_name(self, key: SessionKey) -> str: ...


def load_round_numbers(calendar_dir: Path = DEFAULT_CALENDAR_DIR) -> dict[tuple[int, str], tuple[int, str]]:
    """Map (year, round id) to (round number, event name) from calendarYYYY.json."""
    out: dict[tuple[int, str], tuple[int, str]] = {}
    for path in sorted(calendar_dir.glob("calendar*.json")):
        data = json.loads(path.read_text())
        for rnd in data.get("rounds", []):
            out[(int(data["year"]), rnd["id"])] = (int(rnd["round"]), rnd.get("name", rnd["id"]))
    return out


def _with_key(df: pd.DataFrame, key: SessionKey) -> pd.DataFrame:
    df = df.copy()
    df["year"] = key.year
    df["round"] = key.round
    df["roundNumber"] = key.round_number
    df["session"] = key.session
    return df


def _filter_keys(keys: Iterable[SessionKey], years, sessions) -> list[SessionKey]:
    years = set(years) if years is not None else None
    sessions = set(sessions) if sessions is not None else None
    return sorted(
        k for k in keys
        if (years is None or k.year in years) and (sessions is None or k.session in sessions)
    )


class JsonSessionStore:
    """Reads the per-session JSON files committed to the repo."""

    def __init__(self, sessions_dir: Path = DEFAULT_SESSIONS_DIR, calendar_dir: Path = DEFAULT_CALENDAR_DIR, cache_size: int = 2):
        self.sessions_dir = Path(sessions_dir)
        self.rounds = load_round_numbers(calendar_dir)
        # Session files are 10-60 MB each, so keep only the last few parsed.
        self._load = lru_cache(maxsize=cache_size)(self._read)

    def list_sessions(self, years=None, sessions=None) -> list[SessionKey]:
        keys = []
        for path in self.sessions_dir.glob("*/*/*/session.json"):
            session, rnd, year = path.parent.name, path.parent.parent.name, path.parent.parent.parent.name
            if not year.isdigit():
                continue
            number, _ = self.rounds.get((int(year), rnd), (999, rnd))
            keys.append(SessionKey(int(year), number, rnd, session))
        return _filter_keys(keys, years, sessions)

    def _read(self, key: SessionKey) -> dict:
        path = self.sessions_dir / str(key.year) / key.round / key.session / "session.json"
        return json.loads(path.read_text())

    def event_name(self, key: SessionKey) -> str:
        cal = self.rounds.get((key.year, key.round))
        if cal:
            return cal[1]
        return (self._load(key).get("meta", {}).get("event") or {}).get("name") or key.round

    def laps(self, key: SessionKey) -> pd.DataFrame:
        data = self._load(key)
        df = pd.DataFrame(data.get("laps", []))
        teams = {code: (d or {}).get("team") for code, d in (data.get("drivers") or {}).items()}
        if df.empty:
            return _with_key(pd.DataFrame(columns=LAP_COLUMNS), key)
        df["team"] = df["driver"].map(teams)
        return _with_key(df.reindex(columns=LAP_COLUMNS), key)

    def corners(self, key: SessionKey) -> pd.DataFrame:
        frames = [
            pd.DataFrame(rows).assign(driver=code)
            for code, rows in (self._load(key).get("corners") or {}).items()
            if rows
        ]
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=CORNER_COLUMNS)
        return _with_key(df.reindex(columns=CORNER_COLUMNS), key)

    def qualifying_results(self, key: SessionKey) -> pd.DataFrame:
        return _with_key(pd.DataFrame(self._load(key).get("qualifyingResults") or []), key)

    def race_results(self, key: SessionKey) -> pd.DataFrame:
        return _with_key(pd.DataFrame(self._load(key).get("raceResults") or []), key)


class ParquetSessionStore:
    """Reads Hive-partitioned Parquet datasets: ``{root}/{table}/year=…/round=…/session=…``.

    Column names are expected to match the JSON field names. If the Parquet
    layer renames columns, add the mapping to ``column_map`` (Parquet name to
    JSON name) rather than changing the analysis code.
    """

    def __init__(self, root: str, calendar_dir: Path = DEFAULT_CALENDAR_DIR, column_map: dict[str, str] | None = None):
        import pyarrow.dataset as ds  # imported lazily so the JSON path needs no pyarrow

        self._ds = ds
        self.root = root.rstrip("/")
        self.rounds = load_round_numbers(calendar_dir)
        self.column_map = column_map or {}
        self._datasets: dict[str, object] = {}

    def _dataset(self, table: str):
        if table not in self._datasets:
            self._datasets[table] = self._ds.dataset(f"{self.root}/{table}", format="parquet", partitioning="hive")
        return self._datasets[table]

    def _table(self, table: str, key: SessionKey) -> pd.DataFrame:
        ds = self._ds
        expr = (ds.field("year") == key.year) & (ds.field("round") == key.round) & (ds.field("session") == key.session)
        df = self._dataset(table).to_table(filter=expr).to_pandas()
        df = df.rename(columns=self.column_map).drop(columns=["year", "round", "session"], errors="ignore")
        return _with_key(df, key)

    def list_sessions(self, years=None, sessions=None) -> list[SessionKey]:
        tbl = self._dataset("laps").to_table(columns=["year", "round", "session"])
        uniq = tbl.to_pandas().drop_duplicates()
        keys = [
            SessionKey(int(r.year), self.rounds.get((int(r.year), r.round), (999, r.round))[0], str(r.round), str(r.session))
            for r in uniq.itertuples()
        ]
        return _filter_keys(keys, years, sessions)

    def event_name(self, key: SessionKey) -> str:
        if (key.year, key.round) in self.rounds:
            return self.rounds[(key.year, key.round)][1]
        meta = self._table("sessions", key)
        event = meta["event"].iloc[0] if "event" in meta.columns and len(meta) else None
        return (event or {}).get("name") or key.round

    def laps(self, key):
        df = self._table("laps", key)
        if "team" not in df.columns:
            teams = self._table("drivers", key)
            df["team"] = df["driver"].map(dict(zip(teams.get("code", []), teams.get("team", []))))
        return df.reindex(columns=LAP_COLUMNS + ["year", "round", "roundNumber", "session"])

    def corners(self, key):
        return self._table("corners", key)

    def qualifying_results(self, key):
        return self._table("qualifying_results", key)

    def race_results(self, key):
        return self._table("race_results", key)


def get_store(backend: str | None = None) -> SessionStore:
    backend = (backend or os.environ.get("F1_DATA_BACKEND") or "json").lower()
    if backend == "json":
        return JsonSessionStore(Path(os.environ.get("F1_SESSIONS_DIR", DEFAULT_SESSIONS_DIR)))
    if backend == "parquet":
        root = os.environ.get("F1_PARQUET_ROOT") or str(REPO_ROOT / "data" / "parquet")
        return ParquetSessionStore(root)
    raise ValueError(f"Unknown F1_DATA_BACKEND {backend!r} (expected json or parquet)")
