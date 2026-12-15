# transform: silver to gold with dbt on DuckDB

This dbt project turns the silver Parquet dataset into the gold tables. DuckDB
reads silver straight from Parquet, so there is no warehouse to load first, and
each gold model is written back out as one Parquet file.

```bash
pip install -r scripts/requirements/requirements-pipeline.txt -r scripts/requirements/requirements-dbt.txt
npm run data:pull        # silver from Blob into data/silver (needs az login)
npm run data:gold        # dbt build: models + tests -> data/gold/*.parquet
```

`scripts/etl/build-gold.sh` wraps `dbt` with the right project and profile
folders. Extra arguments pass through, for example
`scripts/etl/build-gold.sh build --select fct_tyre_stints+` or
`scripts/etl/build-gold.sh docs generate`.

| Variable | Default | |
|---|---|---|
| `F1_SILVER_DIR` | `data/silver` | Input dataset |
| `F1_GOLD_DIR` | `data/gold` | Where gold Parquet files go |
| `F1_WAREHOUSE` | `data/warehouse.duckdb` | DuckDB file holding the staging views, handy for poking around afterwards |

## Models

**Staging** (`models/staging`, views). One per silver table, plus the season
calendars from `public/data/calendar*.json`. This is where cleaning happens:
snake_case names, a `session_id` key (`2026-abu-dhabi-Q`), tyre compounds
normalised (the fetchers wrote `nan`, `None` and `UNKNOWN` for missing ones),
green, pit and red flag markers on laps, and corner passes with impossible
readings dropped.

**Marts** (`models/marts`, written to gold):

| Model | Grain | Highlights |
|---|---|---|
| `dim_sessions` | session | round number and date from the calendar, session type, lap counts |
| `fct_laps` | valid lap | gap to session best and to the driver's own best, % of session best |
| `fct_driver_sessions` | driver × session | best and median green-flag lap, gap to fastest, official position, grid, points |
| `fct_corner_performance` | driver × session × corner | median apex/entry/exit speed, corner time, braking distance, rank at that corner |
| `fct_tyre_stints` | race stint | fuel-corrected degradation in s/lap, the same method as `scripts/analytics/tyre_deg.py` |
| `fct_driver_standings` | driver × round | running championship points, wins, podiums, position |
| `fct_teammate_qualifying` | driver × session | best qualifying time against the teammate's |

## Tests

`dbt build` runs 45 tests alongside the models and skips anything downstream
of a failing test. They cover keys (unique, not null, relationships between
sessions, laps and drivers), allowed values, value ranges (lap times, apex
speeds, points) and a few singular checks in `tests/singular`: one winner per
race, a race winner scoring 25 or 26 points, standings never going down, and
no finished session reaching gold without laps. The degradation range check is
a warning rather than an error, because a drying track (Canada 2024) genuinely
produces stints that get quicker by more than a second a lap.

CI builds the project over a synthetic silver dataset
(`tests/dbt/make_silver_fixture.py`) and `tests/python/test_dbt_gold.py`
checks the numbers that come out, for example that fuel correction recovers
the tyre wear built into the fixture exactly.

## Querying gold

```sql
-- duckdb
SELECT driver_code, team_name, points, wins
FROM 'data/gold/fct_driver_standings.parquet'
WHERE year = 2025
QUALIFY round_number = max(round_number) OVER ()
ORDER BY points DESC LIMIT 5;
```

In Blob the same files sit under `f1-data/gold/`.
