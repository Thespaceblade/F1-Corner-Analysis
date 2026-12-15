#!/usr/bin/env bash
# Build the gold layer: run the dbt project in transform/ over the silver
# Parquet dataset, test it, and write one Parquet file per gold table.
#
#   scripts/etl/build-gold.sh                 dbt build (models + tests)
#   scripts/etl/build-gold.sh test            any other dbt command and flags pass through
#
# F1_SILVER_DIR (default data/silver) and F1_GOLD_DIR (default data/gold) move
# the input and output. Run from anywhere; paths are relative to the repo root.
set -euo pipefail
cd "$(dirname "$0")/../.."

export F1_SILVER_DIR="${F1_SILVER_DIR:-data/silver}"
export F1_GOLD_DIR="${F1_GOLD_DIR:-data/gold}"
export F1_WAREHOUSE="${F1_WAREHOUSE:-data/warehouse.duckdb}"
export DBT_SEND_ANONYMOUS_USAGE_STATS=false
# Plain output when piped (CI logs, the ingest PR body).
[ -t 1 ] || export DBT_USE_COLORS=false

if [ ! -f "$F1_SILVER_DIR/manifest.json" ]; then
  echo "No silver dataset at $F1_SILVER_DIR. Run npm run data:pull (or data:build) first." >&2
  exit 1
fi
# DuckDB's COPY does not create folders.
mkdir -p "$F1_GOLD_DIR" "$(dirname "$F1_WAREHOUSE")"

cmd="${1:-build}"
[ $# -gt 0 ] && shift
dbt "$cmd" --project-dir transform --profiles-dir transform "$@"
