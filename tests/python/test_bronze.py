import gzip
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bronze", ROOT / "scripts" / "etl" / "bronze.py")
bronze = importlib.util.module_from_spec(spec)
sys.modules["bronze"] = bronze
spec.loader.exec_module(bronze)


def write(path: Path, obj, mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_stage_gzips_raw_responses_with_a_manifest(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "bronze"
    write(cache / "openf1" / "laps_session_key=1.json", [{"lap_number": 1}])
    write(cache / "jolpica" / "2024_1_results.json_limit=100.json", {"MRData": {}})
    written = bronze.stage(cache, out, "2024-03-04", newer_than=None)
    assert sorted(written) == [
        "jolpica/ingest_date=2024-03-04/2024_1_results.json_limit=100.json.gz",
        "jolpica/ingest_date=2024-03-04/_manifest.json",
        "openf1/ingest_date=2024-03-04/_manifest.json",
        "openf1/ingest_date=2024-03-04/laps_session_key=1.json.gz",
    ]
    part = out / "openf1" / "ingest_date=2024-03-04"
    assert json.loads(gzip.decompress((part / "laps_session_key=1.json.gz").read_bytes())) == [{"lap_number": 1}]
    manifest = json.loads((part / "_manifest.json").read_text())
    assert manifest["count"] == 1 and "laps_session_key=1.json.gz" in manifest["files"]


def test_stage_only_takes_files_newer_than_the_marker(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "bronze"
    write(cache / "openf1" / "old.json", [], mtime=1_000)
    write(cache / "openf1" / "new.json", [], mtime=3_000)
    written = bronze.stage(cache, out, "2024-03-04", newer_than=2_000)
    assert "openf1/ingest_date=2024-03-04/new.json.gz" in written
    assert not any("old.json" in w for w in written)


def test_restore_puts_back_the_newest_copy(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "bronze"
    write(cache / "openf1" / "laps.json", ["monday"])
    bronze.stage(cache, out, "2024-03-04", None)
    write(cache / "openf1" / "laps.json", ["tuesday"])
    bronze.stage(cache, out, "2024-03-05", None)
    # Both days are kept.
    assert len(list(out.glob("openf1/ingest_date=*/laps.json.gz"))) == 2

    fresh = tmp_path / "fresh-cache"
    assert bronze.restore(out, fresh) == 1
    assert json.loads((fresh / "openf1" / "laps.json").read_text()) == ["tuesday"]
