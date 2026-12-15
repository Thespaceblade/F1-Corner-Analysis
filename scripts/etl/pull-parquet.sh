#!/usr/bin/env bash
# Download the Parquet dataset from Azure Blob storage into data/parquet.
# Needs the Azure CLI, signed in (az login) with read access to the account.
# Usage: AZURE_STORAGE_ACCOUNT=<name> scripts/etl/pull-parquet.sh [dest]
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
DEST="${1:-data/parquet}"

mkdir -p "$DEST"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
az storage blob download-batch --account-name "$ACCOUNT" --auth-mode login \
  --source "$CONTAINER" --pattern 'parquet/*' --destination "$tmp" --overwrite \
  --only-show-errors -o none
# Blob names start with parquet/; copy their contents into DEST.
cp -R "$tmp/parquet/." "$DEST/"
echo "Pulled $(find "$DEST" -name '*.parquet' | wc -l | tr -d ' ') Parquet files into $DEST"
