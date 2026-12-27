# Session data layers (bronze, silver, gold)

Session data used to be 181 `session.json` files (2.1 GB) committed under
`public/data/sessions` and baked into the Docker image. It now lives in Azure
Blob storage in layers (see the Architecture section of the main README):

- `bronze/`: raw OpenF1 and Jolpica responses, gzipped, append only (`bronze.py`)
- `silver/`: the Parquet dataset below, about 76 MB, which the site queries with DuckDB (`session_parquet.py`)
- `predictions/`: live qualifying predictions and scores as JSON, written once (`push-predictions.sh`, see `scripts/analytics/README.md`)
- `gold/`: analysis tables built from silver by the dbt project in `transform/` (`build-gold.sh`)

```
OpenF1 / Jolpica ──> cache/{openf1,jolpica} ──bronze.py stage──> Blob f1-data/bronze/
                         │
                  backfill_seasons.py ──> session.json (working files, not committed)
                                                 │
                                   session_parquet.py build
                                                 │
                                                 v
                  Azure Blob  f1-data/silver/{table}/year=/round=/session=/data.parquet
                                                 │
                     lib/parquetData.ts (download + ETag cache, DuckDB queries)
                                                 │
                                                 v
                           /api/sessions/{year}/{round}/{session}
```

## Silver tables

One file per table per session, Hive partitioned by `year`, `round` and
`session`. Columns keep the camelCase names from `session.json`.

| Table | Rows | Notes |
|---|---|---|
| `sessions` | 1 per session | meta, `event` struct, `notes`, `qualifyingBoundaries` struct, and the key order of the original JSON |
| `drivers` | 1 per driver | `code`, `team`, `number`, `defaultCompound` |
| `laps` | 1 per lap | `sectorTimesSeconds` and `flags` are list columns |
| `corners` | 1 per corner pass | the JSON's per-driver lists, flattened with a `driver` column. About 90% of the bytes |
| `qualifying_results` | 1 per driver | Q and SQ sessions |
| `race_results` | 1 per driver | R and S sessions |

`manifest.json` at the root lists every session with a SHA-256 per file.

The conversion is lossless: `session_parquet.py check` rebuilds every
`session.json` from Parquet and compares it with the original. A key the
converter does not know raises an error, so a new pipeline field has to be
added to the schema in `session_parquet.py` before it can be stored.

## Commands

```bash
pip install -r scripts/requirements/requirements-pipeline.txt

npm run data:pull      # Blob silver/ -> data/silver   (needs az login and AZURE_STORAGE_ACCOUNT)
npm run data:export    # data/silver -> public/data/sessions/*.json, for the older scripts
npm run data:build     # public/data/sessions -> data/silver (only rewrites files that changed)
npm run data:push      # data/silver -> Blob silver/
npm run data:gold      # data/silver -> data/gold with dbt (pip install -r scripts/requirements/requirements-dbt.txt)

scripts/etl/push-layer.sh gold                 # data/gold -> Blob gold/
scripts/etl/pull-layer.sh bronze data/bronze 'openf1/ingest_date=2026-12-*'   # part of bronze
python scripts/etl/bronze.py stage             # cache/{openf1,jolpica} -> data/bronze/{source}/ingest_date=today/
python scripts/etl/bronze.py restore           # newest bronze copy of each response -> cache/, for offline replays
```

Ad hoc analysis over every season:

```sql
-- duckdb
SELECT year, driver, round(avg(apexSpeed), 1) AS avg_apex
FROM read_parquet('data/silver/corners/*/*/*/data.parquet', hive_partitioning = true)
GROUP BY ALL ORDER BY avg_apex DESC LIMIT 10;
```

## Running the site locally

With the dataset pulled to `data/silver`, add to `.env.local`:

```
DATA_SOURCE=parquet
```

`PARQUET_DIR` overrides the folder. To read straight from Blob instead, set
`PARQUET_BLOB_URL=https://<account>.blob.core.windows.net/f1-data/silver`
(uses your `az login` through DefaultAzureCredential).

Without `DATA_SOURCE=parquet` the app still reads `public/data/sessions` JSON
(file mode), so `npm run data:export` also works.

## App settings

| Variable | Default | |
|---|---|---|
| `DATA_SOURCE` | (file mode) | `parquet` turns this source on. The Docker image sets it |
| `PARQUET_BLOB_URL` | | Container path in Blob. Managed identity, or a SAS token in the URL |
| `PARQUET_DIR` | `data/silver` | Local dataset, used when `PARQUET_BLOB_URL` is empty |
| `PARQUET_CACHE_DIR` | OS temp dir | Where Blob files are cached |
| `PARQUET_CACHE_TTL_SECONDS` | `900` | After this, a cached file is revalidated with a HEAD request (ETag) |
| `DUCKDB_THREADS` / `DUCKDB_MEMORY_LIMIT` | `2` / `256MB` | Kept small for the 1 GiB Container App |

## Replaying from bronze

Fixing something in the fetch or corner code means rebuilding silver. Bronze
holds every response, so that needs no API calls:

```bash
scripts/etl/pull-layer.sh bronze
python scripts/etl/bronze.py restore
python scripts/data_fetching/backfill_seasons.py --years 2026 --source openf1 --force
npm run data:build && npm run data:gold
```

## Weekly ingestion

`.github/workflows/ingest-race-weekend.yml` pulls silver, exports JSON,
fetches new sessions, archives the raw responses to bronze, converts to
Parquet, builds and tests gold with dbt, runs the checks, and uploads only the
silver files that changed (manifest last) plus the gold tables. A failing check
or dbt test keeps silver and gold from being uploaded; bronze is uploaded either way. It then opens a PR with the rebuilt
sessions index and season caches; merging it deploys the site and lists the
new sessions.
