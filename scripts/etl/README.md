# Session data layer (Parquet + DuckDB)

Session data used to be 181 `session.json` files (2.1 GB) committed under
`public/data/sessions` and baked into the Docker image. It now lives in Azure
Blob storage as a Parquet dataset of about 76 MB, and the site queries it with
DuckDB.

```
OpenF1 / Jolpica ──> backfill_seasons.py ──> session.json (working files, not committed)
                                                 │
                                   session_parquet.py build
                                                 │
                                                 v
                  Azure Blob  f1-data/parquet/{table}/year=/round=/session=/data.parquet
                                                 │
                     lib/parquetData.ts (download + ETag cache, DuckDB queries)
                                                 │
                                                 v
                           /api/sessions/{year}/{round}/{session}
```

## Tables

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

npm run data:pull      # Blob -> data/parquet   (needs az login and AZURE_STORAGE_ACCOUNT)
npm run data:export    # data/parquet -> public/data/sessions/*.json, for the older scripts
npm run data:build     # public/data/sessions -> data/parquet (only rewrites files that changed)
npm run data:push      # data/parquet -> Blob
```

Ad hoc analysis over every season:

```sql
-- duckdb
SELECT year, driver, round(avg(apexSpeed), 1) AS avg_apex
FROM read_parquet('data/parquet/corners/*/*/*/data.parquet', hive_partitioning = true)
GROUP BY ALL ORDER BY avg_apex DESC LIMIT 10;
```

## Running the site locally

With the dataset pulled to `data/parquet`, add to `.env.local`:

```
DATA_SOURCE=parquet
```

`PARQUET_DIR` overrides the folder. To read straight from Blob instead, set
`PARQUET_BLOB_URL=https://<account>.blob.core.windows.net/f1-data/parquet`
(uses your `az login` through DefaultAzureCredential).

Without `DATA_SOURCE=parquet` the app still reads `public/data/sessions` JSON
(file mode), so `npm run data:export` also works.

## App settings

| Variable | Default | |
|---|---|---|
| `DATA_SOURCE` | (file mode) | `parquet` turns this source on. The Docker image sets it |
| `PARQUET_BLOB_URL` | | Container path in Blob. Managed identity, or a SAS token in the URL |
| `PARQUET_DIR` | `data/parquet` | Local dataset, used when `PARQUET_BLOB_URL` is empty |
| `PARQUET_CACHE_DIR` | OS temp dir | Where Blob files are cached |
| `PARQUET_CACHE_TTL_SECONDS` | `900` | After this, a cached file is revalidated with a HEAD request (ETag) |
| `DUCKDB_THREADS` / `DUCKDB_MEMORY_LIMIT` | `2` / `256MB` | Kept small for the 1 GiB Container App |

## Weekly ingestion

`.github/workflows/ingest-race-weekend.yml` pulls the dataset, exports JSON,
fetches new sessions, runs the checks, converts to Parquet and uploads only the
files that changed (manifest last). It then opens a PR with the rebuilt
sessions index and season caches; merging it deploys the site and lists the
new sessions.
