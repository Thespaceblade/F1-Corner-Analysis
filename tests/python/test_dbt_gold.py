"""Run the dbt project over the synthetic silver fixture and check the gold numbers.

Skipped when dbt is not installed (pip install -r scripts/requirements/requirements-dbt.txt).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("dbt") is None, reason="dbt not installed")


@pytest.fixture(scope="module")
def gold(tmp_path_factory):
    duckdb = pytest.importorskip("duckdb")
    tmp = tmp_path_factory.mktemp("lake")
    subprocess.run([sys.executable, str(ROOT / "tests/dbt/make_silver_fixture.py"), str(tmp / "silver")], check=True)
    env = {
        **os.environ,
        "F1_SILVER_DIR": str(tmp / "silver"),
        "F1_GOLD_DIR": str(tmp / "gold"),
        "F1_WAREHOUSE": str(tmp / "warehouse.duckdb"),
    }
    result = subprocess.run(["bash", str(ROOT / "scripts/etl/build-gold.sh")], env=env, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    con = duckdb.connect()

    def query(sql: str):
        return con.sql(sql.replace("gold.", f"{tmp / 'gold'}/").replace(".pq", ".parquet")).fetchall()

    return query


def test_every_gold_table_is_written(gold):
    for table in ("dim_sessions", "fct_laps", "fct_driver_sessions", "fct_corner_performance",
                  "fct_tyre_stints", "fct_driver_standings", "fct_teammate_qualifying"):
        assert gold(f"select count(*) from 'gold.{table}.pq'")[0][0] > 0, table


def test_fuel_correction_recovers_the_tyre_wear(gold):
    # The fixture's laps get 0.08 s slower per lap of tyre age and 0.055 s
    # quicker per lap from fuel burn. After correction only the wear is left.
    slopes = gold("select distinct round(deg_s_per_lap, 3) from 'gold.fct_tyre_stints.pq' where deg_s_per_lap is not null")
    assert slopes == [(0.08,)]


def test_standings_add_up(gold):
    rows = gold("""
        select driver_code, points, wins, championship_position
        from 'gold.fct_driver_standings.pq' where round_number = 2 order by championship_position
    """)
    # VER 25 + 18, NOR 18 + 25 tie on points and wins; PER 15 + 12, PIA 12 + 15.
    assert [r[1] for r in rows] == [43, 43, 27, 27]
    assert {r[0] for r in rows[:2]} == {"VER", "NOR"}


def test_teammate_head_to_head(gold):
    rows = gold("""
        select driver_code, sum(beat_teammate::int) from 'gold.fct_teammate_qualifying.pq'
        where session_code = 'Q' group by 1 order by 1
    """)
    assert dict(rows) == {"NOR": 2, "PER": 0, "PIA": 0, "VER": 2}


def test_round_numbers_come_from_the_calendar(gold):
    rows = gold("select round_id, round_number from 'gold.dim_sessions.pq' group by all order by 2")
    assert rows == [("bahrain", 1), ("saudi-arabia", 2)]
