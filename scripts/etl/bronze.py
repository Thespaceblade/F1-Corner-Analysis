#!/usr/bin/env python3
"""Bronze layer: keep every raw API response the pipeline fetched.

The OpenF1 and Jolpica clients (scripts/fastf1_pipeline/openf1.py) save each
response they download under cache/openf1/ and cache/jolpica/. This script
copies those files, gzipped and untouched, into an append-only bronze dataset:

    {root}/{source}/ingest_date=2026-12-15/{request}.json.gz
    {root}/{source}/ingest_date=2026-12-15/_manifest.json

A file is never rewritten once uploaded: a later fetch of the same request
lands under a new ingest_date, so the history of what the APIs returned is
kept. That makes silver rebuildable without calling the APIs again, for
example after fixing corner detection: `restore` puts the newest copy of each
response back in the cache, and backfill_seasons.py --force then replays from
it offline.

Usage:
    python scripts/etl/bronze.py stage   [--cache cache] [--out data/bronze] [--newer-than FILE] [--changed-list FILE]
    python scripts/etl/bronze.py restore [--bronze data/bronze] [--cache cache]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = ROOT / "cache"
DEFAULT_BRONZE = ROOT / "data" / "bronze"
SOURCES = ("openf1", "jolpica")
PARTITION_RE = re.compile(r"^ingest_date=(\d{4}-\d{2}-\d{2})$")
MANIFEST = "_manifest.json"


def gzip_bytes(data: bytes) -> bytes:
    # mtime=0 keeps the output identical for identical input.
    return gzip.compress(data, compresslevel=9, mtime=0)


def stage(cache: Path, out: Path, ingest_date: str, newer_than: float | None) -> list[str]:
    """Copy new cache files into bronze. Returns paths written, relative to out."""
    written: list[str] = []
    for source in SOURCES:
        src_dir = cache / source
        if not src_dir.is_dir():
            continue
        files = sorted(p for p in src_dir.iterdir() if p.is_file() and p.suffix == ".json")
        if newer_than is not None:
            files = [p for p in files if p.stat().st_mtime > newer_than]
        if not files:
            continue
        part = out / source / f"ingest_date={ingest_date}"
        part.mkdir(parents=True, exist_ok=True)
        manifest_path = part / MANIFEST
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"files": {}}
        for path in files:
            raw = path.read_bytes()
            json.loads(raw)  # refuse to archive something that is not JSON
            name = path.name + ".gz"
            (part / name).write_bytes(gzip_bytes(raw))
            manifest["files"][name] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            written.append(f"{source}/ingest_date={ingest_date}/{name}")
        manifest.update(source=source, ingestDate=ingest_date, count=len(manifest["files"]))
        manifest["files"] = dict(sorted(manifest["files"].items()))
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        written.append(f"{source}/ingest_date={ingest_date}/{MANIFEST}")
    return written


def latest_files(bronze: Path, source: str) -> dict[str, Path]:
    """Newest bronze copy of each request for one source."""
    latest: dict[str, Path] = {}
    src_dir = bronze / source
    if not src_dir.is_dir():
        return latest
    parts = sorted(p for p in src_dir.iterdir() if p.is_dir() and PARTITION_RE.match(p.name))
    for part in parts:  # oldest first, so newer dates win
        for f in part.glob("*.json.gz"):
            latest[f.name[: -len(".gz")]] = f
    return latest


def restore(bronze: Path, cache: Path) -> int:
    count = 0
    for source in SOURCES:
        dest = cache / source
        for name, f in latest_files(bronze, source).items():
            dest.mkdir(parents=True, exist_ok=True)
            with gzip.open(f, "rb") as src, open(dest / name, "wb") as dst:
                shutil.copyfileobj(src, dst)
            count += 1
    return count


def cmd_stage(args: argparse.Namespace) -> int:
    newer = args.newer_than.stat().st_mtime if args.newer_than else None
    written = stage(args.cache, args.out, args.date, newer)
    if args.changed_list:
        args.changed_list.write_text("".join(f"{w}\n" for w in written))
    raw = sum(1 for w in written if not w.endswith(MANIFEST))
    print(f"Staged {raw} raw responses into {args.out} (ingest_date={args.date})")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    print(f"Restored {restore(args.bronze, args.cache)} responses from {args.bronze} into {args.cache}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    s = sub.add_parser("stage", help="cache/{openf1,jolpica} -> bronze dataset")
    s.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    s.add_argument("--out", type=Path, default=DEFAULT_BRONZE)
    s.add_argument("--date", default=today, help="ingest_date partition (default: today, UTC)")
    s.add_argument("--newer-than", type=Path, help="only files modified after this file (a marker touched before fetching)")
    s.add_argument("--changed-list", type=Path, help="write the paths written here, one per line")
    s.set_defaults(func=cmd_stage)

    r = sub.add_parser("restore", help="bronze dataset -> cache, newest copy of each response")
    r.add_argument("--bronze", type=Path, default=DEFAULT_BRONZE)
    r.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    r.set_defaults(func=cmd_restore)

    args = parser.parse_args(argv)
    if args.cmd == "stage" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        parser.error("--date must look like 2026-12-15")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
