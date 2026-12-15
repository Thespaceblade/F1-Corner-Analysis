#!/usr/bin/env python3
"""Convert per-session JSON to a partitioned Parquet dataset, and back.

The dataset is the source of truth for session data. It lives in Azure Blob
storage and the website and the analysis code query it with DuckDB.

Layout (Hive partitioned, one file per table per session):

    {root}/{table}/year=2026/round=abu-dhabi/session=Q/data.parquet
    {root}/manifest.json

Tables and their columns (camelCase, the same names as session.json):

    sessions            one row: meta fields, event, notes, qualifyingBoundaries
    drivers             one row per driver: code, team, number, defaultCompound
    laps                one row per lap (sectorTimesSeconds and flags are lists)
    corners             one row per corner pass, plus a "driver" column
    qualifying_results  official qualifying classification (Q and SQ)
    race_results        official race classification (R and S)

year, round and session are not stored inside the files: they come from the
partition path. Read with hive_partitioning enabled.

The conversion is lossless: `export` rebuilds a session.json that loads to the
same object as the original. Unknown keys raise instead of being dropped, so a
new field in the pipeline output cannot vanish silently.

Usage:
    python scripts/etl/session_parquet.py build  [--sessions public/data/sessions] [--out data/parquet]
    python scripts/etl/session_parquet.py export [--parquet data/parquet] [--out public/data/sessions]
    python scripts/etl/session_parquet.py check  [--sessions ...] [--parquet ...]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SESSIONS = ROOT / "public" / "data" / "sessions"
DEFAULT_PARQUET = ROOT / "data" / "parquet"
SCHEMA_VERSION = 1

TABLES = ("sessions", "drivers", "laps", "corners", "qualifying_results", "race_results")

# Every top-level key a session.json may have, in the order the pipeline writes them.
TOP_LEVEL_KEYS = ("meta", "drivers", "laps", "corners", "notes", "qualifyingBoundaries", "raceResults", "qualifyingResults")
META_KEYS = (
    "year", "round", "session", "generatedAt", "requestedDrivers", "status",
    "totalLapCount", "validLapCount", "outlierLapCount", "event", "availableDrivers",
)
EVENT_KEYS = ("name", "country", "officialName")
BOUNDARY_KEYS = ("q1Start", "q1End", "q2Start", "q2End", "q3Start", "q3End")

STR = pa.string()
I32 = pa.int32()
F64 = pa.float64()
BOOL = pa.bool_()

SCHEMAS: dict[str, pa.Schema] = {
    "sessions": pa.schema([
        ("generatedAt", STR),
        ("requestedDrivers", pa.list_(STR)),
        ("status", STR),
        ("totalLapCount", I32),
        ("validLapCount", I32),
        ("outlierLapCount", I32),
        ("event", pa.struct([(k, STR) for k in EVENT_KEYS])),
        ("availableDrivers", pa.list_(STR)),
        ("notes", pa.list_(STR)),
        ("qualifyingBoundaries", pa.struct([(k, F64) for k in BOUNDARY_KEYS])),
        # Which top-level keys the JSON had, in order. raceResults: [] and a
        # missing raceResults key mean different things to the pipeline checks.
        ("payloadKeys", pa.list_(STR)),
        ("metaKeys", pa.list_(STR)),
        ("eventKeys", pa.list_(STR)),
    ]),
    "drivers": pa.schema([
        ("code", STR),
        ("team", STR),
        ("number", I32),
        ("defaultCompound", STR),
    ]),
    "laps": pa.schema([
        ("driver", STR),
        ("lapNumber", I32),
        ("stint", I32),
        ("compound", STR),
        ("tyreLife", I32),
        ("lapTimeSeconds", F64),
        ("sessionTimeSeconds", F64),
        ("sectorTimesSeconds", pa.list_(F64)),
        ("isPersonalBest", BOOL),
        ("trackStatus", STR),
        ("hasData", BOOL),
        ("flags", pa.list_(STR)),
        ("isValid", BOOL),
    ]),
    "corners": pa.schema([
        ("driver", STR),
        ("detectedCornerIndex", I32),
        ("lapNumber", I32),
        ("entrySpeed", F64),
        ("apexSpeed", F64),
        ("exitSpeed", F64),
        ("cornerTime", F64),
        ("brakingDistance", F64),
        ("accelerationDistance", F64),
        ("entryDistance", F64),
        ("apexDistance", F64),
        ("exitDistance", F64),
        ("minSpeed", F64),
        ("cornerNumber", I32),
        ("cornerType", STR),
    ]),
    "qualifying_results": pa.schema([
        ("position", I32),
        ("driverCode", STR),
        ("driverNumber", I32),
        ("teamName", STR),
        ("q1Time", F64),
        ("q2Time", F64),
        ("q3Time", F64),
    ]),
    "race_results": pa.schema([
        ("position", I32),
        ("driverCode", STR),
        ("driverNumber", I32),
        ("teamName", STR),
        ("gridPosition", I32),
        ("status", STR),
        ("points", F64),
        ("classifiedPosition", STR),
        ("time", F64),
        ("lapsCompleted", I32),
    ]),
}

# Row keys that may be absent in a few older records (corner metadata added later).
OPTIONAL_ROW_KEYS = {"corners": {"cornerNumber", "cornerType"}}


@dataclass(frozen=True)
class SessionKey:
    year: int
    round: str
    session: str

    def partition(self) -> str:
        return f"year={self.year}/round={self.round}/session={self.session}"

    def as_dict(self) -> dict[str, Any]:
        return {"year": self.year, "round": self.round, "session": self.session}


class SchemaError(ValueError):
    pass


def _check_keys(where: str, obj: dict, allowed: Iterable[str]) -> None:
    extra = [k for k in obj if k not in set(allowed)]
    if extra:
        raise SchemaError(f"{where}: unknown keys {extra}. Add them to scripts/etl/session_parquet.py first.")


def _rows_table(name: str, rows: list[dict], where: str, extra: dict[str, list] | None = None) -> pa.Table:
    schema = SCHEMAS[name]
    row_cols = [f.name for f in schema if not (extra and f.name in extra)]
    optional = OPTIONAL_ROW_KEYS.get(name, set())
    for i, row in enumerate(rows):
        _check_keys(f"{where}[{i}]", row, row_cols)
        missing = [c for c in row_cols if c not in row and c not in optional]
        if missing:
            raise SchemaError(f"{where}[{i}]: missing keys {missing}")
    columns = {c: [row.get(c) for row in rows] for c in row_cols}
    if extra:
        columns.update(extra)
    # Rows that omitted an optional key must come back without it, so keep a
    # mask when any row is missing one.
    table = pa.table({f.name: pa.array(columns[f.name], type=f.type) for f in schema}, schema=schema)
    absent = {c: [c not in row for row in rows] for c in optional if any(c not in row for row in rows)}
    if absent:
        meta = {b"absentKeys": json.dumps({c: [i for i, a in enumerate(v) if a] for c, v in absent.items()}).encode()}
        table = table.replace_schema_metadata(meta)
    return table


def session_to_tables(payload: dict, key: SessionKey) -> dict[str, pa.Table]:
    """Split one session.json payload into one Arrow table per dataset table."""
    where = f"{key.year}/{key.round}/{key.session}"
    _check_keys(where, payload, TOP_LEVEL_KEYS)
    meta = payload.get("meta") or {}
    _check_keys(f"{where}.meta", meta, META_KEYS)
    event = meta.get("event") or {}
    _check_keys(f"{where}.meta.event", event, EVENT_KEYS)
    if (meta.get("year"), meta.get("round"), meta.get("session")) != (key.year, key.round, key.session):
        raise SchemaError(
            f"{where}: meta says {meta.get('year')}/{meta.get('round')}/{meta.get('session')}, "
            "which does not match the folder it was read from"
        )
    bounds = payload.get("qualifyingBoundaries")
    if bounds is not None:
        _check_keys(f"{where}.qualifyingBoundaries", bounds, BOUNDARY_KEYS)

    sessions = pa.table(
        {
            "generatedAt": [meta.get("generatedAt")],
            "requestedDrivers": [meta.get("requestedDrivers")],
            "status": [meta.get("status")],
            "totalLapCount": [meta.get("totalLapCount")],
            "validLapCount": [meta.get("validLapCount")],
            "outlierLapCount": [meta.get("outlierLapCount")],
            "event": [event if "event" in meta and meta["event"] is not None else None],
            "availableDrivers": [meta.get("availableDrivers")],
            "notes": [payload.get("notes")],
            "qualifyingBoundaries": [bounds],
            "payloadKeys": [list(payload.keys())],
            "metaKeys": [list(meta.keys())],
            "eventKeys": [list(event.keys())],
        },
        schema=SCHEMAS["sessions"],
    )

    drivers_obj = payload.get("drivers") or {}
    driver_rows = []
    for code, info in drivers_obj.items():
        if info.get("code") != code:
            raise SchemaError(f"{where}.drivers.{code}: code field is {info.get('code')!r}")
        driver_rows.append(info)

    corner_rows: list[dict] = []
    corner_drivers: list[str] = []
    for code, passes in (payload.get("corners") or {}).items():
        corner_rows.extend(passes)
        corner_drivers.extend([code] * len(passes))

    return {
        "sessions": sessions,
        "drivers": _rows_table("drivers", driver_rows, f"{where}.drivers"),
        "laps": _rows_table("laps", payload.get("laps") or [], f"{where}.laps"),
        "corners": _rows_table("corners", corner_rows, f"{where}.corners", extra={"driver": corner_drivers}),
        "qualifying_results": _rows_table("qualifying_results", payload.get("qualifyingResults") or [], f"{where}.qualifyingResults"),
        "race_results": _rows_table("race_results", payload.get("raceResults") or [], f"{where}.raceResults"),
    }


def _table_rows(table: pa.Table, drop: Iterable[str] = ()) -> list[dict]:
    rows = table.to_pylist()
    meta = table.schema.metadata or {}
    absent = json.loads(meta[b"absentKeys"]) if b"absentKeys" in meta else {}
    for col, idxs in absent.items():
        for i in idxs:
            rows[i].pop(col, None)
    for row in rows:
        for col in drop:
            row.pop(col, None)
    return rows


def tables_to_session(tables: dict[str, pa.Table], key: SessionKey) -> dict:
    """Inverse of session_to_tables."""
    s = tables["sessions"].to_pylist()[0]
    event_full = s["event"]
    event = None if event_full is None else {k: event_full[k] for k in s["eventKeys"]}
    meta_values = {
        "year": key.year,
        "round": key.round,
        "session": key.session,
        "generatedAt": s["generatedAt"],
        "requestedDrivers": s["requestedDrivers"],
        "status": s["status"],
        "totalLapCount": s["totalLapCount"],
        "validLapCount": s["validLapCount"],
        "outlierLapCount": s["outlierLapCount"],
        "event": event,
        "availableDrivers": s["availableDrivers"],
    }
    meta = {k: meta_values[k] for k in s["metaKeys"]}

    drivers = {row["code"]: row for row in _table_rows(tables["drivers"])}

    corners: dict[str, list] = {}
    corner_table = tables["corners"]
    driver_col = corner_table.column("driver").to_pylist()
    for code, row in zip(driver_col, _table_rows(corner_table, drop=("driver",))):
        corners.setdefault(code, []).append(row)
    # Drivers with an empty corner list are kept in the JSON; their order comes from drivers.
    corner_order = list(dict.fromkeys(driver_col))

    values = {
        "meta": meta,
        "drivers": drivers,
        "laps": _table_rows(tables["laps"]),
        "corners": {code: corners[code] for code in corner_order},
        "notes": s["notes"],
        "qualifyingBoundaries": s["qualifyingBoundaries"],
        "raceResults": _table_rows(tables["race_results"]),
        "qualifyingResults": _table_rows(tables["qualifying_results"]),
    }
    return {k: values[k] for k in s["payloadKeys"]}


def _empty_corner_drivers(payload: dict) -> list[str]:
    return [code for code, passes in (payload.get("corners") or {}).items() if not passes]


def parquet_bytes(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    # zstd + dictionary encoding: corners compress about 15x against indented JSON.
    pq.write_table(table, sink, compression="zstd", use_dictionary=True, write_statistics=True)
    return sink.getvalue()


def discover_json(sessions_dir: Path) -> list[tuple[SessionKey, Path]]:
    found = []
    for path in sorted(sessions_dir.glob("*/*/*/session.json")):
        session, rnd, year = path.parent.name, path.parent.parent.name, path.parent.parent.parent.name
        if year.isdigit():
            found.append((SessionKey(int(year), rnd, session), path))
    return found


def discover_parquet(parquet_dir: Path) -> list[SessionKey]:
    keys = []
    for path in sorted((parquet_dir / "sessions").glob("year=*/round=*/session=*/data.parquet")):
        parts = {p.split("=", 1)[0]: p.split("=", 1)[1] for p in path.parent.relative_to(parquet_dir / "sessions").parts}
        keys.append(SessionKey(int(parts["year"]), parts["round"], parts["session"]))
    return keys


def read_session_tables(parquet_dir: Path, key: SessionKey) -> dict[str, pa.Table]:
    return {t: pq.read_table(parquet_dir / t / key.partition() / "data.parquet") for t in TABLES}


def write_session(parquet_dir: Path, key: SessionKey, payload: dict) -> list[str]:
    """Write one session's files. Returns the paths (relative to the root) whose bytes changed."""
    if _empty_corner_drivers(payload):
        # A driver key with no corner rows has nowhere to live in the corners table.
        raise SchemaError(f"{key.partition()}: empty corner lists for {_empty_corner_drivers(payload)}")
    changed = []
    for table, data in session_to_tables(payload, key).items():
        rel = f"{table}/{key.partition()}/data.parquet"
        dest = parquet_dir / rel
        blob = parquet_bytes(data)
        if dest.exists() and dest.read_bytes() == blob:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
        changed.append(rel)
    return changed


def write_manifest(parquet_dir: Path) -> bool:
    """Rewrite manifest.json from the files on disk. Returns True when it changed."""
    sessions = []
    for key in discover_parquet(parquet_dir):
        files = {}
        for t in TABLES:
            p = parquet_dir / t / key.partition() / "data.parquet"
            files[t] = {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}
        sessions.append({**key.as_dict(), "files": files})
    manifest = {"schemaVersion": SCHEMA_VERSION, "tables": list(TABLES), "sessions": sessions}
    text = json.dumps(manifest, indent=2) + "\n"
    path = parquet_dir / "manifest.json"
    if path.exists() and path.read_text() == text:
        return False
    path.write_text(text)
    return True


def cmd_build(args: argparse.Namespace) -> int:
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    changed: list[str] = []
    found = discover_json(args.sessions)
    if not found:
        print(f"No session.json files under {args.sessions}", file=sys.stderr)
        return 1
    for key, path in found:
        changed.extend(write_session(out, key, json.loads(path.read_text())))
    if write_manifest(out):
        changed.append("manifest.json")
    total = sum(p.stat().st_size for p in out.rglob("*.parquet"))
    print(f"{len(found)} sessions -> {out} ({total / 1e6:.1f} MB of Parquet), {len(changed)} files changed")
    if args.changed_list:
        args.changed_list.write_text("".join(f"{c}\n" for c in changed))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    keys = discover_parquet(args.parquet)
    if args.years:
        keys = [k for k in keys if k.year in args.years]
    for key in keys:
        payload = tables_to_session(read_session_tables(args.parquet, key), key)
        dest = args.out / str(key.year) / key.round / key.session / "session.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(payload, indent=2, allow_nan=False))
    print(f"Exported {len(keys)} sessions from {args.parquet} to {args.out}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    bad = 0
    found = discover_json(args.sessions)
    for key, path in found:
        original = json.loads(path.read_text())
        try:
            rebuilt = tables_to_session(read_session_tables(args.parquet, key), key)
        except FileNotFoundError:
            print(f"MISSING {key.partition()}")
            bad += 1
            continue
        if rebuilt != original:
            print(f"DIFFERS {key.partition()}")
            bad += 1
    print(f"Checked {len(found)} sessions: {bad} problems")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="session JSON -> Parquet dataset")
    b.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    b.add_argument("--out", type=Path, default=DEFAULT_PARQUET)
    b.add_argument("--changed-list", type=Path, help="write the paths of changed files here, one per line")
    b.set_defaults(func=cmd_build)

    e = sub.add_parser("export", help="Parquet dataset -> session JSON (for the fetch and check scripts)")
    e.add_argument("--parquet", type=Path, default=DEFAULT_PARQUET)
    e.add_argument("--out", type=Path, default=DEFAULT_SESSIONS)
    e.add_argument("--years", type=int, nargs="*")
    e.set_defaults(func=cmd_export)

    c = sub.add_parser("check", help="confirm every session.json survives the round trip")
    c.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    c.add_argument("--parquet", type=Path, default=DEFAULT_PARQUET)
    c.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
